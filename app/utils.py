"""共通のちょっとした処理。"""

from __future__ import annotations


def format_duration(seconds: int) -> str:
    """秒数を「1時間30分」「15分」「45秒」のような表記にする。"""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}時間{minutes}分"
    if minutes:
        return f"{minutes}分"
    return f"{secs}秒"
