"""Discord クライアント本体。各層の組み立てと監視タスクの起動を行う。"""

from __future__ import annotations

import asyncio
import logging

import discord

from app.api.minecraft import PlayerCounter
from app.api.pterodactyl import PterodactylClient
from app.bot.notifier import Notifier
from app.config import Config
from app.power.controller import ServerController
from app.power.monitor import IdleMonitor

log = logging.getLogger(__name__)


class PowerBot(discord.Client):
    def __init__(self, config: Config) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents)

        self._config = config
        self._api = PterodactylClient(config.panel_url, config.api_key, config.server_id)
        self._monitor_task: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        await self._api.__aenter__()

        notifier = Notifier(self._config, self)
        controller = ServerController(self._config, self._api, notifier)
        notifier.bind_start_handler(controller.start_server)

        # bot 再起動後も過去のメッセージのボタンが動くように登録する
        self.add_view(notifier.build_view())

        counter = PlayerCounter(
            self._config.mc_host,
            self._config.mc_port,
            self._config.mc_edition,
            self._config.ping_timeout,
        )
        monitor = IdleMonitor(self._config, self._api, counter, controller)
        self._monitor_task = self.loop.create_task(monitor.run(), name="idle-monitor")

    async def on_ready(self) -> None:
        log.info("%s としてログインしました", self.user)

    async def close(self) -> None:
        if self._monitor_task is not None:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None
        await self._api.close()
        await super().close()
