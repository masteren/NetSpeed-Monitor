#!/usr/bin/env python3
"""NetSpeed server: stores what the agent sends and serves the dashboard.

Two listeners:
* web    (behind nginx)   - dashboard, JSON API, WebSocket; password login
* ingest (Tailscale only) - POST /ingest from the agent, bearer token

Storage is one SQLite file:
* samples      one row per second (bytes down/up), kept `raw_days`
* minutes      per-minute totals and peaks, kept forever
* pings        one row per ping round, kept `raw_days`
* ping_minutes per-minute latency summary, kept forever
* speedtests   every result, kept forever
* outages      internet down (all pings lost) or no data from the agent

Usage:
  netspeed_server.py -c server.ini init       # create secrets, print password
  netspeed_server.py -c server.ini password   # new random password
  netspeed_server.py -c server.ini            # run
"""

import argparse
import asyncio
import base64
import configparser
import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import WSMsgType, web

log = logging.getLogger("netspeed-server")
HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

OUTAGE_MIN_LOST = 2        # consecutive lost ping rounds that make an outage
AGENT_GAP = 60             # seconds without samples that count as "no data"
COOKIE = "netspeed_session"

DEFAULTS = {
    "server": {
        "web_host": "127.0.0.1",
        "web_port": "8020",
        "ingest_host": "127.0.0.1",
        "ingest_port": "8021",
        "db": "netspeed.db",
        "timezone": "Asia/Tokyo",
        "raw_days": "7",
        "contract_down_mbps": "1000",
        "contract_up_mbps": "1000",
        "session_days": "90",
    },
    "secrets": {
        "agent_token": "",
        "password_hash": "",
        "cookie_key": "",
    },
}


# --------------------------------------------------------------------------
# Passwords and sessions
# --------------------------------------------------------------------------

def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    # PBKDF2 rather than scrypt: hashlib.scrypt is missing on Python builds
    # linked against LibreSSL (e.g. the macOS system Python).
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 600_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_password(pw, stored):
    try:
        _, salt, h = stored.split("$")
        expect = hash_password(pw, base64.b64decode(salt)).split("$")[2]
    except ValueError:
        return False
    return hmac.compare_digest(expect, h)


def make_session(key, days):
    exp = int(time.time() + days * 86400)
    nonce = secrets.token_hex(8)
    msg = f"{exp}.{nonce}"
    sig = hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return f"{msg}.{sig}"


def valid_session(key, value):
    try:
        exp, nonce, sig = value.split(".")
        if int(exp) < time.time():
            return False
    except (ValueError, AttributeError):
        return False
    expect = hmac.new(key.encode(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expect, sig)


class LoginLimiter:
    """At most 5 failed logins per IP per 15 minutes, 30 overall per hour."""

    def __init__(self):
        self.fails = {}       # ip -> [timestamps]
        self.all = []

    def blocked(self, ip):
        now = time.time()
        self.all = [t for t in self.all if now - t < 3600]
        mine = [t for t in self.fails.get(ip, []) if now - t < 900]
        self.fails[ip] = mine
        return len(mine) >= 5 or len(self.all) >= 30

    def fail(self, ip):
        now = time.time()
        self.fails.setdefault(ip, []).append(now)
        self.all.append(now)


# --------------------------------------------------------------------------
# Database
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (ts INTEGER PRIMARY KEY, dt REAL, rx INTEGER, tx INTEGER);
CREATE TABLE IF NOT EXISTS minutes (ts INTEGER PRIMARY KEY, rx INTEGER, tx INTEGER,
    rx_peak REAL, tx_peak REAL, secs REAL);
CREATE TABLE IF NOT EXISTS pings (ts INTEGER PRIMARY KEY, rtt REAL);
CREATE TABLE IF NOT EXISTS ping_minutes (ts INTEGER PRIMARY KEY, n INTEGER, lost INTEGER,
    rtt_sum REAL, rtt_min REAL, rtt_max REAL);
CREATE TABLE IF NOT EXISTS speedtests (ts INTEGER PRIMARY KEY, down REAL, up REAL, ping REAL,
    jitter REAL, loss REAL, server TEXT, isp TEXT, url TEXT, bg_down REAL, bg_up REAL,
    busy INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS outages (start INTEGER, end INTEGER, kind TEXT,
    PRIMARY KEY (start, kind));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        # Kept in meta, not read from samples: raw samples are pruned after
        # raw_days, and a gap longer than that must still be recorded.
        row = self.db.execute("SELECT value FROM meta WHERE key = 'last_sample'").fetchone()
        last = row[0] if row else self.db.execute("SELECT MAX(ts) FROM samples").fetchone()[0]
        self.last_sample = last
        self.last_sample_seen = time.time() if last else None
        # Rebuild the in-progress ping-loss streak from the last rows.
        self.loss_start = None
        self.loss_count = 0
        for ts, rtt in self.db.execute(
                "SELECT ts, rtt FROM pings WHERE ts > ? ORDER BY ts", (time.time() - 3600,)):
            self._track_ping(ts, rtt, record=False)

    def _track_ping(self, ts, rtt, record=True):
        if rtt is None:
            if self.loss_start is None:
                self.loss_start = ts
            self.loss_count += 1
            return
        if self.loss_start is not None and self.loss_count >= OUTAGE_MIN_LOST and record:
            self.db.execute("INSERT OR IGNORE INTO outages VALUES (?, ?, 'internet')",
                            (self.loss_start, ts))
        self.loss_start = None
        self.loss_count = 0

    def ingest(self, batch):
        """Store a batch; return the fresh samples and pings to push live."""
        # Parse everything first: a bad row then fails the batch before any
        # database write or in-memory state change.
        samples = sorted((int(ts), float(dt), int(rx), int(tx)) for ts, dt, rx, tx in batch.get("s", []))
        pings = sorted((int(ts), None if rtt is None else float(rtt)) for ts, rtt in batch.get("p", []))
        tests = [dict(t, ts=int(t["ts"])) for t in batch.get("t", [])]
        fresh = {"s": [], "p": []}
        now = time.time()
        db = self.db
        saved = (self.last_sample, self.last_sample_seen, self.loss_start, self.loss_count)
        db.execute("BEGIN")
        try:
            for ts, dt, rx, tx in samples:
                if not (dt > 0) or rx < 0 or tx < 0:     # also rejects NaN
                    continue
                cur = db.execute("INSERT OR IGNORE INTO samples VALUES (?, ?, ?, ?)", (ts, dt, rx, tx))
                if cur.rowcount != 1:
                    continue            # already have it (resent batch)
                m = ts - ts % 60
                db.execute("""INSERT INTO minutes VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(ts) DO UPDATE SET rx = rx + excluded.rx, tx = tx + excluded.tx,
                    rx_peak = MAX(rx_peak, excluded.rx_peak), tx_peak = MAX(tx_peak, excluded.tx_peak),
                    secs = secs + excluded.secs""", (m, rx, tx, rx / dt, tx / dt, dt))
                if self.last_sample is not None and ts - self.last_sample > AGENT_GAP:
                    db.execute("INSERT OR IGNORE INTO outages VALUES (?, ?, 'nodata')",
                               (self.last_sample, ts))
                if self.last_sample is None or ts > self.last_sample:
                    self.last_sample = ts
                    self.last_sample_seen = now
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('last_sample', ?)", (ts,))
                if ts > now - 10:
                    fresh["s"].append([ts, rx / dt, tx / dt])
            for ts, rtt in pings:
                cur = db.execute("INSERT OR IGNORE INTO pings VALUES (?, ?)", (ts, rtt))
                if cur.rowcount != 1:
                    continue
                m = ts - ts % 60
                lost = 1 if rtt is None else 0
                r = rtt or 0.0
                db.execute("""INSERT INTO ping_minutes VALUES (?, 1, ?, ?, ?, ?)
                    ON CONFLICT(ts) DO UPDATE SET n = n + 1, lost = lost + excluded.lost,
                    rtt_sum = rtt_sum + excluded.rtt_sum,
                    rtt_min = CASE WHEN excluded.lost = 1 THEN rtt_min
                                   WHEN rtt_min IS NULL THEN excluded.rtt_min
                                   ELSE MIN(rtt_min, excluded.rtt_min) END,
                    rtt_max = CASE WHEN excluded.lost = 1 THEN rtt_max
                                   WHEN rtt_max IS NULL THEN excluded.rtt_max
                                   ELSE MAX(rtt_max, excluded.rtt_max) END""",
                           (m, lost, r, None if lost else r, None if lost else r))
                self._track_ping(ts, rtt)
                if ts > now - 30:
                    fresh["p"].append([ts, rtt])
            for t in tests:
                db.execute("INSERT OR IGNORE INTO speedtests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    int(t["ts"]), t.get("down"), t.get("up"), t.get("ping"), t.get("jitter"),
                    t.get("loss"), t.get("server"), t.get("isp"), t.get("url"),
                    t.get("bg_down"), t.get("bg_up"), 1 if t.get("busy") else 0, t.get("error")))
                fresh.setdefault("t", []).append(int(t["ts"]))
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            # Keep memory in step with the database.
            self.last_sample, self.last_sample_seen, self.loss_start, self.loss_count = saved
            raise
        return fresh

    def prune(self, raw_days):
        cutoff = time.time() - raw_days * 86400
        self.db.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        self.db.execute("DELETE FROM pings WHERE ts < ?", (cutoff,))


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------

class Api:
    def __init__(self, store, cfg):
        self.s = store
        self.cfg = cfg
        self.tz = ZoneInfo(cfg["timezone"])

    def _day_start(self, d):
        return int(datetime(d.year, d.month, d.day, tzinfo=self.tz).timestamp())

    def _bytes_between(self, a, b):
        rx, tx = self.s.db.execute(
            "SELECT COALESCE(SUM(rx), 0), COALESCE(SUM(tx), 0) FROM minutes WHERE ts >= ? AND ts < ?",
            (a, b)).fetchone()
        return rx, tx

    def summary(self):
        now = datetime.now(self.tz)
        today = self._day_start(now)
        # The next local midnight, not today + 86400: days with a DST change aren't 24 h.
        tomorrow = self._day_start(now.date() + timedelta(days=1))
        month = self._day_start(now.replace(day=1))
        trx, ttx = self._bytes_between(today, tomorrow)
        mrx, mtx = self._bytes_between(month, tomorrow)
        peak = self.s.db.execute(
            "SELECT MAX(rx_peak), MAX(tx_peak) FROM minutes WHERE ts >= ?", (today,)).fetchone()
        last_test = self.s.db.execute(
            "SELECT ts, down, up, ping, busy FROM speedtests WHERE error IS NULL ORDER BY ts DESC LIMIT 1"
        ).fetchone()
        last_ping = self.s.db.execute("SELECT ts, rtt FROM pings ORDER BY ts DESC LIMIT 1").fetchone()
        return {
            "now": time.time(),
            "timezone": self.cfg["timezone"],
            "contract": {"down": float(self.cfg["contract_down_mbps"]),
                         "up": float(self.cfg["contract_up_mbps"])},
            "last_sample": self.s.last_sample,
            "last_sample_seen": self.s.last_sample_seen,
            "today": {"rx": trx, "tx": ttx, "rx_peak": peak[0], "tx_peak": peak[1]},
            "month": {"rx": mrx, "tx": mtx},
            "last_test": dict(zip(("ts", "down", "up", "ping", "busy"), last_test)) if last_test else None,
            "last_ping": dict(zip(("ts", "rtt"), last_ping)) if last_ping else None,
            "outage_open": self.s.loss_count >= OUTAGE_MIN_LOST and self.s.loss_start,
        }

    def live(self, seconds):
        seconds = max(10, min(seconds, 3600))
        since = time.time() - seconds
        rows = self.s.db.execute(
            "SELECT ts, rx * 1.0 / dt, tx * 1.0 / dt FROM samples WHERE ts >= ? ORDER BY ts",
            (since,)).fetchall()
        pings = self.s.db.execute("SELECT ts, rtt FROM pings WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        return {"samples": rows, "pings": pings}

    def history(self, hours):
        hours = max(1, min(hours, 24 * 90))
        bucket = 60 if hours <= 24 else 600 if hours <= 24 * 7 else 3600
        since = int(time.time() - hours * 3600)
        since -= since % bucket
        traffic = self.s.db.execute(f"""
            SELECT ts - ts % {bucket} AS b, SUM(rx) * 1.0 / SUM(secs), SUM(tx) * 1.0 / SUM(secs),
                   MAX(rx_peak), MAX(tx_peak)
            FROM minutes WHERE ts >= ? GROUP BY b ORDER BY b""", (since,)).fetchall()
        lat = self.s.db.execute(f"""
            SELECT ts - ts % {bucket} AS b,
                   CASE WHEN SUM(n) > SUM(lost) THEN SUM(rtt_sum) / (SUM(n) - SUM(lost)) END,
                   SUM(lost) * 1.0 / SUM(n)
            FROM ping_minutes WHERE ts >= ? GROUP BY b ORDER BY b""", (since,)).fetchall()
        return {"bucket": bucket, "since": since, "traffic": traffic, "latency": lat}

    def daily(self, days):
        days = max(1, min(days, 400))
        today = datetime.now(self.tz).date()
        out = []
        for i in range(days - 1, -1, -1):
            d = today - timedelta(days=i)
            a = self._day_start(d)
            b = self._day_start(d + timedelta(days=1))
            rx, tx = self._bytes_between(a, b)
            out.append([d.isoformat(), rx, tx])
        return out

    def speedtests(self, days):
        since = time.time() - max(1, min(days, 3650)) * 86400
        cols = ("ts", "down", "up", "ping", "jitter", "loss", "server", "isp", "url",
                "bg_down", "bg_up", "busy", "error")
        rows = self.s.db.execute("SELECT * FROM speedtests WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def outages(self, days):
        since = time.time() - max(1, min(days, 3650)) * 86400
        rows = self.s.db.execute(
            "SELECT start, end, kind FROM outages WHERE end >= ? ORDER BY start DESC LIMIT 500",
            (since,)).fetchall()
        out = [{"start": a, "end": b, "kind": k} for a, b, k in rows]
        if self.s.loss_count >= OUTAGE_MIN_LOST:
            out.insert(0, {"start": self.s.loss_start, "end": None, "kind": "internet"})
        return out


# --------------------------------------------------------------------------
# Web app
# --------------------------------------------------------------------------

def client_ip(request):
    # nginx sets X-Real-IP; the web listener only binds to localhost.
    return request.headers.get("X-Real-IP") or request.remote or "?"


def same_origin(request):
    """True unless a browser says the request came from another origin.

    The session cookie is SameSite=Lax, which stops other *sites* but not
    other subdomains of the same site (e.g. a compromised app next door).
    WebSockets have no CORS, so check Origin ourselves.
    """
    origin = request.headers.get("Origin")
    if origin is None:
        return True          # not a browser cross-origin request
    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    return origin == f"{proto}://{request.host}"


def csp(request):
    host = request.host
    return ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            f"connect-src 'self' wss://{host} ws://{host}; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'; object-src 'none'")


def build_web(state):
    cfg, sec = state["cfg"], state["sec"]
    api = state["api"]
    limiter = LoginLimiter()

    def authed(request):
        return valid_session(sec["cookie_key"], request.cookies.get(COOKIE, ""))

    @web.middleware
    async def guard(request, handler):
        open_paths = ("/login", "/static/style.css", "/static/login.js", "/favicon.svg")
        if (request.path == "/ws" or request.method == "POST") and not same_origin(request):
            log.warning("cross-origin %s %s from %s", request.method, request.path,
                        request.headers.get("Origin"))
            raise web.HTTPForbidden()
        if request.path in open_paths or authed(request):
            resp = await handler(request)
        elif request.path.startswith("/api/") or request.path == "/ws":
            raise web.HTTPUnauthorized()
        else:
            raise web.HTTPFound("/login")
        if isinstance(resp, web.StreamResponse) and not resp.prepared:
            resp.headers.setdefault("X-Content-Type-Options", "nosniff")
            # same-origin, not no-referrer: with no-referrer Chrome sends "Origin: null"
            # on form posts, which the origin check (rightly) rejects.
            resp.headers.setdefault("Referrer-Policy", "same-origin")
            resp.headers.setdefault("X-Frame-Options", "DENY")
            resp.headers.setdefault("Content-Security-Policy", csp(request))
        return resp

    app = web.Application(middlewares=[guard])

    async def login_page(request):
        if authed(request):
            raise web.HTTPFound("/")
        return web.FileResponse(STATIC / "login.html")

    async def login(request):
        ip = client_ip(request)
        if limiter.blocked(ip):
            return web.json_response({"error": "too_many"}, status=429)
        data = await request.post()
        pw = str(data.get("password", ""))[:200]
        ok = await asyncio.get_running_loop().run_in_executor(
            None, check_password, pw, sec["password_hash"])
        if not ok:
            limiter.fail(ip)
            log.warning("failed login from %s", ip)
            return web.json_response({"error": "wrong"}, status=403)
        days = int(cfg["session_days"])
        resp = web.json_response({"ok": True})
        resp.set_cookie(COOKIE, make_session(sec["cookie_key"], days), max_age=days * 86400,
                        httponly=True, secure=True, samesite="Lax", path="/")
        return resp

    async def logout(request):
        resp = web.Response(status=303, headers={"Location": "/login"})
        resp.del_cookie(COOKIE, path="/")
        return resp

    async def favicon(request):
        return web.FileResponse(STATIC / "favicon.svg")

    async def index(request):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    def arg(request, name, default):
        try:
            return int(request.query.get(name, default))
        except ValueError:
            raise web.HTTPBadRequest()

    async def j_summary(r):
        return web.json_response(api.summary())

    async def j_live(r):
        return web.json_response(api.live(arg(r, "seconds", 900)))

    async def j_history(r):
        return web.json_response(api.history(arg(r, "hours", 24)))

    async def j_daily(r):
        return web.json_response(api.daily(arg(r, "days", 30)))

    async def j_speedtests(r):
        return web.json_response(api.speedtests(arg(r, "days", 30)))

    async def j_outages(r):
        return web.json_response(api.outages(arg(r, "days", 30)))

    async def ws(request):
        sock = web.WebSocketResponse(heartbeat=30)
        await sock.prepare(request)
        state["sockets"].add(sock)
        try:
            async for msg in sock:
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            state["sockets"].discard(sock)
        return sock

    app.add_routes([
        web.get("/login", login_page), web.post("/login", login), web.post("/logout", logout),
        web.get("/", index), web.get("/ws", ws),
        web.get("/api/summary", j_summary), web.get("/api/live", j_live),
        web.get("/api/history", j_history), web.get("/api/daily", j_daily),
        web.get("/api/speedtests", j_speedtests), web.get("/api/outages", j_outages),
        web.static("/static", STATIC),
        web.get("/favicon.svg", favicon),
    ])
    return app


async def broadcast(state, msg):
    async def one(sock):
        try:
            await asyncio.wait_for(sock.send_str(msg), 5)
        except Exception:
            state["sockets"].discard(sock)
            await sock.close()
    await asyncio.gather(*(one(s) for s in list(state["sockets"])))


def build_ingest(state):
    token = state["sec"]["agent_token"]
    app = web.Application(client_max_size=8 * 1024 * 1024)

    async def ingest(request):
        auth = request.headers.get("Authorization", "")
        if not hmac.compare_digest(auth.encode(), ("Bearer " + token).encode()):
            raise web.HTTPUnauthorized()
        try:
            batch = await request.json()
            fresh = state["store"].ingest(batch)
        except (ValueError, KeyError, TypeError) as e:
            log.warning("bad batch: %s", e)
            raise web.HTTPBadRequest()
        if (fresh["s"] or fresh["p"] or fresh.get("t")) and state["sockets"]:
            # Push in the background: a slow browser must not hold up the agent.
            asyncio.create_task(broadcast(state, json.dumps(fresh)))
        return web.json_response({"ok": True})

    app.add_routes([web.post("/ingest", ingest)])
    return app


async def housekeeping(state):
    raw_days = int(state["cfg"]["raw_days"])
    while True:
        try:
            state["store"].prune(raw_days)
        except Exception:
            log.exception("prune failed")
        await asyncio.sleep(3600)


async def serve(cfg_path, cfg):
    srv, sec = cfg["server"], cfg["secrets"]
    if not (sec["agent_token"] and sec["password_hash"] and sec["cookie_key"]):
        raise SystemExit(f"run '{Path(__file__).name} -c {cfg_path} init' first")
    db_path = Path(srv["db"])
    if not db_path.is_absolute():
        db_path = Path(cfg_path).resolve().parent / db_path
    store = Store(str(db_path))
    state = {"cfg": srv, "sec": sec, "store": store, "api": Api(store, srv), "sockets": set()}

    runners = []
    for app, host, port in ((build_web(state), srv["web_host"], srv["web_port"]),
                            (build_ingest(state), srv["ingest_host"], srv["ingest_port"])):
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, host, int(port)).start()
        runners.append(runner)
        log.info("listening on %s:%s", host, port)
    asyncio.create_task(housekeeping(state))
    try:
        await asyncio.Event().wait()
    finally:
        for r in runners:
            await r.cleanup()


def write_secret(cfg, path, **values):
    for k, v in values.items():
        cfg["secrets"][k] = v
    with open(path, "w") as f:
        cfg.write(f)
    Path(path).chmod(0o600)


def main():
    ap = argparse.ArgumentParser(description="NetSpeed server")
    ap.add_argument("-c", "--config", default="server.ini")
    ap.add_argument("command", nargs="?", choices=("run", "init", "password"), default="run")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_dict(DEFAULTS)
    cfg.read(args.config)

    if args.command == "init":
        sec = cfg["secrets"]
        pw = None
        values = {}
        if not sec["agent_token"]:
            values["agent_token"] = secrets.token_urlsafe(32)
        if not sec["cookie_key"]:
            values["cookie_key"] = secrets.token_urlsafe(32)
        if not sec["password_hash"]:
            pw = secrets.token_urlsafe(12)
            values["password_hash"] = hash_password(pw)
        write_secret(cfg, args.config, **values)
        print("agent token:", cfg["secrets"]["agent_token"])
        if pw:
            print("dashboard password:", pw)
        return
    if args.command == "password":
        pw = secrets.token_urlsafe(12)
        # A new cookie key also signs out every device that was logged in.
        write_secret(cfg, args.config, password_hash=hash_password(pw),
                     cookie_key=secrets.token_urlsafe(32))
        print("dashboard password:", pw)
        return
    asyncio.run(serve(args.config, cfg))


if __name__ == "__main__":
    main()
