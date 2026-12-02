"""📆 출석 배지 — 누적 출석일이 쌓이면 역할 아이콘(메달)이 한 단계씩 올라가요.

## 왜 (2026-12-03, 방장 요청)

출석은 서버에서 가장 꾸준한 활동인데 보이는 보상이 코인뿐이었어요. 누적 일수에 맞춰
닉네임 옆 메달이 바뀌면 "오래 다닌 사람"이 채팅에서 바로 보여요.

## 정한 것 (방장 결정)

- **누적** 출석 기준이에요. 한 번 오른 단계는 내려가지 않아요(연속이 끊겨도 그대로).
- 역할은 **포지션 역할(타격대·척후대·전략가·감시자) 바로 위**에 둬요. 디스코드는 아이콘이
  있는 가장 높은 역할 하나만 이름 옆에 보여줘서, 아래에 두면 포지션 아이콘에 가려요.
  그래서 출석 배지가 있는 사람은 포지션 아이콘 대신 메달이 보여요(포지션 역할은 그대로 있어요).
- 단계 기준은 2026-12-03 실측 분포로 잡았어요(누적 7일+ 22명 · 30일+ 12명 · 60일+ 8명 ·
  100일+ 1명 · 최고 100일). 위 두 단계는 아직 아무도 없어요 — 목표로 남겨둔 거예요.

## 🚨 역할 이름은 코드가 만들어요

디스코드에서 손으로 이름을 바꾸면 새로 하나 더 만들어져요(이 저장소에서 반복된 사고).
이름은 **정확히 일치**로 찾아요. 그림은 `config/attend_tier/<키>.png`(볼륨 밖).
"""
from __future__ import annotations

import logging
import os

import discord

from utils.position_roles import POSITION_OPTION_SET

log = logging.getLogger(__name__)

# (누적 일수, 역할 이름, 그림 키) — 낮은 단계부터
TIERS: list[tuple[int, str, str]] = [
    (7, "📆 출석 7일", "bronze"),
    (30, "📆 출석 30일", "silver"),
    (60, "📆 출석 60일", "gold"),
    (100, "📆 출석 100일", "neon"),
    (200, "📆 출석 200일", "diamond"),
    (365, "📆 출석 365일", "legend"),
]
ROLE_NAMES = {name for _, name, _ in TIERS}

_ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "config", "attend_tier")


def tier_for(total: int) -> tuple[int, str, str] | None:
    """누적 일수에 맞는 가장 높은 단계. 7일 미만이면 None."""
    got = None
    for tier in TIERS:
        if total >= tier[0]:
            got = tier
    return got


def next_tier(total: int) -> tuple[int, str, str] | None:
    """다음 단계(아직 못 받은 것 중 가장 낮은 것). 다 받았으면 None."""
    return next((t for t in TIERS if total < t[0]), None)


# 그림 이모지(`akg_medal_<키>`)가 없을 때만 쓰는 예비 이모지
_FALLBACK = {"bronze": "🥉", "silver": "🥈", "gold": "🥇", "neon": "💠", "diamond": "💎", "legend": "👑"}


def medal(tier: tuple[int, str, str]) -> str:
    """글 안에 넣는 메달 **그림** 이모지(2026-12-03 방장: 이모지 말고 메달 그림으로).
    🚨 임베드 **제목**에는 쓰지 마세요 — 커스텀 이모지가 글자로 보여요."""
    from utils.custom_emoji import akg_text
    return akg_text(f"medal_{tier[2]}", _FALLBACK.get(tier[2], "🏅"))


def medal_path(tier: tuple[int, str, str]) -> str | None:
    """메달 그림 파일(임베드 썸네일·큰 그림용). 없으면 None."""
    path = os.path.join(_ICON_DIR, f"{tier[2]}.png")
    return path if os.path.isfile(path) else None


def _icon_bytes(key: str) -> bytes | None:
    path = os.path.join(_ICON_DIR, f"{key}.png")
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        log.warning("📆 출석 배지 그림이 없어요: %s", path)
        return None


async def _get_or_create(guild: discord.Guild, name: str, key: str) -> discord.Role | None:
    role = discord.utils.find(lambda r: r.name == name, guild.roles)
    if role is not None:
        return role
    kwargs = dict(name=name, colour=discord.Colour.default(), hoist=False, mentionable=False,
                  permissions=discord.Permissions.none(), reason="출석 배지 역할 자동 생성")
    icon = _icon_bytes(key)
    # 역할 아이콘은 부스트 레벨 2부터예요. 떨어지면 아이콘 없이라도 만들어요.
    if icon and "ROLE_ICONS" in guild.features:
        kwargs["display_icon"] = icon
    try:
        role = await guild.create_role(**kwargs)
    except discord.HTTPException:
        kwargs.pop("display_icon", None)
        role = await guild.create_role(**kwargs)

    try:
        await _place_above_positions(guild, role)
    except discord.HTTPException:
        log.warning("📆 출석 배지 역할 위치 조정 실패 (%s)", name, exc_info=True)
    log.info("📆 출석 배지 역할을 만들었어요: %s", name)
    return role


async def _place_above_positions(guild: discord.Guild, role: discord.Role) -> None:
    """`role`을 포지션 역할(가장 위의 것) 바로 위로 옮겨요.

    🚨 **`role.edit(position=…)`을 쓰지 마세요.** 2026-12-03 첫 배포 때 그렇게 했다가
    메달은 맨 아래에 남고 **랭크 역할(레디언트·불멸·초월자)이 포지션 역할 사이로 섞였어요**
    (같은 위치 값을 가진 역할이 여럿이라 discord.py가 계산한 순서가 틀어짐). 그래서 봇이 옮길 수
    있는 역할 **전부의 순서를 빠짐없이** 정해서 한 번에 보내요(CLAUDE.md의 벌크 PATCH 규칙).
    """
    me_top = guild.me.top_role.position
    order = [r for r in sorted(guild.roles, key=lambda r: (-r.position, r.id))
             if not r.is_default() and r.position < me_top and r.id != role.id]
    anchor = next((i for i, r in enumerate(order) if r.name in POSITION_OPTION_SET), None)
    if anchor is None:
        return
    order.insert(anchor, role)            # 위에서 아래 순서라 '앞'이 '위'예요
    n = len(order)
    if n >= me_top:
        return                            # 봇 역할보다 위로 밀어 올리게 되면 하지 않아요
    await guild.edit_role_positions({r: n - i for i, r in enumerate(order)},
                                    reason="출석 배지가 이름 옆에 보이도록")


async def sync_role(member: discord.Member, total: int) -> str | None:
    """누적 출석일에 맞는 배지 하나만 남겨요. **이번에 새로 붙인** 역할 이름을 돌려줘요.

    한 번 오른 단계는 안 내려가요 — `total`은 누적이라 줄지 않으니 따로 막을 필요가 없어요."""
    tier = tier_for(total)
    target = tier[1] if tier else None

    # ⚠️ 떼는 걸 먼저 해요. 붙이고 떼면 중간에 실패했을 때 두 개가 달려요(voice_rank와 같아요).
    for role in list(member.roles):
        if role.name in ROLE_NAMES and role.name != target:
            try:
                await member.remove_roles(role, reason="출석 배지 단계 변경")
            except discord.Forbidden:
                return None

    if tier is None or any(r.name == target for r in member.roles):
        return None
    try:
        role = await _get_or_create(member.guild, tier[1], tier[2])
        if role is None:
            return None
        await member.add_roles(role, reason=f"누적 출석 {total}일")
    except discord.Forbidden:
        log.info("📆 출석 배지 역할 권한이 없어요 (guild=%s)", member.guild.id)
        return None
    return target
