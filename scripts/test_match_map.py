# -*- coding: utf-8 -*-
"""🗺️ 경기 알림 '이 판 자세히 보기'(`utils/match_map.py`·`cogs/match_map.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_match_map.py

  [1] 저장할 때 킬러 자리 하나만 남김 (`match_store.detail_blob`) — 전원 위치는 버림
  [2] 이벤트 뽑기 — 내 킬(팀킬 제외)·내 데스(자살 제외)·라운드 번호 1부터·(0,0) 버림
  [3] 그림 — PNG · 내 자리가 없으면 적 위치만
  [4] 버튼 — custom_id 모양 · 재시작 뒤 되살리기(정규식) · 100자 넘으면 버튼 없음
  [5] 경기 알림 카드에 버튼이 붙는다
"""
import asyncio
import json
import os
import re
import sys
import zlib

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_match_map_test"

from utils import match_map as mm, match_store  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


PLAYERS = [{"puuid": "me", "name": "Me", "tag": "KR1", "team": "Red"},
           {"puuid": "mate", "name": "Mate", "tag": "1", "team": "Red"},
           {"puuid": "b1", "name": "B1", "tag": "0", "team": "Blue"}]


def kill(rnd, killer, victim, at, killer_at=None, everyone=True):
    k = {"round": rnd, "killer_puuid": killer, "victim_puuid": victim, "victim_death_location": at,
         "damage_weapon_name": "Vandal"}
    if everyone:
        locs = [{"player_puuid": "mate", "location": {"x": 1, "y": 1}, "view_radians": 0.1}]
        if killer_at:
            locs.append({"player_puuid": killer, "location": killer_at, "view_radians": 1.0})
        k["player_locations_on_kill"] = locs
    return k


print("[1] 저장할 때 킬러 자리만")
raw = {"metadata": {"matchid": "m1", "map": "Ascent"}, "players": {"all_players": PLAYERS}, "rounds": [{}],
       "kills": [kill(0, "me", "b1", {"x": 500, "y": 600}, killer_at={"x": 100, "y": 200}),
                 kill(1, "b1", "me", {"x": 300, "y": 300}, killer_at={"x": 50, "y": 50})]}
saved = json.loads(zlib.decompress(match_store.detail_blob(raw)))
k0 = saved["kills"][0]
check("killer_location = 킬러 자리", k0.get("killer_location") == {"x": 100, "y": 200}, k0)
check("전원 위치(player_locations_on_kill)는 버림", "player_locations_on_kill" not in k0)
check("🚨 원본은 안 건드림 (henrik 캐시가 같은 객체를 다시 씀)", "player_locations_on_kill" in raw["kills"][0])
no_loc = json.loads(zlib.decompress(match_store.detail_blob(
    {**raw, "kills": [kill(0, "me", "b1", {"x": 5, "y": 5}, everyone=False)]})))
check("위치 정보가 없던 킬은 killer_location 없이", "killer_location" not in no_loc["kills"][0])

print("\n[2] 이벤트 뽑기")
m = {"metadata": {"map": "Ascent"}, "players": {"all_players": PLAYERS},
     "kills": [{**saved["kills"][0]}, {**saved["kills"][1]},
               {"round": 2, "killer_puuid": "me", "victim_puuid": "mate", "victim_death_location": {"x": 9, "y": 9}},
               {"round": 3, "killer_puuid": "me", "victim_puuid": "me", "victim_death_location": {"x": 8, "y": 8}},
               {"round": 4, "killer_puuid": "b1", "victim_puuid": "me", "victim_death_location": {"x": 0, "y": 0}},
               None]}
ev = mm.events(m, "me")
check("내 킬 1 (팀킬 제외) · 내 자리 있음", len(ev["kills"]) == 1 and ev["kills"][0]["me"] == {"x": 100, "y": 200}, ev["kills"])
check("내 데스 1 (자살·(0,0) 제외) · 라운드는 1부터", ev["deaths"] == [{"round": 2, "at": {"x": 300, "y": 300}, "weapon": "Vandal"}],
      ev["deaths"])
check("선수 찾기는 대소문자 무시", mm.find_player(m, "me", "kr1")["puuid"] == "me")

print("\n[3] 그림")
mapinfo = {"xm": 0.0001, "ym": -0.0001, "xa": 0.5, "ya": 0.5, "name": "어센트",
           "callouts": [{"name": "A 메인", "u": 0.52, "v": 0.49}]}
png = mm.render(mapinfo, None, ev, "어센트 · Me#KR1", "선 = 내 자리 → 적이 쓰러진 곳")
check("PNG", png[:4] == b"\x89PNG")
old = {"kills": [{"round": 1, "me": None, "victim": {"x": 5, "y": 5}, "weapon": "Vandal"}], "deaths": []}
check("내 자리 없는 옛 경기도 그려짐", mm.render(mapinfo, None, old, "t", "s")[:4] == b"\x89PNG")
check("가장 많이 죽은 곳", mm.spots(mapinfo, [{"x": 1, "y": 1}] * 2) == [("A 메인", 2)])
try:
    open(os.path.join(BOT_DIR, "..", "전적그림", "미리보기_이판자세히_가짜.png"), "wb").write(png)
except OSError:
    pass

print("\n[4] 버튼")
from cogs import match_map as cog  # noqa: E402

mid = "a1b2c3d4-0000-4000-8000-1234567890ab"
view = cog.map_view(mid, 123456789012345678)
btn = view.children[0]
check("custom_id 모양", btn.custom_id == f"akgui:mmap:{mid}:123456789012345678", btn.custom_id)
check("영속 뷰(timeout 없음)", view.timeout is None)
pat = cog.MatchMapButton.__discord_ui_compiled_template__
mt = pat.fullmatch(btn.custom_id)
check("재시작 뒤 정규식으로 되살림", mt and mt["mid"] == mid and mt["uid"] == "123456789012345678")
check("경기 ID 없으면 버튼 없음", cog.map_view(None, 1) is None)
check("100자 넘으면 버튼 없음", cog.map_view("a" * 95, 1) is None)

print("\n[5] 경기 알림 카드에 버튼")
import discord  # noqa: E402
from utils import match_feed  # noqa: E402


class Chan:
    def __init__(self):
        self.sent, self.guild = [], None

    async def send(self, **kw):
        self.sent.append(kw)


full = {"metadata": {"matchid": mid, "game_start": 9_999_999_999, "map": "Haven", "mode": "Competitive",
                     "mode_id": "competitive"},
        "players": {"all_players": PLAYERS}, "rounds": [], "kills": []}
stat = {"kills": 8, "deaths": 0, "assists": 0, "headshots": 1, "bodyshots": 1, "legshots": 0, "damage_made": 500,
        "score": 300, "total_rounds": 2, "won": True, "agent": "Jett", "tier": 12}


async def post():
    ch = Chan()
    bot = type("B", (), {"get_channel": lambda self, cid: ch})()
    match_feed.get_allowed_channel_id = lambda g, e: 1
    match_feed.notify_prefs.is_enabled = lambda uid, key: asyncio.sleep(0, True)
    match_feed.match_feed_store.prime = lambda uid, ids: asyncio.sleep(0, False)
    match_feed.match_feed_store.seen = lambda uid: asyncio.sleep(0, set())
    match_feed.match_feed_store.mark = lambda uid, ids: asyncio.sleep(0, None)
    match_feed.stat_art.match_card = lambda data: asyncio.sleep(0, None)
    await match_feed.post_new_matches(bot, 42, "Me#KR1", [full], lambda m: stat)
    return ch.sent


sent = asyncio.run(post())
v = sent[0].get("view") if sent else None
check("카드에 '이 판 자세히 보기' 버튼", isinstance(v, discord.ui.View)
      and v.children[0].custom_id == f"akgui:mmap:{mid}:42", sent and sent[0].keys())

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 이 판 자세히 보기 전부 정상")
