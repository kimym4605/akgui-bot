"""⚔️ 내전 전적을 내전 경매 사이트(naejeon-auction.fly.dev)와 주고받아요 (2026-12-26).

전적은 **여기(봇 DB) 한 곳에만** 있어요. 사이트는 읽어 가서 보여주고, 경기 결과를 보내줄 뿐이에요.

  - `GET  /api/scrim/player/{디스코드 ID}` → 통산·시즌 승패, KDA, 맵별 승패, 최근 경기
  - `GET  /api/scrim/board` → 승수 순위와 지난 경기
  - `GET  /api/scrim/games` → 경기 원본 전부와 참가자 이름. 순위·선수 화면·명예의 전당은 **사이트가** 계산해요
  - `POST /api/scrim/result` → `{"key", "winners": [ID], "losers": [ID], "map", "by"}` 한 경기를 기록

🚨 `PROFILE_TOKEN`을 아는 쪽(경매 사이트)만 쓸 수 있어요(`profile_web._allowed`).
🚨 `key`는 경기마다 하나예요. 응답이 끊겨 사이트가 같은 경기를 다시 보내도 **두 번 기록하지 않아요**
   (경기 원본의 `note`에 남겨 두고 찾아봐요). 승패가 다르게 다시 오면 409로 거절해요.
🚨 기록은 **운영진만** 할 수 있어요(`by`가 `staff_check.is_staff`가 아니면 403). 지울 수 없는 기록이라서예요.
KDA는 HenrikDev에서 찾아요. 못 찾으면 몇 분 뒤 한 번만 더 찾아요.
업적은 여기서 판정하지 않아요 — 본인이 `/프로필`이나 `/업적`을 볼 때 열리고 알려줘요.
"""
import asyncio
import logging
import time

from aiohttp import web

from utils import profile_web

log = logging.getLogger(__name__)

NOTE = "경매 사이트 · "
RETRY_SECONDS = 240
MAX_SIDE = 10          # 한쪽 최대 인원
BOARD_SIZE = 50
MAX_GAMES = 1000
STAT_KEYS = ("userId", "name", "team", "agent", "kills", "deaths", "assists", "score", "headshots", "shots", "damage")
_LOCK = asyncio.Lock()
_tasks: set[asyncio.Task] = set()   # 참조를 들고 있어야 중간에 안 치워져요


def _wl(doc: dict) -> dict:
    return {"wins": doc.get("wins", 0), "losses": doc.get("losses", 0),
            "streak": doc.get("streak", 0), "best": doc.get("bestStreak", 0)}


def _kda(row: dict) -> dict | None:
    if not row.get("matches"):
        return None
    rounds, shots = row.get("rounds") or 0, row.get("shots") or 0
    return {"matches": row["matches"], "kills": row.get("kills", 0), "deaths": row.get("deaths", 0),
            "assists": row.get("assists", 0), "bestKills": row.get("bestKills") or 0,
            "adr": round((row.get("damage") or 0) / rounds) if rounds else None,
            "hs": round((row.get("headshots") or 0) / shots * 100) if shots else None}


def _recent(doc: dict, uid: str) -> dict:
    mine = next((p for p in (doc.get("stats") or {}).get("players") or [] if str(p.get("userId")) == uid), None)
    return {"map": doc.get("map"), "at": doc.get("at"), "won": uid in doc.get("winners", []),
            "kda": [mine.get("kills", 0), mine.get("deaths", 0), mine.get("assists", 0)] if mine else None}


async def player(store, uid: int) -> dict:
    total, season, kda, maps, recent = await asyncio.gather(
        store.get_record(uid), store.get_season_record(uid), store.kda_summary(uid),
        store.map_stats(uid), store.recent_matches(uid, 8))
    return {"all": _wl(total), "season": {"name": store.current_season(), **_wl(season)}, "kda": _kda(kda),
            "maps": sorted(maps, key=lambda m: -(m["wins"] + m["losses"])),
            "recent": [_recent(d, str(uid)) for d in recent]}


async def board(store, find_member) -> dict:
    docs, matches = await asyncio.gather(store.top(limit=BOARD_SIZE), store.latest_matches(15))

    async def person(uid):
        member = await find_member(int(uid))
        if member is None:
            return None     # 서버를 나간 사람은 이름을 못 알아내요
        return {"id": str(uid), "name": member.display_name[:32],
                "avatar": str(member.display_avatar.replace(size=128, static_format="webp"))}

    rows = []
    for doc in docs:
        who = await person(doc["userId"])
        if who:
            rows.append({**who, **_wl(doc)})
    past = []
    for doc in matches:
        sides = [[await person(u) or {"id": None, "name": "나간 멤버", "avatar": None} for u in doc.get(k, [])]
                 for k in ("winners", "losers")]
        past.append({"map": doc.get("map"), "at": doc.get("at"), "winners": sides[0], "losers": sides[1],
                      "key": _key(doc)})   # 사이트가 그날 경매로 잇는 데 써요
    return {"rows": rows, "games": past}


def _key(doc: dict) -> str | None:
    """사이트에서 기록한 경기면 그 방 번호와 몇 번째 경기인지(`방:1`)."""
    note = doc.get("note") or ""
    return note[len(NOTE):] if note.startswith(NOTE) else None


async def games(store, find_member) -> dict:
    """경기 원본(새것부터)과 지금 서버에 있는 참가자. 나간 사람은 `people`에 없어요."""
    docs = await store.latest_matches(MAX_GAMES, with_stats=True)
    rows, uids = [], set()
    for doc in docs:
        stats = doc.get("stats")
        lines = [{k: p.get(k) for k in STAT_KEYS} for p in (stats or {}).get("players") or []]
        uids.update(doc.get("winners", []), doc.get("losers", []), (p["userId"] for p in lines if p["userId"]))
        rows.append({"id": str(doc["_id"]), "at": doc.get("at"), "season": doc.get("season"), "map": doc.get("map"),
                     "key": _key(doc), "winners": doc.get("winners", []), "losers": doc.get("losers", []),
                     "stats": {"startedAt": stats.get("startedAt"), "roundsPlayed": stats.get("roundsPlayed"),
                               "rounds": stats.get("rounds"), "wonTeam": stats.get("wonTeam"), "players": lines}
                     if lines else None})
    people = {}
    for uid in uids:
        member = await find_member(int(uid))
        if member is not None:
            people[uid] = {"name": member.display_name[:32],
                           "avatar": str(member.display_avatar.replace(size=128, static_format="webp"))}
    return {"season": store.current_season(), "people": people, "games": rows}


def _ids(value) -> list[int] | None:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_SIDE:
        return None
    if not all(isinstance(v, str) and v.isascii() and v.isdigit() and len(v) <= 20 for v in value):
        return None
    ids = [int(v) for v in value]
    return ids if len(set(ids)) == len(ids) else None


async def _attach_kda(store, fetcher, session, match_id, roster, prefer, at) -> None:
    """실패해도 승패 기록은 그대로예요. 경기 직후엔 전적 서버에 아직 없을 수 있어서 한 번 더 봐요."""
    for wait in (0, RETRY_SECONDS):
        await asyncio.sleep(wait)
        try:
            stats = await fetcher(session(), set(roster), reported_at=at, prefer=prefer)
            if stats is not None:
                await store.attach_stats(match_id, stats)
                return
        except Exception:  # noqa: BLE001
            log.warning("⚔️ 경매 사이트 경기의 KDA 조회에서 예외 (match=%s)", match_id, exc_info=True)
    log.info("⚔️ 경매 사이트 경기의 KDA를 못 찾았어요 (match=%s)", match_id)


def add_routes(app: web.Application, find_member, session, store=None, fetcher=None,
               staff_getter=profile_web.is_staff) -> None:
    """`session()`은 HenrikDev를 부를 aiohttp 세션. `store`·`fetcher`·`staff_getter`는 테스트에서만 바꿔 끼워요."""
    if store is None:
        from utils import scrim_record_store as store
    if fetcher is None:
        from utils.scrim_stats_fetch import fetch_for_match as fetcher
    from utils.valorant_maps import MAPS

    def reply(body, status=200):
        return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})

    def guarded(handler):
        async def run(request: web.Request) -> web.Response:
            if not profile_web._allowed(request):
                return reply({"error": "unauthorized"}, 401)
            try:
                return await handler(request)
            except Exception:  # noqa: BLE001 — DB가 잠깐 끊겨도 웹 서버가 이유 없이 500을 내지 않게
                log.warning("⚔️ 경매 사이트 전적 요청 실패 (%s)", request.path, exc_info=True)
                return reply({"error": "failed"}, 503)
        return run

    async def get_player(request):
        uid = int(request.match_info["uid"])
        if await find_member(uid) is None:
            return reply({"error": "not a member"}, 404)
        return reply(await player(store, uid))

    async def get_board(request):
        return reply(await board(store, find_member))

    async def get_games(request):
        return reply(await games(store, find_member))

    async def post_result(request):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return reply({"error": "bad request"}, 400)
        key, map_name, by = body.get("key"), body.get("map"), body.get("by")
        winners, losers = _ids(body.get("winners")), _ids(body.get("losers"))
        if (not isinstance(key, str) or not 3 <= len(key) <= 60 or winners is None or losers is None
                or set(winners) & set(losers) or (map_name is not None and map_name not in MAPS)
                or _ids([by]) is None):
            return reply({"error": "bad request"}, 400)
        if not staff_getter(await find_member(int(by))):
            return reply({"error": "not staff"}, 403)
        note = NOTE + key
        async with _LOCK:
            old = await store.find_by_note(note)
            if old is not None:
                same = set(old["winners"]) == {str(u) for u in winners} and set(old["losers"]) == {str(u) for u in losers}
                return reply({"ok": same, "again": True}, 200 if same else 409)
            # 이미 기록된 경기인지 먼저 봐요 — 그 사이 누가 서버를 나갔어도 "기록됨"이라고 답해야 해요.
            members = [await find_member(u) for u in winners + losers]
            if any(m is None for m in members):
                return reply({"error": "not a member"}, 400)
            match_id = await store.record_match(members[0].guild.id, winners, losers,
                                                reported_by=int(by), note=note, map_name=map_name)
        if match_id is None:
            return reply({"error": "bad request"}, 400)
        task = asyncio.create_task(_attach_kda(store, fetcher, session, match_id, winners + losers, int(by), time.time()))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return reply({"ok": True, "again": False})

    app.router.add_get(r"/api/scrim/player/{uid:\d{1,20}}", guarded(get_player))
    app.router.add_get("/api/scrim/board", guarded(get_board))
    app.router.add_get("/api/scrim/games", guarded(get_games))
    app.router.add_post("/api/scrim/result", guarded(post_result))
