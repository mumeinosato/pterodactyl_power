"""停止通知メッセージと起動ボタン。

Discord に依存する表示まわりはすべてここに閉じ込め、電源制御ロジック
(app.power.controller) からは Notifier のメソッド越しにだけ触る。
"""

from __future__ import annotations

import json
import logging
from typing import Awaitable, Callable

import discord

from app.config import Config
from app.utils import format_duration

log = logging.getLogger(__name__)

START_BUTTON_ID = "pterodactyl_power:start"

# 起動処理を行い (成功したか, 表示用メッセージ) を返す関数
StartHandler = Callable[[], Awaitable[tuple[bool, str]]]


class Notifier:
    """停止通知の送信と、その後始末を担当する。"""

    def __init__(self, config: Config, bot: discord.Client) -> None:
        self._config = config
        self._bot = bot
        self._start_handler: StartHandler | None = None
        self._notice_message_id: int | None = self._load_notice_id()

    def bind_start_handler(self, handler: StartHandler) -> None:
        """ボタンが押されたときに呼ぶ処理を登録する。"""
        self._start_handler = handler

    @property
    def start_handler(self) -> StartHandler | None:
        return self._start_handler

    def build_view(self, *, disabled: bool = False, label: str = "サーバーを起動") -> "StartButtonView":
        return StartButtonView(self, disabled=disabled, label=label)

    # ---- 通知メッセージIDの永続化 (bot 再起動をまたいでボタンを片付けるため) ----

    def _load_notice_id(self) -> int | None:
        path = self._config.state_file
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            value = data.get("notice_message_id")
            return int(value) if value is not None else None
        except (OSError, ValueError, TypeError) as exc:
            log.warning("状態ファイル %s を読めませんでした: %s", path, exc)
            return None

    def _save_notice_id(self, message_id: int | None) -> None:
        self._notice_message_id = message_id
        try:
            self._config.state_file.write_text(
                json.dumps({"notice_message_id": message_id}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            log.warning("状態ファイル %s を書けませんでした: %s", self._config.state_file, exc)

    def forget_notice(self) -> None:
        """通知メッセージを処理済みとして記録から外す。"""
        self._save_notice_id(None)

    # ---- Discord ヘルパー ----

    async def _get_channel(self) -> discord.abc.Messageable | None:
        channel_id = self._config.discord_channel_id
        channel = self._bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self._bot.fetch_channel(channel_id)
            except discord.HTTPException as exc:
                log.error("チャンネル %s を取得できませんでした: %s", channel_id, exc)
                return None
        if not isinstance(channel, discord.abc.Messageable):
            log.error("チャンネル %s はメッセージを送信できる種類ではありません", channel_id)
            return None
        return channel

    async def _fetch_notice(self) -> discord.Message | None:
        if self._notice_message_id is None:
            return None
        channel = await self._get_channel()
        if channel is None:
            return None
        try:
            return await channel.fetch_message(self._notice_message_id)
        except discord.NotFound:
            self._save_notice_id(None)
            return None
        except discord.HTTPException as exc:
            log.warning("通知メッセージを取得できませんでした: %s", exc)
            return None

    # ---- 通知 ----

    async def send_stopped_notice(self, idle_seconds: int) -> None:
        """停止したことを起動ボタン付きで知らせる。"""
        channel = await self._get_channel()
        if channel is None:
            return

        embed = discord.Embed(
            title="🛑 サーバーを停止しました",
            description=(
                f"プレイヤーが{format_duration(idle_seconds)}いなかったため自動停止しました。\n"
                "下のボタンから起動できます。"
            ),
            colour=discord.Colour.dark_grey(),
            timestamp=discord.utils.utcnow(),
        )
        port = '' if self._config.mc_port == 25565 else f":{self._config.mc_port}"
        embed.add_field(name="アドレス", value=f"`{self._config.mc_host}{port}`")

        try:
            message = await channel.send(embed=embed, view=self.build_view())
        except discord.HTTPException as exc:
            log.error("停止通知の送信に失敗しました: %s", exc)
            return

        self._save_notice_id(message.id)

    async def clear_notice(self, reason: str) -> None:
        """未処理の起動ボタンを無効化する (外部からサーバーが起動された場合など)。"""
        message = await self._fetch_notice()
        self._save_notice_id(None)
        if message is None:
            return

        embed = message.embeds[0] if message.embeds else discord.Embed()
        embed.title = "✅ サーバーは起動しています"
        embed.description = reason
        embed.colour = discord.Colour.green()
        try:
            await message.edit(embed=embed, view=None)
        except discord.HTTPException as exc:
            log.warning("通知メッセージを更新できませんでした: %s", exc)


class StartButtonView(discord.ui.View):
    """起動ボタン。timeout=None かつ固定 custom_id なので bot 再起動後も動作する。

    add_view() で登録したインスタンスは全メッセージで共有されるため、
    ボタンの見た目を変えるときは self を書き換えず新しい View を作ること。
    """

    def __init__(
        self,
        notifier: Notifier,
        *,
        disabled: bool = False,
        label: str = "サーバーを起動",
    ) -> None:
        super().__init__(timeout=None)
        self._notifier = notifier
        button: discord.ui.Button = self.children[0]  # type: ignore[assignment]
        button.disabled = disabled
        button.label = label

    @discord.ui.button(
        label="サーバーを起動",
        emoji="▶️",
        style=discord.ButtonStyle.success,
        custom_id=START_BUTTON_ID,
    )
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        message = interaction.message
        handler = self._notifier.start_handler
        if message is None or handler is None:
            await interaction.response.send_message(
                "⚠️ 起動処理を実行できませんでした。", ephemeral=True
            )
            return

        # 連打防止のため、まずボタンを無効化して応答する
        await interaction.response.edit_message(
            view=self._notifier.build_view(disabled=True, label="起動中...")
        )

        success, text = await handler()
        embed = message.embeds[0] if message.embeds else discord.Embed()

        try:
            if success:
                embed.title = "✅ サーバーを起動しました"
                embed.description = text
                embed.colour = discord.Colour.green()
                embed.set_footer(text=f"操作: {interaction.user.display_name}")
                self._notifier.forget_notice()
                await message.edit(embed=embed, view=None)
            else:
                # 失敗時はもう一度押せるようにボタンを戻す
                await message.edit(view=self._notifier.build_view())
        except discord.HTTPException as exc:
            log.warning("通知メッセージを更新できませんでした: %s", exc)

        if not success:
            try:
                await interaction.followup.send(f"⚠️ {text}", ephemeral=True)
            except discord.HTTPException as exc:
                # 起動待ちが長引くと interaction token (15分) が切れることがある
                log.warning("エラー通知を送信できませんでした: %s", exc)
