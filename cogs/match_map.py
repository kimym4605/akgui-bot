"""🗺️ 경기 알림 카드의 '이 판 자세히 보기' 버튼 (2026-12-14 사용자 요청). 그리기는 `utils/match_map.py`.

## 🚨 DynamicItem이에요
경기 알림은 하루 종일 쌓이고 그 사이 배포가 있어요. 일반 View 버튼은 재시작하면 죽어서, custom_id에
경기 ID와 디스코드 ID를 박아 두고(`akgui:mmap:<경기ID>:<디스코드ID>`) 눌린 순간 되살려요
(`cogs/custom_theme.py` ReviewButton과 같은 방식). 새 슬래시 명령어 없음.

- **누구나** 누를 수 있고 그림은 누른 사람에게만(ephemeral) — 카드 자체가 공개라서(사용자 결정).
- 같은 판을 여러 명이 누르면 그린 그림을 잠깐 재사용해요(`_cache`, 최근 `CACHE_MAX`장).
"""
from __future__ import annotations

import io
import logging

import aiohttp
import discord
from discord.ext import commands

from utils import match_map, match_store, riot_account_store

log = logging.getLogger(__name__)

CACHE_MAX = 30
_cache: dict[str, tuple[bytes, str]] = {}


def _load_match_sync(match_id: str) -> dict | None:
    doc = match_store._matches.find_one({"_id": match_id}, {"summary": 1})
    if not doc:
        return None
    return match_store._with_details_sync([doc["summary"]])[0]


class MatchMapButton(discord.ui.DynamicItem[discord.ui.Button],
                     template=r"akgui:mmap:(?P<mid>[0-9a-fA-F-]{8,40}):(?P<uid>\d+)"):
    def __init__(self, mid: str, uid: int):
        super().__init__(discord.ui.Button(label="이 판 자세히 보기", emoji="🗺️",
                                           style=discord.ButtonStyle.secondary,
                                           custom_id=f"akgui:mmap:{mid}:{uid}"))
        self.mid, self.uid = mid, uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["mid"], int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        key = f"{self.mid}:{self.uid}"
        try:
            if key not in _cache:
                made = await self._make()
                if isinstance(made, str):
                    await interaction.followup.send(made, ephemeral=True)
                    return
                if len(_cache) >= CACHE_MAX:
                    _cache.pop(next(iter(_cache)))
                _cache[key] = made
            png, desc = _cache[key]
        except Exception:  # noqa: BLE001
            log.warning("🗺️ 이 판 자세히 보기 실패 (%s)", key, exc_info=True)
            await interaction.followup.send("지금은 그릴 수 없어요. 잠시 뒤에 다시 눌러 주세요.", ephemeral=True)
            return
        embed = discord.Embed(title="🗺️ 이 판 자세히 보기", description=desc, color=0x3DD6C6)
        embed.set_image(url="attachment://match_map.png")
        embed.set_footer(text="🟢 킬 · 🔴 데스(숫자 = 라운드) · 봇에 저장된 경기 기록")
        await interaction.followup.send(embed=embed, file=discord.File(io.BytesIO(png), filename="match_map.png"),
                                        ephemeral=True)

    async def _make(self) -> tuple[bytes, str] | str:
        import asyncio

        acc = riot_account_store.get_account(self.uid)
        if not acc:
            return "이 경기 주인의 라이엇 계정 등록이 풀려서 그릴 수 없어요."
        match = await asyncio.to_thread(_load_match_sync, self.mid)
        if not match:
            return "이 경기 기록이 봇에 없어요. (저장되기 전 경기이거나 오래돼서 지워졌어요)"
        if not match.get("kills"):
            return "이 경기는 킬 기록이 저장돼 있지 않아요. (오래돼서 지워졌어요)"
        name, tag = acc
        async with aiohttp.ClientSession() as session:
            made = await match_map.make(session, match, name, tag)
        if made is None:
            return "이 경기의 맵 그림을 찾을 수 없어요."
        png, ev, mapinfo = made
        lines = [f"<@{self.uid}> 님의 킬 **{len(ev['kills'])}** · 데스 **{len(ev['deaths'])}**"]
        dspots = match_map.spots(mapinfo, [x["at"] for x in ev["deaths"]])
        kspots = match_map.spots(mapinfo, [k["me"] or k["victim"] for k in ev["kills"]])
        if kspots:
            lines.append("🟢 킬 많이 한 곳: " + " · ".join(f"**{n}** {c}번" for n, c in kspots))
        if dspots:
            lines.append("🔴 많이 죽은 곳: " + " · ".join(f"**{n}** {c}번" for n, c in dspots))
        if ev["kills"] and not any(k["me"] for k in ev["kills"]):
            lines.append("-# 이 경기는 내 자리가 저장되기 전이라, 킬은 적이 쓰러진 곳으로 표시해요")
        return png, "\n".join(lines)


def map_view(match_id: str | None, user_id: int) -> discord.ui.View | None:
    """경기 알림 카드에 붙일 View. 경기 ID가 없거나 custom_id에 못 넣는 모양이면 None(버튼 없이 나가요)."""
    if not match_id or len(f"akgui:mmap:{match_id}:{user_id}") > 100:
        return None
    view = discord.ui.View(timeout=None)
    view.add_item(MatchMapButton(match_id, user_id))
    return view


class MatchMap(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        bot.add_dynamic_items(MatchMapButton)


async def setup(bot: commands.Bot):
    await bot.add_cog(MatchMap(bot))
