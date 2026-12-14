# -*- coding: utf-8 -*-
"""🎞️ 라운드 다시 보기 · 🎯 랭크 목표 · 🏆 📊 전적 업적 검증 (2026-12-15).

    python scripts/test_replay_goal_ach.py

네트워크·DB 쓰기 없이 돌아요(가짜 경기·가짜 맵).
"""
import asyncio
import io
import json
import os
import sys
import zlib

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

from PIL import Image  # noqa: E402

from utils import achievement_data, match_achievements, match_store, rank_goal, round_replay  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(f"  {'OK  ' if ok else 'FAIL'}  {name}" + (f" - {detail}" if not ok and detail != "" else ""))
    if not ok:
        fails += 1


# ---------------------------------------------------------------------------
# 가짜 경기: 5대5, 2라운드. 1라운드: 내가(0번) 적 3명 잡고 설치, 2라운드: 내가 죽음
# ---------------------------------------------------------------------------
P = [{"puuid": f"p{i}", "name": f"선수{i}", "tag": "KR1", "team": "Blue" if i < 5 else "Red",
      "character": "Jett", "stats": {"score": 300 - i * 10, "kills": 20 - i}} for i in range(10)]


def locs(alive):
    return [{"player_puuid": f"p{i}", "location": {"x": 1000 + i * 300, "y": 2000 - i * 100}, "view_radians": 0.5}
            for i in alive]


kills = []
alive = set(range(10))
for n, v in enumerate((5, 6, 7)):
    kills.append({"round": 0, "kill_time_in_round": 10000 + n * 5000, "killer_puuid": "p0", "victim_puuid": f"p{v}",
                  "victim_death_location": {"x": 4000, "y": 1000 + n * 200}, "damage_weapon_name": "Vandal",
                  "player_locations_on_kill": locs(sorted(alive))})
    alive.discard(v)
kills.append({"round": 1, "kill_time_in_round": 8000, "killer_puuid": "p8", "victim_puuid": "p0",
              "victim_death_location": {"x": 1200, "y": 1800}, "damage_weapon_name": "",
              "player_locations_on_kill": locs(range(10))})
MATCH = {
    "metadata": {"matchid": "m-test", "map": "Ascent", "mode_id": "competitive", "game_start": 1765700000},
    "players": {"all_players": P},
    "teams": {"blue": {"has_won": True}, "red": {"has_won": False}},
    "rounds": [
        {"winning_team": "Blue", "end_type": "Bomb detonated",
         "plant_events": {"planted_by": {"puuid": "p0"}, "plant_location": {"x": 4100, "y": 1100}, "plant_site": "A",
                          "plant_time_in_round": 30000, "player_locations_on_plant": locs([0, 1, 2, 3, 4, 8, 9])}},
        {"winning_team": "Red", "end_type": "Eliminated"},
    ],
    "kills": kills,
}

print("🎞️ 위치 저장 (pos_blob)")
blob = match_store.pos_blob(MATCH)
pos = json.loads(zlib.decompress(blob))
check("선수 10명 번호표", len(pos["p"]) == 10, len(pos["p"]))
check("킬 4개 · 설치 1개", len(pos["k"]) == 4 and len(pos["e"]) == 1, (len(pos["k"]), len(pos["e"])))
check("킬 한 줄 = [라운드, ms, 킬러, 희생자, 무기, x, y, 위치들]", pos["k"][0][:5] == [0, 10000, 0, 5, "Vandal"], pos["k"][0][:5])
check("시선은 라디안×100 정수", pos["k"][0][7][0][3] == 50, pos["k"][0][7][0])
check("위치 없는 경기는 None", match_store.pos_blob({**MATCH, "kills": [{**k, "player_locations_on_kill": []} for k in kills]}) is None)
detail = json.loads(zlib.decompress(match_store.detail_blob(MATCH)))
check("상세(detail)에는 여전히 전원 위치를 안 넣어요",
      all("player_locations_on_kill" not in k for k in detail["kills"]))

print("🎞️ 라운드 목록")
rows = round_replay.round_rows(MATCH, pos, "p0")
check("라운드 2개", [r["index"] for r in rows] == [0, 1], rows)
check("1라운드: 킬 3 · 승리 · 스파이크 폭발", rows[0]["kills"] == 3 and rows[0]["won"] is True
      and rows[0]["end"] == "스파이크 폭발", rows[0])
check("2라운드: 데스 · 패배", rows[1]["died"] and rows[1]["won"] is False, rows[1])
many = [{"index": i, "won": True, "kills": 1 if i % 3 == 0 else 0, "died": False, "end": ""} for i in range(30)]
picked = round_replay.pick_rounds(many)
check("30라운드면 25개로, 내가 킬한 라운드는 다 남김", len(picked) == 25
      and all(r["index"] in {p["index"] for p in picked} for r in many if r["kills"]), len(picked))

print("🎞️ GIF 그리기 (가짜 맵)")
MAPINFO = {"key": "ascent", "name": "어센트", "xm": 0.00007, "ym": -0.00007, "xa": 0.5, "ya": 0.5, "callouts": []}
gif, info = round_replay.render(MAPINFO, Image.new("RGBA", (64, 64), (90, 90, 90, 255)), MATCH, pos, 0, "p0",
                                {"jett": Image.new("RGBA", (64, 64), (200, 200, 255, 255))})
im = Image.open(io.BytesIO(gif))
check("GIF로 나와요", im.format == "GIF", im.format)
check("여러 장(사이 프레임 포함)", getattr(im, "n_frames", 1) >= 4 * round_replay.TWEEN, getattr(im, "n_frames", 1))
check("요약: 킬 3 · 승리", info["kills"] == 3 and info["won"] is True and not info["died"], info)
check("크기 1MB 이하", len(gif) < 1_000_000, len(gif))
try:
    round_replay.render(MAPINFO, None, MATCH, pos, 5, "p0", {})
    check("사건 없는 라운드는 ValueError", False)
except ValueError:
    check("사건 없는 라운드는 ValueError", True)

print("🎯 랭크 목표")
check("점수: 골드 1 0RR = 900", rank_goal.points(10, 0) == 900)
check("목표는 지금보다 위 · 불멸 1까지", rank_goal.goal_options(15) == list(range(16, 23)), rank_goal.goal_options(15))
check("불멸 1 이상이면 고를 게 없음", rank_goal.goal_options(22) == [])
doc = {"goal": 16, "start": rank_goal.points(13, 50)}
trend = {"games": 10, "avg": 5.0, "win_avg": 20.0, "win_rate": 0.55, "loss_avg": 15.0}
p = rank_goal.progress(doc, {"index": 15, "rr": 30}, trend)
check("남은 RR = 70 (플래티넘 3 30RR → 다이아 1)", p["need"] == 70, p)
check("판당 +5면 약 14판", p["games"] == 14, p)
check("본전 승률 = 15/35", abs(p["breakeven"] - 15 / 35) < 1e-9, p)
check("진행률 (1530-1250)/(1500... ) 0~1", 0 < p["ratio"] < 1, p)
txt = rank_goal.text(p, trend)
check("글에 목표·남은 RR·판수", "다이아몬드 1" in txt and "70" in txt and "약 14판" in txt, txt)
p2 = rank_goal.progress(doc, {"index": 16, "rr": 5}, trend)
check("닿으면 reached", p2["reached"] and "목표 달성" in rank_goal.text(p2, trend))
p3 = rank_goal.progress(doc, {"index": 15, "rr": 30}, {"games": 5, "avg": -3.0, "win_avg": 18.0, "loss_avg": 21.0,
                                                       "win_rate": 0.4})
check("흐름이 마이너스면 판수 대신 안내", p3["games"] is None and "줄고" in rank_goal.text(p3, {"games": 5, "avg": -3.0}))
check("저장된 랭크가 없으면 안내", "채워져요" in rank_goal.text(rank_goal.progress(doc, None, {}), {}))

print("🏆 📊 전적 업적")
full = match_store._with_details_sync([MATCH])[0]
row = match_achievements._game_row(full, "선수0#kr1")
check("한 판 숫자: 판 MVP(점수 1등)", row["mvp"] == 1, row)
check("경쟁전 승리", row["mode"] == "competitive" and row["result"] == 1, row)
check("설치 1", row["spike"] == 1, row)
check("다른 계정이면 None", match_achievements._game_row(full, "없는사람#kr1") is None)
check("데스매치는 안 셈", match_achievements._game_row(
    {**full, "metadata": {**full["metadata"], "mode_id": "deathmatch"}}, "선수0#kr1") is None)
check("연승: 승승패승승승 → 3", match_achievements._best_streak([[1, 1], [2, 1], [3, -1], [4, 1], [5, 1], [6, 1]]) == 3)
check("무승부는 끊지 않음", match_achievements._best_streak([[1, 1], [2, 0], [3, 1]]) == 2)
cat = achievement_data.BY_CATEGORY.get("match") or []
check("📊 전적 분야 21개", len(cat) == 21, len(cat))
check("업적 키 겹침 없음", len(achievement_data.BY_KEY) == len(achievement_data.ACHIEVEMENTS))
check("metric은 전부 match_achievements.KEYS 또는 rank_goal",
      all(a["metric"] in match_achievements.KEYS or a["metric"] == "rank_goal" for a in cat))

# /업적 임베드 길이 — 아무것도 안 연 사람(가장 긴 화면)
from cogs import achievement as ach_cog  # noqa: E402

stats0 = {a["metric"]: 0 for a in achievement_data.ACHIEVEMENTS}
total = 0
for key in achievement_data.CATEGORIES:
    lines = [ach_cog._progress_text(a, stats0, False) for a in achievement_data.BY_CATEGORY.get(key, [])]
    text = "\n".join(lines)
    total += min(len(text), 1000) + 30
check("/업적 전체 화면이 임베드 6000자 안", total < 5600, total)

print("🧩 화면 조각")
import discord  # noqa: E402

from cogs import match_map, rank  # noqa: E402


async def _views():
    v = match_map.RoundPickView("m-test", 1, "p0", rows)
    sel = [c for c in v.children if isinstance(c, discord.ui.Select)][0]
    check("라운드 메뉴 칸 = 라운드 수", len(sel.options) == 2, len(sel.options))
    check("라운드 메뉴 설명에 킬·끝난 방식", "킬 3" in sel.options[0].description, sel.options[0].description)
    g = rank.GoalSetView(1, "a#b", "Gold 1", rank_goal.goal_options(10), has_goal=True)
    gsel = [c for c in g.children if isinstance(c, discord.ui.Select)][0]
    check("목표 메뉴: 골드 2 ~ 불멸 1", gsel.options[0].label == "골드 2" and gsel.options[-1].label == "불멸 1",
          [o.label for o in gsel.options])
    check("목표가 있으면 지우기 버튼", any(isinstance(c, discord.ui.Button) for c in g.children))

asyncio.run(_views())

print("=" * 50)
print("✅ 전부 통과" if not fails else f"❌ 실패 {fails}건")
sys.exit(1 if fails else 0)
