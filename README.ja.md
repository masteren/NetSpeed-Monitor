# NetSpeed Monitor

[English](README.md) | **日本語** | [中文](README.zh-CN.md)

[![CI](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/masteren/NetSpeed-Monitor/actions/workflows/ci.yml)

Windows 用の軽量なネットワーク速度モニター（Python、tkinter + psutil）。タスクトレイ常駐、フローティング表示、日ごとの使用量の記録。

![メイン画面](docs/main-ja.png)

## 機能

- 1 行のフローティング表示（ダーク / ライト、マウスを乗せると今日の使用量）
- リアルタイムのグラフ、今日 / 今月 / 直近 7 日の使用量、最高速度
- 仮想アダプタ・VPN を除外して二重計上を防ぐ
- 低速が続いたら自動でシャットダウン / スリープ（30 秒のカウントダウン付き）
- English・日本語・中文。インストール不要、インターネットに接続しない

![フローティング表示](docs/float.png)

## 使い方

```bash
pip install -r requirements.txt
pythonw netspeed.pyw
```

Windows 10 / 11、Python 3.8 以上。[`linux/`](linux/README.ja.md) フォルダには Raspberry Pi で家全体を監視する版がある。

## ライセンス

[MIT](LICENSE)。Tomosawa 氏の *NetworkSpeedMoniter 1.35* に着想を得た新規実装（コードは含まない）。
