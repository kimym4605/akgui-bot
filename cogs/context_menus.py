"""🖱️ 사람 우클릭 메뉴 5개 (2026-12-09).

사람 이름·프로필을 우클릭(휴대폰은 길게 누르기) → **앱** → 메뉴. 디스코드 공식 이름은
"컨텍스트 메뉴 명령어"예요.

## 왜 만들었나
전역 슬래시 명령어가 94/100이라 남은 자리가 6개뿐이에요(🚨 2026-11-26 한도 사고).
우클릭 메뉴는 **슬래시 100개 한도와 따로** 세요(사람 메뉴 15개 · 메시지 메뉴 15개,
디스코드 2026-03-03 변경). 그래서 새 기능을 넣을 자리가 생겨요.

## 메뉴 (결과는 전부 **누른 사람에게만** 보여요 — 아무 채널에서나 눌려서 도배되지 않게)
| 메뉴 | 다시 쓰는 것 | 지키는 것 |
|---|---|---|
| 프로필 보기 | `attendance.send_profile_card` | 🔒 남의 카드는 코인 칸 "비공개"(2026-09-29 결정: 잔액은 본인만) |
| 전적 보기 | `Rank.send_rank_report(subject=)` | 🔒 대상이 `/알림설정` '경기 결과 자동 공개'를 껐으면 안 보여요. 남의 역할·지역·악귀력은 안 건드려요 |
| 업적과 내전 보기 | `achievement.build_achievement_embed`·`build_scrim_embed` | `/업적`·`/내전전적`은 원래 남도 볼 수 있어요 |
| 코인 보내기 | `coin.transfer_coins` | 개수는 작은 창으로 물어요. 받는 사람에게 DM |
| 어항 구경 | `fishing.build_tank_reply` | |

## ⚠️ 이름에 이모지를 안 넣었어요
이름을 디스코드가 거부하면 **명령어 동기화가 통째로 실패**해요(봇 시작 때 sync). 확실한 한글만 써요.
🎯 미션은 안 올려요 — 미션 문구가 "`/전적`으로"처럼 슬래시 명령어 기준이라서요.
"""
from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils import notify_prefs

log = logging.getLogger(__name__)

MENU_NAMES = ("프로필 보기", "전적 보기", "업적과 내전 보기", "코인 보내기", "어항 구경")


async def _reject_bot(interaction: discord.Interaction, member: discord.abc.User) -> bool:
    """봇을 우클릭했으면 안내하고 True."""
    if member.bot:
        await interaction.response.send_message("봇은 볼 수 있는 기록이 없어요.", ephemeral=True)
        return True
    return False


class CoinAmountModal(discord.ui.Modal):
    """코인 보내기 — 개수만 묻는 작은 창."""

    def __init__(self, receiver: discord.Member):
        super().__init__(title=f"{receiver.display_name}님에게 코인 보내기"[:45])
        self.receiver = receiver
        self.amount = discord.ui.TextInput(
            label="보낼 악귀코인 개수", placeholder="예: 10", min_length=1, max_length=5, required=True
        )
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.amount.value.strip().replace(",", "")
        if not raw.isdigit():
            await interaction.response.send_message("숫자만 적어 주세요. (예: 10)", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        from cogs.coin import transfer_coins     # 함수 안 import: cog끼리 순환을 피해요
        sent = await transfer_coins(interaction, self.receiver, int(raw), ephemeral=True)
        if not sent:
            return
        # 우클릭은 결과가 나만 보여서, 받는 사람은 DM이 없으면 모르고 지나가요.
        try:
            await self.receiver.send(
                f"🪙 **{interaction.user.display_name}**님이 악귀코인 **{int(raw)}개**를 보냈어요!"
            )
        except (discord.Forbidden, discord.HTTPException):
            log.info("🪙 코인 보내기 DM 실패(DM 막힘): %s", self.receiver)


class ContextMenus(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        callbacks = (self.profile, self.rank, self.achievements, self.coin, self.tank)
        self.menus = [
            app_commands.ContextMenu(name=name, callback=cb)
            for name, cb in zip(MENU_NAMES, callbacks)
        ]
        for menu in self.menus:
            menu.guild_only = True
            bot.tree.add_command(menu)

    async def cog_unload(self):
        for menu in self.menus:
            self.bot.tree.remove_command(menu.name, type=menu.type)

    # ── 프로필 보기 ───────────────────────────────────────────
    async def profile(self, interaction: discord.Interaction, member: discord.Member):
        if await _reject_bot(interaction, member):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        from cogs.attendance import send_profile_card
        await send_profile_card(interaction, member, ephemeral=True)

    # ── 전적 보기 ─────────────────────────────────────────────
    async def rank(self, interaction: discord.Interaction, member: discord.Member):
        if await _reject_bot(interaction, member):
            return
        rank_cog = self.bot.get_cog("Rank")
        if rank_cog is None:
            await interaction.response.send_message("전적 기능이 잠시 꺼져 있어요.", ephemeral=True)
            return
        # ⚠️ DB(공개 설정)를 읽기 **전에** defer — 디스코드는 3초 안에 응답이 없으면 토큰을 버려요.
        await interaction.response.defer(ephemeral=True, thinking=True)
        if member.id != interaction.user.id and not await notify_prefs.is_enabled(member.id, "match_feed"):
            await interaction.followup.send(f"🔒 {member.display_name}님은 전적 공개를 꺼 두셨어요.", ephemeral=True)
            return
        await rank_cog.send_rank_report(interaction, ephemeral=True, subject=member)

    # ── 업적과 내전 보기 ──────────────────────────────────────
    async def achievements(self, interaction: discord.Interaction, member: discord.Member):
        if await _reject_bot(interaction, member):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        from cogs.achievement import attach_scrim_card, build_achievement_embed, build_scrim_embed
        embeds = [await build_achievement_embed(member)]
        files: list[discord.File] = []
        scrim = await build_scrim_embed(member)
        if scrim is not None:
            card = await attach_scrim_card(member, scrim)
            if card is not None:
                files.append(card)
            embeds.append(scrim)
        await interaction.followup.send(embeds=embeds, files=files, ephemeral=True)

    # ── 코인 보내기 ───────────────────────────────────────────
    async def coin(self, interaction: discord.Interaction, member: discord.Member):
        if member.bot:
            await interaction.response.send_message("봇에게는 코인을 보낼 수 없어요.", ephemeral=True)
            return
        if member.id == interaction.user.id:
            await interaction.response.send_message("자기 자신에게는 보낼 수 없어요.", ephemeral=True)
            return
        await interaction.response.send_modal(CoinAmountModal(member))

    # ── 어항 구경 ─────────────────────────────────────────────
    async def tank(self, interaction: discord.Interaction, member: discord.Member):
        if await _reject_bot(interaction, member):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        from cogs.fishing import build_tank_reply
        embed, files = await build_tank_reply(member)
        if member.id != interaction.user.id:
            embed.title = f"🪣 {member.display_name}님의 어항"     # 원래 제목은 "🪣 내 어항"이에요
        await interaction.followup.send(embed=embed, files=files, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ContextMenus(bot))
