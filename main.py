"""エントリポイント。"""

from __future__ import annotations

import logging
import sys

import discord

from app.bot.client import PowerBot
from app.config import Config, ConfigError


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logging.getLogger("discord").setLevel(logging.WARNING)


def main() -> int:
    setup_logging()
    log = logging.getLogger("main")

    try:
        config = Config.load()
    except ConfigError as exc:
        log.error("設定エラー: %s", exc)
        log.error(".env.example を .env にコピーして値を設定してください")
        return 1

    bot = PowerBot(config)
    try:
        bot.run(config.discord_token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord へのログインに失敗しました。DISCORD_TOKEN を確認してください")
        return 1
    except KeyboardInterrupt:
        log.info("終了します")
    return 0


if __name__ == "__main__":
    sys.exit(main())
