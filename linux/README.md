# NetSpeed for Linux: whole-home monitor with a web dashboard

**English** | [日本語](README.ja.md) | [中文](README.zh-CN.md)

The Windows app shows one PC's traffic. This folder adds a separate setup for the whole home:

- **`agent/`** runs on a Raspberry Pi (or any Linux box) at home. Every second it reads
  the router's WAN byte counters over UPnP, so it sees every device's traffic, not just the
  Pi's own. It also pings two public hosts every 5 seconds and runs an Ookla speed test
  once an hour. Python standard library only.
- **`server/`** runs on a VPS. It stores the data and serves a dashboard with live
  updates over WebSocket. Python + aiohttp + SQLite.

```
Router ──UPnP──▶ Pi agent ──HTTP over Tailscale──▶ server ──HTTPS/WebSocket──▶ browser
```

![Dashboard](../docs/dashboard.png)

## What the dashboard shows

- Live download / upload (1, 5 or 15 minutes), latency, today's and this month's usage
- History for 24 hours / 7 days / 30 days: average traffic and latency with packet-loss marks
- Speed tests against the contracted speed. A hollow dot means other devices were busy
  when the test started, so the result may be low.
- Daily usage for the last 30 days
- Outages: **Offline** (every ping failed for ≥ 10 s) and **No data** (the agent sent
  nothing for over 60 s: the Pi or the router was off)

English, 日本語 and 中文: follows the browser language until you pick one with the
中 / 日 / EN buttons (remembered per browser). Light and dark themes follow the system.

## Requirements

- A router with UPnP IGD enabled. Test it with `python3 netspeed_agent.py --check`.
- For speed tests: the [Ookla speedtest CLI](https://www.speedtest.net/apps/cli).
  Leave `[speedtest] enabled = no` without it.
- A private path from the agent to the server. Tailscale or WireGuard is best: the
  ingest listener should not be reachable from the internet.

## Server setup

```bash
mkdir -p ~/apps/netspeed && cp -r server/* ~/apps/netspeed/ && cd ~/apps/netspeed
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp server.example.ini server.ini     # set ingest_host to the server's Tailscale IP
.venv/bin/python netspeed_server.py -c server.ini init
# prints the agent token and the dashboard password (only a hash is stored)
sudo cp netspeed-server.service /etc/systemd/system/ && sudo systemctl enable --now netspeed-server
```

Put nginx in front for HTTPS (see `nginx.example.conf`; the WebSocket needs the
`Upgrade` / `Connection` headers).

To change the password (this also signs out every device):

```bash
.venv/bin/python netspeed_server.py -c server.ini password && sudo systemctl restart netspeed-server
```

### Backups

`backup.sh` copies the database with SQLite's backup API (safe while the server is
writing), checks the copy with `PRAGMA integrity_check`, and keeps the last 14 days in
`~/backup/netspeed`, together with `server.ini`. Run it daily from cron:

```
40 3 * * * /home/ubuntu/apps/netspeed/backup.sh >> /home/ubuntu/backup/netspeed/backup.log 2>&1
```

To restore: stop the service, copy a `netspeed-YYYY-MM-DD.db` over `netspeed.db`, delete
`netspeed.db-wal` and `netspeed.db-shm`, start the service. These backups sit on the same
machine. They protect against a corrupted database or a bad change, not against losing
the server; for that, pull them to another machine:

**Off-site copy.** `agent/pull-backup.sh` (install it next to the agent:
`sudo install -m755 agent/pull-backup.sh /opt/netspeed-agent/`) runs on the Pi (or any
machine) and fetches the
newest database backup over SSH with a key that can do nothing else. On the server, add
the key to `~/.ssh/authorized_keys` with a forced command and a source address:

```
restrict,from="<Pi's Tailscale IP>",command="/home/ubuntu/apps/netspeed/send-latest-backup.sh" ssh-ed25519 AAAA... netspeed-backup
```

`restrict` turns off shells, port forwarding and the rest; whatever command the client
asks for, the server only runs `send-latest-backup.sh`, which writes the newest backup
and refuses one older than 36 hours. The Pi checks each copy with `PRAGMA integrity_check`
and keeps 30 days. Only the database is copied, not `server.ini`: its cookie key would let
anyone with the Pi forge a dashboard login.

```
10 5 * * * HOST=ubuntu@100.x.y.z /opt/netspeed-agent/pull-backup.sh >> $HOME/backup/netspeed/pull.log 2>&1
```

## Agent setup (Raspberry Pi)

```bash
sudo install -d /opt/netspeed-agent && sudo cp agent/netspeed_agent.py /opt/netspeed-agent/
sudo cp agent/agent.example.ini /etc/netspeed-agent.ini     # fill in url and token
sudo chown $USER /etc/netspeed-agent.ini && sudo chmod 600 /etc/netspeed-agent.ini
sudo cp agent/netspeed-agent@.service /etc/systemd/system/
sudo systemctl enable --now netspeed-agent@$USER
journalctl -u netspeed-agent@$USER -f
```

## Tests

```bash
pip install -r linux/server/requirements.txt     # for the server tests
python3 -m unittest discover -s linux/tests -v
```

Without aiohttp, the server tests are skipped and the agent tests still run (standard
library only, so they also run on the Pi). They cover counter wraps, the local queue, bytes
around a failed router read, speed-test parsing and retries, sending and trimming, dedupe
of resent batches, outage detection, DST day boundaries, login and sessions, origin checks,
and the WebSocket push.

## How it works

| Part | Approach |
|---|---|
| Traffic | `GetTotalBytesReceived` / `GetTotalBytesSent` from the router's `WANCommonInterfaceConfig` service, once a second on the wall-clock second. UPnP defines them as 32-bit, so they wrap at 4 GiB; a smaller reading counts as a wrap only if the wrapped amount fits the line speed (`max_mbps`), otherwise as a router restart. |
| Speed test timing | Runs once an hour at `minute` past the hour (default 2). Before each test, the average home traffic over the last 10 s is checked. Above `busy_mbps` the test waits 5 minutes (up to 3 times), then runs and is marked busy. The measured background rate is stored with the result. |
| Delivery | Everything goes into a local SQLite queue first and is sent in batches of up to 1000 rows. If the server or the internet is down, nothing is lost: the queue drains when it comes back. The server ignores rows it already has, so a resent batch counts once. |
| Storage | Per-second samples and raw pings are kept for 7 days. Per-minute totals, peaks and latency summaries are kept forever, and so is every speed test. |
| Login | One password per server, stored as a PBKDF2-SHA256 hash. A signed cookie (HttpOnly, Secure, SameSite=Lax) keeps each device logged in for 90 days. 5 failed attempts per IP in 15 minutes (30 in total per hour) lock the login; devices already signed in are not affected. |
| Browser hardening | The WebSocket and every POST must come from the dashboard's own origin. SameSite stops other sites but not sibling subdomains, and WebSockets have no CORS. A strict Content-Security-Policy allows no inline scripts. Logout is POST-only. |
| Ingest | Bind it to a private address (Tailscale). Requests need the agent token (bearer), compared in constant time. |
