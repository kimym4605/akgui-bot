# -*- coding: utf-8 -*-
"""🏆 주간 기록 순위(`utils/week_records.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_week_records.py

  [1] 경기 하나 → 등록자마다 따로 더한다 (미등록자·데스매치·상세 없음은 빠짐)
  [2] 순위 — 첫킬 횟수(같으면 첫 교전 승률) · 클러치 횟수(같으면 큰 N) · 에이스 없으면 4킬
  [3] 모으기 — BATCH개씩 상세를 붙이고, 그 주 기간·라운드제 모드만 읽는다
  [4] 글·임베드 모양, 빈 부문은 빠짐, 아무것도 없으면 None
"""
import asyncio
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_week_records_test"

from utils import week_records as wr  # noqa: E402

# 🪪 이름→puuid 조회도 가짜로(2026-12-17) — 이 테스트는 DB 없이 돌아요.
wr.match_store.puuids_for_keys_sync = lambda keys: {}

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


RED = ["me", "r2", "r3", "r4", "r5"]
BLUE = ["b1", "b2", "b3", "b4", "b5"]


def match(rounds_kills, winners, mode="competitive", mid="m"):
    players = [{"puuid": p, "name": p.upper(), "tag": "KR", "team": "Red" if p in RED else "Blue"}
               for p in RED + BLUE]
    kills = [{"round": r, "kill_time_in_round": t, "killer_puuid": k, "victim_puuid": v}
             for r, evs in enumerate(rounds_kills) for t, k, v in evs]
    return {"metadata": {"mode_id": mode, "matchid": mid}, "players": {"all_players": players},
            "rounds": [{"winning_team": w} for w in winners], "kills": kills}


ace = [(1000 * i, "me", b) for i, b in enumerate(BLUE, 1)]
b1_first = [(100, "b1", "r2"), (200, "me", "b1")]

print("[1] 경기 하나 → 등록자마다")
totals = wr.defaultdict(wr._empty)
wr.tally_match(match([ace, b1_first], ["Red", "Red"]), {"me#kr", "b1#kr", "nobody#kr"}, totals)
check("me: 1판 2라운드 · 에이스 1 · 첫킬 1", (totals["me#kr"]["games"], totals["me#kr"]["rounds"],
                                         totals["me#kr"]["aces"], totals["me#kr"]["first_kills"]) == (1, 2, 1, 1),
      dict(totals["me#kr"]))
check("b1(상대 팀 등록자)도 따로: 첫킬 1 · 첫데스 1", (totals["b1#kr"]["first_kills"], totals["b1#kr"]["first_deaths"]) == (1, 1),
      dict(totals["b1#kr"]))
check("미등록자(r2)는 안 센다", "r2#kr" not in totals)
wr.tally_match(match([ace], ["Red"], mode="deathmatch"), {"me#kr"}, totals)
wr.tally_match({"metadata": {"mode_id": "competitive"}, "players": {"all_players": [{"name": "ME", "tag": "KR"}]}},
               {"me#kr"}, totals)
check("데스매치·상세 없는 판은 판 수에 안 들어감", totals["me#kr"]["games"] == 1, totals["me#kr"]["games"])

print("\n[2] 순위")


def T(**k):
    t = wr._empty()
    t.update(k)
    t["games"] = 1
    return t


tot = {
    "a": T(first_kills=10, first_deaths=10, clutches=[2], quads=1),
    "b": T(first_kills=10, first_deaths=2, clutches=[2, 2]),
    "c": T(first_kills=12, first_deaths=20, clutches=[3, 2]),
    "d": T(first_kills=0, clutches=[]),
}
r = wr.rank(tot)
check("첫킬: 많은 순, 같으면 첫 교전 승률 (c 12 → b 10(83%) → a 10(50%))",
      [k for k, _ in r["first_kills"]] == ["c", "b", "a"], [k for k, _ in r["first_kills"]])
check("클러치: 횟수 같으면 큰 N (c 1대3 → b → a)", [k for k, _ in r["clutches"]] == ["c", "b", "a"],
      [k for k, _ in r["clutches"]])
check("에이스가 아무도 없으면 4킬로", r["aces_key"] == "quads" and [k for k, _ in r["aces"]] == ["a"], r["aces"])
check("0회는 순위에 안 나옴", all(k != "d" for cat in ("first_kills", "clutches", "aces") for k, _ in r[cat]))
tot["d"]["aces"] = 1
check("에이스가 한 명이라도 있으면 에이스", wr.rank(tot)["aces_key"] == "aces")
tot["a"].update(plants=3, defuses=1)
tot["b"].update(plants=2, defuses=2)
tot["c"].update(plants=5, defuses=0)
check("💣 스파이크: 설치+해체 많은 순, 같으면 해체 많은 쪽 (c 5 → b 4(해체2) → a 4(해체1)), 0회 제외",
      [k for k, _ in wr.rank(tot)["spike"]] == ["c", "b", "a"], [k for k, _ in wr.rank(tot)["spike"]])

print("\n[3] 모으기")


class FakeCol:
    def __init__(self, docs):
        self.docs, self.q = docs, None

    def find(self, q, proj=None):
        self.q = q
        return iter(self.docs)


summaries = [{"summary": {**match([ace], ["Red"], mid=f"m{i}"), "rounds": None, "kills": None}} for i in range(45)]
batches = []


def fake_details(batch):
    batches.append(len(batch))
    return [{**m, **match([ace], ["Red"], mid=m["metadata"]["matchid"])} for m in batch]


wr.match_store._matches = FakeCol(summaries)
wr.match_store._with_details_sync = fake_details
res = asyncio.run(wr.weekly("2026-W51", {"me#kr": 7}))
check(f"🚨 {wr.BATCH}개씩 나눠 상세를 붙인다", batches == [20, 20, 5], batches)
check("45판 에이스 45회", res and res["aces"] == [(7, res["aces"][0][1])] and res["aces"][0][1]["aces"] == 45, res and res["aces"])
q = wr.match_store._matches.q
check("그 주 기간 · 라운드제 모드만 · 등록자 경기만", q["at"]["$gte"] == wr.duo_stats.week_bounds("2026-W51")[0]
      and "deathmatch" not in q["mode"]["$in"] and q["riots"] == {"$in": ["me#kr"]}, q)
check("등록자가 없으면 None", asyncio.run(wr.weekly("2026-W51", {})) is None)
wr.match_store._matches = FakeCol([])
check("경기가 없으면 None(발표 안 함)", asyncio.run(wr.weekly("2026-W51", {"me#kr": 7})) is None)


class Broken:
    def find(self, *a, **k):
        raise RuntimeError("db down")


wr.match_store._matches = Broken()
check("🚨 DB가 죽어도 None", asyncio.run(wr.weekly("2026-W51", {"me#kr": 7})) is None)

print("\n[4] 글·임베드")
r = {"first_kills": [(1, T(first_kills=14, first_deaths=10))], "clutches": [(2, T(clutches=[2, 3]))],
     "aces": [], "aces_key": "aces", "aces_label": "에이스", "players": 13}
lines = wr.field_lines(r)
check("빈 부문(에이스)은 빠짐", [n for n, _ in lines] == ["⚡ 첫킬왕", "🧊 클러치왕"], lines)
check("첫킬 줄", lines[0][1] == "🥇 <@1> · **14회** (첫 교전 58%)", lines[0][1])
check("클러치 줄 (최고 N)", lines[1][1] == "🥇 <@2> · **2회** (최고 1대3)", lines[1][1])
r_sp = {**r, "spike": [(3, T(plants=5, defuses=2))]}
sp_lines = wr.field_lines(r_sp)
check("💣 스파이크 장인 칸 (맨 아래)", sp_lines[-1] == ("💣 스파이크 장인", "🥇 <@3> · **7회** (설치 5 · 해체 2)"),
      sp_lines[-1])
r_only = {"first_kills": [], "clutches": [], "aces": [], "aces_key": "aces", "aces_label": "에이스",
          "spike": [("me#kr", T(plants=1))]}
wr.rank = lambda totals, top=wr.TOP: r_only
wr.match_store._matches = FakeCol(summaries[:1])
res = asyncio.run(wr.weekly("2026-W51", {"me#kr": 7}))
check("스파이크만 있어도 발표한다 (디스코드 ID로 바뀜)", res and res["spike"][0][0] == 7, res and res.get("spike"))

from cogs import weekly_mvp  # noqa: E402

e = weekly_mvp.build_records_embed("2026-W51", r)
check("임베드: 제목·참여 수·칸 2개", e.title == "🏆 2026-W51 주간 기록" and "13명" in e.description and len(e.fields) == 2,
      (e.title, e.description, len(e.fields)))

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 주간 기록 순위 전부 정상")
