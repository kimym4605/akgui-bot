# -*- coding: utf-8 -*-
"""📦 전적 저장소(`utils/match_store.py`)와 `/전적`의 "저장된 기록 먼저" 검증 (2026-12-14).

    python scripts/test_match_store.py            # 전부 (테스트 DB 흐름 포함)
    python scripts/test_match_store.py --no-db    # DB 없이 (모양·고리·/전적 흐름만)

⚠️ MONGODB_DB_NAME을 `agwi_match_store_test`로 덮어써서 **운영 DB는 건드리지 않아요.**
   같은 Atlas 클러스터의 다른 DB를 쓰고, 끝나면 지워요. 실제 HenrikDev는 안 불러요.

  [1] 저장 모양: 요약은 v3 모양 그대로 → `/전적` 집계가 원본과 **같은 숫자**를 낸다
  [2] 🚨 저장하면서 **원본 응답을 건드리지 않는다** (henrik_api 캐시가 같은 객체를 다시 내줌)
  [3] 상세: 큰 것(10명 위치·중복 킬·그림 주소)은 빼고, 히트맵 재료(죽은 위치·설치 위치)는 남긴다
  [4] henrik_api 고리: 실제로 받은 200만 넘긴다 (캐시 적중·429는 안 넘김), 고리가 터져도 응답은 그대로
  [5] DB: 같은 경기 두 번 → 한 번만 · 모드별 최신순 · 랭크 저장 · 상세 압축 왕복 · TTL 인덱스
  [6] /전적 흐름 (가짜 HenrikDev)
        ⒜ 빨리 오면 → 예전 그대로 (저장소는 읽지도 않음)
        ⒝ 늦게 오면 → 저장된 기록 먼저 → 같은 메시지를 새 기록으로 바꿈
        ⒞ 늦다가 실패 → 저장된 기록 그대로 + "응답하지 않아" 안내로 바꿈
        ⒟ 바로 실패(429) → 저장된 기록이 있으면 그걸로, 없으면 예전 안내
        ⒠ 🚨 계정 없음(404)은 저장된 기록으로 덮지 않음
        ⒡ 저장된 것도 없으면 → "느려서 조회 중" 안내 → 지우고 새 기록
        ⒢ 🚨 저장된 기록으로는 역할·상위%·주간 악귀력·AI 평을 **하나도** 안 건드림
"""
import asyncio
import copy
import json
import os
import sys
import types
from datetime import datetime, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
# ★ 운영 DB 보호: 반드시 .env 로드 '뒤에' 덮어써요.
os.environ["MONGODB_DB_NAME"] = "agwi_match_store_test"
os.environ["HENRIKDEV_API_KEY"] = "test-key"

USE_DB = "--no-db" not in sys.argv

import discord  # noqa: E402

from utils import henrik_api, match_store  # noqa: E402
from cogs import rank as rank_cog  # noqa: E402

assert match_store._db.name == "agwi_match_store_test", match_store._db.name

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


def _mk_async(fn):
    async def _f(*a, **k):
        return fn(*a, **k)
    return _f


NAME, TAG, ME = "Tester", "KR1", 4242
T0 = 1_797_000_000


def make_match(mid, mode, kills, *, start, won=True, name=NAME, tag=TAG):
    """v3 경기 하나 — HenrikDev가 주는 모양을 줄여서 그대로 흉내 내요."""
    loc = {"x": 100, "y": -200}
    me = {
        "puuid": "p-me", "name": name, "tag": tag, "team": "Red", "level": 100,
        "character": "Jett", "currenttier": 12, "currenttier_patched": "Gold 1",
        "player_card": "card-uuid", "player_title": "title-uuid", "party_id": "party-1",
        "session_playtime": {"minutes": 30}, "platform": {"type": "pc", "os": {"name": "Windows"}},
        "behavior": {"afk_rounds": 0.0}, "ability_casts": {"q_cast": 3},
        "assets": {"card": {"small": "https://img/1.png"}, "agent": {"small": "https://img/2.png"}},
        "stats": {"score": 4500, "kills": kills, "deaths": 10, "assists": 3,
                  "bodyshots": 20, "headshots": 6, "legshots": 2},
        "economy": {"spent": {"overall": 30000}},
        "damage_made": 2800, "damage_received": 2500,
    }
    other = {**copy.deepcopy(me), "puuid": "p-other", "name": "Other", "tag": "0001", "team": "Blue"}
    rounds = [{
        "winning_team": "Red", "end_type": "Eliminated", "bomb_planted": True, "bomb_defused": False,
        "plant_events": {"plant_location": {"x": 1, "y": 2}, "plant_site": "A",
                         "planted_by": {"puuid": "p-me"},
                         "player_locations_on_plant": [{"player_puuid": "p-me", "location": loc}] * 10},
        "defuse_events": {"defuse_location": None, "player_locations_on_defuse": None},
        "player_stats": [{
            "player_puuid": "p-me", "kills": 1, "damage": 150,
            "kill_events": [{"killer_puuid": "p-me", "player_locations_on_kill": [loc] * 10}],
            "economy": {"weapon": {"id": "w", "name": "Vandal", "assets": {"killfeed_icon": "https://img/3.png"}}},
        }],
    }]
    kills_list = [{
        "round": 0, "kill_time_in_round": 15000, "killer_puuid": "p-me", "victim_puuid": "p-other",
        "victim_death_location": {"x": 4018, "y": -903}, "damage_weapon_name": "Vandal",
        "damage_weapon_assets": {"killfeed_icon": "https://img/4.png"},
        "player_locations_on_kill": [{"player_puuid": "p-me", "location": loc}] * 10,
        "assistants": [],
    }]
    return {
        "is_available": True,
        "metadata": {"map": "Haven", "mode": mode.title(), "mode_id": mode, "game_start": start,
                     "matchid": mid, "region": "kr", "rounds_played": 20},
        "players": {"all_players": [me, other]},
        "teams": {"red": {"has_won": won, "rounds_won": 13 if won else 7, "rounds_lost": 7 if won else 13},
                  "blue": {"has_won": not won, "rounds_won": 7 if won else 13, "rounds_lost": 13 if won else 7}},
        "rounds": rounds,
        "kills": kills_list,
    }


# =====================================================================
print("[1] 저장 모양: 요약은 v3 모양 그대로 → 집계 숫자가 같다")
m = make_match("m-1", "competitive", 25, start=T0)
s = match_store.summary_of(m)
orig = rank_cog.aggregate_match_stats([m], NAME, TAG, tier_id=12, rr=40)
again = rank_cog.aggregate_match_stats([s], NAME, TAG, tier_id=12, rr=40)
keys = ("kills", "deaths", "assists", "headshots", "damage_made", "score", "total_rounds", "wins", "kd", "acs", "adr",
        "agwi_score", "agents_ranked", "recent")
check("요약으로 집계해도 원본과 같은 숫자", all(orig[k] == again[k] for k in keys),
      {k: (orig[k], again[k]) for k in keys if orig[k] != again[k]})
p0 = s["players"]["all_players"][0]
check("선수 칸에서 그림 주소·플랫폼·카드·칭호가 빠진다",
      not ({"assets", "platform", "session_playtime", "player_card", "player_title"} & set(p0)), sorted(p0))
check("경제·스킬·파티·행동은 남는다 (나중에 쓸 재료)",
      {"economy", "ability_casts", "party_id", "behavior", "puuid"} <= set(p0), sorted(p0))
doc = match_store._doc_of(m, datetime.now(timezone.utc))
check("문서: 계정 열쇠는 소문자 이름#태그", doc["riots"] == ["other#0001", "tester#kr1"], doc["riots"])
check("문서: 모드는 mode_id 소문자", doc["mode"] == "competitive", doc["mode"])
check("문서: 시작 시각이 UTC datetime", doc["at"] == datetime.fromtimestamp(T0, tz=timezone.utc), doc["at"])
check("시작 시각이 없는 경기는 안 저장", match_store._doc_of({**m, "metadata": {"matchid": "x"}}, doc["at"]) is None)
check("is_available=False 경기는 안 저장", match_store._doc_of({**m, "is_available": False}, doc["at"]) is None)
check("riot_key는 공백·대소문자를 안 가린다", match_store.riot_key(" Tester ", "kr1") == "tester#kr1")


print("\n[2] 🚨 저장하면서 원본 응답을 건드리지 않는다")
m2 = make_match("m-2", "competitive", 20, start=T0)
before = json.dumps(m2, sort_keys=True)
match_store.summary_of(m2)
match_store.detail_blob(m2)
match_store._doc_of(m2, datetime.now(timezone.utc))
check("요약·상세를 만든 뒤에도 원본이 그대로", json.dumps(m2, sort_keys=True) == before)


print("\n[3] 상세: 큰 건 빼고 히트맵 재료는 남긴다")
import zlib  # noqa: E402
detail = json.loads(zlib.decompress(match_store.detail_blob(m2)))
text = json.dumps(detail)
check("10명 위치(player_locations_on_*)가 없다", "player_locations_on" not in text)
check("라운드 안 중복 kill_events가 없다", "kill_events" not in text)
check("그림 주소(assets)가 없다", "https://img" not in text and "assets" not in text)
check("죽은 위치(victim_death_location)는 남는다", detail["kills"][0]["victim_death_location"] == {"x": 4018, "y": -903})
check("설치 위치·사이트는 남는다", detail["rounds"][0]["plant_events"]["plant_location"] == {"x": 1, "y": 2}
      and detail["rounds"][0]["plant_events"]["plant_site"] == "A")
check("라운드별 무기는 남는다", detail["rounds"][0]["player_stats"][0]["economy"]["weapon"]["name"] == "Vandal")


print("\n[4] henrik_api 고리")
seen = []


def sink(path, payload):
    seen.append(path)


def bad_sink(path, payload):
    raise RuntimeError("boom")


async def test_sink():
    henrik_api._cache.clear()
    henrik_api._limiter = henrik_api._RateLimiter(henrik_api.RATE_LIMIT_PER_MIN, henrik_api.RATE_WINDOW_SECONDS)
    responses = {"/ok": (200, {"data": [1]}), "/rl": (429, {}), "/err": (500, {})}

    async def fake_send(session, path, headers, params):
        st, body = responses[path]
        return st, body, 60.0, 20

    real = henrik_api._send
    henrik_api._send = fake_send
    henrik_api.add_response_sink(sink)
    henrik_api.add_response_sink(bad_sink)
    henrik_api.add_response_sink(sink)            # 두 번 달아도 한 번만
    try:
        st, body = await henrik_api.request(None, "/ok", headers={})
        check("고리가 터져도 응답은 그대로 온다", st == 200 and body == {"data": [1]}, (st, body))
        check("실제로 받은 200은 넘긴다 (같은 고리를 두 번 달아도 한 번)", seen == ["/ok"], seen)
        await henrik_api.request(None, "/ok", headers={})
        check("캐시 적중은 안 넘긴다 (이미 넘겼어요)", seen == ["/ok"], seen)
        await henrik_api.request(None, "/rl", headers={}, max_retry_wait=0)
        await henrik_api.request(None, "/err", headers={})
        check("429·500은 안 넘긴다", seen == ["/ok"], seen)
        henrik_api.remove_response_sink(sink)
        henrik_api._cache.clear()
        await henrik_api.request(None, "/ok", headers={})
        check("떼면 더는 안 넘긴다", seen == ["/ok"], seen)
    finally:
        henrik_api._send = real
        henrik_api.remove_response_sink(sink)
        henrik_api.remove_response_sink(bad_sink)
        henrik_api._cache.clear()


asyncio.run(test_sink())


async def test_on_response_routes():
    calls = []
    real_ingest, real_mmr, real_rr = match_store.ingest, match_store.save_mmr, match_store.save_rr
    match_store.ingest = _mk_async(lambda data: calls.append(("ingest", len(data))))
    match_store.save_mmr = _mk_async(lambda data: calls.append(("mmr", data["account"]["name"])))
    match_store.save_rr = _mk_async(lambda name, tag, data: calls.append(("rr", name, len(data))))
    try:
        match_store.on_response("/valorant/v3/matches/kr/A/B", {"data": [{"metadata": {}}]})
        match_store.on_response("/valorant/v3/mmr/kr/pc/A/B", {"data": {"account": {"name": "A"}}})
        match_store.on_response("/valorant/v1/account/A/B", {"data": {"region": "kr"}})
        match_store.on_response("/valorant/v1/mmr-history/kr/A/B", {"name": "A", "tag": "B", "data": [{}, {}]})
        match_store.on_response("/valorant/v3/matches/kr/A/B", {"data": []})
        match_store.on_response("/valorant/v3/matches/kr/A/B", {"errors": []})
        await asyncio.sleep(0.01)
        check("경기 목록 → 경기 저장, mmr → 랭크 저장, 📈 mmr-history → RR 저장, 나머지는 무시",
              calls == [("ingest", 1), ("mmr", "A"), ("rr", "A", 2)], calls)
    finally:
        match_store.ingest, match_store.save_mmr, match_store.save_rr = real_ingest, real_mmr, real_rr


asyncio.run(test_on_response_routes())
# 이벤트 루프 밖에서 불러도 안 터져요(스크립트에서 henrik_api를 쓸 때)
try:
    match_store.on_response("/valorant/v3/matches/kr/A/B", {"data": [{"metadata": {}}]})
    check("이벤트 루프 밖에서 불러도 안 터진다", True)
except Exception as e:  # noqa: BLE001
    check("이벤트 루프 밖에서 불러도 안 터진다", False, repr(e))


# =====================================================================
if USE_DB:
    print("\n[5] DB (테스트 DB)")
    match_store._db.client.drop_database("agwi_match_store_test")
    match_store._index_ready = False
    try:
        batch = [make_match(f"c{i}", "competitive", 10 + i, start=T0 + i * 3600) for i in range(12)]
        batch += [make_match(f"u{i}", "unrated", 30, start=T0 + i * 3600 + 60) for i in range(3)]
        batch += [make_match("dm1", "deathmatch", 40, start=T0 + 99999)]
        added = asyncio.run(match_store.ingest(batch))
        check("16경기 저장", added == 16, added)
        added2 = asyncio.run(match_store.ingest(batch + [make_match("c99", "competitive", 5, start=T0 + 50 * 3600)]))
        check("🚨 같은 경기를 또 받으면 새 것만 (30분마다 같은 10경기를 받아요)", added2 == 1, added2)
        check("상세도 경기마다 하나", match_store._detail.count_documents({}) == 17,
              match_store._detail.count_documents({}))

        got = asyncio.run(match_store.load_for_report("tester", "KR1", 10))
        comp = got["competitive"]
        check("경쟁전 10개, 최신순 (대소문자 달라도 찾는다)", len(comp) == 10
              and [c["metadata"]["matchid"] for c in comp[:3]] == ["c99", "c11", "c10"],
              [c["metadata"]["matchid"] for c in comp[:3]])
        check("일반전 3개 (데스매치는 안 섞임)", len(got["unrated"]) == 3, len(got["unrated"]))
        check("마지막 경기 시각 = 가장 최근 경쟁전/일반전",
              got["last_at"] == datetime.fromtimestamp(T0 + 50 * 3600, tz=timezone.utc), got["last_at"])
        st = rank_cog.aggregate_match_stats(comp, NAME, TAG)
        check("저장된 경기로 /전적 집계가 된다", st is not None and st["matches_counted"] == 10, st and st["matches_counted"])
        check("없는 계정은 빈 목록", asyncio.run(match_store.load_for_report("Nobody", "000", 10))["competitive"] == [])

        asyncio.run(match_store.save_mmr({"account": {"name": "Tester", "tag": "KR1", "puuid": "p-me"},
                                          "current": {"tier": {"id": 15, "name": "Platinum 1"}, "rr": 33},
                                          "peak": {"tier": {"id": 16}}, "seasonal": [1] * 50}))
        mmr = asyncio.run(match_store.load_for_report("tester", "kr1", 10))["mmr"]
        check("랭크 정보 저장 (현재 티어·RR)", mmr and mmr["current"]["rr"] == 33 and mmr["current"]["tier"]["id"] == 15,
              mmr)
        check("시즌 기록 같은 큰 칸은 안 저장", mmr and "seasonal" not in mmr)

        det = asyncio.run(match_store.with_details(comp[:3] + [{"metadata": {"matchid": "없는판"}}]))
        check("🎬 요약에 상세(킬·라운드)를 붙인다 — 원본 요약은 그대로",
              all(m.get("kills") for m in det[:3]) and "kills" not in comp[0] and "kills" not in det[3],
              [bool(m.get("kills")) for m in det])
        d = match_store.load_detail_sync("c3")
        check("상세 압축 → 풀기 왕복", d and d["kills"][0]["damage_weapon_name"] == "Vandal")
        ttl = [ix for ix in match_store._detail.list_indexes() if ix.get("expireAfterSeconds")]
        check("상세는 TTL로 지워진다", ttl and ttl[0]["expireAfterSeconds"] == match_store.DETAIL_KEEP_DAYS * 86400,
              ttl)
        hist = [{"match_id": f"m{i}", "mmr_change_to_last_game": c, "currenttierpatched": "Gold 1",
                 "currenttier": 12, "ranking_in_tier": 40, "date_raw": T0 + i * 3600}
                for i, c in enumerate([10, -20, 15])]
        n1 = match_store._save_rr_sync("Tester", "KR1", hist + [{"match_id": "x"}])
        n2 = match_store._save_rr_sync("tester", "kr1", hist)
        check("📈 RR 기록 저장 — 같은 판은 한 줄 (대소문자 달라도)", (n1, n2) == (3, 0), (n1, n2))
        rr = asyncio.run(match_store.recent_rr("TESTER", "KR1", 10))
        check("📈 최신순으로 읽는다", [h["change"] for h in rr] == [15, -20, 10], rr)
        stats = match_store.stats_sync()
        check("점검 숫자", stats["matches"]["count"] == 17 and stats["detail"]["count"] == 17, stats)

        # 🪪 아이디를 바꾼 사람(2026-12-17): 옛 이름으로 저장된 경기를 새 이름으로 꺼내요.
        match_store._puuid_cache.clear()
        olds = [make_match(f"r{i}", "competitive", 20, start=T0 + i * 3600, name="옛 이름", tag="OLD")
                for i in range(3)]
        for m in olds:
            for p in m["players"]["all_players"]:
                if p["puuid"] == "p-me":
                    p["puuid"] = "p-ren"
        asyncio.run(match_store.ingest(olds))
        got = asyncio.run(match_store.load_for_report("새 이름", "NEW", 10))
        check("🪪 puuid를 모르면 새 이름으로는 못 찾음(예전 그대로)", got["competitive"] == [], len(got["competitive"]))
        asyncio.run(match_store.save_mmr({"account": {"name": "새 이름", "tag": "NEW", "puuid": "p-ren"},
                                          "current": {"tier": {"id": 15, "name": "Platinum 1"}, "rr": 0}}))
        check("🪪 랭크 응답에서 이름→puuid를 기억", match_store._ids.find_one({"_id": "새 이름#new"})["puuid"] == "p-ren")
        match_store._puuid_cache.clear()           # 봇을 다시 켠 것처럼 — DB에서 다시 읽어요
        got = asyncio.run(match_store.load_for_report("새 이름", "NEW", 10))
        st = rank_cog.aggregate_match_stats(got["competitive"], "새 이름", "NEW")
        check("🪪 옛 이름 경기 3판을 새 이름으로 꺼내 /전적 집계", st is not None and st["matches_counted"] == 3,
              st and st["matches_counted"])
        q, pid = match_store.owner_query_sync("새 이름", "NEW")
        check("🪪 저장소 찾기 조건에 puuid", pid == "p-ren" and match_store._matches.count_documents(q) == 3, q)
    finally:
        match_store._db.client.drop_database("agwi_match_store_test")
else:
    print("\n[5] DB — 건너뜀 (--no-db)")


# =====================================================================
print("\n[6] /전적 흐름 (가짜 HenrikDev)")

COMP = [make_match(f"fc{i}", "competitive", 20, start=T0 + i) for i in range(10)]     # 새 기록: 20킬
STORED_COMP = [make_match(f"sc{i}", "competitive", 10, start=T0 + i) for i in range(10)]  # 저장 기록: 10킬
MMR_OK = (200, {"data": {"current": {"tier": {"id": 12, "name": "Gold 1"}, "rr": 40}}})


class FakeMsg:
    def __init__(self, args, kwargs):
        self.args, self.kwargs = args, kwargs
        self.edits = []
        self.deleted = False

    async def edit(self, **kw):
        self.edits.append(kw)

    async def delete(self):
        self.deleted = True


class Rec:
    def __init__(self):
        self.sent = []          # FakeMsg
        self.sample, self.weekly, self.position, self.tier, self.coach = [], [], [], [], []
        self.stored_loads = 0
        self.timing = None


class FakeMember(discord.Member):
    def __init__(self, uid):   # noqa: D401
        self._fake_id = uid

    @property
    def id(self):
        return self._fake_id


class FakeInter:
    def __init__(self, rec):
        self.user = FakeMember(ME)

        async def send(*a, **k):
            msg = FakeMsg(a, k)
            rec.sent.append(msg)
            return msg
        self.followup = type("F", (), {"send": staticmethod(send)})()


RR_HIST = [{"change": 18}, {"change": -17}, {"change": 20}]     # 📈 최신순
DETAIL_CALLS = []      # 🎬 플레이 스타일이 저장된 상세를 읽으러 간 횟수


def install(rec, *, delay=0.0, fresh=None, raises=None, stored=True, stored_unrated=None):
    """delay초 뒤에 fresh(=mmr 응답 튜플, 경쟁전 튜플)를 주거나 raises를 던지는 가짜 HenrikDev."""
    fresh = fresh or (MMR_OK, (200, {"data": COMP}))

    async def fake_mmr(session, headers, region, name, tag):
        await asyncio.sleep(delay)
        if raises:
            raise raises
        return fresh[0]

    async def fake_matches(session, headers, region, name, tag, size, mode):
        await asyncio.sleep(delay)
        if raises:
            raise raises
        return fresh[1] if mode == "competitive" else (200, {"data": []})

    async def fake_detect(session, headers, name, tag):
        return None, 404

    async def fake_load(name, tag, limit):
        rec.stored_loads += 1
        if not stored:
            return None
        return {"competitive": STORED_COMP[:limit], "unrated": stored_unrated or [],
                "mmr": {"current": {"tier": {"id": 11, "name": "Silver 3"}, "rr": 90}},
                "last_at": datetime(2026, 12, 14, 3, 17, tzinfo=timezone.utc)}

    rank_cog.fetch_current_mmr = fake_mmr
    rank_cog.fetch_matches_by_mode = fake_matches
    rank_cog.henrik_api.detect_region = fake_detect
    rank_cog.match_store.load_for_report = fake_load
    rank_cog.match_store.recent_rr = _mk_async(lambda name, tag, limit=10: RR_HIST)
    rank_cog.duo_stats.partners = _mk_async(lambda *a, **k: [{"user_id": 77, "games": 5, "wins": 4}])
    rank_cog.duo_stats.registered_accounts = lambda members=None: {}
    DETAIL_CALLS.clear()
    rank_cog.match_store.with_details = _mk_async(lambda ms: DETAIL_CALLS.append(len(ms)) or ms)
    rank_cog.get_account = lambda uid: (NAME, TAG)
    rank_cog.is_matching_account = lambda uid, name, tag: True
    rank_cog.riot_account_store.get_region = lambda uid: "kr"
    rank_cog.record_stats = lambda riot_id, kd, score: rec.sample.append(round(kd, 2))
    rank_cog.get_kd_percentile = lambda kd: 12.0
    rank_cog.get_sample_size = lambda: 7
    rank_cog.agwi_weekly_store.record = _mk_async(lambda uid, score, grade, riot_id, stats=None: rec.weekly.append(stats))
    rank_cog.sync_tier_role = _mk_async(
        lambda member, tier, icon_bytes=None: rec.tier.append(tier) or {"status": "unchanged"})
    rank_cog.sync_position_role = _mk_async(
        lambda member, position: rec.position.append(position) or {"status": "unchanged"})
    rank_cog.valorant_coach.coach = _mk_async(lambda stats, tier_name: rec.coach.append(tier_name) or None)
    rank_cog.stat_art.report_card = _mk_async(lambda d: None)        # 글 리포트로 숫자를 봐요
    rank_cog.rank_timing_store.record = _mk_async(lambda **k: setattr(rec, "timing", k))


rank_cog.FRESH_BUDGET_SECONDS = 0.15
rank_cog.SLOW_NOTICE_SECONDS = 0.15


def run(**kw):
    rec = Rec()
    install(rec, **kw)
    cog = rank_cog.Rank.__new__(rank_cog.Rank)
    cog.session, cog.tier_icons, cog._bg_tasks = None, {}, set()

    async def go():
        r = await cog.send_rank_report(FakeInter(rec))
        await asyncio.sleep(0.02)          # 시간 기록 태스크
        return r
    rec.result = asyncio.run(go())
    return rec


def embed_desc(kwargs):
    e = kwargs.get("embed")
    return (e.description or "") if e is not None else ""


def footer(kwargs):
    e = kwargs.get("embed")
    return (e.footer.text or "") if e is not None else ""


print(" ⒜ 빨리 오면 예전 그대로")
a = run(delay=0.0)
check("리포트 하나", len(a.sent) == 1 and a.sent[0].kwargs.get("embed") is not None, len(a.sent))
check("새 기록 숫자(K/D 2.00)", "**2.00**" in embed_desc(a.sent[0].kwargs), embed_desc(a.sent[0].kwargs)[:200])
check("저장소는 읽지도 않는다", a.stored_loads == 0, a.stored_loads)
check("🎬 새 기록엔 킬 기록이 이미 있어 상세를 안 읽는다", DETAIL_CALLS == [], DETAIL_CALLS)
_fields = {f.name: f.value for f in a.sent[0].kwargs["embed"].fields}
check("🤝 함께한 사람 칸", (_fields.get("🤝 함께한 사람") or "").startswith("<@77> · 5판 4승 (80%)"), _fields)
check("📈 랭크 흐름: 최근 3판 RR 합 +21", "최근 3판 RR **+21**" in (_fields.get("📈 랭크 흐름") or ""), _fields)


print(" 🎯 AI 피드백 버튼")


class _Resp:
    def __init__(self, log):
        self.log = log

    async def send_message(self, *a, **k):
        self.log.append(("msg", a, k))

    async def defer(self, **k):
        self.log.append(("defer", k))


class _Follow:
    def __init__(self, log):
        self.log = log

    async def send(self, *a, **k):
        self.log.append(("follow", a, k))


def click(view, coach_reply):
    log, calls = [], []
    rank_cog.valorant_coach.coach = _mk_async(lambda stats, tier: calls.append(tier) or coach_reply)
    inter = types.SimpleNamespace(response=_Resp(log), followup=_Follow(log))
    btn = next(c for c in view.children if "AI 피드백" in (c.label or ""))
    asyncio.run(btn.callback(inter))
    return log, calls


_view = a.sent[0].kwargs["view"]
_buttons = [c for c in _view.children if isinstance(c, discord.ui.Button)]
check("버튼 세 개: AI 피드백 · 자세히 보기 · 랭크 목표(2026-12-15)",
      {c.label for c in _buttons} == {"📊 자세히 보기", "🎯 AI 피드백", "🎯 랭크 목표"},
      [c.label for c in _buttons])
_selects = [c for c in _view.children if isinstance(c, discord.ui.Select)]
check("📊 더 보기 드롭다운 (2026-12-14): 시간대·천적·스킬·히트맵·매너",
      len(_selects) == 1 and [o.value for o in _selects[0].options] == ["hours", "rivals", "skills", "heatmap", "manner"],
      [o.value for s in _selects for o in s.options])
_log, _calls = click(_view, "에임보다 포지션을 먼저 잡아요.")
check("누르면 그때 AI를 부른다 (티어 이름 넘김)", _calls == ["Gold 1"], _calls)
check("생각 중 표시 후 누른 사람에게만", _log[0] == ("defer", {"ephemeral": True, "thinking": True})
      and _log[1][0] == "follow" and _log[1][2].get("ephemeral") is True, _log)
check("피드백 글이 임베드로", "포지션" in (_log[1][2]["embed"].description or ""), _log[1])
_log, _calls = click(_view, None)
check("AI가 실패하면 다시 눌러 달라는 안내", "다시 눌러" in _log[-1][1][0], _log)
_small = rank_cog.RankDetailView("A", "B", {"matches_counted": 2}, 2, False, tier_name="Gold 1")
_log, _calls = click(_small, "x")
check("3판 미만이면 AI를 안 부른다", _calls == [] and _log[0][0] == "msg", (_log, _calls))


print(" 📈 랭크 흐름 글")
_pk = {"tier": {"id": 21, "name": "Ascendant 1"}, "rr": 0, "season": {"short": "e11a6"}}
t = rank_cog.rank_trend_text(_pk, [{"change": c} for c in (18, -17, 0, -19)])
print("     " + t.replace("\n", "\n     "))
check("최고 티어 한국어 + 시즌", t.startswith("🏔️ 최고 티어 **초월자 1** · E11A6"), t)
check("합계 −18, 하나하나는 최신→예전", "최근 4판 RR **−18**" in t and "+18 · −17 · 0 · −19" in t, t)
check("2판뿐이면 RR 줄은 빼고 최고 티어만", rank_cog.rank_trend_text(_pk, [{"change": 3}] * 2).count("\n") == 0)
check("배치 전(티어 0)·아무것도 없으면 None", rank_cog.rank_trend_text({"tier": {"id": 0, "name": "Unrated"}}, []) is None
      and rank_cog.rank_trend_text(None, None) is None)
check("출처는 HenrikDev", "HenrikDev API" in footer(a.sent[0].kwargs), footer(a.sent[0].kwargs))
check("역할·표본·악귀력 한 번씩 · 🎯 AI 평은 버튼 누를 때만(0번)",
      (len(a.tier), len(a.sample), len(a.weekly), len(a.position), len(a.coach))
      == (1, 1, 1, 1, 0), (a.tier, a.sample, a.weekly, a.position, a.coach))
check("성공(True)", a.result is True)
check("시간 기록: served=fresh", a.timing and a.timing["served"] == "fresh" and a.timing["outcome"] == "ok", a.timing)

print(" ⒝ 늦게 오면 저장된 기록 먼저 → 새 기록으로 바꿈")
b = run(delay=0.4)
check("메시지는 하나만 보낸다(바꾸기)", len(b.sent) == 1, len(b.sent))
first = b.sent[0]
check("먼저 보낸 건 저장 기록(K/D 1.00)", "**1.00**" in embed_desc(first.kwargs), embed_desc(first.kwargs)[:300])
check("'저장된 기록' · '불러오는 중' 안내가 맨 위", embed_desc(first.kwargs).startswith("📦 **저장된 기록**")
      and "불러오는 중" in embed_desc(first.kwargs), embed_desc(first.kwargs)[:120])
check("마지막 경기 시각이 KST로", "12/14 12:17" in embed_desc(first.kwargs), embed_desc(first.kwargs)[:120])
check("저장 기록의 티어(Silver 3)", "Silver 3" in embed_desc(first.kwargs))
check("출처가 저장소", "저장소" in footer(first.kwargs), footer(first.kwargs))
check("wait=True로 보내서 메시지를 받아 둔다", first.kwargs.get("wait") is True)
check("새 기록으로 한 번 바꾼다", len(first.edits) == 1, len(first.edits))
check("🎬 저장 기록일 때만 상세를 한 번 읽는다", DETAIL_CALLS == [10], DETAIL_CALLS)
if first.edits:
    ed = first.edits[0]
    check("바꾼 건 새 기록(K/D 2.00)·안내 없음", "**2.00**" in embed_desc(ed) and "저장된 기록" not in embed_desc(ed),
          embed_desc(ed)[:200])
    check("그림을 갈아 끼운다(attachments 넘김)", "attachments" in ed, sorted(ed))
check("🚨 역할·표본·악귀력·AI 평은 새 기록으로 한 번씩만",
      (len(b.tier), len(b.sample), len(b.weekly), len(b.position), len(b.coach)) == (1, 1, 1, 1, 0),
      (b.tier, b.sample, b.weekly, b.position, b.coach))
check("🚨 악귀력에 들어간 건 새 기록 숫자", b.weekly and b.weekly[0]["kd"] == 2.0, b.weekly)
check("시간 기록: served=stored+fresh, 첫 화면이 더 빠름",
      b.timing and b.timing["served"] == "stored+fresh" and b.timing["first_s"] < b.timing["total_s"], b.timing)

print(" ⒞ 늦다가 실패하면 저장 기록 그대로 + 안내만 바꿈")
c = run(delay=0.3, raises=asyncio.TimeoutError())
check("메시지는 하나", len(c.sent) == 1, len(c.sent))
check("안내를 '응답하지 않아'로 바꾼다", c.sent and len(c.sent[0].edits) == 1
      and "응답하지 않아" in embed_desc(c.sent[0].edits[0]), c.sent and [embed_desc(e)[:80] for e in c.sent[0].edits])
check("🚨 아무것도 저장 안 함 (역할·표본·악귀력·포지션·AI 평)",
      (c.tier, c.sample, c.weekly, c.position, c.coach) == ([], [], [], [], []),
      (c.tier, c.sample, c.weekly, c.position, c.coach))
check("성공으로 친다(미션 인정)", c.result is True)
check("시간 기록: outcome=timeout, served=stored_only",
      c.timing and c.timing["outcome"] == "timeout" and c.timing["served"] == "stored_only", c.timing)

print(" ⒟ 바로 실패(429)")
d1 = run(fresh=((429, {"_retry_after": 20}), (429, {})))
check("저장 기록이 있으면 오류 대신 저장 기록", len(d1.sent) == 1 and "저장된 기록" in embed_desc(d1.sent[0].kwargs),
      [m.args for m in d1.sent])
check("   └ '응답하지 않아' 안내", "응답하지 않아" in embed_desc(d1.sent[0].kwargs))
d2 = run(fresh=((429, {"_retry_after": 20}), (429, {})), stored=False)
check("저장 기록이 없으면 예전 안내('20초쯤 뒤에')", len(d2.sent) == 1 and d2.sent[0].args
      and "20초쯤 뒤에" in d2.sent[0].args[0], [m.args for m in d2.sent])
check("   └ 실패라 False/None", not d2.result)
d3 = run(raises=RuntimeError("x"), stored=False)
check("예외 + 저장 기록 없음 → '오류가 발생했어요'", d3.sent and "오류가 발생했어요" in (d3.sent[0].args or [""])[0],
      [m.args for m in d3.sent])

print(" ⒠ 🚨 계정 없음(404)은 저장 기록으로 덮지 않음")
e = run(fresh=((404, {"errors": [{"message": "No MMR"}]}), (200, {"data": []})))
check("'찾을 수 없어요' 안내", len(e.sent) == 1 and "찾을 수 없어요" in (e.sent[0].args or [""])[0],
      [m.args for m in e.sent])
check("저장 기록은 안 읽는다", e.stored_loads == 0, e.stored_loads)

print(" ⒡ 저장된 것도 없으면 느림 안내 → 지우고 새 기록")
f = run(delay=0.4, stored=False)
notice = [m for m in f.sent if m.args and "느려서" in m.args[0]]
reports = [m for m in f.sent if m.kwargs.get("embed") is not None]
check("느림 안내가 떴다가 지워진다", len(notice) == 1 and notice[0].deleted, [m.args for m in f.sent])
check("새 기록 리포트가 따로 나간다", len(reports) == 1 and "**2.00**" in embed_desc(reports[0].kwargs))
check("시간 기록: 안내 뜸, served=fresh", f.timing and f.timing["slow_notice"] and f.timing["served"] == "fresh",
      f.timing)

print(" ⒢ 일반전만 모드 + 저장 기록")
UNR = [make_match(f"su{i}", "unrated", 30, start=T0 + i) for i in range(4)]


def run_unrated(**kw):
    rec = Rec()
    install(rec, **kw)
    cog = rank_cog.Rank.__new__(rank_cog.Rank)
    cog.session, cog.tier_icons, cog._bg_tasks = None, {}, set()
    rec.result = asyncio.run(cog.send_rank_report(FakeInter(rec), mode=rank_cog.MODE_UNRATED))
    return rec


g = run_unrated(delay=0.3, raises=asyncio.TimeoutError(), stored_unrated=UNR)
check("일반전 저장 기록(K/D 3.00)으로 보여준다", g.sent and "**3.00**" in embed_desc(g.sent[0].kwargs),
      g.sent and embed_desc(g.sent[0].kwargs)[:200])
check("   └ 경쟁전 저장 기록은 안 섞인다(일반전 4경기)", g.sent and "일반전 4경기" in embed_desc(g.sent[0].kwargs))
g2 = run_unrated(delay=0.3, raises=asyncio.TimeoutError(), stored_unrated=[])
check("일반전 저장 기록이 없으면 저장 기록으로 안 버틴다", g2.sent and all("저장된 기록" not in embed_desc(m.kwargs)
                                                    for m in g2.sent), [m.args for m in g2.sent])

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 전적 저장소 · 저장된 기록 먼저 보여주기 전부 정상")
