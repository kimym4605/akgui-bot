"""🎬 이주의 클립 순수 로직 테스트 (DB·디스코드 없이). python scripts/test_clip_week.py"""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import clip_week as cw  # noqa: E402

KST = cw.KST
fails = []


def check(name, cond):
    print(("✅ " if cond else "❌ ") + name)
    if not cond:
        fails.append(name)


# --- 기간 ---
sun_2159 = datetime(2026, 12, 20, 21, 59, tzinfo=KST)
sun_2200 = datetime(2026, 12, 20, 22, 0, tzinfo=KST)
mon = datetime(2026, 12, 14, 9, 0, tzinfo=KST)
sun_today = datetime(2026, 12, 13, 15, 0, tzinfo=KST)
check("일요일 21:59 → 그날 22:00 마감", cw.period_end(sun_2159) == sun_2200)
check("일요일 22:00 정각 → 다음 주", cw.period_end(sun_2200) == sun_2200 + timedelta(days=7))
check("월요일 → 그 주 일요일", cw.period_end(mon) == sun_2200)
check("출시일(12/13) 오후 → 첫 마감 12/20에 묶임", cw.period_end(sun_today) == cw.FIRST_CLOSE)
check("출시일 새벽 1시도 첫 주", cw.period_end(datetime(2026, 12, 13, 1, 0, tzinfo=KST)) == cw.FIRST_CLOSE)
check("첫 주 시작 = 12/13 0시", cw.period_start(cw.FIRST_CLOSE) == cw.FIRST_START)
check("둘째 주는 평소대로 7일", cw.period_start(sun_2200 + timedelta(days=7)) == sun_2200)
check("기간 키", cw.period_key(sun_2200) == "2026-12-20")
check("기간 라벨", cw.period_label(sun_2200) == "12/13 ~ 12/20")
check("마감 직후 last_closed", cw.last_closed(sun_2200 + timedelta(minutes=5)) == sun_2200)
check("마감 직전 last_closed는 지난주", cw.last_closed(sun_2159) == sun_2200 - timedelta(days=7))
check("UTC 입력도 KST로", cw.period_end(datetime(2026, 12, 20, 12, 59, tzinfo=cw.timezone.utc)) == sun_2200)

# --- 투표자 정리 ---
check("본인·봇 제외", cw.clean_voters({1, 2, 3, 99}, author=1, bot_ids={99}) == {2, 3})

# --- 순위 ---
t0 = datetime(2026, 12, 14, tzinfo=KST)
C = lambda tid, author, voters, h: cw.Clip(tid, author, f"clip{tid}", t0 + timedelta(hours=h), set(voters))
clips = [
    C(1, 10, {1, 2, 3}, 5),      # 3표
    C(2, 11, {1, 2, 3}, 1),      # 3표, 더 먼저 → 1등
    C(3, 10, {1, 2, 3, 4}, 9),   # 4표지만 같은 사람(10)… 이게 10의 최고 → 1등
    C(4, 12, {1}, 2),
    C(5, 13, set(), 0),          # 0표 제외
    C(6, 14, {1, 2}, 3),         # 나간 사람
]
top = cw.rank(clips, is_member=lambda u: u != 14)
check("1등 = 4표", top[0].thread == 3)
check("동점이면 먼저 올린 클립", top[1].thread == 2)
check("한 사람은 한 번만 · 나간 사람 제외", [c.thread for c in top] == [3, 2, 4])
check("0표만 있으면 아무도 없음", cw.rank([C(7, 1, set(), 0)]) == [])
check("상금 3칸", cw.PRIZES == (30, 15, 10) and len(cw.rank(clips)) <= 3)

print()
if fails:
    print(f"❌ 실패 {len(fails)}개")
    sys.exit(1)
print("✅ 전부 통과")
