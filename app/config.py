"""環境変数(.env)からの設定読み込み。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(Exception):
    """設定が欠けている、または不正な場合に送出する。"""


def _require(key: str) -> str:
    value = os.environ.get(key, "").strip()
    if not value:
        raise ConfigError(f"環境変数 {key} が設定されていません")
    return value


def _require_int(key: str) -> int:
    raw = _require(key)
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"環境変数 {key} は整数である必要があります (現在値: {raw!r})") from None


def _optional_int(key: str, default: int) -> int:
    raw = os.environ.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"環境変数 {key} は整数である必要があります (現在値: {raw!r})") from None
    if value <= 0:
        raise ConfigError(f"環境変数 {key} は正の整数である必要があります (現在値: {value})")
    return value


@dataclass(frozen=True)
class Config:
    discord_token: str
    discord_channel_id: int

    panel_url: str
    api_key: str
    server_id: str

    mc_host: str
    mc_port: int
    mc_edition: str

    idle_timeout: int
    check_interval: int
    shutdown_timeout: int
    startup_timeout: int
    ping_timeout: int

    state_file: Path

    @classmethod
    def load(cls, env_file: str | os.PathLike[str] | None = ".env") -> "Config":
        if env_file is not None:
            load_dotenv(env_file)

        edition = os.environ.get("MC_EDITION", "java").strip().lower() or "java"
        if edition not in ("java", "bedrock"):
            raise ConfigError(f"MC_EDITION は java か bedrock を指定してください (現在値: {edition!r})")

        default_port = 25565 if edition == "java" else 19132

        return cls(
            discord_token=_require("DISCORD_TOKEN"),
            discord_channel_id=_require_int("DISCORD_CHANNEL_ID"),
            panel_url=_require("PTERODACTYL_URL").rstrip("/"),
            api_key=_require("PTERODACTYL_API_KEY"),
            server_id=_require("PTERODACTYL_SERVER_ID"),
            mc_host=_require("MC_HOST"),
            mc_port=_optional_int("MC_PORT", default_port),
            mc_edition=edition,
            idle_timeout=_optional_int("IDLE_TIMEOUT_SECONDS", 900),
            check_interval=_optional_int("CHECK_INTERVAL_SECONDS", 60),
            shutdown_timeout=_optional_int("SHUTDOWN_TIMEOUT_SECONDS", 180),
            startup_timeout=_optional_int("STARTUP_TIMEOUT_SECONDS", 300),
            ping_timeout=_optional_int("PING_TIMEOUT_SECONDS", 5),
            state_file=Path(os.environ.get("STATE_FILE", "state.json").strip() or "state.json"),
        )
