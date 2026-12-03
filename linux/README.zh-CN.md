# NetSpeed Linux 版：带网页仪表盘的全家网络监控

[English](README.md) | [日本語](README.ja.md) | **中文**

Windows 版只能看到一台电脑的流量。这个目录是另一套监控，看的是全家的网络：

- **`agent/`** 运行在家里的树莓派（或任意一台 Linux 机器）上。它每秒通过 UPnP 读取路由器 WAN 口的
  字节计数，所以能看到家里所有设备的流量，而不只是树莓派自己的。它还每 5 秒 ping 两个公网地址，
  每小时用 Ookla 测一次速。只用 Python 标准库。
- **`server/`** 运行在云服务器上，负责保存数据，并提供一个通过 WebSocket 实时更新的网页仪表盘。
  使用 Python + aiohttp + SQLite。

```
路由器 ──UPnP──▶ 树莓派采集端 ──HTTP（走 Tailscale）──▶ 服务器 ──HTTPS/WebSocket──▶ 浏览器
```

![仪表盘](../docs/dashboard.png)

## 仪表盘上能看到什么

- 实时下载 / 上传（最近 1、5、15 分钟）、延迟、今天和本月的用量
- 24 小时 / 7 天 / 30 天的历史：平均流量，以及标出丢包的延迟曲线
- 测速结果和合同速度的对比。空心的点表示测速开始时家里其他设备正在占用网络，结果可能偏低。
- 最近 30 天的每日用量
- 断网记录：**断网**（所有 ping 连续失败 10 秒以上）和 **无数据**（采集端超过 60 秒没有上报，
  说明树莓派或路由器关机了）

界面有中文、日本語和 English 三种语言：默认跟随浏览器语言，用 中 / 日 / EN 按钮选择后，
会记在当前浏览器里。深色、浅色主题跟随系统设置。

## 准备工作

- 路由器开启了 UPnP IGD。可以用 `python3 netspeed_agent.py --check` 测试。
- 测速需要 [Ookla speedtest CLI](https://www.speedtest.net/apps/cli)。没装的话，把
  `[speedtest] enabled` 设为 `no`。
- 采集端到服务器之间需要一条私有通道，最好用 Tailscale 或 WireGuard：接收数据的端口不应该从公网
  能访问到。

## 服务器端安装

```bash
mkdir -p ~/apps/netspeed && cp -r server/* ~/apps/netspeed/ && cd ~/apps/netspeed
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp server.example.ini server.ini     # 把 ingest_host 改成服务器的 Tailscale IP
.venv/bin/python netspeed_server.py -c server.ini init
# 会打印采集端用的 token 和网页登录密码（服务器上只保存密码的哈希）
sudo cp netspeed-server.service /etc/systemd/system/ && sudo systemctl enable --now netspeed-server
```

前面用 nginx 提供 HTTPS（参考 `nginx.example.conf`；WebSocket 需要转发 `Upgrade` /
`Connection` 头）。

更换密码（所有设备也会同时退出登录）：

```bash
.venv/bin/python netspeed_server.py -c server.ini password && sudo systemctl restart netspeed-server
```

### 备份

`backup.sh` 用 SQLite 的备份 API 复制数据库（服务器正在写入时也能得到一致的副本），用
`PRAGMA integrity_check` 检查副本，连同 `server.ini` 一起在 `~/backup/netspeed` 里保留最近 14 天。
用 cron 每天运行：

```
40 3 * * * /home/ubuntu/apps/netspeed/backup.sh >> /home/ubuntu/backup/netspeed/backup.log 2>&1
```

恢复方法：停止服务，用某个 `netspeed-YYYY-MM-DD.db` 覆盖 `netspeed.db`，删除 `netspeed.db-wal` 和
`netspeed.db-shm`，再启动服务。这些备份和数据库在同一台机器上，能防数据库损坏或改错东西，防不了
服务器本身丢失；要防这个，需要把备份拉到另一台机器上：

**异地备份。** `agent/pull-backup.sh`（装在采集端旁边：
`sudo install -m755 agent/pull-backup.sh /opt/netspeed-agent/`）运行在树莓派（或任意机器）上，
通过 SSH 取回最新的数据库备份，用的是一把除此之外什么都做不了的密钥。在服务器上把这把密钥加进
`~/.ssh/authorized_keys`，并指定强制命令和来源地址：

```
restrict,from="<树莓派的 Tailscale IP>",command="/home/ubuntu/apps/netspeed/send-latest-backup.sh" ssh-ed25519 AAAA... netspeed-backup
```

`restrict` 会关掉 shell、端口转发等所有功能；不管客户端要求执行什么命令，服务器都只运行
`send-latest-backup.sh`。它只输出最新的备份，如果最新的备份超过 36 小时就拒绝发送。树莓派会用
`PRAGMA integrity_check` 检查每份副本，保留 30 天。只复制数据库，不复制 `server.ini`：里面的
Cookie 签名密钥会让能接触到树莓派的人伪造网页登录。

```
10 5 * * * HOST=ubuntu@100.x.y.z /opt/netspeed-agent/pull-backup.sh >> $HOME/backup/netspeed/pull.log 2>&1
```

## 采集端安装（树莓派）

```bash
sudo install -d /opt/netspeed-agent && sudo cp agent/netspeed_agent.py /opt/netspeed-agent/
sudo cp agent/agent.example.ini /etc/netspeed-agent.ini     # 填入 url 和 token
sudo chown $USER /etc/netspeed-agent.ini && sudo chmod 600 /etc/netspeed-agent.ini
sudo cp agent/netspeed-agent@.service /etc/systemd/system/
sudo systemctl enable --now netspeed-agent@$USER
journalctl -u netspeed-agent@$USER -f
```

## 测试

```bash
pip install -r linux/server/requirements.txt     # 服务器端的测试需要
python3 -m unittest discover -s linux/tests -v
```

没装 aiohttp 时，服务器端的测试会被跳过，采集端的测试照常运行（只用标准库，所以在树莓派上也能
跑）。测试覆盖：计数器回绕、本地队列、路由器读取失败前后的流量、测速结果的解析和重试、发送和队列
裁剪、重发数据的去重、断网检测、夏令时的日期边界、登录和会话、来源检查、WebSocket 推送。

## 实现方式

| 部分 | 做法 |
|---|---|
| 流量 | 每秒整点从路由器的 `WANCommonInterfaceConfig` 服务读取 `GetTotalBytesReceived` / `GetTotalBytesSent`。UPnP 规定这两个计数器是 32 位的，满 4 GiB 会归零；读数变小时，只有归零后的差值在线路速度（`max_mbps`）范围内才算回绕，否则当作路由器重启。 |
| 测速时间 | 每小时在第 `minute` 分钟（默认 2）运行一次。每次测速前先看最近 10 秒全家的平均流量，超过 `busy_mbps` 就等 5 分钟（最多 3 次），之后照常测速并标记为“繁忙”。测得的背景流量会和结果一起保存。 |
| 上报 | 所有数据先写进本地的 SQLite 队列，再按每批最多 1000 行发送。服务器或外网断了也不会丢数据，恢复后队列会自动发完。服务器会忽略已经有的数据，所以重发的批次只算一次。 |
| 存储 | 每秒的采样和原始 ping 保留 7 天。每分钟的总量、峰值和延迟汇总永久保存，每次测速结果也永久保存。 |
| 登录 | 每台服务器一个密码，以 PBKDF2-SHA256 哈希保存。签名 Cookie（HttpOnly、Secure、SameSite=Lax）让每台设备保持登录 90 天。同一 IP 15 分钟内失败 5 次（或每小时全部合计 30 次）会锁定登录；已经登录的设备不受影响。 |
| 浏览器端加固 | WebSocket 和所有 POST 请求都必须来自仪表盘自己的源（origin）。SameSite 能挡住其他网站，挡不住同一网站的其他子域名，而且 WebSocket 没有 CORS。严格的 Content-Security-Policy 不允许内联脚本。退出登录只接受 POST。 |
| 数据接收 | 绑定到私有地址（Tailscale）。请求需要带采集端 token（Bearer），用恒定时间比较。 |
