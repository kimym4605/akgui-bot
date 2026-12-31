"""🧧 2027 새해 복주머니 (1/1~1/3). 규칙·저장은 `utils/newyear.py`, 그림은 `utils/newyear_art.py`.

- `/패널 종류:newyear`로 박는 패널 → 🧧 버튼 → 운세 카드가 **🔮 새해-운세 방에 무음으로** 올라가고(서로 비교하며 놀게),
  코인 잔액·새해 목표는 **본인에게만** 보여요.
- 카드를 패널 채널에 올렸더니 한복 그림과 패널이 위로 밀려서 방을 나눴어요(사용자 요청 2027-01-01).
  그 방을 못 찾으면 누른 채널에 올려요. 운세 카드마다 `나도 열기` 버튼이 붙어요.
- 이미 연 사람이 또 누르면 자기 운세를 본인에게만 다시 보여줘요(채널에 또 안 올라가요).
- 새 슬래시 명령어는 없어요. 버튼은 DynamicItem이라 재시작 뒤에도 살아요.
- 🚨 12/31 목표 DM(`remind_loop`) 때문에 **2028-01-07까지 이 cog를 지우지 마세요.**
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
from datetime import datetime, time

import discord
from discord.ext import commands, tasks

from utils import newyear as ny
from utils import newyear_art
from utils.balodle_data import AGENTS
from utils.interaction_ack import ack

log = logging.getLogger(__name__)

COLOR = 0xD63A3A
# 🔮｜새해-운세 (2027-01-01 생성). 바꾸려면 Fly secret으로.
CARD_CHANNEL_ID = int(os.getenv("NEWYEAR_CARD_CHANNEL_ID") or 1588248887859089449)
NOTICE_CHANNEL_ID = 1493406455309668462      # 📢｜공지사항
PANEL_CHANNEL_ID = 1588248440020799588       # 🧧｜새해-복주머니
BANNER_MESSAGE_ID = 1588248449286144184      # 그 방의 한복 그림 글 — 공지에 같은 그림을 붙여요
NO_PING = discord.AllowedMentions.none()
SORRY = "앗, 복주머니를 여는 중에 문제가 생겼어요. 잠시 뒤 다시 눌러 주세요. 세뱃돈은 사라지지 않아요."


def _file(png: bytes | None, name: str) -> dict:
    """그림이 있으면 send에 넘길 `file` 인자, 없으면 빈 dict."""
    return {"file": discord.File(io.BytesIO(png), filename=name)} if png else {}


def panel_embed(has_art: bool) -> discord.Embed:
    lo, hi = min(ny.COINS), max(ny.COINS)
    e = discord.Embed(
        title="🧧 2027 새해 복주머니",
        description=(
            "새해 복 많이 받으세요! 아래 버튼을 누르면 복주머니가 열려요.\n\n"
            f"🪙 **세뱃돈** {lo}~{hi} 악귀코인\n"
            f"🔮 **올해의 운세** 카드가 <#{CARD_CHANNEL_ID}> 에 올라가요\n"
            "🎯 **새해 목표**를 적어 두면 12월 31일에 DM으로 다시 보여 줘요 (선택, 나만 보여요)\n\n"
            f"한 사람당 한 번 · <t:{int(ny.END.timestamp()) - 60}:f>까지"),
        color=COLOR)
    if has_art:
        e.set_image(url="attachment://newyear.png")
    return e


def notice_text() -> str:
    return (
        "@everyone\n"
        "# 🌅 새해 복 많이 받으세요!\n"
        "2027년 새해를 맞아 **새해 복주머니**를 준비했어요 🧧\n\n"
        f"<#{PANEL_CHANNEL_ID}> 에서 버튼을 누르면 복주머니가 열려요.\n"
        f"🪙 **세뱃돈** {min(ny.COINS)}~{max(ny.COINS)} 악귀코인\n"
        f"🔮 **올해의 운세** — 카드는 <#{CARD_CHANNEL_ID}> 에 올라가요. 서로 비교해 보세요!\n"
        "🎯 **새해 목표**를 적어 두면 12월 31일에 봇이 DM으로 다시 보여 줘요\n\n"
        "한 사람당 한 번, **1월 3일(일) 밤 11시 59분까지** 열 수 있어요.\n"
        "서버 배너도 한복 입은 악귀들로 바뀌었어요 👑 올해도 즐겁게 놀아요!")


def fortune_text(doc: dict) -> str:
    """그림을 못 그렸을 때 대신 보여줄 글."""
    stars = " · ".join(f"{k} {'★' * n}{'☆' * (5 - n)}" for k, n in doc["stars"].items())
    return (f"**총운 {doc['grade']}** — {doc['meaning']}\n{stars}\n"
            f"올해의 요원 **{AGENTS[doc['agent']]['ko']}** · 행운의 무기 **{doc['weapon']}** · 행운의 맵 **{doc['map']}**\n"
            f"조심할 것: {doc['caution']}\n> {doc['saying']}")


class OpenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"akgui:ny27:open(?P<again>:me)?"):
    """🧧 패널에는 '복주머니 열기', 남의 운세 카드 밑에는 '나도 열기'."""

    def __init__(self, again: bool = False):
        super().__init__(discord.ui.Button(
            label="나도 열기" if again else "복주머니 열기", emoji="🧧",
            style=discord.ButtonStyle.secondary if again else discord.ButtonStyle.danger,
            custom_id="akgui:ny27:open" + (":me" if again else "")))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(bool(match["again"]))

    async def callback(self, interaction: discord.Interaction):
        # 🚨 코인보다 응답이 먼저(3초 토큰).
        if not await ack(interaction, ephemeral=True, thinking=True):
            return
        try:
            await open_for(interaction)
        except Exception:  # noqa: BLE001
            log.exception("🧧 복주머니 열기 실패: %s", interaction.user.id)
            await interaction.followup.send(SORRY, ephemeral=True)


class GoalButton(discord.ui.DynamicItem[discord.ui.Button], template=r"akgui:ny27:goal"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="새해 목표 적기", emoji="🎯", style=discord.ButtonStyle.primary,
                                           custom_id="akgui:ny27:goal"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(GoalModal())


class GoalModal(discord.ui.Modal, title="🎯 2027년 새해 목표"):
    goal = discord.ui.TextInput(label="올해 꼭 이루고 싶은 것 하나", placeholder="예: 다이아 가기, 일찍 자기",
                                max_length=ny.GOAL_MAX)

    async def on_submit(self, interaction: discord.Interaction):
        if not await ack(interaction, ephemeral=True, thinking=True):
            return
        text = str(self.goal).strip()
        try:
            saved = bool(text) and await ny.set_goal(interaction.user.id, text)
        except Exception:  # noqa: BLE001
            log.exception("🧧 새해 목표 저장 실패: %s", interaction.user.id)
            await interaction.followup.send("목표를 저장하지 못했어요. 잠시 뒤 다시 적어 주세요.", ephemeral=True)
            return
        if not saved:
            await interaction.followup.send("먼저 🧧 복주머니를 열고, 목표를 한 글자 이상 적어 주세요.", ephemeral=True)
            return
        await interaction.followup.send(
            f"🎯 적어 뒀어요!\n> {text}\n12월 31일 저녁에 DM으로 다시 보여 드릴게요.\n"
            "-# 다시 적으면 새 목표로 바뀌어요 · DM을 막아 두면 못 받아요", ephemeral=True, allowed_mentions=NO_PING)


def _view(*items) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for item in items:
        view.add_item(item)
    return view


async def open_for(interaction: discord.Interaction) -> None:
    user = interaction.user
    doc = None
    if not ny.is_open(datetime.now(ny.KST)):
        doc = await ny.get(user.id)
        if doc is None:
            await interaction.followup.send("새해 복주머니 이벤트는 지금 열려 있지 않아요 🧧", ephemeral=True)
            return
        first, balance = False, await ny.pay(doc)      # 기간 안에 열었는데 지급만 실패했던 사람
    else:
        doc, first, balance = await ny.open_bag(user.id)
    if balance is not None:
        log.info("🧧 세뱃돈: %s +%d코인 (%s)", user.id, doc["coins"], doc["grade"])

    png = await newyear_art.fortune_card(doc, user.display_name)
    public = None
    if first:
        try:
            room = interaction.client.get_channel(CARD_CHANNEL_ID) or interaction.channel
            public = await room.send(
                f"🧧 {user.mention}님이 복주머니를 열었어요! 세뱃돈 **{doc['coins']}코인**"
                + ("" if png else "\n" + fortune_text(doc)),
                view=_view(OpenButton(again=True)), silent=True, allowed_mentions=NO_PING,
                **_file(png, "fortune.png"))
        except Exception as error:  # noqa: BLE001 — 채널에 못 올려도 본인에게는 보여줘요
            log.warning("🧧 운세 카드를 채널에 못 올렸어요: %s", error)

    if balance is not None:
        text = f"🧧 새해 복 많이 받으세요! 세뱃돈 **{doc['coins']}코인**을 받았어요. (지금 {balance}코인)"
    else:
        text = f"🧧 이미 연 복주머니예요. 세뱃돈 **{doc['coins']}코인**을 받았어요."
    if doc.get("goal"):
        text += f"\n🎯 내 새해 목표: {doc['goal']}"
    else:
        text += "\n🎯 새해 목표를 적어 두면 12월 31일에 DM으로 다시 보여 드려요."
    if public is not None:
        text += f"\n🔮 다른 사람 운세도 구경하기: {public.jump_url}"
    extra = _file(png, "fortune.png")                  # 카드는 다른 방에 올라가니 본인에게도 바로 보여줘요
    if not extra:
        text += "\n\n" + fortune_text(doc)
    await interaction.followup.send(text, view=_view(GoalButton()), ephemeral=True,
                                    allowed_mentions=NO_PING, **extra)


class NewYear(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(OpenButton, GoalButton)
        self.remind_loop.start()
        self._notice_tries = 0
        if datetime.now(ny.KST) < ny.NOTICE_UNTIL:
            self.notice_loop.start()

    async def cog_unload(self):
        self.remind_loop.cancel()
        self.notice_loop.cancel()

    # -------------------------- 📢 1/1 오전 10시 공지 (한 번) --------------------------
    async def notice_once(self, now: datetime) -> bool:
        """올릴 때가 됐고 아직 안 올렸으면 올려요. @everyone 알림이 울려요(사용자 결정)."""
        if not ny.notice_due(now) or not await ny.claim_notice():
            return False
        try:
            channel = self.bot.get_channel(NOTICE_CHANNEL_ID) or await self.bot.fetch_channel(NOTICE_CHANNEL_ID)
            extra = {}
            try:
                room = self.bot.get_channel(PANEL_CHANNEL_ID) or await self.bot.fetch_channel(PANEL_CHANNEL_ID)
                extra["file"] = await (await room.fetch_message(BANNER_MESSAGE_ID)).attachments[0].to_file()
            except Exception as error:  # noqa: BLE001 — 그림이 없어도 글은 올려요
                log.warning("🧧 새해 공지에 붙일 그림을 못 가져왔어요: %s", error)
            message = await channel.send(
                notice_text(), allowed_mentions=discord.AllowedMentions(everyone=True, users=False, roles=False), **extra)
        except Exception:
            await ny.release_notice()                  # 다음 번에 다시 해 봐요
            raise
        log.info("🧧 새해 공지를 올렸어요: %s", message.id)
        return True

    @tasks.loop(minutes=1)
    async def notice_loop(self):
        now = datetime.now(ny.KST)
        if now >= ny.NOTICE_UNTIL or self._notice_tries >= 5:
            self.notice_loop.stop()
            return
        try:
            if ny.notice_due(now):
                await self.notice_once(now)
                self.notice_loop.stop()                # 올렸거나 이미 올라가 있어요
        except Exception:  # noqa: BLE001
            self._notice_tries += 1
            log.warning("🧧 새해 공지 올리기 실패 (%d번째)", self._notice_tries, exc_info=True)

    @notice_loop.before_loop
    async def before_notice(self):
        await self.bot.wait_until_ready()

    async def panel(self, interaction: discord.Interaction):
        """`/패널 종류:newyear` — 이 채널에 복주머니 패널을 올려요."""
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("텍스트 채널에서 써주세요.", ephemeral=True)
            return
        if not await ack(interaction, ephemeral=True, thinking=True):
            return
        png = await newyear_art.panel_card()
        await interaction.channel.send(embed=panel_embed(png is not None), view=_view(OpenButton()),
                                       **_file(png, "newyear.png"))
        await interaction.followup.send("🧧 복주머니 패널을 올렸어요.", ephemeral=True)
        log.info("🧧 새해 복주머니 패널 게시: 채널 %s", interaction.channel.id)

    # -------------------------- 🎯 12/31 목표 돌려주기 --------------------------
    async def remind_once(self, now: datetime) -> int:
        sent = 0
        for row in await ny.due_goals(now):
            try:
                uid = int(row["_id"])
                user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
                await user.send(ny.goal_message(row["goal"]), allowed_mentions=NO_PING)
            except discord.HTTPException as error:     # DM을 막아 둔 사람 등 — 기간 안에 다음 날 다시
                log.info("🧧 새해 목표 DM 실패 %s: %s", row["_id"], error)
                continue
            await ny.mark_reminded(uid)
            sent += 1
            await asyncio.sleep(1)
        if sent:
            log.info("🧧 새해 목표를 %d명에게 돌려줬어요", sent)
        return sent

    @tasks.loop(time=time(hour=20, tzinfo=ny.KST))
    async def remind_loop(self):
        try:
            await self.remind_once(datetime.now(ny.KST))
        except Exception:  # noqa: BLE001
            log.warning("🧧 새해 목표 DM 루프 실패", exc_info=True)

    @remind_loop.before_loop
    async def before_remind(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(NewYear(bot))
