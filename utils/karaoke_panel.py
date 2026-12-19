"""🎤 노래방 리모컨 패널의 화면 (2026-12-19, 사용자 요청).

노래방 채팅에 메시지 하나를 두고 버튼으로 예약·조작해요. 이 파일은 **그리기만** 해요
(디스코드 연결 없이 테스트할 수 있게). 버튼·갱신은 `cogs/music.py`.

정한 것(사용자):
- 곡이 넘어가면 패널을 맨 아래로 다시 올리고, 예약이 늘거나 줄 때는 그 자리에서 고쳐요.
- ➕ 예약은 **노래방 통화방에 있는 사람만**.
- 노래방 통화방에선 곡마다 오던 "지금 재생 중"·"대기열에 추가" 메시지 대신 패널만 바꿔요.
"""
from __future__ import annotations

import discord

from utils import settings_store

PANEL_KEY = "karaoke_panel"        # data/settings.json → {"channel": id, "message": id}
EMBED_COLOR = 0xE91E63
MAX_LINES = 15                     # 예약 목록에 한 번에 보여줄 곡 수
TITLE_CHARS = 42


def load_location() -> dict | None:
    loc = settings_store.get_setting(PANEL_KEY)
    if isinstance(loc, dict) and loc.get("channel") and loc.get("message"):
        return loc
    return None


def save_location(channel_id: int, message_id: int) -> None:
    settings_store.set_setting(PANEL_KEY, {"channel": int(channel_id), "message": int(message_id)})


def fmt_duration(seconds) -> str:
    if not seconds:
        return "?:??"
    m, s = divmod(int(seconds), 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def fmt_total(seconds: int) -> str:
    minutes = (int(seconds) + 59) // 60
    if minutes >= 60:
        return f"약 {minutes // 60}시간 {minutes % 60}분"
    return f"약 {minutes}분"


def clean_title(title: str | None, limit: int = TITLE_CHARS) -> str:
    """링크 글자 안에서 깨지는 [ ] 와 마크다운 기호를 막고 길이를 줄여요."""
    t = (title or "제목 없음").replace("[", "(").replace("]", ")").replace("\n", " ").strip()
    if len(t) > limit:
        t = t[: limit - 1].rstrip() + "…"
    return discord.utils.escape_markdown(t)


def build_embed(*, current, queue, paused: bool = False, repeat_label: str | None = None,
                volume_pct: int = 100, blocked: bool = False, elsewhere_id: int | None = None,
                karaoke_id: int | None = None, last_action: str | None = None) -> discord.Embed:
    """`current`·`queue`의 곡은 title·webpage_url·duration·requester_name·thumbnail을 가진 것."""
    embed = discord.Embed(title="🎤 노래방 리모컨", color=EMBED_COLOR)
    room = f"<#{karaoke_id}>" if karaoke_id else "노래방 통화방"

    if elsewhere_id is not None:
        embed.description = (
            f"🎧 지금은 봇이 <#{elsewhere_id}>에서 노래를 틀고 있어요.\n"
            "봇은 한 번에 한 방에만 들어갈 수 있어서, 그쪽이 끝나면 여기서 예약할 수 있어요."
        )
        embed.set_footer(text="➕ 곡 예약은 노래방 통화방에 들어가서 눌러 주세요")
        return embed

    parts: list[str] = []
    if blocked:
        parts.append("⏸️ **유튜브가 잠깐 막아서 쉬는 중이에요.** 예약은 그대로 두고 곧 다시 틀어요.\n")

    if current is not None:
        state = " · ⏸️ 일시정지 중" if paused else ""
        parts.append(
            "**🎶 지금 부르는 곡**\n"
            f"[{clean_title(current.title, 60)}]({current.webpage_url})\n"
            f"`{fmt_duration(current.duration)}` · 🙋 {discord.utils.escape_markdown(current.requester_name)}{state}"
        )
        if getattr(current, "thumbnail", None):
            embed.set_thumbnail(url=current.thumbnail)
    elif not queue:
        parts.append(f"지금은 조용해요. {room}에 들어가서 **➕ 곡 예약**으로 첫 곡을 넣어 보세요!")

    items = list(queue)
    if items:
        total = sum(int(t.duration or 0) for t in items)
        lines = [f"**📋 예약 {len(items)}곡** · 합계 {fmt_total(total)}"]
        for i, t in enumerate(items[:MAX_LINES], start=1):
            lines.append(f"`{i:>2}` {clean_title(t.title)} · {fmt_duration(t.duration)} · "
                         f"{discord.utils.escape_markdown(t.requester_name)}")
        if len(items) > MAX_LINES:
            lines.append(f"… 그리고 {len(items) - MAX_LINES}곡 더")
        parts.append("\n".join(lines))
    elif current is not None:
        parts.append("**📋 예약** 없음 — 이 곡이 끝나면 조용해져요.")

    embed.description = "\n\n".join(parts)[:4000]

    foot = []
    if repeat_label:
        foot.append(repeat_label)
    if volume_pct != 100:
        foot.append(f"🔊 {volume_pct}%")
    if last_action:
        foot.append(f"마지막 조작: {last_action}")
    foot.append("예약은 노래방 통화방에 들어가서 ➕")
    embed.set_footer(text=" · ".join(foot))
    return embed
