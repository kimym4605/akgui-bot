"""⚔️ 경매 사이트와 내전 전적을 주고받는 주소 테스트 — 진짜 DB·디스코드·HenrikDev에 붙지 않아요."""
import asyncio
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")
os.environ["MONGODB_DB_NAME"] = "agwi_scrim_web_test"
os.environ["PROFILE_TOKEN"] = "tok"

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from utils import scrim_web

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


class Avatar:
    def replace(self, **_):
        return "https://cdn.discordapp.com/a.webp"


class Member:
    def __init__(self, uid):
        self.id, self.display_name, self.display_avatar = uid, f"멤버{uid}", Avatar()
        self.guild = type("G", (), {"id": 9})()


async def find(uid):
    return Member(uid) if uid < 100 else None


class Store:
    """`scrim_record_store`와 같은 함수들만 흉내 내요."""
    def __init__(self):
        self.docs, self.stats, self.broken = [], [], False

    def current_season(self):
        return "S1"

    async def get_record(self, uid, scope="all"):
        if self.broken:
            raise RuntimeError("일부러 낸 DB 오류")
        return {"userId": str(uid), "wins": 7, "losses": 3, "streak": 2, "bestStreak": 4}

    async def get_season_record(self, uid):
        return {"wins": 1, "losses": 0, "streak": 1, "bestStreak": 1}

    async def kda_summary(self, uid):
        return {"matches": 2, "kills": 30, "deaths": 20, "assists": 8, "damage": 6000, "headshots": 25,
                "shots": 100, "rounds": 40, "bestKills": 19} if uid == 1 else {"matches": 0}

    async def map_stats(self, uid):
        return [{"map": "펄", "wins": 1, "losses": 0}, {"map": "어센트", "wins": 2, "losses": 2}]

    async def recent_matches(self, uid, limit):
        return [{"map": "펄", "at": "2026-12-01", "winners": ["1"], "losers": ["2"],
                 "stats": {"players": [{"userId": "1", "kills": 19, "deaths": 9, "assists": 3}]}}]

    async def top(self, limit=10):
        return [{"userId": "1", "wins": 7, "losses": 3}, {"userId": "500", "wins": 6, "losses": 0}]

    async def latest_matches(self, limit, with_stats=False):
        if with_stats:
            line = {"userId": "1", "name": "일번", "tag": "KR1", "team": "red", "agent": "Jett", "kills": 19, "damageTaken": 5}
            return [{"_id": "g2", "at": "2026-12-02", "season": "S1", "map": "펄", "winners": ["1"], "losers": ["500"],
                     "note": "경매 사이트 · room:7", "reportedBy": "50", "guildId": "9",
                     "stats": {"matchId": "x", "startedAt": 5, "roundsPlayed": 20, "rounds": {"red": 13, "blue": 7},
                               "wonTeam": "red", "players": [line, {**line, "userId": None, "name": "손님"}]}},
                    {"_id": "g1", "at": "2026-12-01", "season": "S1", "map": None, "winners": ["2"], "losers": ["3"], "note": "옛 경기"}]
        return [{"map": None, "at": "2026-12-01", "winners": ["1"], "losers": ["500"], "note": "경매 사이트 · room:7"},
                {"map": "펄", "at": "2026-10-31", "winners": ["1"], "losers": ["2"], "note": "/팀짜기 · 통화방"}]

    async def find_by_note(self, note):
        return next((d for d in self.docs if d["note"] == note), None)

    async def record_match(self, guild_id, winners, losers, *, reported_by=None, note="", map_name=None):
        await asyncio.sleep(0.01)
        self.docs.append({"note": note, "winners": [str(u) for u in winners], "losers": [str(u) for u in losers],
                          "map": map_name, "guild": guild_id, "by": reported_by})
        return f"m{len(self.docs)}"

    async def attach_stats(self, match_id, stats):
        self.stats.append((match_id, stats))


async def main():
    store, asked = Store(), []

    async def fetcher(session, roster, *, reported_at, prefer):
        asked.append((session, roster, prefer))
        return None if len(asked) == 1 else {"players": []}

    scrim_web.RETRY_SECONDS = 0.05
    app = web.Application()
    scrim_web.add_routes(app, find, lambda: "세션", store=store, fetcher=fetcher,
                         staff_getter=lambda m: m is not None and m.id >= 50)
    async with TestClient(TestServer(app)) as c:
        async def call(method, path, body=None, token="tok"):
            r = await c.request(method, path, json=body, headers={"Authorization": f"Bearer {token}"})
            return r.status, await r.json()

        for method, path in (("GET", "/api/scrim/player/1"), ("GET", "/api/scrim/board"), ("GET", "/api/scrim/games"), ("POST", "/api/scrim/result")):
            check(f"토큰이 틀리면 거절: {path}", (await call(method, path, {} if method == "POST" else None, "x"))[0] == 401)

        code, p = await call("GET", "/api/scrim/player/1")
        check("개인 전적", code == 200 and p["all"] == {"wins": 7, "losses": 3, "streak": 2, "best": 4} and p["season"]["name"] == "S1", p)
        check("KDA·ADR·헤드샷", p["kda"]["adr"] == 150 and p["kda"]["hs"] == 25 and p["kda"]["bestKills"] == 19, p["kda"])
        check("맵은 많이 한 순서", [m["map"] for m in p["maps"]] == ["어센트", "펄"])
        check("최근 경기에 그날 KDA", p["recent"][0] == {"map": "펄", "at": "2026-12-01", "won": True, "kda": [19, 9, 3]}, p["recent"])
        _, q = await call("GET", "/api/scrim/player/2")
        check("KDA가 없으면 null", q["kda"] is None and q["recent"][0]["kda"] is None and q["recent"][0]["won"] is False)
        check("서버 멤버가 아니면 404", (await call("GET", "/api/scrim/player/500"))[0] == 404)

        _, b = await call("GET", "/api/scrim/board")
        check("순위에서 나간 사람은 빠져요", [r["name"] for r in b["rows"]] == ["멤버1"], b)
        check("지난 경기의 나간 사람은 이름 없이", b["games"][0]["losers"][0] == {"id": None, "name": "나간 멤버", "avatar": None})

        check("경매 사이트에서 온 경기만 그 경매 번호를 알려줘요", [g["key"] for g in b["games"]] == ["room:7", None], b["games"])

        _, g = await call("GET", "/api/scrim/games")
        check("경기 원본: 새것부터, 점수·킬·경매 번호", [x["id"] for x in g["games"]] == ["g2", "g1"] and g["games"][0]["key"] == "room:7"
              and g["games"][0]["stats"]["rounds"] == {"red": 13, "blue": 7} and g["games"][0]["stats"]["players"][0]["kills"] == 19, g)
        check("경기 원본: 기록이 안 붙은 경기", g["games"][1]["stats"] is None and g["games"][1]["key"] is None and g["season"] == "S1")
        check("경기 원본: 나간 사람은 이름표가 없어요", set(g["people"]) == {"1", "2", "3"} and g["people"]["1"]["name"] == "멤버1", g["people"])
        check("경기 원본: 라이엇 태그·보고한 사람은 안 내줘요", not {"tag", "damageTaken"} & set(g["games"][0]["stats"]["players"][0])
              and not {"reportedBy", "note", "guildId"} & set(g["games"][0]), g["games"][0])

        good = {"key": "room:1", "winners": ["1", "2"], "losers": ["3", "4"], "map": "펄", "by": "50"}
        both = await asyncio.gather(*[call("POST", "/api/scrim/result", good) for _ in range(4)])
        check("같은 경기를 동시에 4번 보내도 한 번만 기록", len(store.docs) == 1 and all(s == 200 and r["ok"] for s, r in both), both)
        check("맵·서버·보고한 사람", store.docs[0]["map"] == "펄" and store.docs[0]["guild"] == 9 and store.docs[0]["by"] == 50)
        await asyncio.sleep(0.15)
        check("KDA를 못 찾으면 한 번 더 찾아서 붙여요", len(asked) == 2 and store.stats == [("m1", {"players": []})], (asked, store.stats))
        check("승패를 바꿔 다시 보내면 409", (await call("POST", "/api/scrim/result", {**good, "winners": ["3", "4"], "losers": ["1", "2"]}))[0] == 409)
        bad = [{**good, "key": ""}, {**good, "key": "room:2", "winners": []}, {**good, "key": "room:2", "losers": ["1", "3"]},
               {**good, "key": "room:2", "map": "없는맵"}, {**good, "key": "room:2", "winners": ["500"]}, {**good, "key": "room:2", "winners": [1]},
               {**good, "key": "room:2", "winners": ["1", "1"]}, {**good, "key": "room:2", "by": None}, [], {**good, "key": "room:2", "winners": ["²"]}]
        codes = [(await call("POST", "/api/scrim/result", x))[0] for x in bad]
        check("이상한 요청은 전부 400이고 기록 안 됨", codes == [400] * len(bad) and len(store.docs) == 1, codes)
        codes = [(await call("POST", "/api/scrim/result", {**good, "key": k, "by": by}))[0]
                 for k, by in (("room:2", "7"), ("room:2", "500"), ("room:1", "7"))]
        check("운영진이 아니면 403이고 기록 안 됨", codes == [403] * 3 and len(store.docs) == 1, codes)
        check("맵 없이도 기록", (await call("POST", "/api/scrim/result", {**good, "key": "room:2", "map": None}))[0] == 200 and len(store.docs) == 2)
        store.broken = True
        check("DB가 끊기면 503", (await call("GET", "/api/scrim/player/1"))[0] == 503)

    from utils import scrim_record_store
    missing = [n for n in dir(Store) if not n.startswith("_") and not callable(getattr(scrim_record_store, n, None))]
    check("진짜 저장소에도 같은 함수가 다 있어요", not missing, missing)


asyncio.run(main())
print("실패:", failed if failed else "없음")
sys.exit(bool(failed))
