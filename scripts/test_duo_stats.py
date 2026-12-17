# -*- coding: utf-8 -*-
"""🤝 듀오 궁합(`utils/duo_stats.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_duo_stats.py

  [1] 같은 파티 짝 뽑기 — 다른 파티·다른 팀·파티 없음은 짝이 아님, 등록자만, 이긴 판
  [2] 주간 순위 — 이긴 판 → 승률 → 판 수, 최소 판 수, 🚨 한 사람은 한 번만(셋이 한 파티)
  [3] 주차 → 기간 (월요일 00:00 KST)
  [4] 글 모양 — /전적 '함께한 사람', 주간결산 임베드
  [5] /전적·주간결산 연결 (가짜 저장소)
"""
import asyncio
import os
import sys
from datetime import datetime, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_duo_test"

from utils import duo_stats as ds  # noqa: E402

# 🪪 이름→puuid 조회도 가짜로(2026-12-17) — 이 테스트는 DB 없이 돌아요.
ds.match_store.puuids_for_keys_sync = lambda keys: {}

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


def P(name, team, party):
    return {"name": name, "tag": "KR", "team": team, "party_id": party}


def summary(players, red_won=True):
    return {"players": {"all_players": players},
            "teams": {"red": {"has_won": red_won}, "blue": {"has_won": not red_won}}}


print("[1] 같은 파티 짝")
s = summary([P("A", "Red", "p1"), P("B", "Red", "p1"), P("C", "Red", "p2"), P("D", "Blue", "p3"),
             P("E", "Blue", "p3"), P("F", "Blue", None)], red_won=True)
pairs = ds.party_pairs(s)
check("같은 파티끼리만 (A+B, D+E)", sorted((a, b) for a, b, _ in pairs) == [("a#kr", "b#kr"), ("d#kr", "e#kr")], pairs)
check("이긴 팀 짝은 승, 진 팀 짝은 패", dict(((a, b), w) for a, b, w in pairs) == {("a#kr", "b#kr"): True,
                                                                           ("d#kr", "e#kr"): False})
check("등록자만 — A만 등록이면 짝 없음", ds.party_pairs(s, {"a#kr", "c#kr"}) == [])
check("팀이 없는 모드(데스매치)는 짝 없음", ds.party_pairs({**s, "teams": {}}) == [])
odd = summary([P("A", "Red", "p1"), P("B", "Blue", "p1")])
check("파티가 같아도 팀이 다르면 짝 아님(이상한 데이터)", ds.party_pairs(odd) == [])

print("\n[2] 주간 순위")
pr = [
    {"a": "a", "b": "b", "games": 8, "wins": 6},
    {"a": "c", "b": "d", "games": 3, "wins": 3},
    {"a": "e", "b": "f", "games": 12, "wins": 6},
    {"a": "g", "b": "h", "games": 2, "wins": 2},     # 판 수 모자람
]
r = ds.rank_duos(pr)
check("이긴 판 많은 순 (a+b 6승 = e+f 6승이면 승률 높은 a+b 먼저)",
      [(x["a"], x["b"]) for x in r] == [("a", "b"), ("e", "f"), ("c", "d")], r)
check("최소 판 수 못 채우면 빠짐", all(x["a"] != "g" for x in r))
trio = [{"a": "x", "b": "y", "games": 10, "wins": 8}, {"a": "x", "b": "z", "games": 10, "wins": 8},
        {"a": "y", "b": "z", "games": 10, "wins": 8}, {"a": "m", "b": "n", "games": 5, "wins": 3}]
r = ds.rank_duos(trio)
check("🚨 셋이 한 파티여도 한 사람은 한 번만 → 2등은 다른 듀오", len(r) == 2 and (r[1]["a"], r[1]["b"]) == ("m", "n"), r)

print("\n[3] 주차 → 기간")
st, en = ds.week_bounds("2026-W51")
check("W51 = 12/14(월) 00:00 KST ~ 12/21 00:00 KST",
      st == datetime(2026, 12, 13, 15, tzinfo=timezone.utc) and en == datetime(2026, 12, 20, 15, tzinfo=timezone.utc),
      (st, en))
check("연초 W01도", ds.week_bounds("2027-W01")[0] == datetime(2027, 1, 3, 15, tzinfo=timezone.utc),
      ds.week_bounds("2027-W01")[0])

print("\n[4] 글 모양")
t = ds.partners_text([{"user_id": 11, "games": 18, "wins": 8}, {"user_id": 22, "games": 3, "wins": 3}])
print("     " + t.replace("\n", "\n     "))
check("멘션 · 판 · 승 · 승률", t.startswith("<@11> · 18판 8승 (44%)\n<@22> · 3판 3승 (100%)"), t)
check("없으면 None", ds.partners_text([]) is None)

from cogs import weekly_mvp  # noqa: E402

e = weekly_mvp.build_duo_embed("2026-W51", [{"a_id": 1, "b_id": 2, "games": 8, "wins": 6},
                                            {"a_id": 3, "b_id": 4, "games": 5, "wins": 3}])
check("주간 임베드: 1등 크게", "<@1> + <@2>" in e.description and "8판 6승" in e.description and "75%" in e.description,
      e.description)
check("주간 임베드: 2등부터 메달", e.fields and e.fields[0].value.startswith("🥈 <@3> + <@4>"), e.fields)
e1 = weekly_mvp.build_duo_embed("2026-W51", [{"a_id": 1, "b_id": 2, "games": 3, "wins": 1}])
check("한 듀오뿐이면 '그다음' 칸 없음", not e1.fields)

print("\n[5] 연결 (가짜 저장소)")


class FakeCol:
    def __init__(self, docs):
        self.docs, self.q = docs, []

    def find(self, q, proj=None):
        self.q.append(q)
        return list(self.docs)


now = datetime.now(timezone.utc)
games = [summary([P("Me", "Red", "p"), P("Bud", "Red", "p"), P("Stranger", "Red", "p")], red_won=w)
         for w in (True, True, False)] + [summary([P("Me", "Red", "q"), P("Pal", "Red", "q")])]
ds.match_store._matches = FakeCol([{"summary": g} for g in games])
rows = asyncio.run(ds.partners("me", "KR", {"me#kr": 1, "bud#kr": 2, "pal#kr": 3}))
check("함께한 사람: Bud 3판 2승 · Pal 1판은 빠짐 · 미등록자(Stranger)는 안 나옴",
      rows == [{"user_id": 2, "games": 3, "wins": 2}], rows)
check("이 계정이 나온 경기만 읽는다", ds.match_store._matches.q[-1]["riots"] == "me#kr", ds.match_store._matches.q)
check("등록자가 나뿐이면 DB를 안 읽는다", asyncio.run(ds.partners("me", "KR", {"me#kr": 1})) == [])

best = asyncio.run(ds.best_duos("2026-W51", {"me#kr": 1, "bud#kr": 2, "pal#kr": 3}))
check("주간: me+bud 3판 2승 1등", best == [{"a_id": 2, "b_id": 1, "games": 3, "wins": 2}], best)
check("주간 쿼리는 그 주 기간", ds.match_store._matches.q[-1]["at"]["$gte"] == st, ds.match_store._matches.q[-1])
check("한 사람이 두 계정이면 자기 자신과 듀오가 안 된다",
      asyncio.run(ds.best_duos("2026-W51", {"me#kr": 1, "bud#kr": 1})) == [])


class Broken:
    def find(self, *a, **k):
        raise RuntimeError("db down")


ds.match_store._matches = Broken()
check("🚨 DB가 죽어도 빈 목록(그 칸·발표만 빠짐)",
      asyncio.run(ds.partners("me", "KR", {"me#kr": 1, "bud#kr": 2})) == []
      and asyncio.run(ds.best_duos("2026-W51", {"me#kr": 1, "bud#kr": 2})) == [])

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 듀오 궁합 전부 정상")
