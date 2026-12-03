"""Tests for the NetSpeed server. Needs aiohttp (pip install -r linux/server/requirements.txt).

Run from the repository root:  python3 -m unittest discover -s linux/tests -v
"""

import asyncio
import json
import sys
import tempfile
import time
import logging
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

try:
    import aiohttp  # noqa: F401
except ImportError:                 # let the agent tests run on machines without it
    raise unittest.SkipTest("aiohttp not installed")

from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import netspeed_server as ns  # noqa: E402


def new_store(tmp):
    return ns.Store(str(Path(tmp) / "t.db"))


def setUpModule():
    # The code under test logs expected failures (timeouts, refused batches);
    # keep the test output to results.
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class Passwords(unittest.TestCase):
    def test_hash_roundtrip(self):
        h = ns.hash_password("correct horse")
        self.assertTrue(ns.check_password("correct horse", h))
        self.assertFalse(ns.check_password("wrong", h))

    def test_salted(self):
        self.assertNotEqual(ns.hash_password("x"), ns.hash_password("x"))

    def test_garbage_hash_is_false_not_error(self):
        self.assertFalse(ns.check_password("x", "not-a-hash"))


class Sessions(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(ns.valid_session("k", ns.make_session("k", 1)))

    def test_other_key(self):
        self.assertFalse(ns.valid_session("other", ns.make_session("k", 1)))

    def test_tampered_expiry(self):
        exp, nonce, sig = ns.make_session("k", 1).split(".")
        self.assertFalse(ns.valid_session("k", f"{int(exp) + 10**6}.{nonce}.{sig}"))

    def test_expired(self):
        self.assertFalse(ns.valid_session("k", ns.make_session("k", -1)))

    def test_garbage(self):
        for v in ("", "a.b", "a.b.c", None):
            self.assertFalse(ns.valid_session("k", v))


class Limiter(unittest.TestCase):
    def test_per_ip(self):
        lim = ns.LoginLimiter()
        for _ in range(5):
            self.assertFalse(lim.blocked("1.1.1.1"))
            lim.fail("1.1.1.1")
        self.assertTrue(lim.blocked("1.1.1.1"))
        self.assertFalse(lim.blocked("2.2.2.2"))

    def test_global_cap(self):
        lim = ns.LoginLimiter()
        for i in range(30):
            lim.fail(f"10.0.0.{i}")
        self.assertTrue(lim.blocked("9.9.9.9"))


class Ingest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = new_store(self.tmp.name)
        self.now = int(time.time())

    def tearDown(self):
        self.tmp.cleanup()

    def one(self, sql, *args):
        return self.s.db.execute(sql, args).fetchone()

    def test_resent_batch_counts_once(self):
        batch = {"s": [[self.now - i, 1.0, 100, 10] for i in range(120)]}
        self.s.ingest(batch)
        self.s.ingest(batch)
        self.assertEqual(self.one("SELECT COUNT(*), SUM(rx) FROM samples"), (120, 12000))
        self.assertEqual(self.one("SELECT SUM(rx), SUM(tx) FROM minutes"), (12000, 1200))

    def test_minute_peak_and_seconds(self):
        m = self.now - self.now % 60 - 120
        self.s.ingest({"s": [[m, 1.0, 100, 0], [m + 1, 2.0, 1000, 0]]})
        self.assertEqual(self.one("SELECT rx, rx_peak, secs FROM minutes WHERE ts = ?", m), (1100, 500.0, 3.0))

    def test_bad_rows_skipped(self):
        self.s.ingest({"s": [[self.now, 0, 1, 1], [self.now + 1, 1.0, -5, 1], [self.now + 2, float("nan"), 1, 1]]})
        self.assertEqual(self.one("SELECT COUNT(*) FROM samples"), (0,))

    def test_nodata_gap(self):
        self.s.ingest({"s": [[self.now - 500, 1.0, 1, 1]]})
        self.s.ingest({"s": [[self.now - 400, 1.0, 1, 1]]})
        self.s.ingest({"s": [[self.now - 390, 1.0, 1, 1]]})          # short gap: not an outage
        self.assertEqual(self.s.db.execute("SELECT start, end, kind FROM outages").fetchall(),
                         [(self.now - 500, self.now - 400, "nodata")])

    def test_internet_outage_needs_two_lost_rounds(self):
        t = self.now - 1000
        self.s.ingest({"p": [[t, 10.0], [t + 5, None], [t + 10, 11.0]]})        # one blip
        self.s.ingest({"p": [[t + 15, None], [t + 20, None], [t + 25, None], [t + 30, 12.0]]})
        self.assertEqual(self.s.db.execute("SELECT start, end, kind FROM outages").fetchall(),
                         [(t + 15, t + 30, "internet")])

    def test_ongoing_outage_reported(self):
        t = self.now - 100
        self.s.ingest({"p": [[t, None], [t + 5, None]]})
        api = ns.Api(self.s, {"timezone": "Asia/Tokyo"})
        self.assertEqual(api.outages(1)[0], {"start": t, "end": None, "kind": "internet"})

    def test_ping_minutes(self):
        m = self.now - self.now % 60 - 60
        self.s.ingest({"p": [[m, 10.0], [m + 5, None], [m + 10, 20.0]]})
        self.assertEqual(self.one("SELECT n, lost, rtt_sum, rtt_min, rtt_max FROM ping_minutes WHERE ts = ?", m),
                         (3, 1, 30.0, 10.0, 20.0))

    def test_bad_batch_changes_nothing(self):
        self.s.ingest({"s": [[self.now - 100, 1.0, 1, 1]]})
        before = (self.s.last_sample, self.s.loss_start, self.s.loss_count)
        with self.assertRaises(ValueError):
            self.s.ingest({"s": [[self.now - 50, 1.0, 1, 1]], "p": [[self.now - 40, None], ["bad", 1.0]]})
        self.assertEqual((self.s.last_sample, self.s.loss_start, self.s.loss_count), before)
        self.assertEqual(self.one("SELECT COUNT(*) FROM samples"), (1,))

    def test_last_sample_survives_prune_and_restart(self):
        old = self.now - 10 * 86400
        self.s.ingest({"s": [[old, 1.0, 1, 1]]})
        self.s.prune(7)
        self.assertEqual(self.one("SELECT COUNT(*) FROM samples"), (0,))
        again = new_store(self.tmp.name)
        self.assertEqual(again.last_sample, old)
        again.ingest({"s": [[self.now, 1.0, 1, 1]]})
        self.assertEqual(again.db.execute("SELECT start, end, kind FROM outages").fetchall(),
                         [(old, self.now, "nodata")])

    def test_speedtest_stored(self):
        self.s.ingest({"t": [{"ts": self.now, "down": 33.7, "up": 90.2, "ping": 6.3, "busy": True}]})
        self.assertEqual(self.one("SELECT down, up, busy, error FROM speedtests"), (33.7, 90.2, 1, None))

    def test_only_fresh_rows_pushed_live(self):
        fresh = self.s.ingest({"s": [[self.now - 3600, 1.0, 1, 1], [self.now, 2.0, 10, 4]]})
        self.assertEqual(fresh["s"], [[self.now, 5.0, 2.0]])


class Days(unittest.TestCase):
    def test_dst_days_have_their_real_length(self):
        api = ns.Api(None, {"timezone": "America/New_York"})
        for d, hours in ((date(2026, 3, 8), 23), (date(2026, 11, 1), 25), (date(2026, 6, 1), 24)):
            nxt = date.fromordinal(d.toordinal() + 1)
            self.assertEqual((api._day_start(nxt) - api._day_start(d)) // 3600, hours, d)

    def test_daily_totals_by_local_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = new_store(tmp)
            api = ns.Api(s, {"timezone": "Asia/Tokyo"})
            today = api._day_start(datetime.now(ZoneInfo("Asia/Tokyo")).date())
            # 23:59:00 yesterday and 00:00:00 today, Tokyo time
            s.ingest({"s": [[today - 60, 1.0, 7, 0], [today, 1.0, 5, 0]]})
            rows = api.daily(2)
            self.assertEqual([r[1] for r in rows], [7, 5])


class Web(unittest.IsolatedAsyncioTestCase):
    """The real aiohttp apps, as nginx would talk to them."""

    HOST = "net.example.test"
    PASSWORD = "pw-for-tests"
    HASH = ns.hash_password(PASSWORD)      # once: it's deliberately slow

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.password = self.PASSWORD
        sec = {"agent_token": "agent-token", "password_hash": self.HASH,
               "cookie_key": "cookie-key"}
        cfg = dict(ns.DEFAULTS["server"], timezone="Asia/Tokyo")
        store = new_store(self.tmp.name)
        self.state = {"cfg": cfg, "sec": sec, "store": store, "api": ns.Api(store, cfg), "sockets": set()}
        self.web = TestClient(TestServer(ns.build_web(self.state)))
        self.ingest = TestClient(TestServer(ns.build_ingest(self.state)))
        await self.web.start_server()
        await self.ingest.start_server()

    async def asyncTearDown(self):
        await self.web.close()
        await self.ingest.close()
        self.tmp.cleanup()

    def headers(self, cookie=None, origin="same", **extra):
        h = {"Host": self.HOST, "X-Forwarded-Proto": "https", "X-Real-IP": "203.0.113.9"}
        if origin == "same":
            h["Origin"] = f"https://{self.HOST}"
        elif origin:
            h["Origin"] = origin
        if cookie:
            h["Cookie"] = f"{ns.COOKIE}={cookie}"
        h.update(extra)
        return h

    async def login(self):
        r = await self.web.post("/login", data={"password": self.password}, headers=self.headers())
        self.assertEqual(r.status, 200)
        # Secure cookies aren't replayed over the test's plain HTTP, so read it ourselves.
        return r.cookies[ns.COOKIE].value

    async def test_unauthenticated(self):
        r = await self.web.get("/api/summary", headers=self.headers(origin=None))
        self.assertEqual(r.status, 401)
        r = await self.web.get("/", headers=self.headers(origin=None), allow_redirects=False)
        self.assertEqual((r.status, r.headers["Location"]), (302, "/login"))

    async def test_login_page_and_style_are_open(self):
        for path in ("/login", "/static/style.css", "/static/login.js"):
            r = await self.web.get(path, headers=self.headers(origin=None))
            self.assertEqual(r.status, 200, path)

    async def test_login_cookie_flags(self):
        r = await self.web.post("/login", data={"password": self.password}, headers=self.headers())
        c = r.cookies[ns.COOKIE]
        self.assertTrue(c["httponly"])
        self.assertTrue(c["secure"])
        self.assertEqual(c["samesite"], "Lax")

    async def test_wrong_password_then_lockout(self):
        for _ in range(5):
            r = await self.web.post("/login", data={"password": "nope"}, headers=self.headers())
            self.assertEqual(r.status, 403)
        r = await self.web.post("/login", data={"password": self.password}, headers=self.headers())
        self.assertEqual(r.status, 429, "the right password must not get through a lockout")

    async def test_api_with_session(self):
        cookie = await self.login()
        for path in ("/api/summary", "/api/live", "/api/history?hours=168", "/api/daily?days=3",
                     "/api/speedtests", "/api/outages"):
            r = await self.web.get(path, headers=self.headers(cookie, origin=None))
            self.assertEqual(r.status, 200, path)
            await r.json()

    async def test_bad_query_is_400(self):
        cookie = await self.login()
        r = await self.web.get("/api/live?seconds=abc", headers=self.headers(cookie, origin=None))
        self.assertEqual(r.status, 400)

    async def test_security_headers(self):
        r = await self.web.get("/login", headers=self.headers(origin=None))
        csp = r.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", csp)
        self.assertIn(f"wss://{self.HOST}", csp)
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertEqual(r.headers["Referrer-Policy"], "same-origin")

    async def test_cross_origin_post_refused(self):
        for origin in ("https://evil.example", f"https://other.{self.HOST}", "null"):
            r = await self.web.post("/login", data={"password": self.password},
                                    headers=self.headers(origin=origin))
            self.assertEqual(r.status, 403, origin)

    async def test_websocket_origin(self):
        cookie = await self.login()
        ws = await self.web.ws_connect("/ws", headers=self.headers(cookie))
        await ws.close()
        with self.assertRaises(aiohttp.WSServerHandshakeError) as e:
            await self.web.ws_connect("/ws", headers=self.headers(cookie, origin=f"https://tavern.{self.HOST}"))
        self.assertEqual(e.exception.status, 403)

    async def test_logout_is_post_only(self):
        cookie = await self.login()
        r = await self.web.get("/logout", headers=self.headers(cookie, origin=None))
        self.assertEqual(r.status, 405)
        r = await self.web.post("/logout", headers=self.headers(cookie), allow_redirects=False)
        self.assertEqual(r.status, 303)
        self.assertEqual(r.cookies[ns.COOKIE].value, "")

    async def test_ingest_auth_and_validation(self):
        good = {"Authorization": "Bearer agent-token"}
        r = await self.ingest.post("/ingest", json={}, headers={"Authorization": "Bearer wrong"})
        self.assertEqual(r.status, 401)
        r = await self.ingest.post("/ingest", json={"s": [[1, "x", 1, 1]]}, headers=good)
        self.assertEqual(r.status, 400)
        r = await self.ingest.post("/ingest", json={"s": [[int(time.time()), 1.0, 1, 1]]}, headers=good)
        self.assertEqual(r.status, 200)

    async def test_live_update_reaches_browser(self):
        cookie = await self.login()
        ws = await self.web.ws_connect("/ws", headers=self.headers(cookie))
        now = int(time.time())
        await self.ingest.post("/ingest", json={"s": [[now, 1.0, 100, 10]]},
                               headers={"Authorization": "Bearer agent-token"})
        msg = json.loads((await ws.receive(timeout=5)).data)
        self.assertEqual(msg["s"], [[now, 100.0, 10.0]])
        await ws.close()

    async def test_stuck_browser_does_not_delay_ingest(self):
        class Stuck:
            async def send_str(self, msg):
                await asyncio.sleep(3600)

            async def close(self):
                pass

        stuck = Stuck()
        self.state["sockets"].add(stuck)
        t = time.perf_counter()
        r = await self.ingest.post("/ingest", json={"s": [[int(time.time()), 1.0, 1, 1]]},
                                   headers={"Authorization": "Bearer agent-token"})
        self.assertEqual(r.status, 200)
        self.assertLess(time.perf_counter() - t, 1.0)
        await asyncio.sleep(5.5)
        self.assertNotIn(stuck, self.state["sockets"], "a stuck socket should be dropped")


if __name__ == "__main__":
    unittest.main()
