# NetSpeed Linux 版：Web ダッシュボード付きの家全体のネットワークモニター

[English](README.md) | **日本語** | [中文](README.zh-CN.md)

Windows 版でわかるのは 1 台の PC の通信量だけです。このフォルダーには、家全体のネットワークを見る別のモニターがあります。

- **`agent/`** は自宅の Raspberry Pi（または任意の Linux マシン）で動きます。UPnP でルーターの WAN 側の
  バイトカウンターを毎秒読み取るので、Raspberry Pi 自身だけでなく、家のすべての機器の通信量がわかります。
  また、5 秒ごとに 2 つの公開ホストへ ping を送り、1 時間に 1 回 Ookla で速度テストを行います。
  Python 標準ライブラリだけで動きます。
- **`server/`** はクラウドサーバーで動きます。データを保存し、WebSocket でリアルタイムに更新される
  ダッシュボードを表示します。Python + aiohttp + SQLite。

```
ルーター ──UPnP──▶ Raspberry Pi のエージェント ──HTTP（Tailscale 経由）──▶ サーバー ──HTTPS/WebSocket──▶ ブラウザー
```

![ダッシュボード](../docs/dashboard.png)

## ダッシュボードでわかること

- リアルタイムのダウンロード / アップロード（直近 1・5・15 分）、遅延、今日と今月の通信量
- 24 時間 / 7 日 / 30 日の履歴：平均トラフィックと、パケットロスを示した遅延のグラフ
- 速度テストの結果と契約速度の比較。白抜きの点は、テスト開始時に他の機器が通信していたことを示し、
  結果が低めに出ている可能性があります。
- 過去 30 日間の日別の通信量
- 切断の記録：**切断**（すべての ping が 10 秒以上続けて失敗）と **データなし**（エージェントから
  60 秒以上報告がない＝Raspberry Pi かルーターの電源が切れていた）

表示言語は日本語・English・中文の 3 つです。最初はブラウザーの言語に合わせ、中 / 日 / EN ボタンで
選ぶと、そのブラウザーに記憶されます。ダーク / ライトテーマは OS の設定に合わせます。

## 必要なもの

- UPnP IGD が有効なルーター。`python3 netspeed_agent.py --check` で確認できます。
- 速度テストには [Ookla speedtest CLI](https://www.speedtest.net/apps/cli) が必要です。入れない場合は
  `[speedtest] enabled` を `no` にしてください。
- エージェントからサーバーまでのプライベートな経路。Tailscale か WireGuard がおすすめです。データを
  受け取るポートは、インターネットから接続できないようにしてください。

## サーバーのセットアップ

```bash
mkdir -p ~/apps/netspeed && cp -r server/* ~/apps/netspeed/ && cd ~/apps/netspeed
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp server.example.ini server.ini     # ingest_host をサーバーの Tailscale IP に変更
.venv/bin/python netspeed_server.py -c server.ini init
# エージェント用のトークンとダッシュボードのパスワードを表示（サーバーにはハッシュだけを保存）
sudo cp netspeed-server.service /etc/systemd/system/ && sudo systemctl enable --now netspeed-server
```

HTTPS は前段の nginx で提供します（`nginx.example.conf` を参照。WebSocket には `Upgrade` /
`Connection` ヘッダーの転送が必要です）。

パスワードの変更（すべての端末がログアウトされます）：

```bash
.venv/bin/python netspeed_server.py -c server.ini password && sudo systemctl restart netspeed-server
```

### バックアップ

`backup.sh` は SQLite のバックアップ API でデータベースをコピーし（サーバーが書き込み中でも一貫した
コピーになります）、`PRAGMA integrity_check` でコピーを検査して、`server.ini` と一緒に
`~/backup/netspeed` に直近 14 日分を残します。cron で毎日実行します：

```
40 3 * * * /home/ubuntu/apps/netspeed/backup.sh >> /home/ubuntu/backup/netspeed/backup.log 2>&1
```

復元するには、サービスを止め、`netspeed-YYYY-MM-DD.db` で `netspeed.db` を上書きし、`netspeed.db-wal`
と `netspeed.db-shm` を削除してから、サービスを起動します。これらのバックアップはデータベースと同じ
マシンにあるので、データベースの破損や誤った変更には対応できますが、サーバー自体を失った場合には
役に立ちません。そのためには、別のマシンへコピーします：

**オフサイトバックアップ。** `agent/pull-backup.sh`（エージェントと同じ場所に入れます：
`sudo install -m755 agent/pull-backup.sh /opt/netspeed-agent/`）は Raspberry Pi（または任意の
マシン）で動き、最新のデータベースのバックアップを SSH で取得します。使う鍵は、それ以外のことは何も
できません。サーバーの `~/.ssh/authorized_keys` に、強制コマンドと接続元アドレスを付けて鍵を登録します：

```
restrict,from="<Raspberry Pi の Tailscale IP>",command="/home/ubuntu/apps/netspeed/send-latest-backup.sh" ssh-ed25519 AAAA... netspeed-backup
```

`restrict` でシェルやポート転送などをすべて無効にします。クライアントがどんなコマンドを要求しても、
サーバーは `send-latest-backup.sh` しか実行しません。これは最新のバックアップだけを出力し、36 時間より
古いものは送りません。Raspberry Pi は受け取ったコピーを `PRAGMA integrity_check` で検査し、30 日分を
残します。コピーするのはデータベースだけで、`server.ini` は含めません。その中の Cookie 署名鍵があると、
Raspberry Pi にアクセスできる人がダッシュボードのログインを偽造できてしまうためです。

```
10 5 * * * HOST=ubuntu@100.x.y.z /opt/netspeed-agent/pull-backup.sh >> $HOME/backup/netspeed/pull.log 2>&1
```

## エージェントのセットアップ（Raspberry Pi）

```bash
sudo install -d /opt/netspeed-agent && sudo cp agent/netspeed_agent.py /opt/netspeed-agent/
sudo cp agent/agent.example.ini /etc/netspeed-agent.ini     # url と token を記入
sudo chown $USER /etc/netspeed-agent.ini && sudo chmod 600 /etc/netspeed-agent.ini
sudo cp agent/netspeed-agent@.service /etc/systemd/system/
sudo systemctl enable --now netspeed-agent@$USER
journalctl -u netspeed-agent@$USER -f
```

## テスト

```bash
pip install -r linux/server/requirements.txt     # サーバーのテストに必要
python3 -m unittest discover -s linux/tests -v
```

aiohttp がない場合、サーバーのテストはスキップされ、エージェントのテストはそのまま実行されます（標準
ライブラリだけなので Raspberry Pi でも動きます）。カウンターのラップアラウンド、ローカルキュー、ルーターの
読み取り失敗前後の通信量、速度テスト結果の解析と再試行、送信とキューの切り詰め、再送データの重複排除、
切断の検出、夏時間の日付の境目、ログインとセッション、オリジンチェック、WebSocket の配信をテストして
います。

## 仕組み

| 部分 | 方法 |
|---|---|
| 通信量 | ルーターの `WANCommonInterfaceConfig` サービスから `GetTotalBytesReceived` / `GetTotalBytesSent` を毎秒ちょうどに読み取ります。UPnP ではこれらは 32 ビットと定められていて 4 GiB で 0 に戻るため、読み取り値が小さくなったときは、戻った分を含めた差が回線速度（`max_mbps`）の範囲内の場合だけラップアラウンドとみなし、それ以外はルーターの再起動とみなします。 |
| 速度テストのタイミング | 1 時間に 1 回、毎時 `minute` 分（既定は 2）に実行します。各テストの前に直近 10 秒の家全体の平均通信量を確認し、`busy_mbps` を超えていれば 5 分待ちます（最大 3 回）。その後はテストを実行し、「混雑中」として記録します。測った他の通信量も結果と一緒に保存します。 |
| 送信 | すべてのデータはまずローカルの SQLite キューに入り、最大 1000 行ずつまとめて送信されます。サーバーやインターネットが止まってもデータは失われず、復旧するとキューが送り切られます。サーバーはすでにあるデータを無視するので、再送されたデータは 1 回しか数えられません。 |
| 保存 | 毎秒のサンプルと ping の生データは 7 日間保存します。分ごとの合計・ピーク・遅延の集計と、速度テストの結果はすべて無期限に保存します。 |
| ログイン | サーバーごとにパスワードが 1 つで、PBKDF2-SHA256 のハッシュとして保存します。署名付き Cookie（HttpOnly、Secure、SameSite=Lax）で、各端末は 90 日間ログインしたままになります。同じ IP から 15 分間に 5 回（全体で 1 時間に 30 回）失敗するとログインがロックされます。すでにログインしている端末には影響しません。 |
| ブラウザー側の対策 | WebSocket とすべての POST は、ダッシュボード自身のオリジンからのものでなければなりません。SameSite は別のサイトは防げますが、同じサイトの別のサブドメインは防げず、WebSocket には CORS もありません。厳しい Content-Security-Policy でインラインスクリプトを禁止しています。ログアウトは POST だけで受け付けます。 |
| データの受信 | プライベートなアドレス（Tailscale）にだけ公開します。リクエストにはエージェントのトークン（Bearer）が必要で、定数時間で比較します。 |
