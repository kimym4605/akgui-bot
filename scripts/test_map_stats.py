# -*- coding: utf-8 -*-
"""🗺️ 맵·공수 성적(`utils/map_stats.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_map_stats.py

  [1] 공격 팀 판정 — 전반 Red · 후반 Blue · 연장 번갈아 · 신속 플레이는 4라운드에서 교대
  [2] 집계 — 맵 승패(무승부 제외) · 공격/수비 라운드
  [3] 글 — 강한/약한 맵(3판↑) · 공수(20라운드↑) · 부족하면 None
  [4] 🚨 이상한 데이터로도 안 터진다
"""
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_map_stats_test"

from utils import map_stats as ms  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


print("[1] 공격 팀 판정")
check("전반 0~11 Red", all(ms.attacker(i, 12) == "red" for i in range(12)))
check("후반 12~23 Blue", all(ms.attacker(i, 12) == "blue" for i in range(12, 24)))
check("연장 24 Red · 25 Blue · 26 Red", [ms.attacker(i, 12) for i in (24, 25, 26)] == ["red", "blue", "red"])
check("신속 플레이 0~3 Red · 4~7 Blue", [ms.attacker(i, 4) for i in (0, 3, 4, 7)] == ["red", "red", "blue", "blue"])


def match(map_name, my_team, won, round_winners, mode="competitive", draw=False):
    other = "Blue" if my_team == "Red" else "Red"
    return {
        "metadata": {"map": map_name, "mode_id": mode},
        "players": {"all_players": [{"name": "Me", "tag": "KR1", "team": my_team},
                                    {"name": "B", "tag": "0", "team": other}]},
        "teams": {my_team.lower(): {"has_won": won and not draw},
                  other.lower(): {"has_won": (not won) and not draw}},
        "rounds": [{"winning_team": w} for w in round_winners],
    }


print("\n[2] 집계")
# Red 쪽으로 24라운드: 전반(공격) 12라운드 중 8승, 후반(수비) 12라운드 중 6승
rw = ["Red"] * 8 + ["Blue"] * 4 + ["Red"] * 6 + ["Blue"] * 6
games = [match("Ascent", "Red", True, rw), match("Ascent", "Red", True, rw), match("Ascent", "Red", False, rw),
         match("Breeze", "Blue", False, rw), match("Breeze", "Blue", False, rw), match("Breeze", "Blue", True, rw),
         match("Haven", "Red", False, rw, draw=True)]
s = ms.summarize(games, "me", "kr1")
check("판 수 7 (무승부도 판엔 들어감)", s["games"] == 7, s["games"])
check("맵은 한글로 · 무승부는 승패에 없음",
      s["maps"] == {"어센트": [2, 1], "브리즈": [1, 2]}, s["maps"])
# Red 4판: 공격 12라운드 8승, 수비 12라운드 6승 · Blue 3판: 공격(후반) 12라운드 6승?? → Blue 입장 승 = Blue가 이긴 라운드
# Blue 판: 전반(Red 공격=내가 수비) Blue 승 4 / 후반(내가 공격) Blue 승 6
check("공격 라운드: Red판 8×4 + Blue판 6×3 = 50승 / 84",
      s["atk"] == [8 * 4 + 6 * 3, 12 * 7], s["atk"])
check("수비 라운드: Red판 6×4 + Blue판 4×3 = 36승 / 84",
      s["def"] == [6 * 4 + 4 * 3, 12 * 7], s["def"])
check("신속 플레이는 4라운드에서 교대",
      ms.summarize([match("Ascent", "Red", True, ["Red"] * 4 + ["Blue"] * 4, mode="swiftplay")], "Me", "KR1")["atk"]
      == [4, 4])

print("\n[3] 글")
t = ms.text(s)
print("     " + t.replace("\n", "\n     "))
check("강한 맵 어센트 · 약한 맵 브리즈", t.startswith("🗺️ 강한 맵 **어센트** 2승 1패 · 약한 맵 **브리즈** 1승 2패"), t)
check("공수 줄", "⚔️ 공격 라운드 승률 **60%** · 🛡️ 수비 **43%**" in t, t)
check("기준 줄", t.endswith("-# 최근 30일 경쟁전 7판 기준 (저장된 경기)"), t)
check("3판 미만이면 None", ms.text(ms.summarize(games[:2], "Me", "KR1")) is None)
one = ms.summarize(games[:3] + [match("Haven", "Red", True, rw[:5])], "Me", "KR1")
check("3판 넘는 맵이 하나면 '가장 많이 한 맵'", ms.text(one).startswith("🗺️ 가장 많이 한 맵 **어센트**"), ms.text(one))
check("일반전 표시", "일반전" in ms.text(s, "일반전"))
same = ms.summarize([match("Ascent", "Red", True, rw)] * 2 + [match("Ascent", "Red", False, rw)]
                    + [match("Breeze", "Red", True, rw)] * 2 + [match("Breeze", "Red", False, rw)], "Me", "KR1")
check("맵 승률이 같으면 '비슷해요'", "맵마다 비슷해요" in ms.text(same), ms.text(same))

print("\n[4] 🚨 이상한 데이터")
weird = [None, {}, {"players": None}, {"players": {"all_players": [None, {"name": "Me", "tag": "KR1"}]}},
         {**games[0], "rounds": [None, {"winning_team": None}, "x"]}, {**games[0], "teams": None}]
try:
    ws = ms.summarize(weird, "Me", "KR1")
    ok = ws["games"] == 2
except Exception as e:  # noqa: BLE001
    ok, ws = False, repr(e)
check("터지지 않고 멀쩡한 판만 센다", ok, ws)

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 맵·공수 성적 전부 정상")
