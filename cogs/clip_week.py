"""🎬 이주의 클립 — 클립방 🔥 투표를 기록하고, 일요일 22:00에 1~3등을 🏆 주간결산에 발표해요.

정한 값·두 번 지급 막기·코인을 결산 때 주는 이유는 `utils/clip_week.py` 맨 위에 있어요.

- 새 슬래시 명령어 없음(전역 100개 한도, 94/100 유지).
- 클립방은 **이름에 "클립"이 든 포럼 채널**로 찾아요(설정 `clip_forum_channel`이 있으면 그걸 우선).
- 봇이 켜질 때 클립방 포럼의 기본 반응이 비어 있으면 🔥로 맞춰요 — 글 목록에서 바로 누를 수 있게.
- 루프는 10분마다 "지난 마감이 아직 결산 안 됐나"를 봐요. 22:00 정각에 봇이 꺼져 있어도
  12시간 안에 켜지면 따라잡아요.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands, tasks

from utils import clip_week as cw
from utils import coin_wallet
from utils.channel_check import get_allowed_channel_id
from utils.settings_store import get_setting

log = logging.getLogger(__name__)

COLOR = discord.Color(0xFF6A3D)
CATCH_UP = timedelta(hours=12)


def find_forum(guild: discord.Guild) -> discord.ForumChannel | None:
    configured = get_setting("clip_forum_channel")
    if configured:
        ch = guild.get_channel(int(configured))
        if isinstance(ch, discord.ForumChannel):
            return ch
    for ch in guild.forums:
        if "클립" in ch.name:
            return ch
    return None


def _created(thread_id: int) -> datetime:
    return discord.utils.snowflake_time(thread_id)


class ClipWeek(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._locks: dict[int, asyncio.Lock] = {}
        self._tally_lock = asyncio.Lock()
        self.close_loop.start()

    async def cog_unload(self):
        self.close_loop.cancel()

    # ------------------------------------------------------------------
    # 🔥 투표 기록
    # ------------------------------------------------------------------
    async def _clip_thread(self, payload) -> discord.Thread | None:
        """반응이 클립방 글의 **첫 메시지**(= 클립 본문)에 달린 거면 그 스레드."""
        if payload.guild_id is None or str(payload.emoji) != cw.VOTE_EMOJI:
            return None
        if payload.message_id != payload.channel_id:   # 포럼 글 첫 메시지 id == 스레드 id
            return None
        guild = self.bot.get_guild(payload.guild_id)
        forum = find_forum(guild) if guild else None
        if forum is None:
            return None
        thread = guild.get_thread(payload.channel_id)
        if thread is None:
            try:
                thread = await self.bot.fetch_channel(payload.channel_id)
            except discord.HTTPException:
                return None
        if not isinstance(thread, discord.Thread) or thread.parent_id != forum.id:
            return None
        return thread

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if payload.member is not None and payload.member.bot:
            return
        thread = await self._clip_thread(payload)
        if thread is None or payload.user_id == thread.owner_id:
            return
        now = datetime.now(timezone.utc)
        end = cw.period_end(now)
        # 이번 주에 올라온 클립에만 코인 대상 기록을 남겨요(지난 클립 몰아 누르기 방지).
        if _created(thread.id) < cw.period_start(end):
            return
        lock = self._locks.setdefault(payload.user_id, asyncio.Lock())
        async with lock:   # 하루 3개 상한을 세는 사이에 두 표가 동시에 끼어들지 않게
            try:
                eligible = await cw.record_vote(thread.id, payload.user_id,
                                                cw.period_key(end), cw.day_key(now))
            except Exception:  # noqa: BLE001
                log.warning("🎬 투표 기록 실패", exc_info=True)
                return
        if eligible is not None:
            log.info("🎬 투표: %s → %s (%s)", payload.user_id, thread.id,
                     "코인 대상" if eligible else "오늘 상한 넘음")

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        thread = await self._clip_thread(payload)
        if thread is None:
            return
        try:
            await cw.remove_vote(thread.id, payload.user_id)
        except Exception:  # noqa: BLE001
            log.warning("🎬 투표 취소 기록 실패", exc_info=True)

    # ------------------------------------------------------------------
    # 기본 반응 🔥
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            forum = find_forum(guild)
            if forum is None or forum.default_reaction_emoji is not None:
                continue
            try:
                await forum.edit(default_reaction_emoji=cw.VOTE_EMOJI)
                log.info("🎬 %s 기본 반응을 🔥로 맞췄어요", forum.name)
            except discord.HTTPException:
                log.info("🎬 클립방 기본 반응을 바꿀 권한이 없어요 (guild=%s)", guild.id)

    # ------------------------------------------------------------------
    # 결산
    # ------------------------------------------------------------------
    async def _collect(self, forum: discord.ForumChannel, start: datetime, end: datetime) -> list[cw.Clip]:
        threads: dict[int, discord.Thread] = {t.id: t for t in forum.threads}
        try:
            async for t in forum.archived_threads(limit=100):
                threads.setdefault(t.id, t)
        except discord.HTTPException:
            log.warning("🎬 보관된 클립 글을 못 읽었어요", exc_info=True)
        bot_ids = {m.id for m in forum.guild.members if m.bot}
        clips = []
        for t in threads.values():
            if not (start <= _created(t.id) < end):
                continue
            try:
                msg = await t.fetch_message(t.id)
            except discord.HTTPException:
                continue   # 첫 글이 지워진 클립
            voters: set[int] = set()
            for r in msg.reactions:
                if str(r.emoji) == cw.VOTE_EMOJI:
                    voters = {u.id async for u in r.users(limit=None)}
            clips.append(cw.Clip(t.id, t.owner_id, t.name, _created(t.id),
                                 cw.clean_voters(voters, t.owner_id, bot_ids)))
        return clips

    async def _pay_voters(self, period: str, clips: list[cw.Clip]) -> tuple[int, int]:
        """결산 순간에도 🔥가 남아 있는 코인 대상 표만 1코인씩. (사람 수, 총 코인)"""
        alive = {c.thread: c.voters for c in clips}
        per_user: Counter = Counter()
        for v in await cw.eligible_votes(period):
            if v["user"] not in alive.get(v["thread"], set()):
                continue
            if await cw.claim_vote(v["_id"]):
                per_user[v["user"]] += 1
        for uid, n in per_user.items():
            try:
                await coin_wallet.add(uid, n, reason=f"{cw.REASON_VOTE}:{period}")
            except Exception:  # noqa: BLE001
                log.exception("🎬 투표 코인 지급 실패 (user=%s, %d코인)", uid, n)
        return len(per_user), sum(per_user.values())

    async def _hand_over_role(self, guild: discord.Guild, winner: discord.Member) -> None:
        role = discord.utils.find(lambda r: r.name == cw.ROLE_NAME, guild.roles)
        try:
            if role is None:
                # 🚨 위치는 안 건드려요(`role.edit(position=)` 금지 — CLAUDE.md).
                role = await guild.create_role(name=cw.ROLE_NAME, color=COLOR, hoist=True,
                                               mentionable=False, reason="이주의 클립 역할 자동 생성")
            for m in list(role.members):   # 먼저 회수 — 중간 실패 시 두 명이 달고 있지 않게
                if m.id != winner.id:
                    await m.remove_roles(role, reason="이주의 클립 교체")
            if role not in winner.roles:
                await winner.add_roles(role, reason="이주의 클립 선정")
        except discord.HTTPException:
            log.info("🎬 역할 권한이 없어요 (guild=%s)", guild.id)

    async def tally(self, guild: discord.Guild, end: datetime) -> str:
        period = cw.period_key(end)
        state = await cw.ensure_week(period)
        if state.get("closed"):
            return f"{period}은 이미 결산했어요."
        forum = find_forum(guild)
        if forum is None:
            return "클립방 포럼을 못 찾았어요."
        start = cw.period_start(end)
        clips = await self._collect(forum, start, end)
        top = cw.rank(clips, is_member=lambda uid: guild.get_member(uid) is not None)
        voters, vote_coins = await self._pay_voters(period, clips)

        for place, clip in enumerate(top):
            prize = cw.PRIZES[place]
            if await cw.claim_prize(period, clip.author):
                try:
                    await coin_wallet.add(clip.author, prize, reason=f"{cw.REASON_PRIZE}:{period}:{place + 1}등")
                except Exception:  # noqa: BLE001
                    log.exception("🎬 등수 코인 지급 실패 (user=%s)", clip.author)
        winner = guild.get_member(top[0].author) if top else None
        if winner is not None:
            await self._hand_over_role(guild, winner)

        channel_id = get_allowed_channel_id("weekly", "WEEKLY_CHANNEL_ID", fallback_group="profile")
        channel = guild.get_channel(channel_id) if channel_id else None
        msg_id = None
        if channel is not None and (top or clips):
            embed = self.build_embed(guild, end, clips, top, voters, vote_coins)
            sent = await channel.send(content=f"🎉 {winner.mention}" if winner else None, embed=embed)
            msg_id = sent.id
        if top:
            try:   # 1등 글에도 축하 한 줄
                t = guild.get_thread(top[0].thread) or await self.bot.fetch_channel(top[0].thread)
                await t.send(f"🏆 이 클립이 **이주의 클립**({cw.period_label(end)})에 뽑혔어요! 🔥 {top[0].score}표")
            except discord.HTTPException:
                pass

        await cw.close_week(period, {
            "ranking": [{"thread": c.thread, "author": c.author, "score": c.score, "title": c.title} for c in top],
            "winner": top[0].author if top else None,
            "clips": len(clips), "voters": voters, "vote_coins": vote_coins, "msg": msg_id,
        })
        return (f"{period}: 클립 {len(clips)}개, 1등 {top[0].title if top else '없음'}, "
                f"투표 코인 {voters}명 {vote_coins}개")

    def build_embed(self, guild, end, clips, top, voters, vote_coins) -> discord.Embed:
        em = discord.Embed(title=f"🎬 이주의 클립 · {cw.period_label(end)}", color=COLOR)
        if not top:
            em.description = (f"이번 주 클립 {len(clips)}개에 🔥 투표가 없어서 쉬어요.\n"
                              f"-# 클립방 글에 🔥를 누르면 투표돼요 · 누른 사람도 1코인")
            return em
        medals = ("🥇", "🥈", "🥉")
        lines = []
        for i, c in enumerate(top):
            m = guild.get_member(c.author)
            who = m.mention if m else "(나간 사람)"
            lines.append(f"{medals[i]} **[{c.title}](https://discord.com/channels/{guild.id}/{c.thread})** "
                         f"— {who} · 🔥 **{c.score}** · +{cw.PRIZES[i]}코인")
        em.description = "\n".join(lines)
        em.add_field(name="투표 보상",
                     value=f"🔥 투표한 **{voters}명**에게 총 **{vote_coins}코인**을 줬어요",
                     inline=False)
        em.add_field(name="어떻게 하나요",
                     value=(f"`🎬｜클립방`에 클립을 올리고, 마음에 드는 클립에 🔥를 눌러요.\n"
                            f"누른 사람도 클립 하나당 1코인(하루 {cw.DAILY_VOTE_CAP}코인까지) · "
                            f"매주 일요일 밤 10시 마감"),
                     inline=False)
        em.set_footer(text=f"1등은 {cw.ROLE_NAME} 역할을 다음 주 1등이 나올 때까지 달아요")
        return em

    @tasks.loop(minutes=10)
    async def close_loop(self):
        now = datetime.now(timezone.utc)
        end = cw.last_closed(now)
        if end < cw.FIRST_CLOSE or now - end > CATCH_UP:
            return
        async with self._tally_lock:
            state = await cw.get_week(cw.period_key(end))
            if state and state.get("closed"):
                return
            for guild in self.bot.guilds:
                if find_forum(guild) is None:
                    continue
                try:
                    log.info("🎬 이주의 클립: %s", await self.tally(guild, end))
                except Exception:  # noqa: BLE001
                    log.warning("🎬 이주의 클립 결산 실패 (guild=%s)", guild.id, exc_info=True)

    @close_loop.before_loop
    async def before_close(self):
        await self.bot.wait_until_ready()

    @close_loop.error
    async def close_error(self, exc: BaseException):
        """🚨 이게 없으면 루프가 영구 정지해요."""
        log.error("🎬 이주의 클립 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.close_loop.restart()


async def setup(bot: commands.Bot):
    await bot.add_cog(ClipWeek(bot))
