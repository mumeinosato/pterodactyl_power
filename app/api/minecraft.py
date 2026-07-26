"""Minecraft の Server List Ping でオンラインプレイヤー数を取得する。"""

from __future__ import annotations

import asyncio
import logging

from mcstatus import BedrockServer, JavaServer

log = logging.getLogger(__name__)


class PlayerCounter:
    """ping に成功すればプレイヤー数、失敗すれば None を返す。

    None は「無人」ではなく「不明」を意味する。呼び出し側は不明を無人として
    扱ってはならない (起動途中や一時的なネットワーク断で誤停止するため)。
    """

    def __init__(self, host: str, port: int, edition: str = "java", timeout: int = 5) -> None:
        self._host = host
        self._port = port
        self._edition = edition
        self._timeout = timeout
        self._server: JavaServer | BedrockServer | None = None

    @property
    def address(self) -> str:
        return f"{self._host}:{self._port}"

    async def _resolve(self) -> JavaServer | BedrockServer:
        """SRV レコードを含めてアドレスを解決する。結果はキャッシュする。"""
        if self._server is not None:
            return self._server

        if self._edition == "bedrock":
            self._server = BedrockServer(self._host, self._port, timeout=self._timeout)
        else:
            self._server = await JavaServer.async_lookup(self.address, timeout=self._timeout)
        return self._server

    async def get_online_count(self) -> int | None:
        try:
            server = await self._resolve()
            status = await asyncio.wait_for(
                server.async_status(tries=1), timeout=self._timeout + 2
            )
        except asyncio.TimeoutError:
            log.debug("%s への ping がタイムアウトしました", self.address)
            return None
        except Exception as exc:  # mcstatus は多様な例外を送出する
            log.debug("%s への ping に失敗しました: %s", self.address, exc)
            return None

        try:
            return int(status.players.online)
        except (AttributeError, TypeError, ValueError):
            log.warning("%s の ping 結果からプレイヤー数を読めませんでした", self.address)
            return None
