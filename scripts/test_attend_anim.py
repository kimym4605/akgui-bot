"""📆 출석 도장 연출(utils/attend_anim.py) 테스트.

    python scripts/test_attend_anim.py
"""
import io
import os
import sys
import time
from datetime import date
from pathlib import Path

BOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOT_DIR))
os.chdir(BOT_DIR)

from PIL import Image  # noqa: E402

from utils import attend_anim  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + detail) if detail else ''}")
    if not ok:
        failures.append(label)


print("1) 보통 출석")
t = time.time()
gif, still, sec = attend_anim.render(today=date(2026, 12, 3), name="테스트", streak=9, total=12, coin_gain=3)
im = Image.open(io.BytesIO(gif))
check("GIF로 열림", im.format == "GIF")
check("크기 640×360", im.size == (640, 360))
check("한 번만 돈다(loop 없음)", "loop" not in im.info, str(im.info.get("loop")))
check("7MB 이하", len(gif) < 7 * 1024 * 1024, f"{len(gif) // 1024}KB")
check("2~4초", 2 <= sec <= 4, f"{sec}초")
check("2초 안에 그림", time.time() - t < 2, f"{time.time() - t:.2f}초")
check("멈춘 그림은 PNG", Image.open(io.BytesIO(still)).format == "PNG")

print("2) 메달 오른 날")
gif2, _, sec2 = attend_anim.render(today=date(2026, 12, 3), name="테스트", streak=30, total=30,
                                   coin_gain=5, medal_key="silver", medal_title="출석 30일")
check("메달 장면만큼 길어짐", sec2 > sec + 1, f"{sec} → {sec2}초")
check("프레임이 더 많음", Image.open(io.BytesIO(gif2)).n_frames > im.n_frames)
_, _, sec3 = attend_anim.render(today=date(2026, 12, 3), name="x", streak=30, total=30, coin_gain=5,
                                medal_key="없는키", medal_title="?")
check("없는 메달 그림이면 메달 장면 없이", abs(sec3 - sec) < 0.01)

print("3) 달력 경계")
check("월초에는 앞 달 도장 없음", attend_anim._stamped_days(date(2026, 12, 1), 5) == set())
check("연속 3일이면 이틀 전까지", attend_anim._stamped_days(date(2026, 12, 10), 3) == {8, 9})
check("연속 0·1일이면 오늘만(앞 도장 없음)",
      attend_anim._stamped_days(date(2026, 12, 10), 0) == set() == attend_anim._stamped_days(date(2026, 12, 10), 1))
pos = attend_anim._layout(date(2026, 8, 31))       # 2026-08-01은 토요일 → 6주
check("6주짜리 달", max(r for _, r in pos.values()) == 5)
bottom = max(attend_anim._cell_box(c, r)[3] for c, r in pos.values())
check("6주째 칸도 그림 안", bottom < attend_anim.H - 8, f"아래 끝 {bottom}")
check("12/1 수요일 → 3번째 열(일=0)", attend_anim._layout(date(2026, 12, 1))[1] == (2, 0))
attend_anim.render(today=date(2026, 8, 31), name="아주아주아주아주긴닉네임이에요정말로길어요", streak=40,
                   total=400, coin_gain=12)
check("6주 달·긴 이름·큰 숫자도 그려짐", True)

print()
if failures:
    print(f"❌ 실패 {len(failures)}건: {failures}")
    sys.exit(1)
print("✅ 출석 도장 연출 테스트 전부 통과")
