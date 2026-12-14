# -*- coding: utf-8 -*-
"""🎬 경기 하이라이트(`utils/match_highlights.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_match_highlights.py

  [1] 에이스·4킬·3킬 — 🚨 팀킬은 안 센다
  [2] 클러치 — 혼자 남은 순간의 적 수 · 🚨 진 라운드는 안 침 · 1대1은 안 침
  [3] 첫킬·첫데스 — 시간순 첫 킬 (기록 순서가 섞여 와도)
  [4] 계산 못 하는 경기는 None (데스매치·기록 없음·선수 없음·세 팀)
  [5] 글 모양 — 큰 것 한 줄 + 첫킬 작은 줄, 같은 클러치는 ×N
  [6] 🚨 이상한 데이터로도 터지지 않는다 (알림이 막히면 안 됨)
  [7] 경기 알림 카드에 붙는다 (그림 카드 / 글 카드 둘 다)
"""
import asyncio
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_highlights_test"

from utils import match_highlights as mh  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


RED = ["me", "r2", "r3", "r4", "r5"]
BLUE = ["b1", "b2", "b3", "b4", "b5"]


def match(rounds_kills, winners, mode="competitive"):
    """rounds_kills[i] = [(시각ms, 킬러, 희생자), ...] (순서 아무렇게나), winners[i] = 'Red'/'Blue'"""
    players = [{"puuid": p, "name": "Me" if p == "me" else p, "tag": "KR1" if p == "me" else "0",
                "team": "Red" if p in RED else "Blue"} for p in RED + BLUE]
    kills = []
    for r, evs in enumerate(rounds_kills):
        for t, killer, victim in evs:
            kills.append({"round": r, "kill_time_in_round": t, "killer_puuid": killer, "victim_puuid": victim,
                          # 🚨 일부러 틀린 팀을 적어요 — 코드는 명단을 봐야 해요(킬 기록의 팀 칸이 아니라)
                          "victim_team": "Blue"})
    return {"metadata": {"mode_id": mode}, "players": {"all_players": players},
            "rounds": [{"winning_team": w} for w in winners], "kills": kills}


def H(m):
    return mh.player_highlights(m, "me", "kr1")     # 대소문자 안 가려요


print("[1] 에이스·4킬·3킬")
ace = [(1000 * i, "me", b) for i, b in enumerate(BLUE, 1)]
quad = [(1000 * i, "me", b) for i, b in enumerate(BLUE[:4], 1)] + [(9000, "r2", "b5")]
triple_tk = [(1000, "me", "b1"), (2000, "me", "b2"), (3000, "me", "b3"), (4000, "me", "r2")]   # 3킬 + 팀킬 1
h = H(match([ace, quad, triple_tk], ["Red", "Red", "Red"]))
check("에이스 1 · 4킬 1 · 3킬 1", (h["aces"], h["quads"], h["triples"]) == (1, 1, 1), h)
check("🚨 팀킬은 킬로 안 센다 (3킬+팀킬 = 4킬 아님)", h["quads"] == 1, h)

print("\n[2] 클러치")
# 우리 팀 4명이 먼저 죽고(나만 남음, 적 3명 살아 있음) → 내가 3명 잡고 이김
clutch3 = [(1000, "b1", "r2"), (1500, "me", "b1"), (2000, "b2", "r3"), (2500, "b2", "r4"), (3000, "b3", "r5"),
           (4000, "me", "b2"), (5000, "me", "b3"), (6000, "me", "b4")]
# 똑같이 혼자 남았는데 짐
lost = [(1000, "b1", "r2"), (2000, "b1", "r3"), (3000, "b1", "r4"), (4000, "b1", "r5"), (5000, "b1", "me")]
# 1대1 (b5는 동료 r2가 먼저 잡아서, 혼자 남았을 땐 b4만 살아 있어요)
one = [(1000, "me", "b1"), (1100, "me", "b2"), (1200, "me", "b3"), (1250, "r2", "b5"), (1300, "b4", "r2"),
       (1400, "b4", "r3"), (1500, "b4", "r4"), (1600, "b4", "r5"), (1700, "me", "b4")]
# (2026-12-14 처음엔 b5를 아무도 안 죽여서 실제론 1대2였어요 — 코드가 1대2로 바르게 잡았어요)
one_v2 = [(1000, "me", "b1"), (1100, "me", "b2"), (1200, "me", "b3"), (1300, "b4", "r2"), (1400, "b4", "r3"),
          (1500, "b4", "r4"), (1600, "b4", "r5"), (1700, "me", "b4"), (1800, "me", "b5")]
h = H(match([clutch3, lost, one], ["Red", "Blue", "Red"]))
check("혼자 남은 **그 순간**의 적 수로 센다 (b1만 죽은 뒤라 1대4)", h["clutches"] == [4], h["clutches"])
check("   └ 혼자 남았을 때 적이 2명이면 1대2 (나머지 둘을 다 잡음 = 에이스)",
      H(match([one_v2], ["Red"]))["clutches"] == [2] and H(match([one_v2], ["Red"]))["aces"] == 1)
check("🚨 진 라운드는 클러치가 아니다", len(h["clutches"]) == 1)
h1 = H(match([one], ["Red"]))
check("1대1은 클러치로 안 친다 (MIN_CLUTCH=2)", h1["clutches"] == [], h1["clutches"])
check("   └ 대신 그 라운드 4킬로는 잡힌다", h1["quads"] == 1, h1)

print("\n[3] 첫킬·첫데스")
shuffled = [(5000, "me", "b2"), (800, "b1", "me"), (3000, "r2", "b1")]      # 시간순 첫 킬은 b1→me
h = H(match([shuffled, [(100, "me", "b1")]], ["Blue", "Red"]))
check("기록 순서가 섞여도 시간순으로 첫 킬을 본다 → 첫데스 1", h["first_deaths"] == 1, h)
check("두 번째 라운드 첫킬 1", h["first_kills"] == 1, h)

print("\n[4] 계산 못 하는 경기 → None")
check("데스매치", H(match([ace], ["Red"], mode="deathmatch")) is None)
check("팀 데스매치(hurm)", H(match([ace], ["Red"], mode="hurm")) is None)
check("킬 기록 없음", H({**match([ace], ["Red"]), "kills": []}) is None)
check("라운드 없음", H({**match([ace], ["Red"]), "rounds": None}) is None)
check("선수 못 찾음(이름 바뀜)", mh.player_highlights(match([ace], ["Red"]), "Other", "KR1") is None)
three = match([ace], ["Red"])
three["players"]["all_players"][9]["team"] = "Green"
check("세 팀(새 모드)", H(three) is None)

print("\n[5] 글 모양")
t = mh.highlight_text({"aces": 1, "quads": 2, "triples": 1, "clutches": [3, 2, 2], "first_kills": 4,
                       "first_deaths": 1, "rounds": 20})
lines = t.split("\n")
check("큰 것 한 줄: 에이스 → 4킬 ×2 → 클러치 큰 순 → 3킬",
      lines[0] == "🔥 **에이스** · 💥 **4킬** ×2 · 🧊 **1대3 클러치** · 🧊 **1대2 클러치** ×2 · ✨ 3킬", lines[0])
check("작은 줄: 첫킬·첫데스", lines[1] == "-# ⚡ 첫킬 4 · 💀 첫데스 1", lines[1])
t0 = mh.highlight_text({"aces": 0, "quads": 0, "triples": 0, "clutches": [], "first_kills": 0,
                        "first_deaths": 2, "rounds": 13})
check("아무것도 없으면 작은 줄만", t0 == "-# ⚡ 첫킬 0 · 💀 첫데스 2", t0)
check("None이면 None", mh.highlight_text(None) is None)

print("\n[6] 🚨 이상한 데이터로도 안 터진다")
weird = [
    {}, {"metadata": None}, {"metadata": {"mode_id": "competitive"}, "players": None},
    {**match([ace], ["Red"]), "kills": [None, {"round": "x"}, {"round": 99, "killer_puuid": "me"}]},
    {**match([ace], ["Red"]), "rounds": [None]},
]
ok = True
for w in weird:
    try:
        mh.text_for(w, "me#KR1")
    except Exception as e:  # noqa: BLE001
        ok = False
        print("     터짐:", repr(e))
check("text_for는 어떤 입력에도 예외를 안 올린다", ok)
check("'#' 없는 아이디는 None", mh.text_for(match([ace], ["Red"]), "me") is None)
check("이름#태그로 바로 글까지", mh.text_for(match([ace], ["Red"]), "Me#KR1").startswith("🔥 **에이스**"))


print("\n[7] 경기 알림 카드에 붙는다")
import discord  # noqa: E402
from utils import match_feed  # noqa: E402

full = match([ace, clutch3], ["Red", "Red"])
full["metadata"].update({"matchid": "hl-1", "game_start": 9_999_999_999, "map": "Haven", "mode": "Competitive"})
for p in full["players"]["all_players"]:
    p.update({"character": "Jett", "stats": {"kills": 5, "deaths": 1, "assists": 0, "headshots": 1, "bodyshots": 1,
                                             "legshots": 0, "score": 300}, "damage_made": 500})
full["teams"] = {"red": {"has_won": True, "rounds_won": 2, "rounds_lost": 0},
                 "blue": {"has_won": False, "rounds_won": 0, "rounds_lost": 2}}
stat = {"kills": 8, "deaths": 0, "assists": 0, "headshots": 1, "bodyshots": 1, "legshots": 0, "damage_made": 500,
        "score": 300, "total_rounds": 2, "won": True, "agent": "Jett", "tier": 12}


class Chan:
    def __init__(self):
        self.sent = []
        self.guild = None

    async def send(self, **kw):
        self.sent.append(kw)


async def post(png):
    ch = Chan()
    bot = type("B", (), {"get_channel": lambda self, cid: ch})()
    match_feed.get_allowed_channel_id = lambda g, e: 1
    match_feed.notify_prefs.is_enabled = lambda uid, key: asyncio.sleep(0, True)
    match_feed.match_feed_store.prime = lambda uid, ids: asyncio.sleep(0, False)
    match_feed.match_feed_store.seen = lambda uid: asyncio.sleep(0, set())
    match_feed.match_feed_store.mark = lambda uid, ids: asyncio.sleep(0, None)
    match_feed.stat_art.match_card = lambda data: asyncio.sleep(0, png)
    n = await match_feed.post_new_matches(bot, 1, "Me#KR1", [full], lambda m: stat)
    return n, ch.sent


n, sent = asyncio.run(post(b"\x89PNG fake"))
desc = (sent[0]["embed"].description or "") if sent else ""
check("그림 카드: 하이라이트가 그림 밑 글로 붙는다", n == 1 and desc.startswith("🔥 **에이스**") and "1대4 클러치" in desc,
      desc)
n, sent = asyncio.run(post(None))
desc = (sent[0]["embed"].description or "") if sent else ""
check("글 카드: 맵·모드 줄 밑에 붙는다", n == 1 and desc.startswith("**") and "🔥 **에이스**" in desc, desc)


print("\n[8] 🎬 플레이 스타일 (/전적, 여러 판 합산)")


def armed(m, weapons):
    """**내 킬**마다 무기 이름을 붙여요(순서대로, 모자라면 마지막 것). 남의 킬은 밴달."""
    mine = [k for k in m["kills"] if k["killer_puuid"] == "me"]
    for k in m["kills"]:
        k["damage_weapon_name"] = "Vandal"
    for i, k in enumerate(mine):
        k["damage_weapon_name"] = weapons[min(i, len(weapons) - 1)]
    return m


# 판 하나 = 20라운드(라운드마다 첫 킬은 내가). 에이스 라운드 1 + 1대4 클러치 라운드 1 + 나머지는 첫킬만.
def game(weapons):
    rk = [ace, clutch3] + [[(100, "me", "b1")] for _ in range(18)]
    return armed(match(rk, ["Red"] * 20), weapons)


g1 = game(["Vandal"] * 9 + [None] * 2 + ["Sheriff"] * 14)       # 킬 25 = 에이스 5 + 클러치 라운드 4 + 첫킬 16...
s = mh.style_summary([g1, game(["Phantom"]), {"metadata": {"mode_id": "deathmatch"}}], "me", "KR1")
check("라운드제 판만 센다 (데스매치 빠짐)", s and s["games"] == 2 and s["rounds"] == 40, s and (s["games"], s["rounds"]))
my_kills = sum(1 for k in g1["kills"] if k["killer_puuid"] == "me")
check("무기별 킬 합 = 내가 적을 잡은 킬 수", s["kills"] == 2 * my_kills, (s["kills"], my_kills))
check("이름 없는 킬은 '스킬'", dict(s["weapons"]).get("스킬") == 2, s["weapons"])
check("무기 이름은 한국어(밴달·셰리프·팬텀)", {"밴달", "셰리프", "팬텀"} <= set(dict(s["weapons"])), s["weapons"])
check("클러치·에이스 합산", s["clutches"] == [4, 4] and s["aces"] == 2, (s["clutches"], s["aces"]))
txt = mh.style_text(s)
print("     " + txt.replace("\n", "\n     "))
check("첫 교전 승률 줄", txt.startswith("⚡ 첫 교전 승률 **"), txt)
check("주력 무기 줄은 스킬을 빼고 두 개까지", "🔫 주력 무기 **" in txt and "스킬" not in txt, txt)
check("몇 판·몇 라운드 기준인지", "최근 2경기 · 40라운드 기준" in txt, txt)
check("🚨 라운드가 적으면(30 미만) 안 보여준다", mh.style_text(mh.style_summary([g1], "me", "KR1")) is None)
check("계산할 판이 없으면 None", mh.style_summary([], "me", "KR1") is None)
check("이상한 판이 섞여도 터지지 않는다",
      mh.style_summary([None, {}, g1, {"metadata": {"mode_id": "competitive"}, "kills": [None]}], "me", "KR1")["games"] == 1)


print("\n[9] 💰 경제 · 💣 설치·해체")


def econ_match(loadouts, winners, plants=(), defuses=(), mode="competitive"):
    """loadouts[i] = 그 라운드 **우리 팀(Red)** 각자의 장비값. 적 팀은 늘 4000.
    plants/defuses = 내가 설치/해체한 라운드 번호."""
    m = match([[(100, "me", "b1")] for _ in loadouts], winners, mode=mode)
    for i, r in enumerate(m["rounds"]):
        r["player_stats"] = ([{"player_puuid": p, "economy": {"loadout_value": loadouts[i]}} for p in RED]
                             + [{"player_puuid": p, "economy": {"loadout_value": 4000}} for p in BLUE])
        r["plant_events"] = {"planted_by": {"puuid": "me" if i in plants else "r2"}}
        r["defuse_events"] = {"defused_by": {"puuid": "me"} if i in defuses else None}
    return m


# 14라운드: 0·12는 피스톨, 1~3 에코(1500), 4~11 풀바이(4200), 13 하프바이(2800)
lo = [800, 1500, 1500, 1500] + [4200] * 8 + [800, 2800]
win = ["Red", "Blue", "Red", "Blue"] + ["Red"] * 6 + ["Blue"] * 2 + ["Blue", "Red"]
h = H(econ_match(lo, win, plants={4, 5, 7}, defuses={10}))
check("피스톨 = 0·12번 라운드 (1승 1패)", (h["pistol_played"], h["pistol_won"]) == (2, 1), h)
check("에코 3판 1승 (피스톨은 에코로 안 셈)", (h["eco_played"], h["eco_won"]) == (3, 1), h)
check("풀바이 8판 6승 · 하프바이(2800)는 어디에도 안 셈", (h["full_played"], h["full_won"]) == (8, 6), h)
check("설치 3 · 해체 1 (남이 설치한 건 안 셈)", (h["plants"], h["defuses"]) == (3, 1), h)
hs = H(econ_match([800] * 6, ["Red"] * 6, mode="swiftplay"))
check("신속 플레이 피스톨은 0·4번", hs["pistol_played"] == 2, hs)
hr = H(econ_match([4000] * 4, ["Red"] * 4, plants={1}, mode="spikerush"))
check("스파이크 러시는 경제 안 셈 · 설치는 셈", hr["pistol_played"] == hr["full_played"] == 0 and hr["plants"] == 1, hr)
h_old = H(match([ace, quad], ["Red", "Red"]))
check("장비값·설치 기록 없는 옛 경기: 피스톨만 세고 나머지 0",
      h_old["pistol_played"] == 1 and h_old["eco_played"] == h_old["plants"] == 0, h_old)
txt = mh.highlight_text(h)
check("경기 알림 작은 줄에 설치·해체", txt.endswith("-# ⚡ 첫킬 14 · 💀 첫데스 0 · 💣 설치 3 · ✂️ 해체 1"), txt)
check("설치·해체 0이면 작은 줄 그대로", mh.highlight_text(h_old).endswith("💀 첫데스 0"), mh.highlight_text(h_old))
s = mh.style_summary([econ_match(lo, win, plants={4, 5, 7}, defuses={10})] * 3, "me", "KR1")
txt = mh.style_text(s)
print("     " + txt.replace("\n", "\n     "))
check("/전적 경제 줄", "💰 피스톨 승률 **50%** (3/6) · 에코 3승/9판 · 풀바이 승률 75%" in txt, txt)
check("/전적 설치·해체 줄", "💣 스파이크 설치 **9** · ✂️ 해체 **3**" in txt, txt)
weird_rounds = {**econ_match(lo, win), "rounds": [None, {"player_stats": [None, {"economy": None}]},
                                                  {"plant_events": "x", "defuse_events": {"defused_by": None}}]}
try:
    H(weird_rounds)
    ok = True
except Exception as e:  # noqa: BLE001
    ok, _ = False, print("     터짐:", repr(e))
check("🚨 이상한 라운드 데이터로도 경제 계산이 안 터진다", ok)


print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 경기 하이라이트 전부 정상")
