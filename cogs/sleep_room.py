"""😴 숙면방 — 들어가서 **2시간**이 지나면 통화에서 자동으로 내보내요 (2026-12-15).
🌙 그리고 **다른 방에서 잠든 사람**을 찾아 숙면방으로 옮겨요 (같은 날).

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

## 🌙 다른 방에서 잠든 사람 (사용자 결정)
- 숙면방이 아닌 통화방에서 **마이크(또는 헤드셋)를 끈 채 `QUIET_LIMIT`(3시간)** → DM으로
  "아직 계세요?" + ✅ 버튼. DM이 막혀 있으면 그 통화방 채팅에 멘션으로.
- `ANSWER_WAIT`(10분) 안에 안 누르면 **숙면방으로 옮겨요** → 그 뒤는 숙면방 2시간 규칙.
  ⭐ 흐름을 "누르면 옮김"이 아니라 **"안 누르면 옮김"** 으로 한 이유: 자는 사람은 못 눌러요.
  잘못 잡혀도 깨어 있으면 다시 들어가면 그만이라(사용자) 기준을 느슨하게 둬도 괜찮아요.
- 화면 공유·카메라를 켠 사람은 깨어 있는 게 확실해서 안 셈. 마이크를 켜면 처음부터 다시.
- ✅ 누르면 다시 3시간을 세요. 본인만 누를 수 있어요.
- Presence Intent(자리 비움·게임 중)는 안 써요 — 포털에서 안 켠 채 코드에 넣으면 봇이 접속을 못 해요.

## 켜질 때 맞추기
지금 숙면방에 있는데 문서가 없으면 지금 시각으로 넣고(재시작 사이에 들어온 사람), 문서는 있는데
숙면방에 없으면 지워요. 🌙 쪽도 같아요(마이크 끈 사람은 넣고, 아닌 사람 문서는 지움).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from utils import sleep_room_store
from utils.interaction_ack import ack
from utils.mission_store import is_sleep_room

log = logging.getLogger(__name__)

SLEEP_LIMIT = timedelta(hours=2)    # 사용자 결정 2026-12-15
QUIET_LIMIT = timedelta(hours=3)    # 사용자: "3~4시간" → 3시간
ANSWER_WAIT = timedelta(minutes=10)


def in_sleep_room(state: discord.VoiceState | None) -> bool:
    return bool(state and state.channel and is_sleep_room(state.channel.name))


def is_quiet(state: discord.VoiceState | None) -> bool:
    """숙면방 밖 통화방에서 마이크(또는 헤드셋)를 끄고, 화면 공유·카메라는 안 켠 상태."""
    if not state or not state.channel or is_sleep_room(state.channel.name):
        return False
    afk = getattr(getattr(state.channel, "guild", None), "afk_channel", None)
    if afk is not None and afk.id == state.channel.id:
        return False
    if getattr(state, "self_stream", False) or getattr(state, "self_video", False):
        return False
    return bool(getattr(state, "self_mute", False) or getattr(state, "self_deaf", False))


def sleep_room_of(guild: discord.Guild) -> discord.VoiceChannel | None:
    return next((c for c in guild.voice_channels if is_sleep_room(c.name)), None)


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
        doc = await sleep_room_store.watch_snooze(self.uid)
        text = (f"✅ 확인했어요! 계속 이용하세요. ({int(QUIET_LIMIT.total_seconds() // 3600)}시간 뒤에 다시 물어볼 수 있어요)"
                if doc else "✅ 이미 처리됐어요. 이 메시지는 무시해도 돼요.")
        try:
            await interaction.edit_original_response(content=text, view=None)
        except discord.HTTPException as error:
            log.info("🌙 확인 글 고치기 실패 %s: %s", self.uid, error)
        if doc:
            log.info("🌙 계속 이용 확인: %s", self.uid)


def _ask_view(uid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(StillHereButton(uid))
    return view


class SleepRoom(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(StillHereButton)
        self.kick_loop.start()

    async def cog_unload(self):
        self.kick_loop.cancel()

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
            if is_quiet(after):
                await sleep_room_store.watch_start(member.id, member.guild.id)   # 이미 있으면 시각 유지
            else:
                doc = await sleep_room_store.watch_stop(member.id)
                if doc and doc.get("ask_message"):
                    await self._edit_ask(doc, "✅ 확인됐어요. 이 메시지는 무시해도 돼요.")
        except Exception:
            log.exception("🌙 마이크 꺼짐 기록 실패: %s", member.id)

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
        quiet: set[int] = set()
        for guild in self.bot.guilds:
            for ch in guild.voice_channels:
                for m in ch.members:
                    if m.bot:
                        continue
                    if is_sleep_room(ch.name):
                        present.add(m.id)
                        await sleep_room_store.joined(m.id, guild.id, ch.id)   # 이미 있으면 시각 유지
                    elif is_quiet(m.voice):
                        quiet.add(m.id)
                        await sleep_room_store.watch_start(m.id, guild.id)
        for doc in await sleep_room_store.all_docs():
            if doc["_id"] not in present:
                await sleep_room_store.left(doc["_id"])
        for doc in await sleep_room_store.watch_all():
            if doc["_id"] not in quiet:
                await sleep_room_store.watch_stop(doc["_id"])
        log.info("😴 숙면방 맞추기: 숙면방 %d명 · 마이크 끈 사람 %d명", len(present), len(quiet))

    # ------------------------------------------------------------------ 1분마다

    async def _kick_due(self):
        cutoff = datetime.now(timezone.utc) - SLEEP_LIMIT
        for doc in await sleep_room_store.due(cutoff):
            guild = self.bot.get_guild(doc.get("guild_id") or 0)
            member = guild.get_member(doc["_id"]) if guild else None
            if member is None or not in_sleep_room(member.voice):
                await sleep_room_store.left(doc["_id"])
                continue
            since = doc["since"]
            if since.tzinfo is None:   # pymongo는 시간대 없는 UTC를 돌려줘요
                since = since.replace(tzinfo=timezone.utc)
            mins = int((datetime.now(timezone.utc) - since).total_seconds() // 60)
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

    async def _ask_due(self):
        """🌙 마이크를 끈 채 3시간 → "아직 계세요?" """
        for doc in await sleep_room_store.watch_ask_due(datetime.now(timezone.utc) - QUIET_LIMIT):
            member = self._member(doc)
            if member is None or not is_quiet(member.voice):
                await sleep_room_store.watch_stop(doc["_id"])
                continue
            room = member.voice.channel
            hours = int(QUIET_LIMIT.total_seconds() // 3600)
            wait = int(ANSWER_WAIT.total_seconds() // 60)
            text = (f"🌙 **{room.name}** 에서 마이크를 끈 채 {hours}시간이 지났어요. 아직 계세요?\n"
                    f"{wait}분 안에 **✅ 아직 있어요**를 안 누르면 😴 숙면방으로 옮겨 드려요.\n"
                    "-# 숙면방은 2시간 뒤 자동으로 나가져요(폰·컴퓨터 쉬게) · 깨어 있으면 다시 들어오면 돼요")
            msg = None
            try:
                msg = await member.send(text, view=_ask_view(member.id))
            except discord.HTTPException:
                try:   # DM을 막아 둔 사람 → 그 통화방 채팅에
                    msg = await room.send(f"{member.mention} " + text, view=_ask_view(member.id),
                                          allowed_mentions=discord.AllowedMentions(users=True, everyone=False,
                                                                                    roles=False))
                except discord.HTTPException as error:
                    log.warning("🌙 확인 메시지를 못 보냈어요 %s: %s", member.id, error)
            await sleep_room_store.watch_asked(member.id, msg.channel.id if msg else None,
                                               msg.id if msg else None)
            log.info("🌙 확인 메시지: %s ('%s', %s)", member.id, room.name,
                     "DM" if msg and isinstance(msg.channel, discord.DMChannel) else ("채널" if msg else "못 보냄"))

    async def _move_due(self):
        """🌙 10분 동안 대답이 없으면 숙면방으로."""
        for doc in await sleep_room_store.watch_move_due(datetime.now(timezone.utc) - ANSWER_WAIT):
            # 🚨 먼저 지워요 — 옮기면 voice 이벤트가 바로 와서 '확인됐어요'로 글을 덮어쓰니까요.
            doc = await sleep_room_store.watch_stop(doc["_id"])
            if doc is None:
                continue
            member = self._member(doc)
            if member is None or not is_quiet(member.voice):
                continue
            target = sleep_room_of(member.guild)
            if target is None:
                log.warning("🌙 숙면방을 못 찾았어요 — 옮기지 않아요")
                continue
            try:
                await member.move_to(target, reason="🌙 마이크 끈 채 오래 — 확인 대답이 없어 숙면방으로")
            except discord.HTTPException as error:
                log.warning("🌙 숙면방으로 옮기기 실패 %s: %s", member.id, error)
                continue
            log.info("🌙 숙면방으로 옮김: %s", member.id)
            if doc.get("ask_message"):
                await self._edit_ask(doc, "😴 대답이 없어서 숙면방으로 옮겼어요. 깨어 있으면 원래 방으로 다시 들어가세요!")

    @tasks.loop(minutes=1)
    async def kick_loop(self):
        # 🚨 tasks.loop는 예외가 한 번 나면 멈춰요 — 단계마다 감싸요(한쪽 오류가 다른 쪽을 막지 않게).
        for step in (self._kick_due, self._move_due, self._ask_due):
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
