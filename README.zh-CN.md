# NetSpeed Monitor

[English](README.md) | [日本語](README.ja.md) | **中文**

[![CI](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml)

Windows 轻量网速监控（Python，tkinter + psutil）：托盘常驻、悬浮窗、每日流量记录。

![主窗口](docs/main-zh.png)

## 功能

- 一行悬浮窗显示网速（深色 / 浅色，鼠标悬停显示今日流量）
- 实时图表，今日 / 本月 / 最近 7 天流量，峰值速度
- 排除虚拟网卡和 VPN，避免重复计算
- 网速持续偏低时自动关机 / 睡眠（带 30 秒倒计时）
- English・日本語・中文；无需安装，不联网

![悬浮窗](docs/float.png)

## 使用方法

```bash
pip install -r requirements.txt
pythonw netspeed.pyw
```

需要 Windows 10 / 11、Python 3.8 以上。[`linux/`](linux/README.zh-CN.md) 文件夹里有用 Raspberry Pi 监控全家网络的版本。

## 许可证

[MIT](LICENSE)。灵感来自 Tomosawa 的 *NetworkSpeedMoniter 1.35*，为全新实现，不含其代码。
