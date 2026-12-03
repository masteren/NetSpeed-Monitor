#!/usr/bin/env python3
"""NetSpeed agent for a Raspberry Pi (or any Linux box on the home network).

Collects three things and pushes them to the NetSpeed server:

* Whole-home WAN traffic, once a second, read from the router's UPnP
  WANCommonInterfaceConfig byte counters (no router login needed).
* Latency / packet loss, by pinging a few public hosts every few seconds.
* A bandwidth test with the Ookla speedtest CLI, once an hour.

Everything is queued in a local SQLite file first and sent in batches, so a
lost connection to the server only delays the data; nothing is dropped.

Standard library only. Python 3.9+.
"""

import argparse
import configparser
import json
import logging
import re
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("netspeed-agent")

WCIC = "urn:schemas-upnp-org:service:WANCommonInterfaceConfig:1"
U32 = 2 ** 32

DEFAULTS = {
    "server": {
        "url": "",                # e.g. http://100.x.y.z:8021
        "token": "",
    },
    "router": {
        "control_url": "",        # empty: find the router with SSDP
    },
    "agent": {
        "queue": "~/.local/share/netspeed-agent/queue.db",
        "max_mbps": "1000",       # fastest the line can go; used to tell a
                                  # counter wrap from a router reboot
    },
    "ping": {
        "targets": "1.1.1.1 8.8.8.8",
        "interval": "5",
    },
    "speedtest": {
        "enabled": "yes",
        "command": "speedtest",
        "server_id": "",          # empty: Ookla picks; set one to compare like with like
        "interval": "3600",
        "minute": "2",            # minutes past the hour (interval 3600) to start
        "busy_mbps": "50",        # postpone the test while the home is busier
        "postpone": "300",        # seconds to wait when busy
        "max_postpones": "3",     # then run anyway and mark it busy
    },
}


# --------------------------------------------------------------------------
# Router (UPnP IGD)
# --------------------------------------------------------------------------

def discover_control_url(timeout=4.0):
    """Find the router's WANCommonInterfaceConfig control URL with SSDP."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           'MAN: "ssdp:discover"\r\nMX: 2\r\n'
           "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n")
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(msg.encode(), ("239.255.255.250", 1900))
        while True:
            data, _ = s.recvfrom(4096)
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                location = m.group(1).decode()
                break
    finally:
        s.close()
    desc = urllib.request.urlopen(location, timeout=timeout).read().decode()
    m = re.search(re.escape(WCIC) + r"</serviceType>.*?<controlURL>(.*?)</controlURL>",
                  desc, re.S)
    if not m:
        raise RuntimeError("router has no WANCommonInterfaceConfig service")
    base = re.match(r"(https?://[^/]+)", location).group(1)
    return base + m.group(1)


class Router:
    def __init__(self, control_url):
        self.url = control_url

    def _call(self, action):
        body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                f'<u:{action} xmlns:u="{WCIC}"/></s:Body></s:Envelope>')
        req = urllib.request.Request(self.url, data=body.encode(), headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{WCIC}#{action}"',
        })
        xml = urllib.request.urlopen(req, timeout=2).read().decode()
        m = re.search(r"<NewTotalBytes\w+>(\d+)</", xml)
        if not m:
            raise RuntimeError(f"unexpected {action} reply")
        return int(m.group(1))

    def counters(self):
        """(bytes received, bytes sent) on the WAN side, since router boot."""
        return self._call("GetTotalBytesReceived"), self._call("GetTotalBytesSent")


def counter_delta(old, new, seconds, max_bytes_per_s):
    """Bytes between two counter readings, or None when they can't be trusted.

    UPnP defines these counters as 32-bit, so they wrap at 4 GiB (every ~34 s
    at 1 Gbps). A smaller reading is a wrap if the wrapped distance is
    plausible for the line speed; otherwise the router restarted.
    """
    if new >= old:
        d = new - old
    elif old < U32:
        d = new + U32 - old
    else:
        return None
    if d > max_bytes_per_s * seconds * 1.5:
        return None
    return d


# --------------------------------------------------------------------------
# Local queue
# --------------------------------------------------------------------------

class Queue:
    """Rows waiting to be sent. One SQLite file, safe across restarts."""

    MAX_ROWS = 2_000_000   # about 3 weeks of samples; oldest dropped beyond

    def __init__(self, path):
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS q (id INTEGER PRIMARY KEY, kind TEXT, row TEXT)")
        self.lock = threading.Lock()

    def put(self, kind, row):
        with self.lock:
            self.db.execute("INSERT INTO q (kind, row) VALUES (?, ?)", (kind, json.dumps(row)))

    def take(self, limit):
        with self.lock:
            rows = self.db.execute("SELECT id, kind, row FROM q ORDER BY id LIMIT ?", (limit,)).fetchall()
        return rows

    def done(self, last_id):
        with self.lock:
            self.db.execute("DELETE FROM q WHERE id <= ?", (last_id,))

    def trim(self):
        with self.lock:
            n = self.db.execute("SELECT COUNT(*) FROM q").fetchone()[0]
            if n > self.MAX_ROWS:
                self.db.execute("DELETE FROM q WHERE id IN (SELECT id FROM q ORDER BY id LIMIT ?)",
                                (n - self.MAX_ROWS,))
                log.warning("queue full, dropped %d oldest rows", n - self.MAX_ROWS)


# --------------------------------------------------------------------------
# Workers
# --------------------------------------------------------------------------

class Agent:
    def __init__(self, cfg):
        self.cfg = cfg
        self.queue = Queue(cfg["agent"]["queue"])
        self.max_bps = float(cfg["agent"]["max_mbps"]) * 1e6 / 8
        self.stop = threading.Event()
        # Recent whole-home rates, for deciding whether the line is busy.
        self.recent = []            # [(ts, rx_bytes_per_s, tx_bytes_per_s)]
        self.recent_lock = threading.Lock()
        self.router = None

    # ---- traffic ---------------------------------------------------------

    def _router(self):
        if self.router is None:
            url = self.cfg["router"]["control_url"] or discover_control_url()
            log.info("router control URL: %s", url)
            self.router = Router(url)
        return self.router

    def sample_loop(self):
        prev = None                 # (perf_counter, rx, tx)
        while not self.stop.is_set():
            # Wake on whole wall-clock seconds so each second gets one sample.
            self.stop.wait(1 - (time.time() % 1) + 0.005)
            ts = int(time.time())
            try:
                rx, tx = self._router().counters()
            except Exception as e:  # router busy, rebooting, or not found yet
                log.warning("router read failed: %s", e)
                if not self.cfg["router"]["control_url"]:
                    self.router = None      # find it again; its address may change
                # Keep `prev`: the next good reading covers the gap, so the bytes
                # moved meanwhile are still counted (dt < 30 s keeps it to one wrap).
                self.stop.wait(2)
                continue
            now = time.perf_counter()
            if prev is not None:
                dt = now - prev[0]
                drx = counter_delta(prev[1], rx, dt, self.max_bps)
                dtx = counter_delta(prev[2], tx, dt, self.max_bps)
                if drx is not None and dtx is not None and 0 < dt < 30:
                    self.queue.put("s", [ts, round(dt, 3), drx, dtx])
                    with self.recent_lock:
                        self.recent.append((ts, drx / dt, dtx / dt))
                        del self.recent[:-60]
            prev = (now, rx, tx)

    def recent_rates(self, seconds=10):
        """Average whole-home (down, up) Mbps over the last few seconds."""
        cutoff = time.time() - seconds
        with self.recent_lock:
            rows = [r for r in self.recent if r[0] >= cutoff]
        if not rows:
            return 0.0, 0.0
        return (sum(r[1] for r in rows) / len(rows) * 8 / 1e6,
                sum(r[2] for r in rows) / len(rows) * 8 / 1e6)

    def busy_mbps(self):
        return sum(self.recent_rates())

    # ---- ping ------------------------------------------------------------

    @staticmethod
    def _ping(host):
        try:
            out = subprocess.run(["ping", "-n", "-c", "1", "-W", "2", host],
                                 capture_output=True, text=True, timeout=5).stdout
        except subprocess.TimeoutExpired:
            return None
        m = re.search(r"time[=<]([\d.]+)\s*ms", out)
        return float(m.group(1)) if m else None

    def ping_loop(self):
        targets = self.cfg["ping"]["targets"].split()
        interval = float(self.cfg["ping"]["interval"])
        with ThreadPoolExecutor(len(targets)) as pool:
            while not self.stop.is_set():
                # +5 ms so we never wake a hair early and stamp two rounds in one second.
                self.stop.wait(interval - (time.time() % interval) + 0.005)
                ts = int(time.time())
                rtts = [r for r in pool.map(self._ping, targets) if r is not None]
                # Lost only if every target failed: one host's hiccup isn't an outage.
                self.queue.put("p", [ts, round(min(rtts), 2) if rtts else None])

    # ---- speedtest -------------------------------------------------------

    def run_speedtest(self, busy):
        st = self.cfg["speedtest"]
        ts = int(time.time())
        # Other devices' traffic right before the test (measured, not estimated):
        # a high value means the result is probably lower than the line can do.
        bg_down, bg_up = self.recent_rates()
        row = {"ts": ts, "busy": busy, "bg_down": bg_down, "bg_up": bg_up}
        try:
            cmd = [st["command"], "--format=json", "--accept-license", "--accept-gdpr"]
            if st["server_id"].strip():
                cmd += ["--server-id", st["server_id"].strip()]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            lines = proc.stdout.strip().splitlines()
            data = json.loads(lines[-1]) if lines else {}
            if data.get("type") != "result":
                raise RuntimeError(data.get("message") or proc.stderr.strip() or "no result")
            dl, ul = data["download"], data["upload"]
            row.update({
                "down": dl["bandwidth"] * 8 / 1e6,
                "up": ul["bandwidth"] * 8 / 1e6,
                "ping": data["ping"]["latency"],
                "jitter": data["ping"].get("jitter"),
                "loss": data.get("packetLoss"),
                "server": "{} ({})".format(data["server"]["name"], data["server"]["location"]),
                "isp": data.get("isp"),
                "url": data.get("result", {}).get("url"),
            })
            log.info("speedtest: %.1f / %.1f Mbps", row["down"], row["up"])
        except Exception as e:
            row["error"] = str(e)[:300]
            log.warning("speedtest failed: %s", e)
        self.queue.put("t", row)

    def speedtest_loop(self):
        st = self.cfg["speedtest"]
        if st.getboolean("enabled") is False:
            return
        interval = int(st["interval"])
        busy_limit = float(st["busy_mbps"])
        while not self.stop.is_set():
            # Run at fixed times: `minute` past each interval boundary (default
            # 2, to dodge jobs that start on the hour).
            offset = float(st["minute"]) * 60
            wait = interval - ((time.time() - offset) % interval)
            if self.stop.wait(wait):
                return
            try:
                busy = False
                for _ in range(int(st["max_postpones"])):
                    rate = self.busy_mbps()
                    if rate <= busy_limit:
                        break
                    log.info("line busy (%.0f Mbps), postponing speedtest", rate)
                    if self.stop.wait(float(st["postpone"])):
                        return
                else:
                    busy = self.busy_mbps() > busy_limit
                self.run_speedtest(busy)
            except Exception:
                # Never let one bad hour end speed testing for good.
                log.exception("speedtest round failed")

    # ---- sending ---------------------------------------------------------

    def send_loop(self):
        url = self.cfg["server"]["url"].rstrip("/") + "/ingest"
        token = self.cfg["server"]["token"]
        backoff = 1
        last_trim = 0
        while not self.stop.is_set():
            rows = self.queue.take(1000)
            if not rows:
                self.stop.wait(1)
                continue
            batch = {"s": [], "p": [], "t": []}
            for _, kind, row in rows:
                batch[kind].append(json.loads(row))
            req = urllib.request.Request(url, data=json.dumps(batch).encode(), headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
            })
            try:
                urllib.request.urlopen(req, timeout=10).read()
            except urllib.error.HTTPError as e:
                if e.code in (400, 413):
                    # The server will never accept this batch; don't block the queue on it.
                    log.error("server rejected batch (%s), dropping %d rows", e.code, len(rows))
                    self.queue.done(rows[-1][0])
                    continue
                log.warning("send failed: HTTP %s", e.code)
            except Exception as e:
                log.warning("send failed: %s (%d rows waiting)", e, len(rows))
            else:
                backoff = 1
                self.queue.done(rows[-1][0])
                if len(rows) < 1000:
                    self.stop.wait(1)
                continue
            # Any failure (network, 401 from a stale token, 5xx): keep the queue
            # bounded while we wait, so a long outage can't fill the disk.
            if time.time() - last_trim > 600:
                self.queue.trim()
                last_trim = time.time()
            self.stop.wait(backoff)
            backoff = min(backoff * 2, 60)

    def run(self):
        workers = [self.sample_loop, self.ping_loop, self.speedtest_loop, self.send_loop]
        threads = [threading.Thread(target=w, name=w.__name__, daemon=True) for w in workers]
        for t in threads:
            t.start()
        try:
            while all(t.is_alive() for t in threads if t.name != "speedtest_loop"):
                time.sleep(5)
            log.error("a worker stopped unexpectedly; exiting so systemd restarts us")
        except KeyboardInterrupt:
            pass
        self.stop.set()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-c", "--config", default="/etc/netspeed-agent.ini")
    ap.add_argument("--check", action="store_true",
                    help="read the router twice and print the rate, then exit")
    ap.add_argument("--speedtest-now", action="store_true",
                    help="run one speedtest, print it and exit (not sent)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(threadName)s: %(message)s")

    cfg = configparser.ConfigParser()
    cfg.read_dict(DEFAULTS)
    cfg.read(args.config)

    if args.check:
        router = Router(cfg["router"]["control_url"] or discover_control_url())
        a = router.counters()
        t0 = time.perf_counter()
        time.sleep(2)
        b = router.counters()
        dt = time.perf_counter() - t0
        print("control URL:", router.url)
        print("down %.2f Mbps, up %.2f Mbps" % ((b[0] - a[0]) * 8 / 1e6 / dt, (b[1] - a[1]) * 8 / 1e6 / dt))
        return
    if args.speedtest_now:
        agent = Agent(cfg)
        agent.queue = type("Q", (), {"put": staticmethod(lambda k, r: print(json.dumps(r, indent=2)))})()
        agent.run_speedtest(False)
        return
    if not cfg["server"]["url"] or not cfg["server"]["token"]:
        raise SystemExit("set [server] url and token in " + args.config)
    Agent(cfg).run()


if __name__ == "__main__":
    main()
