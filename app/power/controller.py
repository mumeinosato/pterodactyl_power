"""電源操作。停止は完全停止を確認してから通知する。"""

from __future__ import annotations

import asyncio
import logging

from app.api.pterodactyl import (
    STATE_OFFLINE,
    STATE_RUNNING,
    STATE_STARTING,
    PterodactylClient,
    PterodactylError,
)
from app.bot.notifier import Notifier
from app.config import Config
from app.utils import format_duration

log = logging.getLogger(__name__)

# kill 送信後に offline を確認する猶予 (秒)
KILL_CONFIRM_TIMEOUT = 60


class ServerController:
    """Pterodactyl サーバーの停止・起動を行う。通知は Notifier に任せる。"""

    def __init__(self, config: Config, client: PterodactylClient, notifier: Notifier) -> None:
        self._config = config
        self._client = client
        self._notifier = notifier
        self._lock = asyncio.Lock()

    # ---- 停止 ----

    async def stop_for_idle(self, idle_seconds: int) -> bool:
        """サーバーを停止し、完全停止を確認してから起動ボタン付きメッセージを送る。"""
        async with self._lock:
            try:
                await self._client.send_power("stop")
            except PterodactylError as exc:
                log.error("停止シグナルの送信に失敗しました: %s", exc)
                return False

            log.info("停止シグナルを送信しました。完全停止を待機します...")
            stopped = await self._client.wait_for_state(
                STATE_OFFLINE, timeout=self._config.shutdown_timeout
            )

            if not stopped:
                log.warning(
                    "%s 秒待っても停止しなかったため kill を送信します",
                    self._config.shutdown_timeout,
                )
                try:
                    await self._client.send_power("kill")
                except PterodactylError as exc:
                    log.error("kill シグナルの送信に失敗しました: %s", exc)
                    return False
                stopped = await self._client.wait_for_state(
                    STATE_OFFLINE, timeout=KILL_CONFIRM_TIMEOUT
                )

            if not stopped:
                # 止まっていないのに起動ボタンを出すと二重起動になるため通知しない
                log.error("サーバーの停止を確認できませんでした。通知は送信しません")
                return False

            log.info("サーバーの完全停止を確認しました")
            await self._notifier.send_stopped_notice(idle_seconds)
            return True

    # ---- 起動 ----

    async def start_server(self) -> tuple[bool, str]:
        """起動シグナルを送り、running になるまで待つ。(成功, 表示用メッセージ) を返す。"""
        if self._lock.locked():
            return False, "別の電源操作を実行中です。しばらく待ってからお試しください。"

        async with self._lock:
            try:
                state = await self._client.get_state()
            except PterodactylError as exc:
                log.error("状態の取得に失敗しました: %s", exc)
                return False, f"パネルに接続できませんでした: {exc}"

            if state in (STATE_RUNNING, STATE_STARTING):
                return True, "サーバーは既に起動しています。"

            try:
                await self._client.send_power("start")
            except PterodactylError as exc:
                log.error("起動シグナルの送信に失敗しました: %s", exc)
                return False, f"起動シグナルを送信できませんでした: {exc}"

            log.info("起動シグナルを送信しました。起動完了を待機します...")
            running = await self._client.wait_for_state(
                STATE_RUNNING, timeout=self._config.startup_timeout
            )
            if not running:
                return False, (
                    f"{format_duration(self._config.startup_timeout)}待っても起動を確認できませんでした。"
                    "パネルで状態を確認してください。"
                )
            return True, "サーバーを起動しました。"

    # ---- 後片付け ----

    async def clear_notice(self, reason: str) -> None:
        """残っている起動ボタンを無効化する。"""
        await self._notifier.clear_notice(reason)
