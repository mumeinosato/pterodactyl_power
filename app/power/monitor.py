"""プレイヤー不在を監視して自動停止を判断するループ。"""

from __future__ import annotations

import asyncio
import logging

from app.api.minecraft import PlayerCounter
from app.api.pterodactyl import STATE_RUNNING, PterodactylClient, PterodactylError
from app.config import Config
from app.power.controller import ServerController
from app.utils import format_duration

log = logging.getLogger(__name__)


class IdleMonitor:
    def __init__(
        self,
        config: Config,
        client: PterodactylClient,
        counter: PlayerCounter,
        controller: ServerController,
    ) -> None:
        self._config = config
        self._client = client
        self._counter = counter
        self._controller = controller
        self._idle_since: float | None = None
        self._last_state: str | None = None

    async def run(self) -> None:
        log.info(
            "監視を開始します (間隔 %s秒 / 無人 %s で停止 / 対象 %s)",
            self._config.check_interval,
            format_duration(self._config.idle_timeout),
            self._counter.address,
        )
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("監視中に予期しないエラーが発生しました")
            await asyncio.sleep(self._config.check_interval)

    async def _tick(self) -> None:
        try:
            state = await self._client.get_state()
        except PterodactylError as exc:
            log.warning("状態を取得できませんでした: %s", exc)
            return

        if state != STATE_RUNNING:
            if self._last_state == STATE_RUNNING:
                log.info("サーバーが稼働状態でなくなりました (state=%s)", state)
            self._idle_since = None
            self._last_state = state
            return

        if self._last_state != STATE_RUNNING:
            log.info("サーバーの稼働を検知しました。無人タイマーをリセットします")
            self._idle_since = None
            self._last_state = state
            # 起動済みなので、残っている起動ボタンは無効化する
            await self._controller.clear_notice("サーバーが起動されたため、このボタンは無効になりました。")

        count = await self._counter.get_online_count()
        if count is None:
            # 不明は無人として扱わない (起動途中や一時的な通信断で誤停止しないため)
            log.debug("プレイヤー数が不明のため、無人タイマーを据え置きます")
            return

        if count > 0:
            if self._idle_since is not None:
                log.info("プレイヤーが戻りました (%s人)。無人タイマーをリセットします", count)
            self._idle_since = None
            return

        now = asyncio.get_running_loop().time()
        if self._idle_since is None:
            self._idle_since = now
            log.info("プレイヤーが0人になりました。%s後に停止します", format_duration(self._config.idle_timeout))
            return

        idle_seconds = int(now - self._idle_since)
        if idle_seconds < self._config.idle_timeout:
            log.debug("無人 %s / %s", format_duration(idle_seconds), format_duration(self._config.idle_timeout))
            return

        log.info("無人が %s 続いたため停止します", format_duration(idle_seconds))
        if await self._controller.stop_for_idle(idle_seconds):
            self._idle_since = None
            self._last_state = None
