"""😴 숙면방 — 들어가서 **2시간**이 지나면 통화에서 자동으로 내보내요 (2026-12-15).
🌙 그리고 같은 방 사람이 **🌙 잠든 사람 알리기** 패널로 알려 주면 확인한 뒤 숙면방으로 옮겨요 (2026-12-21).

## 왜 (사용자)
"통화방에 들어와 있으면 핸드폰은 계속 켜져 있고, 컴퓨터도 자동으로 안 꺼지니까."
→ 잠든 사람의 기기가 쉴 수 있게 통화를 끊어 줘요.

## 마이크·헤드셋은 코드가 아니라 **채널 권한**이에요
숙면방 채널 권한에서 @everyone의 **말하기·방송·사운드보드**를 막았어요(서버 설정, 12/15).
🚨 봇이 서버 음소거/서버 헤드셋 끄기를 거는 방식은 **쓰지 않아요** — 서버 음소거는 방을 나가도
   안 풀려서, 봇이 재시작 중이면 다른 방에서도 말을 못 하는 사람이 생겨요(본인이 못 풀어요).
   채널 권한은 그 방 안에서만 걸리고 나가면 자동으로 풀려요. 아무도 말을 못 하니 들리는 것도 없어요.

## 😴 숙면방 2시간
- 숙면방 판정은 `mission_store.is_sleep_room`(이름에 '숙면방') — 통화 시간 제외와 같은 기준.
- 들어오면 `sleep_room` 문서(처음 들어온 시각). 숙면방끼리 옮기면 시각 유지, 나가면 지움.
- 1분마다 `SLEEP_LIMIT` 넘은 사람을 `move_to(None)`으로 내보내요. 🔕 DM·멘션은 안 해요(깨우니까).

## 🌙 잠든 것 같아요 (사용자 결정 2026-12-21)
12/15에는 "숙면방 밖에서 마이크를 끈 채 3시간"이면 봇이 알아서 물어봤어요. 마이크만 꺼 두고 게임하거나
듣기만 하는 사람도 잡혀서, **같은 방 사람이 알려 줄 때만** 묻는 방식으로 바꿨어요(자동 감지는 없앰).
- 채널에 고정한 **🌙 잠든 사람 알리기** 패널(`/패널 종류:sleep`) → 버튼 → **지금 내 통화방 사람 목록**에서
  고르기(나만 보임). 처음엔 사람 우클릭 메뉴로 만들었는데 ① 메뉴가 '앱' 안에 숨어 있어 사용자도 못 찾았고
  ② discord.py 2.7.1이 사람 우클릭 메뉴를 5개로 막는데 이미 5개라 패널로 바꿨어요(사용자 결정).
- 신고하는 사람과 신고받는 사람이 **같은 통화방**에 있어야 해요(숙면방·AFK방은 안 됨).
- 신고받은 사람에게 DM으로 "아직 계세요?" + ✅. DM이 막혀 있으면 그 통화방 채팅에 멘션으로.
  둘 다 못 보내도 10분 뒤 옮겨요 — 잘못 옮겨져도 깨어 있으면 다시 들어오면 그만(사용자, 12/15).
  누가 신고했는지는 본인에게 안 알려요(로그에만 남겨요).
- `ANSWER_WAIT`(10분) 안에 ✅를 안 누르면 **숙면방으로 옮겨요** → 그 뒤는 숙면방 2시간 규칙.
  ⭐ "안 누르면 옮김"인 이유: 자는 사람은 못 눌러요. 장난 신고도 누르면 끝이라 안전해요.
- 📺 화면 공유·카메라를 켠 사람도 알릴 수 있어요 — 켠 채 잠드는 사람이 있어서요(12/22 건의, 처음엔 막았어요).
- ✅ 누르거나, 기다리는 동안 마이크·헤드셋을 만지거나 화면 공유·카메라를 **켜면** 깨어 있는 걸로 봐요
  (화면 공유·카메라가 **꺼지는 건** 폰이 잠기면 저절로도 일어나서 안 셈) →
  `AWAKE_COOLDOWN`(30분) 동안 다시 신고 못 해요(같은 사람을 계속 깨우는 장난 막기).
- 기다리는 동안 다른 방으로 가거나 나가면 취소.
- 🗂️ **신고 이력**(사용자 결정 12/21): 남용을 막으려고 신고마다 DB `sleep_reports`에 남기고, 행정반
  `#🌙｜잠든사람-신고기록`(운영진만 보임)에 글 하나 → 결과가 나오면 그 글을 고쳐요. 알린 사람의 최근 7일
  신고 수와 그중 상대가 깨어 있던 수를 같이 적어요(장난 신고가 많으면 거기서 보여요). 모두에게는 안 보여요.
- Presence Intent(자리 비움·게임 중)는 안 써요 — 포털에서 안 켠 채 코드에 넣으면 봇이 접속을 못 해요.

## 켜질 때 맞추기
지금 숙면방에 있는데 문서가 없으면 지금 시각으로 넣고(재시작 사이에 들어온 사람), 문서는 있는데
숙면방에 없으면 지워요. 🌙 신고 문서는 그 사람이 아직 신고 때 방에 있으면 그대로 두고(재시작해도
10분 확인이 이어져요), 아니면 지워요.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from utils import sleep_room_store
from utils.interaction_ack import ack
from utils.mission_store import is_sleep_room

log = logging.getLogger(__name__)

SLEEP_LIMIT = timedelta(hours=2)        # 사용자 결정 2026-12-15
ANSWER_WAIT = timedelta(minutes=10)
AWAKE_COOLDOWN = timedelta(minutes=30)  # 깨어 있다고 확인된 뒤 다시 신고 못 하는 시간

# 🗂️ 행정반 `#🌙｜잠든사람-신고기록` (운영진 역할만 보임, 2026-12-21 생성). 바꾸려면 Fly secret으로.
DEFAULT_LOG_CHANNEL_ID = 1584584870766841906
LOG_CHANNEL_ID = int(os.getenv("SLEEP_REPORT_LOG_CHANNEL_ID") or DEFAULT_LOG_CHANNEL_ID)
STATS_WINDOW = timedelta(days=7)
RESULT_TEXT = {
    None: ("⏳ 확인 기다리는 중", 0xF1C40F),
    "awake_button": ("✅ 깨어 있었음 — ✅ 버튼을 누름", 0x2ECC71),
    "awake_voice": ("✅ 깨어 있었음 — 마이크·헤드셋 등을 만짐", 0x2ECC71),
    "moved": ("😴 대답이 없어 숙면방으로 옮김", 0x5865F2),
    "cancelled": ("↩️ 취소 — 확인 전에 방을 나가거나 옮김", 0x95A5A6),
    "failed": ("⚠️ 옮기지 못함 (권한·숙면방 없음 등)", 0xE74C3C),
}


def log_embed(rep: dict, total: int, awake: int) -> discord.Embed:
    """행정반 신고 기록 글 하나. 멘션은 글 안에서만 보이고 알림은 안 가요(allowed_mentions none)."""
    result, color = RESULT_TEXT.get(rep.get("result"), RESULT_TEXT[None])
    if rep.get("done_at"):
        result += f" · <t:{int(_aware(rep['done_at']).timestamp())}:t>"
    e = discord.Embed(title="🌙 잠든 사람 신고", color=color, timestamp=_aware(rep["at"]))
    e.add_field(name="알린 사람", value=f"<@{rep['reporter_id']}>", inline=True)
    e.add_field(name="대상", value=f"<@{rep['target_id']}>", inline=True)
    e.add_field(name="통화방", value=rep.get("channel_name") or "?", inline=True)
    e.add_field(name="확인 알림", value=rep.get("delivered") or "?", inline=True)
    e.add_field(name="결과", value=result, inline=False)
    warn = " ⚠️" if awake >= 3 else ""
    e.add_field(name="알린 사람의 최근 7일",
                value=f"{total}번 알림 · 그중 상대가 깨어 있던 것 **{awake}번**{warn}", inline=False)
    return e


def in_sleep_room(state: discord.VoiceState | None) -> bool:
    return bool(state and state.channel and is_sleep_room(state.channel.name))


def _is_afk(channel) -> bool:
    afk = getattr(getattr(channel, "guild", None), "afk_channel", None)
    return afk is not None and afk.id == channel.id


def _awake_signal(before: discord.VoiceState, after: discord.VoiceState) -> bool:
    """본인이 깨어서 만졌는지 — 자는 사람은 못 해요.

    마이크·헤드셋은 켜든 끄든 깨어 있는 걸로 봐요. 📺 화면 공유·📷 카메라는 **켰을 때만** —
    꺼지는 건 폰 화면이 잠기거나 앱이 뒤로 가면 저절로 일어나서, 자는 사람도 꺼질 수 있어요(12/22).
    """
    if any(getattr(before, k, False) != getattr(after, k, False) for k in ("self_mute", "self_deaf")):
        return True
    return any(not getattr(before, k, False) and getattr(after, k, False) for k in ("self_stream", "self_video"))


def sleep_room_of(guild: discord.Guild) -> discord.VoiceChannel | None:
    return next((c for c in guild.voice_channels if is_sleep_room(c.name)), None)


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt   # pymongo는 시간대 없는 UTC


class StillHereButton(discord.ui.DynamicItem[discord.ui.Button], template=r"akgui:sleepchk:(?P<uid>\d+)"):
    """🌙 "아직 있어요" — 재시작 뒤에도 살아 있어야 해서 DynamicItem이에요."""

    def __init__(self, uid: int):
        super().__init__(discord.ui.Button(label="아직 있어요", emoji="✅", style=discord.ButtonStyle.success,
                                           custom_id=f"akgui:sleepchk:{uid}"))
        self.uid = uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["uid"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.uid:
            await interaction.response.send_message("본인만 누를 수 있어요.", ephemeral=True)
            return
        # 🚨 DB보다 응답이 먼저(3초 토큰) — 받아 두고 나서 원래 메시지를 고쳐요.
        if not await ack(interaction):
            return
        doc = await sleep_room_store.watch_awake(self.uid, datetime.now(timezone.utc) + AWAKE_COOLDOWN)
        text = "✅ 확인했어요! 계속 이용하세요." if doc else "✅ 이미 처리됐어요. 이 메시지는 무시해도 돼요."
        try:
            await interaction.edit_original_response(content=text, view=None)
        except discord.HTTPException as error:
            log.info("🌙 확인 글 고치기 실패 %s: %s", self.uid, error)
        if doc:
            log.info("🌙 계속 이용 확인(✅): %s", self.uid)
            cog = interaction.client.get_cog("SleepRoom")
            if cog is not None:
                await cog._close_report(doc, "awake_button")


def _ask_view(uid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(StillHereButton(uid))
    return view


def _voice_tag(state: discord.VoiceState | None) -> str:
    if getattr(state, "self_deaf", False):
        tag = "🎧 헤드셋 꺼짐"
    elif getattr(state, "self_mute", False):
        tag = "🔇 마이크 꺼짐"
    else:
        tag = "🎙️ 마이크 켜짐"
    if getattr(state, "self_stream", False):
        tag += " · 📺 화면 공유 중"
    if getattr(state, "self_video", False):
        tag += " · 📷 카메라 켜짐"
    return tag


def panel_embed() -> discord.Embed:
    wait = int(ANSWER_WAIT.total_seconds() // 60)
    hours = int(SLEEP_LIMIT.total_seconds() // 3600)
    return discord.Embed(
        title="🌙 잠든 사람 알리기",
        description=(
            "같은 통화방에서 누가 잠든 것 같으면 알려 주세요.\n\n"
            "1. 그 사람과 **같은 통화방**에 들어가 있는 채로 아래 버튼을 눌러요\n"
            "2. 지금 방에 있는 사람 목록에서 고르면 끝이에요 (나만 보여요)\n\n"
            f"그 사람에게 \"아직 계세요?\" 확인이 가고, **{wait}분** 안에 대답이 없으면 😴 숙면방으로 옮겨요.\n"
            f"숙면방은 {hours}시간 뒤 자동으로 나가져요 — 폰·컴퓨터가 밤새 켜져 있지 않게요.\n"
            "-# 누가 알렸는지는 본인에게 알려 주지 않아요(기록은 운영진이 확인해요) · 깨어 있던 사람은 30분 동안 다시 알릴 수 없어요"),
        color=0x5865F2,
    )


class SleepReportButton(discord.ui.DynamicItem[discord.ui.Button], template=r"akgui:sleeprep"):
    """🌙 패널 버튼 — 재시작 뒤에도 살아 있어야 해서 DynamicItem이에요."""

    def __init__(self):
        super().__init__(discord.ui.Button(label="잠든 사람 알리기", emoji="🌙", style=discord.ButtonStyle.primary,
                                           custom_id="akgui:sleeprep"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("SleepRoom")
        room = getattr(getattr(interaction.user, "voice", None), "channel", None)
        if cog is None:
            await interaction.response.send_message("잠시 뒤 다시 해 주세요.", ephemeral=True)
            return
        if room is None:
            await interaction.response.send_message(
                "통화방에 들어가 있을 때만 쓸 수 있어요. 잠든 사람이 있는 방에 들어간 뒤 눌러 주세요.", ephemeral=True)
            return
        if is_sleep_room(room.name) or _is_afk(room):
            await interaction.response.send_message("숙면방(잠수방)에서는 쓸 수 없어요.", ephemeral=True)
            return
        others = [m for m in room.members if not m.bot and m.id != interaction.user.id]
        if not others:
            await interaction.response.send_message(f"**{room.name}** 에 나 말고 다른 사람이 없어요.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🌙 **{room.name}** 에서 잠든 것 같은 사람을 골라 주세요.",
            view=PickSleeperView(cog, others), ephemeral=True)


class PickSleeperView(discord.ui.View):
    """같은 방 사람 목록(나만 보임). 최대 25명 — 선택 목록 한도예요."""

    def __init__(self, cog: "SleepRoom", members: list[discord.Member]):
        super().__init__(timeout=180)
        self.cog = cog
        members = sorted(members, key=lambda m: (not (m.voice and (m.voice.self_mute or m.voice.self_deaf)),
                                                 m.display_name))[:25]
        select = discord.ui.Select(
            placeholder="잠든 것 같은 사람",
            options=[discord.SelectOption(label=m.display_name[:100], value=str(m.id), description=_voice_tag(m.voice))
                     for m in members])
        select.callback = self._picked
        self.select = select
        self.add_item(select)

    async def _picked(self, interaction: discord.Interaction):
        # 🚨 DB 전에 먼저 응답(3초 토큰) — 목록을 지우고 '처리 중'으로 바꿔 둬요(두 번 못 누르게).
        try:
            await interaction.response.edit_message(content="🌙 알리는 중…", view=None)
        except discord.HTTPException:
            return
        member = interaction.guild.get_member(int(self.select.values[0])) if interaction.guild else None
        if member is None:
            reply = "그 사람을 찾지 못했어요. 이미 나갔을 수 있어요."
        else:
            reply = await self.cog._report(interaction.user, member)
        try:
            await interaction.edit_original_response(content=reply)
        except discord.HTTPException as error:
            log.info("🌙 신고 답장 실패 %s: %s", interaction.user.id, error)


def _panel_view() -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(SleepReportButton())
    return view


class SleepRoom(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # 같은 사람을 두 명이 동시에 신고하면 DM이 두 번 가지 않게(프로세스 하나라 이걸로 충분해요).
        self._report_lock = asyncio.Lock()

    async def cog_load(self):
        self.bot.add_dynamic_items(StillHereButton, SleepReportButton)
        self.kick_loop.start()

    async def cog_unload(self):
        self.kick_loop.cancel()

    # ------------------------------------------------------------------ 🌙 패널·신고

    async def panel(self, interaction: discord.Interaction):
        """`/패널 종류:sleep` — 이 채널에 🌙 잠든 사람 알리기 패널을 올려요."""
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("텍스트 채널에서 써주세요.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🌙 {channel.mention} 에 잠든 사람 알리기 패널을 올렸어요.\n"
            "-# 메시지를 **고정(핀)** 해두면 새로 온 사람도 바로 찾아요.", ephemeral=True)
        await channel.send(embed=panel_embed(), view=_panel_view())
        log.info("🌙 잠든 사람 알리기 패널 게시: 채널 %s", channel.id)

    async def _report(self, reporter: discord.Member, member: discord.Member) -> str:
        """신고를 처리하고 신고한 사람에게 보여 줄 글을 돌려줘요."""
        if member.bot:
            return "봇은 잠들지 않아요 🤖"
        if member.id == reporter.id:
            return "본인은 알릴 수 없어요. 잘 거면 😴 숙면방으로 가 주세요!"
        mine = getattr(getattr(reporter, "voice", None), "channel", None)
        theirs = getattr(getattr(member, "voice", None), "channel", None)
        if mine is None:
            return "통화방에 들어가 있을 때만 쓸 수 있어요."
        if theirs is None or theirs.id != mine.id:
            return f"**{member.display_name}**님은 지금 같은 통화방에 없어요. 같은 방에 있는 사람만 알릴 수 있어요."
        if is_sleep_room(theirs.name) or _is_afk(theirs):
            return "이미 숙면방(또는 잠수방)에 있어요."
        # 📺 화면 공유·카메라를 켠 채 잠드는 사람도 있어서 막지 않아요(12/22 기능추천방 건의로 뺌).
        wait = int(ANSWER_WAIT.total_seconds() // 60)
        now = datetime.now(timezone.utc)
        async with self._report_lock:
            doc = await sleep_room_store.watch_get(member.id)
            if doc and doc.get("asked_at"):
                left = ANSWER_WAIT - (now - _aware(doc["asked_at"]))
                mins = max(1, int(left.total_seconds() // 60) + 1)
                return f"이미 **{member.display_name}**님에게 물어보는 중이에요. 대답이 없으면 {mins}분 안에 숙면방으로 옮겨요."
            if doc and doc.get("cooldown_until") and _aware(doc["cooldown_until"]) > now:
                mins = int((_aware(doc["cooldown_until"]) - now).total_seconds() // 60) + 1
                return (f"**{member.display_name}**님은 방금 깨어 있다고 확인했어요. "
                        f"{mins}분 뒤에 다시 알릴 수 있어요.")
            text = (f"🌙 **{theirs.name}** 에 같이 있는 분이 주무시는 것 같다고 알려 줬어요. 아직 계세요?\n"
                    f"{wait}분 안에 **✅ 아직 있어요**를 안 누르면 😴 숙면방으로 옮겨 드려요.\n"
                    "-# 숙면방은 2시간 뒤 자동으로 나가져요(폰·컴퓨터 쉬게) · 깨어 있으면 다시 들어오면 돼요")
            msg = None
            try:
                msg = await member.send(text, view=_ask_view(member.id))
            except discord.HTTPException:
                try:   # DM을 막아 둔 사람 → 그 통화방 채팅에
                    msg = await theirs.send(f"{member.mention} " + text, view=_ask_view(member.id),
                                            allowed_mentions=discord.AllowedMentions(users=True, everyone=False,
                                                                                      roles=False))
                except discord.HTTPException as error:
                    log.warning("🌙 확인 메시지를 못 보냈어요 %s: %s", member.id, error)
            where = ("DM" if msg and isinstance(msg.channel, discord.DMChannel) else ("채널" if msg else "못 보냄"))
            report_id = await self._open_report(reporter, member, theirs, where)
            await sleep_room_store.watch_report(member.id, member.guild.id, theirs.id, reporter.id,
                                                msg.channel.id if msg else None, msg.id if msg else None,
                                                report_id)
        log.info("🌙 잠든 것 같아요: %s → %s ('%s', %s)", reporter.id, member.id, theirs.name, where)
        if msg is None:
            return (f"**{member.display_name}**님에게 알림을 못 보냈어요. "
                    f"{wait}분 동안 마이크를 만지지 않으면 그대로 😴 숙면방으로 옮겨요.")
        how = "DM으로" if where == "DM" else "이 통화방 채팅에"
        return (f"🌙 **{member.display_name}**님에게 {how} 확인 메시지를 보냈어요. "
                f"{wait}분 안에 대답이 없으면 😴 숙면방으로 옮겨요. (누가 알렸는지는 상대에게 안 알려요 · 기록은 운영진이 확인해요)")

    # ------------------------------------------------------------------ 🗂️ 신고 이력

    async def _open_report(self, reporter, member, room, delivered: str):
        """신고 한 건을 DB에 남기고 행정반에 글을 올려요. 실패해도 신고 자체는 계속돼요."""
        try:
            report_id = await sleep_room_store.report_add({
                "reporter_id": reporter.id, "target_id": member.id, "guild_id": member.guild.id,
                "channel_id": room.id, "channel_name": room.name, "delivered": delivered})
        except Exception:
            log.exception("🗂️ 신고 이력 저장 실패: %s → %s", reporter.id, member.id)
            return None
        rep = {"reporter_id": reporter.id, "target_id": member.id, "channel_name": room.name,
               "delivered": delivered, "at": datetime.now(timezone.utc), "result": None}
        try:
            total, awake = await sleep_room_store.report_stats(reporter.id, datetime.now(timezone.utc) - STATS_WINDOW)
            msg = await self.bot.get_partial_messageable(LOG_CHANNEL_ID).send(
                embed=log_embed(rep, total, awake), allowed_mentions=discord.AllowedMentions.none())
            await sleep_room_store.report_set(report_id, log_channel=LOG_CHANNEL_ID, log_message=msg.id)
        except Exception as error:
            log.warning("🗂️ 행정반 신고 기록 글 실패: %s", error)
        return report_id

    async def _close_report(self, doc: dict, result: str):
        """확인 결과를 이력에 적고 행정반 글을 고쳐요."""
        report_id = doc.get("report_id")
        if report_id is None:
            return
        try:
            rep = await sleep_room_store.report_set(report_id, result=result, done_at=datetime.now(timezone.utc))
            if not rep or not rep.get("log_message"):
                return
            total, awake = await sleep_room_store.report_stats(rep["reporter_id"],
                                                               datetime.now(timezone.utc) - STATS_WINDOW)
            ch = self.bot.get_partial_messageable(rep["log_channel"])
            await ch.get_partial_message(rep["log_message"]).edit(embed=log_embed(rep, total, awake))
        except Exception as error:
            log.warning("🗂️ 신고 결과 기록 실패 %s: %s", report_id, error)

    # ------------------------------------------------------------------ 이벤트

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState):
        if member.bot:
            return
        was, now = in_sleep_room(before), in_sleep_room(after)
        try:
            if now:
                await sleep_room_store.joined(member.id, member.guild.id, after.channel.id)
                if not was:
                    log.info("😴 숙면방 입장: %s ('%s')", member.id, after.channel.name)
            elif was:
                await sleep_room_store.left(member.id)
        except Exception:
            log.exception("😴 숙면방 기록 실패: %s", member.id)
        try:
            doc = await sleep_room_store.watch_get(member.id)
            if doc is None:
                return
            if after.channel is None or after.channel.id != doc.get("channel_id"):
                doc = await sleep_room_store.watch_stop(member.id)      # 나갔거나 다른 방 → 취소
                if doc and doc.get("asked_at"):
                    if doc.get("ask_message"):
                        await self._edit_ask(doc, "✅ 확인됐어요. 이 메시지는 무시해도 돼요.")
                    await self._close_report(doc, "cancelled")
            elif doc.get("asked_at") and _awake_signal(before, after):
                doc = await sleep_room_store.watch_awake(member.id, datetime.now(timezone.utc) + AWAKE_COOLDOWN)
                if doc:
                    log.info("🌙 계속 이용 확인(마이크 등): %s", member.id)
                    if doc.get("ask_message"):
                        await self._edit_ask(doc, "✅ 깨어 계신 걸 확인했어요. 이 메시지는 무시해도 돼요.")
                    await self._close_report(doc, "awake_voice")
        except Exception:
            log.exception("🌙 신고 기록 처리 실패: %s", member.id)

    async def _edit_ask(self, doc: dict, text: str):
        try:
            ch = self.bot.get_partial_messageable(doc["ask_channel"])
            await ch.get_partial_message(doc["ask_message"]).edit(content=text, view=None)
        except discord.HTTPException as error:
            log.info("🌙 확인 메시지 고치기 실패 %s: %s", doc["_id"], error)

    # ------------------------------------------------------------------ 켜질 때

    async def _sync_on_start(self):
        """재시작 사이에 들어오거나 나간 사람을 맞춰요."""
        present: set[int] = set()
        for guild in self.bot.guilds:
            for ch in guild.voice_channels:
                if not is_sleep_room(ch.name):
                    continue
                for m in ch.members:
                    if m.bot:
                        continue
                    present.add(m.id)
                    await sleep_room_store.joined(m.id, guild.id, ch.id)   # 이미 있으면 시각 유지
        for doc in await sleep_room_store.all_docs():
            if doc["_id"] not in present:
                await sleep_room_store.left(doc["_id"])
        kept = 0
        for doc in await sleep_room_store.watch_all():
            member = self._member(doc)
            room = getattr(getattr(member, "voice", None), "channel", None)
            if room is None or room.id != doc.get("channel_id"):   # 옛 '마이크 3시간' 문서도 여기서 지워져요
                await sleep_room_store.watch_stop(doc["_id"])
                if doc.get("asked_at"):
                    await self._close_report(doc, "cancelled")
            else:
                kept += 1
        log.info("😴 숙면방 맞추기: 숙면방 %d명 · 신고 확인 중 %d명", len(present), kept)

    # ------------------------------------------------------------------ 1분마다

    async def _kick_due(self):
        cutoff = datetime.now(timezone.utc) - SLEEP_LIMIT
        for doc in await sleep_room_store.due(cutoff):
            guild = self.bot.get_guild(doc.get("guild_id") or 0)
            member = guild.get_member(doc["_id"]) if guild else None
            if member is None or not in_sleep_room(member.voice):
                await sleep_room_store.left(doc["_id"])
                continue
            mins = int((datetime.now(timezone.utc) - _aware(doc["since"])).total_seconds() // 60)
            try:
                await member.move_to(None, reason=f"😴 숙면방 {SLEEP_LIMIT.seconds // 3600}시간 — 기기 쉬게 자동 퇴장")
                log.info("😴 숙면방 자동 퇴장: %s (%d분)", member.id, mins)
            except discord.HTTPException as error:
                log.warning("😴 숙면방 자동 퇴장 실패 %s: %s", member.id, error)
                continue   # 다음 분에 다시 시도해요
            await sleep_room_store.left(member.id)

    def _member(self, doc: dict) -> discord.Member | None:
        guild = self.bot.get_guild(doc.get("guild_id") or 0)
        return guild.get_member(doc["_id"]) if guild else None

    async def _move_due(self):
        """🌙 신고 뒤 10분 동안 대답이 없으면 숙면방으로."""
        for doc in await sleep_room_store.watch_move_due(datetime.now(timezone.utc) - ANSWER_WAIT):
            # 🚨 먼저 지워요 — 옮기면 voice 이벤트가 바로 와서 '확인됐어요'로 글을 덮어쓰니까요.
            doc = await sleep_room_store.watch_stop(doc["_id"])
            if doc is None:
                continue
            member = self._member(doc)
            room = getattr(getattr(member, "voice", None), "channel", None)
            if room is None or room.id != doc.get("channel_id") or is_sleep_room(room.name):
                await self._close_report(doc, "cancelled")
                continue
            target = sleep_room_of(member.guild)
            if target is None:
                log.warning("🌙 숙면방을 못 찾았어요 — 옮기지 않아요")
                await self._close_report(doc, "failed")
                continue
            try:
                await member.move_to(target, reason="🌙 잠든 것 같다는 알림 — 확인 대답이 없어 숙면방으로")
            except discord.HTTPException as error:
                log.warning("🌙 숙면방으로 옮기기 실패 %s: %s", member.id, error)
                await self._close_report(doc, "failed")
                continue
            log.info("🌙 숙면방으로 옮김: %s (신고 %s)", member.id, doc.get("reporter_id"))
            await self._close_report(doc, "moved")
            if doc.get("ask_message"):
                await self._edit_ask(doc, "😴 대답이 없어서 숙면방으로 옮겼어요. 깨어 있으면 원래 방으로 다시 들어가세요!")

    @tasks.loop(minutes=1)
    async def kick_loop(self):
        # 🚨 tasks.loop는 예외가 한 번 나면 멈춰요 — 단계마다 감싸요(한쪽 오류가 다른 쪽을 막지 않게).
        for step in (self._kick_due, self._move_due):
            try:
                await step()
            except Exception:
                log.exception("😴 숙면방 루프 오류 (%s)", step.__name__)

    @kick_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()
        try:
            await self._sync_on_start()
        except Exception:
            log.exception("😴 숙면방 맞추기 실패")


async def setup(bot: commands.Bot):
    await bot.add_cog(SleepRoom(bot))
