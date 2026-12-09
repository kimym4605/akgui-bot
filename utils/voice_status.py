"""🔊 음성채널 상태 글 — 채널 이름 아래 한 줄 (2026-12-09).

디스코드가 2026-04에 봇도 쓸 수 있게 열었어요(`PUT /channels/{id}/voice-status`,
SET_VOICE_CHANNEL_STATUS 권한 — 봇은 관리자라 있어요). discord.py 2.7.1엔 저수준 호출
`http.edit_voice_channel_status`만 있어서 여기서 감싸요.

쓰는 곳: 🎤 노래방(지금 곡) · 📣 파티 구인으로 연 방(게임 · 인원).

🚨 **상태 글은 덤이에요.** 실패해도(권한·한도·채널 삭제) 예외를 밖으로 안 내요 —
   노래 재생이나 방 열기가 이것 때문에 죽으면 안 되니까요. 로그만 남겨요.
"""
from __future__ import annotations

import logging

import discord

log = logging.getLogger(__name__)

MAX_LEN = 500   # 디스코드 상태 글 최대 길이


async def set_status(channel: discord.abc.GuildChannel | None, text: str | None) -> bool:
    """상태 글을 바꿔요. `text`가 None이나 빈 글이면 지워요. 바꿨으면 True."""
    if channel is None or not isinstance(channel, discord.VoiceChannel):
        return False
    status = (text or "").strip()[:MAX_LEN] or None
    try:
        await channel._state.http.edit_voice_channel_status(status, channel_id=channel.id)
        return True
    except (discord.HTTPException, discord.Forbidden) as e:
        log.info("🔊 상태 글 실패 (%s): %s", channel.name, e)
        return False
    except Exception as e:  # noqa: BLE001
        log.warning("🔊 상태 글 실패 (%s): %s: %s", channel.name, type(e).__name__, e)
        return False
