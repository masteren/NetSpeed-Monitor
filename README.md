# NetSpeed Monitor

**English** | [日本語](README.ja.md) | [中文](README.zh-CN.md)

[![CI](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml)

A lightweight network speed monitor for Windows (Python, tkinter + psutil): tray icon, floating window and daily usage history.

![Main window](docs/main-en.png)

## Features

- Floating one-line speed display (dark / light, hover for today's usage)
- Live chart, usage for today / this month / last 7 days, peak speeds
- Skips virtual and VPN adapters so traffic isn't counted twice
- Auto shutdown / sleep when the speed stays low, with a 30-second countdown
- English, 日本語 and 中文; no installer, no internet access

![Floating window](docs/float.png)

## Getting started

```bash
pip install -r requirements.txt
pythonw netspeed.pyw
```

Requires Windows 10 / 11 and Python 3.8+. The [`linux/`](linux/README.md) folder adds a whole-home monitor for a Raspberry Pi.

## License

[MIT](LICENSE). Inspired by *NetworkSpeedMoniter 1.35* by Tomosawa; no code is shared.
