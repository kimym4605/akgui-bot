"""😴 숙면방 — 들어가서 **2시간**이 지나면 통화에서 자동으로 내보내요 (2026-12-15).

## 왜 (사용자)
"통화방에 들어와 있으면 핸드폰은 계속 켜져 있고, 컴퓨터도 자동으로 안 꺼지니까."
→ 잠든 사람의 기기가 쉴 수 있게 통화를 끊어 줘요.

## 마이크·헤드셋은 코드가 아니라 **채널 권한**이에요
숙면방 채널 권한에서 @everyone의 **말하기·방송**을 막았어요(서버 설정, 12/15).
🚨 봇이 서버 음소거/서버 헤드셋 끄기를 거는 방식은 **쓰지 않아요** — 서버 음소거는 방을 나가도
   안 풀려서, 봇이 재시작 중이면 다른 방에서도 말을 못 하는 사람이 생겨요(본인이 못 풀어요).
   채널 권한은 그 방 안에서만 걸리고 나가면 자동으로 풀려요. 아무도 말을 못 하니 들리는 것도 없어요.

## 동작
- 숙면방 판정은 `mission_store.is_sleep_room`(이름에 '숙면방') — 통화 시간 제외와 같은 기준.
- 들어오면 `sleep_room` 문서(처음 들어온 시각). 숙면방끼리 옮기면 시각 유지, 나가면 지움.
- 1분마다 `SLEEP_LIMIT` 넘은 사람을 `move_to(None)`으로 내보내요. 🔕 DM·멘션은 안 해요(깨우니까).
- 켜질 때 맞추기: 지금 숙면방에 있는데 문서가 없으면 지금 시각으로 넣고(재시작 사이에 들어온 사람),
  문서는 있는데 숙면방에 없으면 지워요.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from utils import sleep_room_store
from utils.mission_store import is_sleep_room

log = logging.getLogger(__name__)

SLEEP_LIMIT = timedelta(hours=2)   # 사용자 결정 2026-12-15


def in_sleep_room(state: discord.VoiceState | None) -> bool:
    return bool(state and state.channel and is_sleep_room(state.channel.name))


class SleepRoom(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.kick_loop.start()

    async def cog_unload(self):
        self.kick_loop.cancel()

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
        log.info("😴 숙면방 맞추기: 지금 %d명", len(present))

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

    @tasks.loop(minutes=1)
    async def kick_loop(self):
        # 🚨 tasks.loop는 예외가 한 번 나면 멈춰요 — 본문을 통째로 감싸요.
        try:
            await self._kick_due()
        except Exception:
            log.exception("😴 숙면방 루프 오류")

    @kick_loop.before_loop
    async def _before(self):
        await self.bot.wait_until_ready()
        try:
            await self._sync_on_start()
        except Exception:
            log.exception("😴 숙면방 맞추기 실패")


async def setup(bot: commands.Bot):
    await bot.add_cog(SleepRoom(bot))
