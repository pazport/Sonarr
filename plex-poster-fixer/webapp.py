#!/usr/bin/env python3
"""
Web UI for Plex Poster Fixer.

Enter Plex details, choose libraries, start/stop a run and watch progress,
including which movie or show is being fixed right now.

Environment:
  WEB_PORT      Port to listen on (default 8484)
  CONFIG_DIR    Where settings.json is stored (default /config)
  UI_PASSWORD   Optional. If set, the UI asks for this password (any username).
  PLEX_URL, PLEX_TOKEN, PLEX_SERVER, LIBRARIES, ARTWORK, LEVELS, DRY_RUN, DELAY
                Used as initial settings until you save settings in the UI.
"""

import collections
import json
import logging
import os
import secrets
import threading
import time
from functools import wraps
from types import SimpleNamespace

from flask import Flask, Response, jsonify, request, send_from_directory
from plexapi.exceptions import Unauthorized

import plex_poster_fixer as core

CONFIG_DIR = os.environ.get("CONFIG_DIR", "/config")
SETTINGS_FILE = os.path.join(CONFIG_DIR, "settings.json")
UI_PASSWORD = os.environ.get("UI_PASSWORD", "")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

app = Flask(__name__, static_folder=None)
log = logging.getLogger("plex-poster-fixer")


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #

def default_settings():
    return {
        "url": os.environ.get("PLEX_URL", ""),
        "token": os.environ.get("PLEX_TOKEN", ""),
        "server": os.environ.get("PLEX_SERVER", ""),
        "libraries": core.env_list("LIBRARIES"),
        "artwork": core.env_list("ARTWORK", core.ALL_ARTWORK),
        "levels": core.env_list("LEVELS", core.ALL_LEVELS),
        "dry_run": core.env_bool("DRY_RUN"),
        "delay": float(os.environ.get("DELAY", "0.1") or 0.1),
    }


def load_settings():
    settings = default_settings()
    try:
        with open(SETTINGS_FILE) as f:
            settings.update(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        log.warning("Could not read %s: %s", SETTINGS_FILE, e)
    return settings


def save_settings(settings):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def public_settings(settings):
    """Settings as sent to the browser: the token itself is never sent back."""
    out = dict(settings)
    token = out.pop("token", "")
    out["token_set"] = bool(token)
    out["token_hint"] = ("…" + token[-4:]) if len(token) >= 8 else ""
    return out


def clean_settings(data, current):
    """Validate settings posted from the browser and merge them into current."""
    s = dict(current)
    s["url"] = str(data.get("url", s["url"]) or "").strip().rstrip("/")
    s["server"] = str(data.get("server", s["server"]) or "").strip()
    token = str(data.get("token") or "").strip()
    if token:  # empty means "keep the saved token"
        s["token"] = token
    if "libraries" in data:
        s["libraries"] = [str(x) for x in data["libraries"] or []]
    if "artwork" in data:
        s["artwork"] = [a for a in data["artwork"] or [] if a in core.ALL_ARTWORK]
    if "levels" in data:
        s["levels"] = [lv for lv in data["levels"] or [] if lv in core.ALL_LEVELS]
    if "dry_run" in data:
        s["dry_run"] = bool(data["dry_run"])
    if "delay" in data:
        try:
            s["delay"] = max(0.0, min(10.0, float(data["delay"])))
        except (TypeError, ValueError):
            pass
    return s


# --------------------------------------------------------------------------- #
# Job state
# --------------------------------------------------------------------------- #

class LogBuffer(logging.Handler):
    def __init__(self, maxlen=500):
        super().__init__()
        self.lines = collections.deque(maxlen=maxlen)
        self.seq = 0
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.seq += 1
            self.lines.append({"seq": self.seq, "level": record.levelname, "text": self.format(record)})
        except Exception:
            self.handleError(record)


log_buffer = LogBuffer()


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.stop_requested = False
        self.plex = None
        self.reset()

    def reset(self):
        self.state = {
            "status": "idle",        # idle, connecting, loading, running, stopping, done, stopped, error
            "error": None,
            "server": None,
            "dry_run": False,
            "started_at": None,
            "finished_at": None,
            "total": 0,
            "processed": 0,
            "ok": 0,
            "skipped": 0,
            "failed": 0,
            "plan": [],
            "current": None,
        }
        self.recent = collections.deque(maxlen=200)
        self.failures = collections.deque(maxlen=500)

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, settings):
        with self.lock:
            if self.running:
                raise RuntimeError("A run is already in progress.")
            self.reset()
            self.stop_requested = False
            self.state.update(status="connecting", started_at=time.time(), dry_run=settings["dry_run"])
            self.thread = threading.Thread(target=self._run, args=(dict(settings),), daemon=True)
            self.thread.start()

    def stop(self):
        with self.lock:
            if self.running:
                self.stop_requested = True
                self.state["status"] = "stopping"

    def _on_event(self, event):
        with self.lock:
            st = self.state
            if event["type"] == "plan":
                st["total"] = event["total"]
                st["plan"] = event["libraries"]
                if st["status"] != "stopping":
                    st["status"] = "running"
            elif event["type"] == "item":
                st["current"] = {k: event[k] for k in ("library", "level", "name", "ratingKey", "index")}
                st["processed"] = event["index"] - 1
            elif event["type"] == "result":
                status = event["status"]
                if status == "failed":
                    st["failed"] += 1
                    self.failures.append({k: event[k] for k in ("library", "level", "name", "kind", "error")})
                elif status == "none-available":
                    st["skipped"] += 1
                else:
                    st["ok"] += 1
                self.recent.appendleft({
                    "time": time.time(),
                    "library": event["library"], "level": event["level"], "name": event["name"],
                    "kind": event["kind"], "status": status, "error": event["error"],
                })

    def _run(self, settings):
        args = SimpleNamespace(
            libraries=settings["libraries"],
            artwork=settings["artwork"] or list(core.ALL_ARTWORK),
            levels=settings["levels"] or list(core.ALL_LEVELS),
            dry_run=settings["dry_run"],
            delay=settings["delay"],
        )
        try:
            plex = core.connect_server(settings["token"], settings["url"] or None,
                                       settings["server"] or None, timeout=30)
            self.plex = plex
            with self.lock:
                self.state["server"] = plex.friendlyName
                if self.state["status"] != "stopping":
                    self.state["status"] = "loading"
            log.info("Connected to '%s'%s", plex.friendlyName, " (dry run)" if args.dry_run else "")
            totals = core.run(plex, args, on_event=self._on_event, should_stop=lambda: self.stop_requested)
            with self.lock:
                self.state["processed"] = totals["processed"]
                self.state["status"] = "stopped" if totals["stopped"] else "done"
        except Unauthorized:
            self._fail("Plex rejected the token (401 Unauthorized).")
        except Exception as e:
            self._fail(str(e) or repr(e))
        finally:
            with self.lock:
                self.state["finished_at"] = time.time()
                self.state["current"] = None if self.state["status"] != "error" else self.state["current"]

    def _fail(self, message):
        log.error("%s", message)
        with self.lock:
            self.state["status"] = "error"
            self.state["error"] = message

    def snapshot(self, log_since=0):
        with self.lock:
            data = dict(self.state)
            data["recent"] = list(self.recent)[:100]
            data["failures"] = list(self.failures)
        data["log"] = [line for line in list(log_buffer.lines) if line["seq"] > log_since]
        return data


job = Job()


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def requires_auth(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if UI_PASSWORD:
            auth = request.authorization
            if not auth or not secrets.compare_digest(auth.password or "", UI_PASSWORD):
                return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Plex Poster Fixer"'})
        return fn(*a, **kw)
    return wrapper


def error(message, code=400):
    return jsonify({"error": message}), code


def settings_from_request():
    """Settings as currently in the form (unsaved), falling back to saved ones."""
    return clean_settings(request.get_json(silent=True) or {}, load_settings())


@app.get("/")
@requires_auth
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/api/settings")
@requires_auth
def get_settings():
    return jsonify(public_settings(load_settings()))


@app.post("/api/settings")
@requires_auth
def post_settings():
    settings = settings_from_request()
    try:
        save_settings(settings)
    except OSError as e:
        return error(f"Could not save settings to {SETTINGS_FILE}: {e}", 500)
    return jsonify(public_settings(settings))


@app.post("/api/servers")
@requires_auth
def list_servers():
    s = settings_from_request()
    if not s["token"]:
        return error("Enter your Plex token first.")
    try:
        servers = core.account_servers(s["token"])
    except Unauthorized:
        return error("Plex rejected the token.")
    except Exception as e:
        return error(f"Could not reach plex.tv: {e}", 502)
    return jsonify({"servers": [{"name": r.name, "owned": bool(r.owned)} for r in servers]})


@app.post("/api/libraries")
@requires_auth
def list_libraries():
    s = settings_from_request()
    if not s["token"]:
        return error("Enter your Plex token first.")
    if not s["url"] and not s["server"]:
        return error("Enter a Plex URL or choose a server.")
    try:
        plex = core.connect_server(s["token"], s["url"] or None, s["server"] or None, timeout=15)
        sections = [{"title": x.title, "type": x.type, "count": x.totalSize}
                    for x in plex.library.sections() if x.type in ("movie", "show")]
    except Unauthorized:
        return error("Plex rejected the token.")
    except Exception as e:
        return error(f"Could not connect: {e}", 502)
    return jsonify({"server": plex.friendlyName, "version": plex.version, "libraries": sections})


@app.post("/api/start")
@requires_auth
def start():
    s = settings_from_request()
    if not s["token"]:
        return error("Enter your Plex token first.")
    if not s["url"] and not s["server"]:
        return error("Enter a Plex URL or choose a server.")
    if not s["artwork"]:
        return error("Choose at least one artwork type.")
    if not s["levels"]:
        return error("Choose at least one item type.")
    try:
        save_settings(s)
    except OSError as e:
        log.warning("Could not save settings to %s: %s", SETTINGS_FILE, e)
    try:
        job.start(s)
    except RuntimeError as e:
        return error(str(e), 409)
    return jsonify({"started": True})


@app.post("/api/stop")
@requires_auth
def stop():
    job.stop()
    return jsonify({"stopping": True})


@app.get("/api/status")
@requires_auth
def status():
    try:
        since = int(request.args.get("log_since", 0))
    except ValueError:
        since = 0
    return jsonify(job.snapshot(since))


@app.get("/api/thumb/<int:rating_key>")
@requires_auth
def thumb(rating_key):
    """Proxy a small poster from Plex so the browser never needs the token."""
    plex = job.plex
    if plex is None:
        return error("Not connected", 404)
    path = f"/photo/:/transcode?width=240&height=360&minSize=1&upscale=1&url=/library/metadata/{rating_key}/thumb"
    try:
        r = plex._session.get(plex.url(path, includeToken=True), timeout=15)
    except Exception:
        return error("Could not load image", 502)
    if r.status_code != 200:
        return error("No image", 404)
    return Response(r.content, mimetype=r.headers.get("Content-Type", "image/jpeg"),
                    headers={"Cache-Control": "no-store"})


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("waitress").setLevel(logging.WARNING)
    log.addHandler(log_buffer)

    port = int(os.environ.get("WEB_PORT", "8484"))
    log.info("Web UI on http://0.0.0.0:%d%s", port, " (password protected)" if UI_PASSWORD else "")
    from waitress import serve
    serve(app, host="0.0.0.0", port=port, threads=8)


if __name__ == "__main__":
    main()
