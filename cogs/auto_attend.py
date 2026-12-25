"""🤖 서버 주인 전용 자동 출석 — 자정이 지나면 봇이 `/출석`을 대신 해 줘요.

## 왜 (2026-12-25)

방장이 연속 121일을 **8분 차이**로 놓쳤어요(12/24 출석 없음 → 12/25 00:08 출석). 밤 10시
리마인더 DM은 정상으로 갔는데도요. 그날은 🧊 보호권 소급 경로로 되살렸고, 방장이
"12시가 지날 때마다 자동으로 출석해 주는 기능을 내 전용으로" 만들어 달라고 했어요.

## 🚨 서버 주인 한 사람만이에요

대상은 `guild.owner_id` 하나예요. 설정·명령어·상점 품목으로 열지 않았어요 — 누구나 쓸 수
있으면 연속 출석 순위와 🧊 보호권이 무의미해져요.
방장이 "자동 출석은 나만 사용하는 것"이라고 못 박았어요(2026-12-25). 다른 사람에게 넓히자고
제안하지 말고, 공지·패치노트·봇 사용법에도 적지 마세요.

## `/출석`과 똑같이 처리해요

`attend_service.attend`(코인·연속·보호권·🏷️ 서버 태그) → 📅 출석 미션 → 📆 출석 메달 역할.
빠지는 건 **채널에 올라가는 출석 메시지와 도장 연출**뿐이에요. 대신 방장 DM으로 한 줄을
**알림 소리 없이** 남겨요(자정마다 울리면 안 되니까요).

## 자정에 봇이 꺼져 있었을 수 있어요

배포·재시작이 자정에 걸리면 그 한 번을 놓쳐요. 그래서 하루에 여러 번 보고(이미 출석했으면
아무것도 안 해요), 켜질 때도 한 번 봐요.
"""
from __future__ import annotations

import datetime
import logging

import discord
from discord.ext import commands, tasks

from cogs import mission
from utils import attend_service, attend_tier, ops_alert

log = logging.getLogger(__name__)

KST = datetime.timezone(datetime.timedelta(hours=9))


def _at(hour: int, minute: int = 0, second: int = 0) -> datetime.time:
    return datetime.time(hour=hour, minute=minute, second=second, tzinfo=KST)


# 첫 줄이 본 실행이에요. 🚨 00:00:00 정각에 두지 마세요 — 루프가 조금만 일찍 깨어나도 아직
# '어제'라서 "이미 출석함"으로 넘어가요. 나머지는 실패했거나 꺼져 있었을 때를 위한 다시 보기예요.
RUN_AT = [_at(0, 0, 5), _at(0, 10), _at(1), _at(9), _at(18), _at(23, 30)]


def receipt(info: dict, new_badge: str | None = None, medal: str = "🏅") -> str:
    """방장 DM에 남기는 한 줄. `/출석` 응답에서 꼭 알아야 하는 것만 추렸어요."""
    text = (f"📆 **자동 출석 완료** · 🔥 연속 **{int(info.get('streak') or 0)}일째** · "
            f"악귀코인 **+{int(info.get('coinGain') or 0)}개** (보유 {int(info.get('coin') or 0)}개)")
    if new_badge:
        text += f"\n{medal} 출석 메달이 **{new_badge}**(으)로 올랐어요!"
    if info.get("usedProtect"):
        text += "\n🧊 어제 빠진 날은 출석 보호권으로 메웠어요."
    elif info.get("brokenPrev"):
        # 봇이 하루 종일 꺼져 있었을 때만 생겨요. 그날 안에 사야 되살아나니 꼭 알려요.
        text += (f"\n💔 어제 출석이 비어서 연속 **{info['brokenPrev']}일**이 끊겼어요. "
                 "**오늘 안에** `/악귀상점`에서 🧊 출석 보호권을 사면 바로 되살아나요.")
    return text


class AutoAttend(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.auto_loop.start()

    async def cog_unload(self):
        self.auto_loop.cancel()

    async def _owner_member(self, guild) -> "discord.Member | None":
        """서버 주인을 **방금 값으로** 가져와요. 🏷️ 서버 태그·🔞 역할을 여기서 읽는데,
        캐시는 낡았을 수 있어요. 디스코드가 느리면 캐시로 대신해요."""
        try:
            return await guild.fetch_member(guild.owner_id)
        except discord.HTTPException:
            return guild.get_member(guild.owner_id)

    async def run_once(self) -> dict | None:
        """오늘 출석이 아직이면 대신 해요. 출석시켰으면 그 정보, 할 일이 없었으면 None."""
        guild = ops_alert.home_guild(self.bot)
        if guild is None or not guild.owner_id:
            return None
        uid = guild.owner_id

        if (await attend_service.status(uid))["done_today"]:
            return None

        # ⚠️ 멤버를 못 찾으면 **출석도 미뤄요**. 멤버 없이 미션을 배정하면 🔞 도박 미션이 그날
        #    배정에서 빠지고(`mission.on_action` 주석), 서버 태그 보너스도 못 받아요.
        #    다음 시각에 다시 보니 하루 안에는 처리돼요.
        member = await self._owner_member(guild)
        if member is None:
            log.warning("🤖 자동 출석 미룸: 서버 주인을 못 찾았어요 (%s)", uid)
            return None

        wears_tag = attend_service.wears_server_tag(member, guild.id)
        success, info = await attend_service.attend(uid, tag_bonus=wears_tag)
        if not success:
            return None   # 그 찰나에 직접 `/출석`을 했어요

        # 여기부터는 `/출석`(cogs/attendance.py do_attend)과 같은 순서예요.
        # 미션 알림은 안 보내요(채널 자리에 None) — 코인만 들어가고 `/미션`에서 보여요.
        await mission.on_action(uid, "attend_check", None, member)

        total = int(info.get("attendance") or 0)
        new_badge = None
        try:
            new_badge = await attend_tier.sync_role(member, total)
        except Exception:  # noqa: BLE001 — 역할 때문에 출석이 깨지면 안 돼요
            log.warning("🤖 자동 출석: 출석 메달 동기화 실패 (user=%s)", uid, exc_info=True)

        log.info("🤖 자동 출석: %s (연속 %s일, +%s코인)", uid, info.get("streak"), info.get("coinGain"))

        tier = attend_tier.tier_for(total)
        try:
            # silent = 알림 소리·푸시 없이. 자정마다 울리면 리마인더보다 더 거슬려요.
            await member.send(receipt(info, new_badge, attend_tier.medal(tier) if tier else "🏅"),
                              silent=True)
        except discord.HTTPException:
            log.info("🤖 자동 출석: 알림 DM 실패(DM 차단 등) — 출석은 됐어요 (user=%s)", uid)
        return info

    async def _safe_run(self):
        try:
            await self.run_once()
        except Exception:  # noqa: BLE001 — 다음 시각에 다시 해 봐요
            log.warning("🤖 자동 출석 실패 — 다음 시각에 다시 해 봐요", exc_info=True)

    @tasks.loop(time=RUN_AT)
    async def auto_loop(self):
        await self._safe_run()

    @auto_loop.before_loop
    async def before_auto(self):
        await self.bot.wait_until_ready()
        await self._safe_run()   # 자정에 꺼져 있었으면 켜지자마자 따라잡아요

    @auto_loop.error
    async def auto_error(self, exc: BaseException):
        """🚨 **이게 없으면 루프가 영구 정지해요.** (cogs/attend_remind.py와 같은 이유)"""
        log.error("🤖 자동 출석 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.auto_loop.restart()


async def setup(bot: commands.Bot):
    await bot.add_cog(AutoAttend(bot))
