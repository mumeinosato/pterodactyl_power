"""Pterodactyl Client API の薄いラッパー。"""

from __future__ import annotations

import asyncio
import logging
from typing import Literal

import aiohttp

log = logging.getLogger(__name__)

PowerSignal = Literal["start", "stop", "restart", "kill"]

# Pterodactyl が返す current_state
STATE_RUNNING = "running"
STATE_STARTING = "starting"
STATE_STOPPING = "stopping"
STATE_OFFLINE = "offline"


class PterodactylError(Exception):
    """API 呼び出しが失敗した場合に送出する。"""


class PterodactylClient:
    def __init__(self, panel_url: str, api_key: str, server_id: str, *, request_timeout: int = 15) -> None:
        self._base = f"{panel_url.rstrip('/')}/api/client/servers/{server_id}"
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        self._timeout = aiohttp.ClientTimeout(total=request_timeout)
        self._session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "PterodactylClient":
        self._session = aiohttp.ClientSession(headers=self._headers, timeout=self._timeout)
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _require_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            raise PterodactylError("PterodactylClient が開始されていません (async with で使用してください)")
        return self._session

    async def get_state(self) -> str:
        """サーバーの現在の電源状態を返す。"""
        session = self._require_session()
        try:
            async with session.get(f"{self._base}/resources") as resp:
                if resp.status != 200:
                    body = await resp.text()
                    raise PterodactylError(f"resources の取得に失敗しました (HTTP {resp.status}): {body[:200]}")
                payload = await resp.json()
        except aiohttp.ClientError as exc:
            raise PterodactylError(f"パネルへの接続に失敗しました: {exc}") from exc
        except asyncio.TimeoutError as exc:
            raise PterodactylError("パネルへの接続がタイムアウトしました") from exc

        try:
            return payload["attributes"]["current_state"]
        except (KeyError, TypeError) as exc:
            raise PterodactylError(f"予期しないレスポンス形式です: {payload!r}") from exc

    async def send_power(self, signal: PowerSignal) -> None:
        """電源シグナルを送る。パネルは受理すると 204 を返す。"""
        session = self._require_session()
        try:
            async with session.post(f"{self._base}/power", json={"signal": signal}) as resp:
                if resp.status not in (202, 204):
                    body = await resp.text()
                    raise PterodactylError(
                        f"電源シグナル {signal!r} の送信に失敗しました (HTTP {resp.status}): {body[:200]}"
                    )
        except aiohttp.ClientError as exc:
            raise PterodactylError(f"パネルへの接続に失敗しました: {exc}") from exc
        except asyncio.TimeoutError as exc:
            raise PterodactylError("パネルへの接続がタイムアウトしました") from exc

    async def wait_for_state(self, target: str, *, timeout: int, interval: int = 5) -> bool:
        """target の状態になるまでポーリングする。到達したら True、タイムアウトで False。"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            try:
                state = await self.get_state()
            except PterodactylError as exc:
                # 一時的な通信断で待機を打ち切らない
                log.warning("状態確認に失敗しました (再試行します): %s", exc)
                state = None

            if state == target:
                return True

            if loop.time() + interval >= deadline:
                log.warning("状態が %r になるのを待てませんでした (最後の状態: %r)", target, state)
                return False

            await asyncio.sleep(interval)
