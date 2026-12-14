# -*- coding: utf-8 -*-
"""📊 /전적 더 보기(`utils/stat_extras.py`·`utils/death_heatmap.py`)와 📉 연패 DM 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_stat_extras.py

  [1] 🎭 요원별 — 많이 한 순 · 2판↑ · 무승부는 승률에서 빠짐
  [2] ⏰ 시간대 — KST 기준 칸 · 3판↑만 승률 · 가장 잘하는/약한 때
  [3] ⚔️ 천적·먹잇감 — 두 판↑ 만난 상대만 · 같은 팀일 땐 안 셈
  [4] ✨ 스킬 — 라운드당 · 서버 평균은 10판↑만 · 궁 아끼는 편
  [5] 🙊 매너 — 팀킬(자살 제외) · 아군 피해 · AFK
  [6] 🗺️ 히트맵 — 내가 죽은 자리만 · (0,0) 버림 · 그림이 그려짐 · 가장 많이 죽은 곳
  [7] 📉 연패 — 3·5연패 그 판에만 · 이긴 판에서 멈춤 · 한 번만 · 오래된 판 X · 설정 끄면 X
  [8] 🚨 이상한 데이터로도 안 터진다
"""
import asyncio
import os
import sys
import time

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_stat_extras_test"

from utils import death_heatmap as dh  # noqa: E402
from utils import stat_extras as sx  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


def match(agent="Jett", won=True, hour_kst=21, kills=(), mid="m", me_team="Red", enemies=("b1", "b2"),
          casts=None, rounds=20, behavior=None, draw=False, map_name="Ascent", k=10, d=5):
    other = "Blue" if me_team == "Red" else "Red"
    players = [{"puuid": "me", "name": "Me", "tag": "KR1", "team": me_team, "character": agent,
                "stats": {"kills": k, "deaths": d}, "ability_casts": casts or {"c_cast": 20, "q_cast": 20, "e_cast": 20, "x_cast": 4},
                "behavior": behavior or {}},
               {"puuid": "mate", "name": "Mate", "tag": "1", "team": me_team, "character": "Sage"}]
    players += [{"puuid": e, "name": e.upper(), "tag": "0", "team": other, "character": "Omen"} for e in enemies]
    start = time.mktime((2026, 12, 14, hour_kst, 30, 0, 0, 0, -1)) - (9 * 3600 - (-time.timezone))
    return {"metadata": {"matchid": mid, "map": map_name, "mode_id": "competitive", "game_start": start,
                         "rounds_played": rounds},
            "players": {"all_players": players},
            "teams": {me_team.lower(): {"has_won": won and not draw}, other.lower(): {"has_won": (not won) and not draw}},
            "kills": [{"killer_puuid": a, "victim_puuid": b, **({"victim_death_location": loc} if loc else {})}
                      for a, b, *rest in kills for loc in [rest[0] if rest else None]]}


print("[1] 🎭 요원별")
ms = [match("Jett", True), match("Jett", True), match("Jett", False), match("Raze", False), match("Raze", True, draw=True),
      match("Omen", True)]
rows = sx.agent_rows(ms, "me", "kr1")
check("많이 한 순 (제트 3 → 레이즈 2 → 오멘 1)", [r["agent"] for r in rows] == ["Jett", "Raze", "Omen"], rows)
t = sx.agent_text(rows)
print("     " + t.replace("\n", "\n     "))
check("제트 3판 승률 67% · K/D 2.00", t.split("\n")[0] == "**제트** 3판 · 승률 67% · K/D 2.00", t)
check("레이즈 무승부는 승률에서 빠짐 (1패 → 0%)", "**레이즈** 2판 · 승률 0%" in t, t)
check("1판짜리(오멘)는 안 보임", "오멘" not in t)
check("2판 넘는 요원이 없으면 None", sx.agent_text(sx.agent_rows([match()], "Me", "KR1")) is None)

print("\n[2] ⏰ 시간대")
hs = [match(won=True, hour_kst=2)] * 3 + [match(won=False, hour_kst=2)] + [match(won=False, hour_kst=21)] * 3 \
     + [match(won=True, hour_kst=13)]
hrows = sx.hour_rows(hs, "Me", "KR1")
check("KST 2시 → 새벽, 21시 → 저녁", hrows[0]["wins"] == 3 and hrows[0]["losses"] == 1 and hrows[3]["losses"] == 3, hrows)
t = sx.hour_text(hrows)
print("     " + t.replace("\n", "\n     "))
check("3판↑ 칸은 승률", "🌙 새벽 **75%** (3승 1패)" in t and "🌆 저녁 **0%** (0승 3패)" in t, t)
check("판이 적은 칸은 작은 글씨", "-# ☀️ 오후 1승 0패 (판이 적어요)" in t, t)
check("가장 잘하는/약한 때", "👉 **새벽**에 가장 잘하고 **저녁**에 가장 약해요" in t, t)
check("3판 넘는 칸이 없으면 None", sx.hour_text(sx.hour_rows([match()] * 2, "Me", "KR1")) is None)

print("\n[3] ⚔️ 천적·먹잇감")
rv = [match(mid="a", kills=[("b1", "me"), ("b1", "me"), ("me", "b2"), ("me", "b2"), ("me", "b2")]),
      match(mid="b", kills=[("b1", "me"), ("b1", "me"), ("me", "b2"), ("me", "b1")]),
      match(mid="c", enemies=("b3",), kills=[("b3", "me")] * 6)]                       # b3는 한 판만 → 제외
r = sx.rivals(rv, "Me", "KR1")
check("천적 b1 (두 판 · 나를 4번)", r["nemesis"] and r["nemesis"]["name"] == "B1#0" and r["nemesis"]["deaths"] == 4, r)
check("먹잇감 b2 (내가 4번)", r["prey"] and r["prey"]["name"] == "B2#0" and r["prey"]["kills"] == 4, r)
check("한 판만 만난 b3는 6번 잡혀도 제외", r["nemesis"]["name"] != "B3#0")
tk = sx.rivals([match(mid="x", kills=[("mate", "me")] * 5, enemies=("b1",)), match(mid="y", kills=[("mate", "me")] * 5, enemies=("b1",))],
               "Me", "KR1")
check("같은 팀(팀킬)은 천적으로 안 셈", tk["nemesis"] is None, tk)
t = sx.rivals_text(r)
print("     " + t.replace("\n", "\n     "))
check("글 두 줄", t.startswith("😈 천적 **B1#0** · 2판 만나서 나를 **4번** 잡음") and "🍖 먹잇감 **B2#0**" in t, t)
same = {"name": "R#1", "kills": 6, "deaths": 7, "matches": 2}
check("천적과 먹잇감이 같은 사람이면 '라이벌' 한 줄",
      sx.rivals_text({"nemesis": same, "prey": same}) == "🤜🤛 라이벌 **R#1** · 2판 만나서 내가 **6번** 잡고 **7번** 잡힘")
check("만난 사람은 있는데 기준 미달이면 안내 한 줄", sx.rivals_text({"nemesis": None, "prey": None, "met": 3}).startswith("-#"))

print("\n[4] ✨ 스킬")
sk = [match(agent="Jett", casts={"c_cast": 20, "q_cast": 10, "e_cast": 40, "x_cast": 1}, rounds=20)] * 3
srows = sx.skill_rows(sk, "Me", "KR1")
check("라운드 합 60 · 궁 3", srows["Jett"]["rounds"] == 60 and srows["Jett"]["x_cast"] == 3, srows)
base = sx.baseline_from([match(agent="Jett", casts={"c_cast": 20, "q_cast": 20, "e_cast": 40, "x_cast": 4}, rounds=20)] * 12)
check("서버 평균 = 전원 라운드당 (제트 궁 0.2)", round(base["Jett"]["x_cast"], 3) == 0.2 and base["Jett"]["games"] == 12, base["Jett"])
t = sx.skill_text(srows, base)
print("     " + t.replace("\n", "\n     "))
check("궁 0.05 vs 0.20 → 궁을 아끼는 편", "궁 0.05 (0.20)" in t and "궁을 아끼는 편" in t, t)
check("평균 판이 10 미만이면 괄호 없음", "(" not in sx.skill_text(srows, {"Jett": {**base["Jett"], "games": 5}}).split("\n")[0])
check("3판 미만 요원뿐이면 None", sx.skill_text(sx.skill_rows(sk[:2], "Me", "KR1"), base) is None)

print("\n[5] 🙊 매너")
mn = sx.manner([match(kills=[("me", "mate"), ("me", "me"), ("me", "b1")],
                      behavior={"afk_rounds": 1, "friendly_fire": {"outgoing": 35, "incoming": 10}, "rounds_in_spawn": 2}),
                match()], "Me", "KR1")
check("팀킬 1 (자살·적 제외) · 아군 피해 35 · AFK 1", (mn["team_kills"], mn["ff_out"], mn["afk_rounds"], mn["games"]) == (1, 35, 1, 2), mn)
check("깨끗하면 😇", "😇" in sx.manner_text(sx.manner([match()], "Me", "KR1")))
check("기록 없으면 None", sx.manner_text(sx.manner([], "Me", "KR1")) is None)

print("\n[6] 🗺️ 히트맵")
hm = [match(map_name="Ascent", kills=[("b1", "me", {"x": 100, "y": 200}), ("b1", "me", {"x": 0, "y": 0}),
                                      ("me", "b1", {"x": 5, "y": 5}), ("b1", "mate", {"x": 7, "y": 7})]),
      match(map_name="Bind", kills=[("b1", "me", {"x": 300, "y": 400})])]
dm = dh.deaths_by_map(hm, "Me", "KR1")
check("내가 죽은 자리만 · (0,0) 버림 · 맵별", dm == {"ascent": [{"x": 100, "y": 200}], "bind": [{"x": 300, "y": 400}]}, dm)
mapinfo = {"xm": 0.0001, "ym": -0.0001, "xa": 0.5, "ya": 0.5, "name": "어센트",
           "callouts": [{"name": "A 메인", "u": 0.52, "v": 0.49}, {"name": "B 사이트", "u": 0.1, "v": 0.9}]}
pts = [{"x": 100, "y": 200}] * 6 + [{"x": -4000, "y": -4000}]     # u = y·xm+xa = 0.1, v = x·ym+ya = 0.9
check("가장 많이 죽은 곳 = 가까운 콜아웃", dh.top_spots(mapinfo, pts) == [("A 메인", 6), ("B 사이트", 1)], dh.top_spots(mapinfo, pts))
png = dh.render(mapinfo, None, pts, "어센트 데스 히트맵", "Me#KR1 · 7번 죽음")
check("그림이 그려짐 (PNG)", png[:4] == b"\x89PNG", len(png))
out = os.path.join(BOT_DIR, "..", "전적그림", "미리보기_데스히트맵_가짜.png")
try:
    open(out, "wb").write(png)
except OSError:
    pass

print("\n[7] 📉 연패")
from utils import match_feed  # noqa: E402

now = time.time()


def cm(mid, won, ago_min, mode="competitive"):
    return {"metadata": {"matchid": mid, "mode_id": mode, "game_start": now - ago_min * 60}, "won": won}


stats_of = lambda m: {"won": m["won"]}  # noqa: E731
ms3 = [cm("l3", False, 10), cm("u", True, 20, mode="unrated"), cm("l2", False, 60), cm("l1", False, 100), cm("w", True, 140)]
check("일반전은 건너뛰고 경쟁전만 · 이긴 판에서 멈춤 → 3연패", match_feed.lose_streak(ms3, stats_of)[0] == 3)
sent = []


class U:
    async def send(self, text):
        sent.append(text)


class Bot:
    def get_user(self, uid):
        return U()


enabled = {"v": True}
match_feed.notify_prefs.is_enabled = lambda uid, key: asyncio.sleep(0, enabled["v"])
check("3연패 → DM", asyncio.run(match_feed.check_lose_streak(Bot(), 1, ms3, stats_of)) and "3연패" in sent[-1], sent)
check("같은 판으로 다시 돌아도 한 번만", not asyncio.run(match_feed.check_lose_streak(Bot(), 1, ms3, stats_of)))
check("4연패는 안 보냄", not asyncio.run(match_feed.check_lose_streak(Bot(), 2, [cm("x", False, 5)] + ms3, stats_of)))
ms5 = [cm("l5", False, 5), cm("l4", False, 8)] + ms3
check("5연패 → DM (오늘은 여기까지)", asyncio.run(match_feed.check_lose_streak(Bot(), 1, ms5, stats_of)) and "5연패" in sent[-1])
old = [cm("o3", False, 200), cm("o2", False, 300), cm("o1", False, 400)]
check("가장 최근 판이 2시간 넘었으면 안 보냄 (재시작 중복 방지)", not asyncio.run(match_feed.check_lose_streak(Bot(), 3, old, stats_of)))
enabled["v"] = False
check("설정을 끄면 안 보냄", not asyncio.run(match_feed.check_lose_streak(Bot(), 4, [cm("z", False, 1)] + ms3[:1] + ms3[2:4], stats_of)))
from utils import notify_prefs  # noqa: E402

check("/알림설정에 '경쟁전 연패 DM'", "lose_streak" in notify_prefs.NOTIFY_KINDS)

print("\n[8] 🚨 이상한 데이터")
weird = [None, {}, {"players": None}, {"metadata": {"game_start": "x"}, "players": {"all_players": [None]}},
         {**match(), "kills": [None, {"killer_puuid": "me"}]}, {**match(), "teams": None, "metadata": None}]
ok = True
for fn in (sx.agent_rows, sx.hour_rows, sx.rivals, sx.skill_rows, sx.manner, dh.deaths_by_map):
    try:
        fn(weird, "Me", "KR1")
    except Exception as e:  # noqa: BLE001
        ok = False
        print("     터짐:", fn.__name__, repr(e))
check("전부 예외 없이 지나감", ok)

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ /전적 더 보기 · 연패 DM 전부 정상")
