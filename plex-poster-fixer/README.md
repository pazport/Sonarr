# Plex Poster Fixer

Fixes Plex posters and backgrounds that show up blank or missing.

For every movie, show, season and episode it:

1. Looks up the artwork that is currently selected.
2. "Unselects" it by selecting a different available poster or background.
3. Selects the original again.

This makes Plex re-process the artwork, which usually brings back missing
posters. If an item has no poster selected at all, the first available one is
selected. Your chosen artwork stays the same: the tool always goes back to the
original. If a poster or background field wasn't locked before, it is unlocked
again afterwards, so later metadata refreshes keep working as before.

## What you need

- **Plex token**: see [Finding an authentication token](https://support.plex.tv/articles/204059436-finding-an-authentication-token-x-plex-token/).
- **Plex URL**, e.g. `http://192.168.1.10:32400`. Or leave it out and pick the
  server from your plex.tv account by name (`PLEX_SERVER`) or from a menu.

## Build

```bash
docker build -t plex-poster-fixer ./plex-poster-fixer
```

## Run

With a URL:

```bash
docker run --rm -e PLEX_URL=http://192.168.1.10:32400 -e PLEX_TOKEN=xxxx plex-poster-fixer
```

Choose the server from a menu (needs `-it`):

```bash
docker run --rm -it -e PLEX_TOKEN=xxxx plex-poster-fixer
```

Choose the server by name:

```bash
docker run --rm -e PLEX_TOKEN=xxxx -e "PLEX_SERVER=My Plex Server" plex-poster-fixer
```

Try it first without changing anything:

```bash
docker run --rm -e PLEX_URL=http://192.168.1.10:32400 -e PLEX_TOKEN=xxxx -e DRY_RUN=true plex-poster-fixer
```

Or edit `docker-compose.yml` and run:

```bash
docker compose up --build
```

## Options

| Variable      | Flag               | Default                         | Description |
|---------------|--------------------|---------------------------------|-------------|
| `PLEX_TOKEN`  | `--token`          | (required)                      | Plex token |
| `PLEX_URL`    | `--url`            |                                 | Direct server URL |
| `PLEX_SERVER` | `--server`         |                                 | Server name on your plex.tv account (used if no URL) |
| `LIBRARIES`   | `--libraries`      | all movie and TV libraries      | Comma-separated library names |
| `ARTWORK`     | `--artwork`        | `poster,art`                    | `poster` and/or `art` (background) |
| `LEVELS`      | `--levels`         | `movie,show,season,episode`     | Which item types to process |
| `DRY_RUN`     | `--dry-run`        | `false`                         | Report only, change nothing |
| `DELAY`       | `--delay`          | `0.1`                           | Seconds between API calls |
| `VERBOSE`     | `-v`               | `false`                         | Log every item |
|               | `--list-servers`   |                                 | List the servers on your account and exit |
|               | `--list-libraries` |                                 | List the libraries on the server and exit |

Exit codes: `0` success, `1` configuration or connection error, `2` finished
but some items failed (see the warnings in the log).

## Notes

- Large libraries take a while: each item needs a few API calls per artwork
  type. To go faster, use `LEVELS=movie,show,season` (skip episodes) or
  `ARTWORK=poster`.
- For a URL on the same machine as Docker, use the host's LAN IP rather than
  `localhost`, or add `--network host`.
