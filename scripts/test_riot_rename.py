# -*- coding: utf-8 -*-
"""🪪 라이엇 아이디를 바꾼 사람 — 옛 이름으로 남은 경기에서도 '나'를 찾는지 (2026-12-17).

    python scripts/test_riot_rename.py

네트워크·DB 없이 돌아요(가짜 경기, DB 조회 함수는 가짜로 바꿔 끼워요).
신고: `언니 연하녀 어때요#010` → `뜨르므즈 므르그#싫은뒈`로 바꾼 사람이 `/전적`에서
"최근 경기 기록을 찾지 못했어요"만 봤어요(경기 안 이름이 전부 옛 이름).
"""
import asyncio
import copy
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

from utils import match_store  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(f"  {'OK  ' if ok else 'FAIL'}  {name}" + (f" - {detail}" if not ok and detail != "" else ""))
    if not ok:
        fails += 1


ME = "me-puuid"
OLD, NEW = ("언니 연하녀 어때요", "010"), ("뜨르므즈 므르그", "싫은뒈")


def player(puuid, name, tag, team="Red", kills=10):
    return {"puuid": puuid, "name": name, "tag": tag, "team": team, "currenttier": 16,
            "stats": {"kills": kills, "deaths": 5, "assists": 3, "score": 3000,
                      "headshots": 10, "bodyshots": 20, "legshots": 2}}


def match(mid, me_name, me_tag, others, duo=None):
    ps = [player(ME, me_name, me_tag)]
    if duo:
        ps.append(player(duo, "듀오", "0001"))
    ps += [player(o, f"남{o}", "kr1", team="Blue") for o in others]
    return {"metadata": {"matchid": mid, "mode": "Competitive", "mode_id": "competitive",
                         "map": "Haven", "game_start": 1765000000, "rounds_played": 20},
            "players": {"all_players": ps, "red": [p for p in ps if p["team"] == "Red"]},
            "teams": {"red": {"has_won": True, "rounds_won": 13, "rounds_lost": 7},
                      "blue": {"has_won": False, "rounds_won": 7, "rounds_lost": 13}},
            "rounds": [], "kills": []}


def me_in(m):
    return next((p for p in m["players"]["all_players"] if p["puuid"] == ME), None)


# DB 조회는 가짜로 — 아무것도 모르는 상태에서 시작해요.
known: dict = {}
match_store.puuids_for_keys_sync = lambda keys: {k: known[k] for k in keys if k in known}
match_store.remember_puuid_sync = lambda n, t, p: known.__setitem__(match_store.riot_key(n, t), p)
match_store._puuid_cache.clear()

print("\n[1] rename_players / align")
m1 = match("m1", *OLD, ["a", "b"])
before = copy.deepcopy(m1)
r = match_store.rename_players(m1, {ME: NEW})
check("그 칸 이름이 지금 이름으로", (me_in(r)["name"], me_in(r)["tag"]) == NEW, me_in(r))
check("red 목록도 같이", r["players"]["red"][0]["name"] == NEW[0])
check("🚨 원본은 그대로(henrik 캐시 공유)", m1 == before)
check("다른 사람은 그대로", [p["name"] for p in r["players"]["all_players"][1:]] == ["남a", "남b"])
check("바꿀 게 없으면 원본 그대로", match_store.rename_players(m1, {"zzz": NEW}) is m1)
m_dup = match("m2", *NEW, ["a"])
check("이미 지금 이름이면 안 건드림", match_store.rename_players(m_dup, {ME: NEW}) is m_dup)
check("puuid 없으면 align은 그대로", match_store.align([m1], *NEW, None)[0] is m1)
check("이상한 값도 안 죽음", match_store.rename_players(None, {ME: NEW}) is None
      and match_store.rename_players({"players": None}, {ME: NEW}) == {"players": None})

print("\n[2] puuid_from_matches — 이 이름으로 받아 온 목록에서 '나' 찾기")
olds = [match(f"o{i}", *OLD, [f"x{i}", f"y{i}"]) for i in range(3)]
check("옛 이름만 있어도 모든 판에 나온 사람 = 나", match_store.puuid_from_matches(olds, *NEW) == ME)
mixed = [match("n1", *NEW, ["q"])] + olds
check("지금 이름이 한 판이라도 있으면 그 사람", match_store.puuid_from_matches(mixed, *NEW) == ME)
duos = [match(f"d{i}", *OLD, [f"x{i}"], duo="duo-puuid") for i in range(3)]
check("듀오로만 했으면(모든 판에 둘) 못 정함", match_store.puuid_from_matches(duos, *NEW) is None)
check("…hint가 있으면 그걸로", match_store.puuid_from_matches(duos, *NEW, hint=ME) == ME)
check("…hint가 그 판들에 없으면 안 믿음", match_store.puuid_from_matches(duos, *NEW, hint="엉뚱") is None)
known[match_store.riot_key(*NEW)] = ME
check("…기억해 둔 값이 있으면 그걸로", match_store.puuid_from_matches(duos, *NEW) == ME)
known.clear()
check("한 판뿐이면 10명 다 '모든 판'이라 못 정함", match_store.puuid_from_matches(olds[:1], *NEW) is None)
check("빈 목록", match_store.puuid_from_matches([], *NEW) is None)

print("\n[3] align_fetched + /전적 집계")
from cogs.rank import _extract_player_match_stats, aggregate_match_stats  # noqa: E402

check("고치기 전: 지금 이름으로는 못 찾음(신고 그대로)", aggregate_match_stats(olds, *NEW) is None)
fixed = asyncio.run(match_store.align_fetched(olds, *NEW))
stats = aggregate_match_stats(fixed, *NEW)
check("고친 뒤: 3판 다 잡힘", bool(stats) and stats["matches_counted"] == 3, stats and stats.get("matches_counted"))
check("찾은 puuid를 기억", known.get(match_store.riot_key(*NEW)) == ME)
check("미션 판정 쪽(_extract)도 잡힘", _extract_player_match_stats(fixed[0], *NEW) is not None)
check("받은 목록 원본은 그대로", me_in(olds[0])["name"] == OLD[0])
known.clear()
fixed2 = asyncio.run(match_store.align_fetched(duos, *NEW, ME))
check("랭크 응답 puuid를 넘기면 듀오여도 잡힘", aggregate_match_stats(fixed2, *NEW)["matches_counted"] == 3)

print("\n[4] 저장소 찾기 조건")
known.clear()
q, p = match_store.owner_query_sync(*NEW)
check("모르면 예전처럼 이름으로만", q == {"riots": match_store.riot_key(*NEW)} and p is None, q)
known[match_store.riot_key(*NEW)] = ME
q, p = match_store.owner_query_sync(*NEW)
check("알면 이름 또는 puuid", q == {"$or": [{"riots": match_store.riot_key(*NEW)}, {"puuids": ME}]} and p == ME, q)
k2 = "남a#kr1"
qs, names = match_store.owners_query_sync({match_store.riot_key(*NEW), k2})
check("여러 명: 아는 사람만 puuid로", qs["$or"][1] == {"puuids": {"$in": [ME]}}
      and sorted(qs["$or"][0]["riots"]["$in"]) == sorted([match_store.riot_key(*NEW), k2]), qs)
check("여러 명: 이름표는 riot_key로 비교되게",
      match_store.riot_key(*names[ME]) == match_store.riot_key(*NEW), names)
known.clear()
qs, names = match_store.owners_query_sync({k2})
check("여러 명: 아무도 모르면 이름으로만", qs == {"riots": {"$in": [k2]}} and names == {})
check("split_key", match_store.split_key("뜨르므즈 므르그#싫은뒈") == ("뜨르므즈 므르그", "싫은뒈"))

print("\n[5] 듀오·주간 기록이 옛 이름 경기를 지금 이름으로 셈")
from utils import duo_stats  # noqa: E402

pair_m = match("p1", *OLD, ["x"], duo="duo-puuid")
for p_ in pair_m["players"]["all_players"]:
    p_["party_id"] = "party-1" if p_["puuid"] in (ME, "duo-puuid") else "solo-" + p_["puuid"]
me_key, duo_key = match_store.riot_key(*NEW), "듀오#0001"
check("고치기 전엔 그 짝이 안 보임", duo_stats.party_pairs(pair_m, {me_key, duo_key}) == [])
renamed = match_store.rename_players(pair_m, {ME: match_store.split_key(me_key)})
check("고친 뒤엔 짝으로 잡힘", duo_stats.party_pairs(renamed, {me_key, duo_key}) == [(me_key, duo_key, True)]
      or duo_stats.party_pairs(renamed, {me_key, duo_key}) == [(duo_key, me_key, True)],
      duo_stats.party_pairs(renamed, {me_key, duo_key}))

print(f"\n{'통과' if not fails else f'실패 {fails}개'}")
sys.exit(1 if fails else 0)
