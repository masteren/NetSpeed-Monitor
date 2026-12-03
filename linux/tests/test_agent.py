"""Tests for the Pi agent. Standard library only.

Run from the repository root:  python3 -m unittest discover -s linux/tests -v
"""

import configparser
import json
import os
import stat
import sys
import tempfile
import threading
import time
import logging
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
import netspeed_agent as na  # noqa: E402

U32 = na.U32
GBIT = 1e9 / 8          # 1 Gbps in bytes per second


def make_agent(tmp, **sections):
    cfg = configparser.ConfigParser()
    cfg.read_dict(na.DEFAULTS)
    cfg["agent"]["queue"] = os.path.join(tmp, "queue.db")
    for section, values in sections.items():
        for k, v in values.items():
            cfg[section][k] = v
    return na.Agent(cfg)


def queued(agent, kind):
    rows = agent.queue.db.execute("SELECT row FROM q WHERE kind = ? ORDER BY id", (kind,))
    return [json.loads(r) for (r,) in rows]


def setUpModule():
    # The code under test logs expected failures (timeouts, refused batches);
    # keep the test output to results.
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class CounterDelta(unittest.TestCase):
    def test_normal_increase(self):
        self.assertEqual(na.counter_delta(100, 300, 1, GBIT), 200)

    def test_32bit_wrap(self):
        self.assertEqual(na.counter_delta(U32 - 100, 50, 1, GBIT), 150)

    def test_router_restart_is_rejected(self):
        # Going from 3 GB to almost nothing would mean ~1.3 GB in one second.
        self.assertIsNone(na.counter_delta(3_000_000_000, 10, 1, GBIT))

    def test_64bit_counter_going_down_is_a_reset(self):
        self.assertIsNone(na.counter_delta(U32 + 5, 10, 1, GBIT))

    def test_too_fast_for_the_line_is_rejected(self):
        self.assertIsNone(na.counter_delta(0, int(GBIT * 10), 1, GBIT))


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = na.Queue(os.path.join(self.tmp.name, "sub", "q.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_fifo_and_done(self):
        for i in range(5):
            self.q.put("s", [i])
        rows = self.q.take(3)
        self.assertEqual([json.loads(r[2]) for r in rows], [[0], [1], [2]])
        self.q.done(rows[-1][0])
        self.assertEqual([json.loads(r[2]) for r in self.q.take(10)], [[3], [4]])

    def test_trim_drops_oldest(self):
        old = na.Queue.MAX_ROWS
        na.Queue.MAX_ROWS = 3
        try:
            for i in range(10):
                self.q.put("s", [i])
            self.q.trim()
        finally:
            na.Queue.MAX_ROWS = old
        self.assertEqual([json.loads(r[2]) for r in self.q.take(10)], [[7], [8], [9]])

    def test_survives_restart(self):
        self.q.put("p", [1, None])
        again = na.Queue(os.path.join(self.tmp.name, "sub", "q.db"))
        self.assertEqual(json.loads(again.take(1)[0][2]), [1, None])


class FakeRouter:
    """Counters that grow 1 MB per read; chosen reads raise like a timeout."""

    def __init__(self, fail_on=()):
        self.rx = 0
        self.calls = 0
        self.fail_on = set(fail_on)

    def counters(self):
        self.calls += 1
        self.rx += 1_000_000
        if self.calls in self.fail_on:
            raise OSError("timeout")
        return self.rx, self.rx // 10


class SampleLoop(unittest.TestCase):
    def run_loop(self, router, reads):
        with tempfile.TemporaryDirectory() as tmp:
            # The fake moves 1 MB per ~1 ms read: raise the line limit so that
            # isn't mistaken for a router restart.
            agent = make_agent(tmp, router={"control_url": "http://router"},
                               agent={"max_mbps": "1000000"})
            agent.router = router
            real_wait = agent.stop.wait

            def fast_wait(timeout=None):
                real_wait(0.001)
                if router.calls >= reads:
                    agent.stop.set()
                return agent.stop.is_set()

            agent.stop.wait = fast_wait
            agent.sample_loop()
            return queued(agent, "s")

    def test_every_byte_counted(self):
        router = FakeRouter()
        rows = self.run_loop(router, 6)
        self.assertEqual(sum(r[2] for r in rows), router.rx - 1_000_000)

    def test_failed_read_does_not_lose_bytes(self):
        router = FakeRouter(fail_on={3})
        rows = self.run_loop(router, 6)
        # Everything after the first good read, including what moved during
        # the failed one, is counted.
        self.assertEqual(sum(r[2] for r in rows), router.rx - 1_000_000)
        self.assertEqual(sum(r[3] for r in rows), router.rx // 10 - 100_000)


class Ping(unittest.TestCase):
    def test_parses_linux_ping_output(self):
        out = ("PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.\n"
               "64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=12.3 ms\n")
        with unittest.mock.patch("subprocess.run") as run:
            run.return_value.stdout = out
            self.assertEqual(na.Agent._ping("1.1.1.1"), 12.3)

    def test_no_reply_is_none(self):
        with unittest.mock.patch("subprocess.run") as run:
            run.return_value.stdout = "1 packets transmitted, 0 received, 100% packet loss\n"
            self.assertIsNone(na.Agent._ping("1.1.1.1"))


FAKE_SPEEDTEST = """#!/usr/bin/env python3
import json, sys
open(sys.argv[0] + ".args", "w").write(json.dumps(sys.argv[1:]))
if "--fail" in open(sys.argv[0] + ".mode").read():
    print(json.dumps({"type": "log", "level": "error", "message": "no servers"}))
    sys.exit(2)
print(json.dumps({"type": "log", "level": "info", "message": "starting"}))
print(json.dumps({"type": "result",
    "ping": {"latency": 6.3, "jitter": 0.4}, "packetLoss": 0,
    "download": {"bandwidth": 4212500, "bytes": 1}, "upload": {"bandwidth": 11275000, "bytes": 1},
    "isp": "ISP", "server": {"name": "Rakuten Mobile, Inc", "location": "Tokyo"},
    "result": {"url": "https://example.invalid/r/1"}}))
"""


class Speedtest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cmd = os.path.join(self.tmp.name, "speedtest")
        Path(self.cmd).write_text(FAKE_SPEEDTEST)
        os.chmod(self.cmd, stat.S_IRWXU)
        Path(self.cmd + ".mode").write_text("ok")

    def tearDown(self):
        self.tmp.cleanup()

    def agent(self, server_id=""):
        return make_agent(self.tmp.name, speedtest={"command": self.cmd, "server_id": server_id})

    def test_result_is_parsed_and_queued(self):
        a = self.agent()
        a.recent = [(time.time(), 1_000_000, 125_000)]      # 8 / 1 Mbps before the test
        a.run_speedtest(busy=False)
        (row,) = queued(a, "t")
        self.assertAlmostEqual(row["down"], 33.7)
        self.assertAlmostEqual(row["up"], 90.2)
        self.assertEqual(row["ping"], 6.3)
        self.assertEqual(row["server"], "Rakuten Mobile, Inc (Tokyo)")
        self.assertAlmostEqual(row["bg_down"], 8.0)
        self.assertAlmostEqual(row["bg_up"], 1.0)
        self.assertNotIn("error", row)

    def test_pinned_server_is_passed(self):
        self.agent("24333").run_speedtest(busy=False)
        args = json.loads(Path(self.cmd + ".args").read_text())
        self.assertEqual(args[-2:], ["--server-id", "24333"])

    def test_no_server_id_lets_ookla_choose(self):
        self.agent().run_speedtest(busy=False)
        self.assertNotIn("--server-id", json.loads(Path(self.cmd + ".args").read_text()))

    def test_failure_is_recorded(self):
        Path(self.cmd + ".mode").write_text("--fail")
        a = self.agent()
        a.run_speedtest(busy=True)
        (row,) = queued(a, "t")
        self.assertEqual(row["error"], "no servers")
        self.assertTrue(row["busy"])

    def test_loop_survives_an_unexpected_error(self):
        a = self.agent()
        a.cfg["speedtest"]["interval"] = "1"
        calls = []

        def boom(busy):
            calls.append(busy)
            if len(calls) >= 2:
                a.stop.set()
            raise RuntimeError("unexpected")

        a.run_speedtest = boom
        a.busy_mbps = lambda: 0.0
        t = threading.Thread(target=a.speedtest_loop, daemon=True)
        t.start()
        t.join(5)
        self.assertGreaterEqual(len(calls), 2, "the loop stopped after the first error")


class Handler(BaseHTTPRequestHandler):
    status = 200
    received = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Handler.received.append((self.headers["Authorization"], json.loads(body)))
        self.send_response(Handler.status)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class SendLoop(unittest.TestCase):
    def setUp(self):
        Handler.status, Handler.received = 200, []
        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        url = "http://127.0.0.1:%d" % self.http.server_port
        self.agent = make_agent(self.tmp.name, server={"url": url, "token": "secret"})
        self.thread = threading.Thread(target=self.agent.send_loop, daemon=True)

    def tearDown(self):
        self.agent.stop.set()
        self.thread.join(5)
        self.http.shutdown()
        self.tmp.cleanup()

    def wait_for(self, cond, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def count(self):
        # Through the queue's lock: the sender thread shares this connection.
        with self.agent.queue.lock:
            return self.agent.queue.db.execute("SELECT COUNT(*) FROM q").fetchone()[0]

    def test_batches_by_kind_with_token(self):
        self.agent.queue.put("s", [1, 1.0, 10, 1])
        self.agent.queue.put("p", [1, 9.5])
        self.agent.queue.put("t", {"ts": 1})
        self.thread.start()
        self.assertTrue(self.wait_for(lambda: self.count() == 0))
        auth, batch = Handler.received[0]
        self.assertEqual(auth, "Bearer secret")
        self.assertEqual(batch, {"s": [[1, 1.0, 10, 1]], "p": [[1, 9.5]], "t": [{"ts": 1}]})

    def test_queue_stays_bounded_while_server_refuses(self):
        Handler.status = 401
        old = na.Queue.MAX_ROWS
        na.Queue.MAX_ROWS = 50
        try:
            for i in range(200):
                self.agent.queue.put("s", [i, 1.0, 1, 1])
            self.thread.start()
            self.assertTrue(self.wait_for(lambda: self.count() <= 50), "queue was never trimmed")
            Handler.status = 200
            self.assertTrue(self.wait_for(lambda: self.count() == 0, 10), "queue did not drain")
        finally:
            na.Queue.MAX_ROWS = old

    def test_rejected_batch_is_dropped_not_retried_forever(self):
        Handler.status = 400
        self.agent.queue.put("s", [1, 1.0, 1, 1])
        self.thread.start()
        self.assertTrue(self.wait_for(lambda: self.count() == 0))


if __name__ == "__main__":
    unittest.main()
