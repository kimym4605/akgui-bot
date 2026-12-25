"""🚪 서버를 나간 사람을 🛡️｜방장-매니저에 알려요 (명령어 없음).

## 왜 (2026-12-26, 방장 요청)

"누가 나갔는지 확인이 안 된다" — 디스코드에는 나간 사람 알림이 없어요. 그래서 누가 나가면
별명·계정·있던 기간·역할을 운영진 채널에 **무음으로** 한 줄 남겨요. 추방·차단이면 감사
로그에서 처리한 사람과 사유를 찾아 같이 적어요.

## 언제 알리나

- 나가는 순간: `on_raw_member_remove` (탈퇴·추방·차단 모두 여기로 와요).
  🚨 `on_member_remove`는 **캐시에 있던 사람만** 불러요. raw 쪽을 써야 안 빠져요.
- 봇이 못 본 사이: 봇이 켜지거나 다시 붙을 때(`on_ready`) DB 명단과 서버를 비교해요.
  🚨 캐시가 덜 찬 채로 비교하면 멀쩡한 사람이 '나감'으로 나와요. 그래서 한 명씩
  `fetch_member`로 **정말 없는지** 확인한 뒤에만 알려요.

글 모양과 명단 저장은 `utils/member_leave.py`.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands

from utils import member_leave, ops_alert

log = logging.getLogger(__name__)

# 🛡️｜방장-매니저 (cogs/anti_spam.py의 알림 채널과 같은 곳). 바꾸려면 Fly secret으로 덮어써요.
DEFAULT_CHANNEL_ID = 1495602706847502387

AUDIT_WAIT = 2.0      # 감사 로그가 이벤트보다 조금 늦게 생겨요
AUDIT_WINDOW = 30.0   # 이 안에 생긴 추방·차단 기록만 이번 일로 봐요
AUDIT_LIMIT = 10
OFFLINE_MAX = 20      # 한 번에 뒤늦게 알릴 최대 인원 (남은 사람은 다음에)
OFFLINE_GAP = 1.0
DEDUP_SECONDS = 60.0  # 같은 사람을 두 경로(나가는 순간·명단 비교)가 겹쳐 알리지 않게


def _channel_id() -> int:
    raw = os.getenv("MEMBER_LEAVE_CHANNEL_ID", "").strip()
    return int(raw) if raw.isdigit() else DEFAULT_CHANNEL_ID


class MemberLeave(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # 🚨 알림·명단 지우기는 이 잠금 안에서만 해요. 명단을 맞추는 도중에 누가 나가면
        #    "지웠는데 다시 써넣어서" 다음에 또 알리게 돼요.
        self._sync_lock = asyncio.Lock()
        self._handling: set[int] = set()      # 나가는 순간 처리 중인 사람
        self._done: dict[int, float] = {}     # 방금 알린 사람 → 알린 시각(monotonic)

    def _just_announced(self, uid: int) -> bool:
        at = self._done.get(uid)
        return at is not None and time.monotonic() - at < DEDUP_SECONDS

    # ── 감사 로그 ────────────────────────────────────────────────────
    async def _audit_entries(self, guild) -> list[dict]:
        """최근 추방·차단 기록. 못 읽으면 빈 목록(= 스스로 나간 것으로 적어요)."""
        out: list[dict] = []
        try:
            for action, kind in ((discord.AuditLogAction.ban, "ban"),
                                 (discord.AuditLogAction.kick, "kick")):
                async for e in guild.audit_logs(limit=AUDIT_LIMIT, action=action):
                    by = getattr(e.user, "display_name", None) or (str(e.user) if e.user else None)
                    out.append({"kind": kind, "target_id": getattr(e.target, "id", None),
                                "at": e.created_at, "by": by, "reason": e.reason})
        except discord.HTTPException as e:
            log.info("🚪 감사 로그를 못 읽었어요 — 추방·차단 구분 없이 알려요 (%s)", e)
        return out

    # ── 알림 ─────────────────────────────────────────────────────────
    async def _announce(self, guild, entry: dict, avatar: str | None = None) -> bool:
        channel = guild.get_channel(_channel_id())
        if channel is None:
            log.warning("🚪 알림 채널(%s)을 못 찾았어요.", _channel_id())
            return False

        c = member_leave.card(entry, getattr(guild, "member_count", None))
        embed = discord.Embed(title=c["title"], description=c["description"],
                              color=c["color"], timestamp=entry["at"])
        for name, value in c["fields"]:
            embed.add_field(name=name, value=value, inline=name in ("처리한 사람", "서버 인원"))
        embed.set_footer(text=c["footer"])
        if avatar:
            embed.set_thumbnail(url=avatar)
        try:
            # silent = 알림 소리·푸시 없이. 기록용이라 울릴 일이 아니에요.
            await channel.send(embed=embed, silent=True,
                               allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("🚪 나간 사람 알림 전송 실패 (user=%s): %s", entry["uid"], e)
            return False

        self._done[int(entry["uid"])] = time.monotonic()
        log.info("🚪 서버 나감 알림: %s (%s, %s%s)", entry["uid"], entry.get("name"),
                 entry.get("kind"), ", 뒤늦게" if entry.get("offline") else "")
        # 🚨 알림이 올라간 **뒤에만** 기록하고 명단에서 지워요. 실패했으면 명단에 남아서
        #    다음에 붙을 때 다시 알려요.
        try:
            await member_leave.record(entry)
            await member_leave.forget(entry["uid"])
        except Exception:  # noqa: BLE001 — 알림은 이미 올라갔어요
            log.warning("🚪 나간 기록 저장 실패 (user=%s)", entry["uid"], exc_info=True)
        return True

    # ── 나가는 순간 ──────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent):
        guild = ops_alert.home_guild(self.bot)
        if guild is None or payload.guild_id != guild.id:
            return
        try:
            await self.handle_leave(guild, payload.user)
        except Exception:  # noqa: BLE001 — 알림 때문에 다른 이벤트가 깨지면 안 돼요
            log.warning("🚪 나간 사람 알림 실패 (user=%s)", getattr(payload.user, "id", "?"),
                        exc_info=True)

    async def handle_leave(self, guild, user) -> bool:
        if user.id in self._handling or self._just_announced(user.id):
            return False
        self._handling.add(user.id)
        try:
            return await self._handle_leave(guild, user)
        finally:
            self._handling.discard(user.id)

    async def _handle_leave(self, guild, user) -> bool:
        now = datetime.now(timezone.utc)
        if getattr(user, "joined_at", None) is not None or getattr(user, "roles", None):
            snap = member_leave.snapshot(user)   # 캐시에 있던 멤버 — 별명·역할을 그대로 알아요
        else:
            # 캐시에 없던 사람은 계정 정보만 와요. 별명·역할·들어온 날은 명단에서 꺼내요.
            saved = await member_leave.lookup(user.id) or {}
            snap = {"_id": str(user.id),
                    "name": saved.get("name") or getattr(user, "global_name", None) or user.name,
                    "account": user.name, "bot": bool(getattr(user, "bot", False)),
                    "joined_at": saved.get("joined_at"), "roles": saved.get("roles") or []}

        if AUDIT_WAIT:
            await asyncio.sleep(AUDIT_WAIT)
        kind, by, reason = member_leave.pick_reason(
            await self._audit_entries(guild), user.id, now - timedelta(seconds=AUDIT_WINDOW))

        entry = {"uid": str(user.id), "name": snap["name"], "account": snap["account"],
                 "bot": snap["bot"], "joined_at": snap["joined_at"], "roles": snap["roles"],
                 "kind": kind, "by": by, "reason": reason, "at": now, "offline": False}
        avatar = getattr(getattr(user, "display_avatar", None), "url", None)
        async with self._sync_lock:
            if self._just_announced(user.id):   # 기다리는 사이 명단 비교가 먼저 알렸어요
                return False
            return await self._announce(guild, entry, avatar)

    # ── 들어온 사람은 명단에 ─────────────────────────────────────────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = ops_alert.home_guild(self.bot)
        if guild is None or member.guild.id != guild.id:
            return
        self._done.pop(member.id, None)   # 다시 들어왔으니, 또 나가면 또 알려요
        try:
            await member_leave.remember(member_leave.snapshot(member))
        except Exception:  # noqa: BLE001 — 다음에 붙을 때 명단을 다시 맞춰요
            log.warning("🚪 멤버 명단에 추가 실패 (user=%s)", member.id, exc_info=True)

    # ── 봇이 못 본 사이 ──────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_ready(self):
        try:
            await self.sync()
        except Exception:  # noqa: BLE001 — 다음에 붙을 때 다시 해 봐요
            log.warning("🚪 멤버 명단 맞추기 실패", exc_info=True)

    async def _really_gone(self, guild, uid: int) -> bool:
        """디스코드에 직접 물어서 정말 없는 사람만 True. 모르겠으면 False(다음에 다시 봐요)."""
        try:
            await guild.fetch_member(uid)
        except discord.NotFound:
            return True
        except discord.HTTPException:
            return False
        return False

    async def sync(self) -> int:
        """명단을 지금 서버와 맞추고, 못 본 사이 나간 사람을 알려요. 알린 사람 수를 돌려줘요."""
        guild = ops_alert.home_guild(self.bot)
        if guild is None:
            return 0
        async with self._sync_lock:
            if not guild.chunked:
                try:
                    await guild.chunk()
                except Exception:  # noqa: BLE001
                    log.warning("🚪 멤버 목록을 다 못 받아서 명단 맞추기를 건너뛰어요", exc_info=True)
                    return 0
            current = [member_leave.snapshot(m) for m in guild.members]
            if not current:
                return 0
            gone = await member_leave.sync_roster(current)
            if not gone:
                return 0
            if len(gone) > OFFLINE_MAX:
                log.warning("🚪 명단에서 사라진 사람이 %d명이에요 — 이번엔 %d명만 알려요",
                            len(gone), OFFLINE_MAX)
                gone = gone[:OFFLINE_MAX]

            entries = await self._audit_entries(guild)
            now = datetime.now(timezone.utc)
            sent = 0
            for doc in gone:
                uid = int(doc["_id"])
                if uid in self._handling or self._just_announced(uid):
                    continue   # 나가는 순간 쪽에서 이미 알렸거나 알리는 중이에요
                if not await self._really_gone(guild, uid):
                    continue
                # 마지막으로 본 뒤에 생긴 추방·차단 기록만 이 사람 것으로 봐요.
                since = doc.get("seen_at") or (now - timedelta(days=1))
                kind, by, reason = member_leave.pick_reason(entries, uid, since)
                entry = {"uid": str(uid), "name": doc.get("name"), "account": doc.get("account"),
                         "bot": bool(doc.get("bot")), "joined_at": doc.get("joined_at"),
                         "roles": doc.get("roles") or [], "kind": kind, "by": by,
                         "reason": reason, "at": now, "offline": True}
                if await self._announce(guild, entry):
                    sent += 1
                    await asyncio.sleep(OFFLINE_GAP)
            return sent


async def setup(bot: commands.Bot):
    await bot.add_cog(MemberLeave(bot))
