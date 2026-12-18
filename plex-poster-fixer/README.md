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

## Web UI (default)

```bash
docker build -t plex-poster-fixer ./plex-poster-fixer
```

```bash
docker run -d --name plex-poster-fixer -p 8484:8484 -v ./config:/config plex-poster-fixer
```

Or use `docker compose up -d --build` with the included `docker-compose.yml`.

Open `http://<docker-host>:8484` and:

1. Paste your Plex token.
2. Enter your Plex URL, **or** press **Find servers** and choose one from your account.
3. Press **Load libraries** and tick the libraries to fix (none ticked = all).
4. Choose posters and/or backgrounds and which item types (movies, shows, seasons, episodes).
5. Tick **Dry run** for a first test, then press **Start fixing**.

While it runs you see the movie or episode being fixed with its poster, a
progress bar with time left, counts of fixed / no artwork / failed items, a
live activity list, a list of failures with the Plex error, and the log.
**Stop** finishes the current item and stops.

Settings are saved in `/config/settings.json`, which includes your Plex token
(file mode 600). The token is never sent back to the browser.

The UI has no login by default, so keep it on your home network. To ask for
a password, set `UI_PASSWORD` (any username works):

```bash
docker run -d -p 8484:8484 -v ./config:/config -e UI_PASSWORD=change-me plex-poster-fixer
```

`PLEX_URL`, `PLEX_TOKEN`, `PLEX_SERVER` and the other variables below pre-fill
the form until you save settings in the UI.

## Command line

The command-line version is still included:

```bash
docker run --rm --entrypoint python -e PLEX_URL=http://192.168.1.10:32400 -e PLEX_TOKEN=xxxx -e DRY_RUN=true plex-poster-fixer plex_poster_fixer.py
```

To pick the server from a menu, leave out `PLEX_URL` and add `-it`.

## Options

| Variable      | CLI flag           | Default                         | Description |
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

Web UI only: `WEB_PORT` (default `8484`), `CONFIG_DIR` (default `/config`), `UI_PASSWORD`.

CLI exit codes: `0` success, `1` configuration or connection error, `2` finished
but some items failed (see the warnings in the log).

## Notes

- Large libraries take a while: each item needs a few API calls per artwork
  type. To go faster, use `LEVELS=movie,show,season` (skip episodes) or
  `ARTWORK=poster`.
- For a URL on the same machine as Docker, use the host's LAN IP rather than
  `localhost`, or add `--network host`.
