"""🔫 무기 칭호 — 매일 06:00에 다시 계산하고 역할을 맞춰요 (2026-12-14). 기준은 `utils/weapon_titles.py`.

새 슬래시 명령어는 없어요(전역 한도 100 — CLAUDE.md). 켜질 때 마지막 계산이 `STALE_HOURS`보다 오래됐으면
`STARTUP_DELAY`초 뒤 한 번 돌려요(배포 직후 미션 자동확인과 겹치지 않게 늦춰요).
"""
from __future__ import annotations

import asyncio
import datetime
import logging

from discord.ext import commands, tasks

from utils import duo_stats, weapon_titles

log = logging.getLogger(__name__)

KST = datetime.timezone(datetime.timedelta(hours=9))
RUN_AT = datetime.time(hour=6, minute=0, tzinfo=KST)
STALE_HOURS = 20
STARTUP_DELAY = 300


class WeaponTitles(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self.daily_loop.start()
        self._startup = asyncio.ensure_future(self._catch_up())

    async def cog_unload(self):
        self.daily_loop.cancel()
        self._startup.cancel()

    async def run(self) -> str:
        """모든 서버에 대해 한 번 계산·저장·역할 맞춤. 결과 설명을 돌려줘요."""
        async with self._lock:
            notes = []
            for guild in self.bot.guilds:
                members = {m.id for m in guild.members}
                accounts = duo_stats.registered_accounts(members)
                titles = await weapon_titles.refresh(accounts)
                by_uid = {accounts[k]: t["key"] for k, t in titles.items() if k in accounts}
                r = await weapon_titles.sync_roles(guild, by_uid)
                notes.append(f"{guild.name}: 등록 {len(accounts)}명 중 칭호 {len(by_uid)}명 "
                             f"(역할 +{r['added']} −{r['removed']}, 새 역할 {r['created']})")
            return " / ".join(notes) or "서버 없음"

    async def _catch_up(self):
        try:
            await self.bot.wait_until_ready()
            last = await weapon_titles.last_refresh()
            now = datetime.datetime.now(datetime.timezone.utc)
            if last is not None and now - last < datetime.timedelta(hours=STALE_HOURS):
                return
            await asyncio.sleep(STARTUP_DELAY)
            log.info("🔫 무기 칭호(켜질 때): %s", await self.run())
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.warning("🔫 무기 칭호 첫 계산 실패", exc_info=True)

    @tasks.loop(time=RUN_AT)
    async def daily_loop(self):
        try:
            log.info("🔫 무기 칭호: %s", await self.run())
        except Exception:  # noqa: BLE001
            log.warning("🔫 무기 칭호 계산 실패", exc_info=True)

    @daily_loop.before_loop
    async def before_daily(self):
        await self.bot.wait_until_ready()

    @daily_loop.error
    async def daily_error(self, exc: BaseException):
        """🚨 이게 없으면 루프가 영구 정지해요(이 저장소에서 실제로 겪은 사고)."""
        log.error("🔫 무기 칭호 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.daily_loop.restart()


async def setup(bot: commands.Bot):
    await bot.add_cog(WeaponTitles(bot))
