"""💯 출석 100일 임박 알림 테스트 — DB·디스코드에 쓰지 않아요(기록·DM은 가짜)."""
import asyncio
import os
import sys
import types
from datetime import date

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

from cogs import attend_remind as cog_mod  # noqa: E402
from utils import attend_soon as s  # noqa: E402

failed = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if not cond else ""))
    if not cond:
        failed.append(name)


T = date(2026, 12, 24)
TODAY, YEST = "2026-12-24", "2026-12-23"


def one(total, last=TODAY, before=None):
    got = s.plan([{"uid": "1", "total": total, "last": last}], {} if before is None else {"1": before}, T)
    return got[0] if got else None


print("[1] 단계")
check("92일은 아직", one(92) is None)
check("93일 → 7일 전", one(93)["stage"] == 7)
check("7일 전을 알렸으면 96일엔 조용", one(96, before=7) is None)
check("97일 → 3일 전", one(97, before=7)["stage"] == 3)
check("처음부터 98일이면 3일 전 한 번", one(98)["stage"] == 3)
check("3일 전을 알렸으면 99일엔 조용", one(99, before=3) is None)
check("100일 달성", one(100, before=3)["stage"] == 0)
check("DM 실패로 하루 밀려 101일이어도 달성 알림", one(101, before=3)["stage"] == 0)
check("달성은 한 번만", one(101, before=0) is None)
check("원래 넘긴 사람은 안 알림", one(121) is None)
check("멈춘 사람 제외", one(95, last="2026-11-14") is None)
check("3일 전 출석까지는 포함", one(95, last="2026-12-21") is not None)

print("[2] 예상 날짜·문구")
check("오늘 출석한 96일 → 12/28", one(96)["eta"] == date(2026, 12, 28))
check("오늘 아직인 95일 → 12/28", one(95, last=YEST)["eta"] == date(2026, 12, 28))
text = s.message_for([one(96)], {"1": "정현"})
check("문구", "정현" in text and "4일 남음" in text and "12/28" in text, text)

print("[3] DM 성공 뒤에만 기록")


async def flow(ok):
    marked, calls = [], []

    async def due():
        return [one(96)]

    async def mark(items):
        marked.extend(items)

    async def send(bot, kind, text, **kw):
        calls.append((text, kw))
        return ok

    old = s.due, s.mark, cog_mod.ops_alert.send
    s.due, s.mark, cog_mod.ops_alert.send = due, mark, send
    try:
        cog = cog_mod.AttendRemind.__new__(cog_mod.AttendRemind)
        guild = types.SimpleNamespace(get_member=lambda uid: types.SimpleNamespace(display_name="별명"))
        cog.bot = types.SimpleNamespace(guilds=[guild])
        n = await cog.soon_once()
    finally:
        s.due, s.mark, cog_mod.ops_alert.send = old
    return n, marked, calls


n, marked, calls = asyncio.run(flow(True))
check("성공 → 기록", n == 1 and len(marked) == 1)
check("서버 별명 사용", "별명" in calls[0][0])
n, marked, _ = asyncio.run(flow(False))
check("실패 → 기록 안 함", n == 0 and not marked)

print("\n실패:" if failed else "\n전부 통과", *failed)
sys.exit(bool(failed))
