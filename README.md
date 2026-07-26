# pterodactyl_power

Pterodactyl 上の Minecraft サーバーを自動で停止し、Discord の起動ボタンから復帰させる bot。

## 動作

1. `CHECK_INTERVAL_SECONDS` ごとに Pterodactyl の `resources` API で電源状態を確認する
2. 稼働中なら Minecraft の Server List Ping でオンラインプレイヤー数を取得する
3. 0人の状態が `IDLE_TIMEOUT_SECONDS` 続いたら `stop` シグナルを送る
4. `current_state` が `offline` になるまでポーリングし、**完全停止を確認してから**指定チャンネルに起動ボタン付きメッセージを送る
5. ボタンが押されたら `start` シグナルを送り、`running` を確認してメッセージを更新する

### 誤停止を避けるための設計

- **ping 失敗は「無人」ではなく「不明」として扱う。** 起動途中や一時的なネットワーク断で 0人と誤認して停止しないよう、ping に失敗した回は無人タイマーを進めない。
- **停止したと決めつけない。** `stop` 後に `offline` を確認できるまで通知を送らない。`SHUTDOWN_TIMEOUT_SECONDS` を超えたら `kill` にフォールバックし、それでも確認できなければ通知を送らずログに残す。
- **起動直後は必ず猶予がある。** サーバーが `running` に変わった時点で無人タイマーをリセットするため、起動してから最短でも `IDLE_TIMEOUT_SECONDS` は停止しない。
- **ボタンは bot 再起動後も動く。** `custom_id` 固定の永続 View を使い、通知メッセージの ID を `state.json` に保存している。

## 構成

```
main.py              エントリポイント、ログ設定
app/
  config.py          .env の読み込みと検証
  utils.py           時間表記などの共通処理
  api/               外部サービスへのアクセス
    pterodactyl.py   Client API (状態取得・電源シグナル・状態待機)
    minecraft.py     mcstatus によるプレイヤー数取得
  power/             電源制御のロジック
    controller.py    停止/起動と完全停止の確認
    monitor.py       定期チェックと無人判定
  bot/               Discord 層
    client.py        Discord クライアント、各層の組み立て
    notifier.py      停止通知メッセージと起動ボタン
```

Discord に依存する表示まわりは `app/bot/notifier.py` に閉じ込めてあり、`power` 層は
Notifier のメソッド越しにしか Discord に触れない。ボタンからの起動は
`notifier.bind_start_handler()` でコールバックを渡しているため、両者は循環参照しない。

## セットアップ

```powershell
# 依存関係
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 設定
copy .env.example .env
# .env を編集する
```

### 必要な値

| 項目 | 取得場所 |
| --- | --- |
| `DISCORD_TOKEN` | Discord Developer Portal > Applications > Bot > Token |
| `DISCORD_CHANNEL_ID` | Discord で開発者モードを有効にし、チャンネルを右クリック > ID をコピー |
| `PTERODACTYL_URL` | パネルの URL（例 `https://panel.example.com`） |
| `PTERODACTYL_API_KEY` | パネル > アカウント設定 > API Credentials（**Client API キー**。Application API キーではない） |
| `PTERODACTYL_SERVER_ID` | パネルのサーバー URL `.../server/abcd1234` の `abcd1234` の部分 |

### Discord bot の権限

Bot 招待時に必要なスコープは `bot` と `applications.commands`、権限は対象チャンネルでの
**メッセージを送信** と **メッセージ履歴を読む** のみ。Privileged Intents は不要。

## 起動

```powershell
.venv\Scripts\python.exe main.py
```

## Docker

### compose で動かす（推奨）

`.env` と [docker-compose.yml](docker-compose.yml) を置いたディレクトリで:

```bash
docker compose pull
docker compose up -d
docker compose logs -f
```

停止は `docker compose down`（ボリュームは残る）。設定を変えたら `.env` を編集して
`docker compose up -d` で再作成する。

ローカルのソースからビルドする場合は、compose の `image:` を `build: .` に置き換えて
`docker compose up -d --build`。

### docker run で動かす

```bash
docker run -d --name pterodactyl-power \
  --restart unless-stopped \
  --env-file .env \
  -v pterodactyl-power-data:/data \
  ghcr.io/mumeinosato/pterodactyl-power:latest
```

### 注意点

- 設定は `.env` を `--env-file` / `env_file` で渡す。イメージには `.env` を含めていない（`.dockerignore` で除外）。
- `STATE_FILE` はイメージ内で `/data/state.json` に固定してある。通知メッセージIDを保持して
  起動ボタンを片付けるため、`/data` にボリュームを割り当てること。割り当てないと、
  コンテナを作り直したときに古い起動ボタンが押しっぱなしで残る。
- compose 側でログを 10MB × 3 世代にローテートしている。`docker run` の場合は
  `--log-opt max-size=10m --log-opt max-file=3` を足す。

### 自動ビルド

`prod` ブランチに push すると [.github/workflows/docker-publish.yml](.github/workflows/docker-publish.yml)
が動き、`ghcr.io/<owner>/pterodactyl-power` に push される。手動実行（workflow_dispatch）も可能。

| タグ | 内容 |
| --- | --- |
| `latest` | `prod` の最新 |
| `sha-<短縮ハッシュ>` | コミット単位で固定したい場合 |

認証は `GITHUB_TOKEN` を使うため、シークレットの追加設定は不要。ジョブに
`packages: write` 権限を付けてある。

初回 push で作られる GHCR パッケージは **private** になる。公開する場合は
GitHub のリポジトリ > Packages > 該当パッケージ > Package settings から
visibility を public に変更する。

ビルド対象は `linux/amd64` のみ。ARM 機（Raspberry Pi など）で動かす場合は
ワークフローの `platforms` に `linux/arm64` を足す。

## 補足

- Bedrock 版を使う場合は `MC_EDITION=bedrock`、`MC_PORT=19132` に設定する。
- Java 版は SRV レコードを解決するため、`MC_HOST` にはプレイヤーが接続するドメインをそのまま指定できる。
- 監視対象は 1 サーバー。複数台を管理する場合はプロセスを複数起動し、`.env` と `STATE_FILE` を分ける。
