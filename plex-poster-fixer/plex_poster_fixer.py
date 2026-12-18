#!/usr/bin/env python3
"""
Plex Poster Fixer

Connects to a Plex Media Server and, for every movie, show, season and episode,
"unselects" the current poster/background (by selecting a different one) and
then reselects the original. This forces Plex to re-process the artwork, which
fixes posters that show up blank or missing in Plex clients.

Configuration is via environment variables (CLI flags override them):

  PLEX_TOKEN      Your Plex token (required)
  PLEX_URL        Direct URL to the server, e.g. http://192.168.1.10:32400
  PLEX_SERVER     Server name to pick from your plex.tv account (used when
                  PLEX_URL is not set). If neither is set and you run with a
                  terminal attached (docker run -it), you are asked to choose.
  LIBRARIES       Comma-separated library names to process (default: all movie
                  and TV libraries)
  ARTWORK         Comma-separated: poster, art (default: poster,art)
  LEVELS          Comma-separated: movie, show, season, episode
                  (default: all four)
  DRY_RUN         true/false - only report what would be done (default: false)
  DELAY           Seconds to wait between API calls (default: 0.1)
"""

import argparse
import logging
import os
import sys
import time

import requests
from plexapi.exceptions import BadRequest, NotFound, Unauthorized
from plexapi.myplex import MyPlexAccount
from plexapi.server import PlexServer

log = logging.getLogger("plex-poster-fixer")

ALL_LEVELS = ("movie", "show", "season", "episode")
ALL_ARTWORK = ("poster", "art")

# artwork type -> (method listing choices, Plex field name holding the lock)
ARTWORK_TYPES = {
    "poster": ("posters", "thumb"),
    "art": ("arts", "art"),
}


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "y", "on")


def env_list(name, default=None):
    value = os.environ.get(name, "")
    items = [v.strip() for v in value.split(",") if v.strip()]
    return items or list(default or [])


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Reselect Plex posters and backgrounds to fix missing artwork.")
    p.add_argument("--url", default=os.environ.get("PLEX_URL"), help="Plex server URL (env PLEX_URL)")
    p.add_argument("--token", default=os.environ.get("PLEX_TOKEN"), help="Plex token (env PLEX_TOKEN)")
    p.add_argument("--server", default=os.environ.get("PLEX_SERVER"), help="Server name from your plex.tv account (env PLEX_SERVER)")
    p.add_argument("--libraries", default=None, help="Comma-separated library names (env LIBRARIES)")
    p.add_argument("--artwork", default=None, help="Comma-separated: poster,art (env ARTWORK)")
    p.add_argument("--levels", default=None, help="Comma-separated: movie,show,season,episode (env LEVELS)")
    p.add_argument("--delay", type=float, default=float(os.environ.get("DELAY", "0.1")), help="Seconds between API calls (env DELAY)")
    p.add_argument("--dry-run", action="store_true", default=env_bool("DRY_RUN"), help="Only report what would change (env DRY_RUN)")
    p.add_argument("--list-servers", action="store_true", help="List servers on your account and exit")
    p.add_argument("--list-libraries", action="store_true", help="List libraries on the server and exit")
    p.add_argument("-v", "--verbose", action="store_true", default=env_bool("VERBOSE"), help="Log every item (env VERBOSE)")
    args = p.parse_args(argv)

    args.libraries = [s.strip() for s in args.libraries.split(",") if s.strip()] if args.libraries else env_list("LIBRARIES")
    args.artwork = [s.strip().lower() for s in args.artwork.split(",") if s.strip()] if args.artwork else env_list("ARTWORK", ALL_ARTWORK)
    args.levels = [s.strip().lower() for s in args.levels.split(",") if s.strip()] if args.levels else env_list("LEVELS", ALL_LEVELS)

    bad = [a for a in args.artwork if a not in ALL_ARTWORK]
    if bad:
        p.error(f"unknown artwork type(s) {bad}; choose from {list(ALL_ARTWORK)}")
    bad = [lv for lv in args.levels if lv not in ALL_LEVELS]
    if bad:
        p.error(f"unknown level(s) {bad}; choose from {list(ALL_LEVELS)}")
    if not args.token:
        p.error("a Plex token is required (set PLEX_TOKEN or pass --token)")
    return args


# --------------------------------------------------------------------------- #
# Server selection
# --------------------------------------------------------------------------- #

def account_servers(token):
    account = MyPlexAccount(token=token)
    return [r for r in account.resources() if "server" in (r.provides or "")]


def choose_interactively(servers):
    print("\nPlex servers on your account:")
    for i, s in enumerate(servers, 1):
        print(f"  {i}) {s.name}")
    while True:
        choice = input(f"Select a server [1-{len(servers)}]: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(servers):
            return servers[int(choice) - 1]
        print("Invalid choice, try again.")


def connect(args):
    if args.url:
        log.info("Connecting to %s", args.url)
        return PlexServer(args.url, args.token)

    servers = account_servers(args.token)
    if not servers:
        raise SystemExit("No Plex servers found on this account.")

    if args.server:
        match = [s for s in servers if s.name.lower() == args.server.lower()]
        if not match:
            names = ", ".join(s.name for s in servers)
            raise SystemExit(f"Server '{args.server}' not found. Available: {names}")
        resource = match[0]
    elif len(servers) == 1:
        resource = servers[0]
    elif sys.stdin.isatty():
        resource = choose_interactively(servers)
    else:
        names = "\n  ".join(s.name for s in servers)
        raise SystemExit(
            "Several servers found; set PLEX_SERVER (or PLEX_URL), or run with -it to choose:\n  " + names
        )

    log.info("Connecting to server '%s' via plex.tv", resource.name)
    return resource.connect()


# --------------------------------------------------------------------------- #
# Artwork fixing
# --------------------------------------------------------------------------- #

def describe(item):
    t = item.type
    if t == "episode":
        return f"{item.grandparentTitle} - S{(item.parentIndex or 0):02d}E{(item.index or 0):02d} - {item.title}"
    if t == "season":
        return f"{item.parentTitle} - {item.title}"
    year = getattr(item, "year", None)
    return f"{item.title} ({year})" if year else item.title


def reselect(item, kind, dry_run=False, delay=0.0):
    """
    Unselect the current artwork of `kind` ('poster' or 'art') by selecting an
    alternative, then select the original again. Returns a short status string.
    """
    list_method, field = ARTWORK_TYPES[kind]
    choices = getattr(item, list_method)()
    if not choices:
        return "none-available"

    current = next((c for c in choices if c.selected), None)
    if current is None:
        # Nothing selected at all: this is a typical "missing poster". Pick the first one.
        current = choices[0]
    alternative = next((c for c in choices if c.ratingKey != current.ratingKey), None)

    was_locked = item.isLocked(field)

    if dry_run:
        return "would-reselect" if alternative else "would-reapply"

    if alternative is not None:
        alternative.select()          # "unselect" the current one
        if delay:
            time.sleep(delay)
    current.select()                  # select the original again
    if delay:
        time.sleep(delay)

    # Selecting artwork makes Plex lock the field; restore the original state
    # so future metadata refreshes keep working as before.
    if not was_locked:
        if kind == "poster":
            item.unlockPoster()
        else:
            item.unlockArt()

    return "reselected" if alternative else "reapplied"


def items_for_section(section, levels):
    if section.type == "movie":
        if "movie" in levels:
            yield "movie", section.all(libtype="movie")
    elif section.type == "show":
        for level in ("show", "season", "episode"):
            if level in levels:
                yield level, section.all(libtype=level)


def run(plex, args):
    sections = [s for s in plex.library.sections() if s.type in ("movie", "show")]
    if args.libraries:
        wanted = {n.lower() for n in args.libraries}
        missing = wanted - {s.title.lower() for s in sections}
        if missing:
            log.warning("Libraries not found (or not movie/TV): %s", ", ".join(sorted(missing)))
        sections = [s for s in sections if s.title.lower() in wanted]

    if not sections:
        log.error("No movie or TV libraries to process.")
        return 1

    totals = {"ok": 0, "skipped": 0, "failed": 0}
    for section in sections:
        log.info("=== Library: %s (%s) ===", section.title, section.type)
        for level, items in items_for_section(section, args.levels):
            log.info("%s: %d %ss", section.title, len(items), level)
            for n, item in enumerate(items, 1):
                name = describe(item)
                for kind in args.artwork:
                    try:
                        status = reselect(item, kind, dry_run=args.dry_run, delay=args.delay)
                    except (BadRequest, NotFound) as e:
                        totals["failed"] += 1
                        log.warning("[%s] %s: %s failed: %s", level, name, kind, e)
                        continue
                    except Exception as e:  # keep going on unexpected errors
                        totals["failed"] += 1
                        log.warning("[%s] %s: %s failed: %r", level, name, kind, e)
                        continue
                    if status == "none-available":
                        totals["skipped"] += 1
                    else:
                        totals["ok"] += 1
                    log.debug("[%s] %s: %s %s", level, name, kind, status)
                if n % 100 == 0:
                    log.info("%s: %d/%d %ss done", section.title, n, len(items), level)

    log.info("Finished. fixed=%d skipped(no artwork)=%d failed=%d%s",
             totals["ok"], totals["skipped"], totals["failed"], " (dry run)" if args.dry_run else "")
    return 0 if totals["failed"] == 0 else 2


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    try:
        if args.list_servers:
            for s in account_servers(args.token):
                print(s.name)
            return 0

        plex = connect(args)
        log.info("Connected to '%s' (version %s)", plex.friendlyName, plex.version)

        if args.list_libraries:
            for s in plex.library.sections():
                print(f"{s.title}\t{s.type}")
            return 0

        return run(plex, args)
    except Unauthorized:
        log.error("Plex rejected the token (401 Unauthorized). Check PLEX_TOKEN.")
        return 1
    except requests.exceptions.RequestException as e:
        log.error("Could not reach Plex: %s", e)
        return 1
    except KeyboardInterrupt:
        log.warning("Interrupted.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
