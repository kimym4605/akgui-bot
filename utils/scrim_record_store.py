"""내전 전적 - 누가 몇 승 몇 패인지, 지금 몇 연승인지를 쌓아두는 곳이에요.

## 왜 새로 만들었나

지금까지 봇 어디에도 **개인 단위 승패가 남지 않았어요.** `bets` 컬렉션에 승리 팀은
기록되지만 거기 들어있는 사람은 팀장 2명과 코인을 건 사람뿐이라, 실제로 경기를 뛴
10명이 누군지 알 수가 없었어요. 그래서 "31승 24패", "최고 연승 7" 같은 걸 보여줄 방법이
없었고, 업적·주간 랭킹처럼 그 위에 얹는 기능도 전부 막혀 있었어요.

## 기록이 들어오는 경로

**내전 경매 사이트의 경기 결과 기록 하나뿐이에요**(`utils/scrim_web.py`). 2026-12-26까지는
`/팀짜기`의 승리 보고 버튼이었는데, 경매 사이트가 대신하게 되면서 없앴어요.

⚠️ `/베팅결과`에도 물려볼까 했는데 **일부러 안 했어요.** `bets` 문서에는 팀장 2명과
코인을 건 사람만 있고 실제로 뛴 10명이 없어서, 거기서 기록하면 *팀장만 판수가 쌓여요*.
"내전 200판"이 사실은 "팀장 200번"이 되는 식으로 전적이 통째로 왜곡돼요. 기록이 적은
것보다 틀린 게 나쁘다고 봤어요.

## 문서 구조

한 사람이 **통산 문서 하나 + 시즌 문서 하나**를 가져요.

    {"_id": "all:123", "userId": "123", "scope": "all",
     "wins": 31, "losses": 24, "streak": 3, "bestStreak": 7, "worstStreak": -4, ...}
    {"_id": "S1:123",  "userId": "123", "scope": "S1",  ...}

경기 원본은 `scrim_matches`에 따로 쌓여요. 여기엔 **어느 맵이었는지**(`map`)도 들어가요.

    {"winners": ["123"], "losers": ["456"], "map": "어센트", "season": "S1", "at": ...}

맵별 승률은 이 원본을 집계해서 내요(`map_stats`). 맵별 카운터를 `scrim_records`에 또
두지 않은 이유: 둘이 어긋나면 되돌릴 방법이 없고, 승리 보고 뒤에 맵을 채워 넣는 것도
원본만 고치면 끝이라서요. 맵은 **선택**이라 안 적힌 경기는 맵별 집계에서만 빠지고
통산 승패에는 그대로 들어가요.

시즌을 문서 안의 중첩 dict로 넣지 않고 `_id`를 나눈 이유는 **랭킹 때문**이에요.
중첩이면 `seasons.S1.wins`로 정렬해야 해서 시즌이 늘 때마다 인덱스가 따라 늘어나는데,
문서를 나누면 `{"scope": "S1"}` 하나로 걸러서 정렬하면 끝이에요.

## 동시성

10명이 한 경기로 동시에 갱신되고, 같은 사람이 연달아 두 경기를 보고할 수도 있어요.
그래서 읽고-계산해서-쓰지 않고 **update 파이프라인**으로 DB 안에서 계산해요
(MongoDB 4.2+). 연승은 "이기면 (직전이 양수면 +1, 아니면 1)"이라 조건식이 필요한데,
이걸 파이썬에서 하면 동시에 들어온 두 경기 중 하나가 통째로 사라져요.
"""
import asyncio
import logging
from datetime import datetime, timezone

from utils.pokemon_store import _db
from utils.settings_store import get_setting, set_setting

log = logging.getLogger(__name__)

_records = _db["scrim_records"]
# 경기 단위 원본이에요. 집계가 틀어졌을 때 되짚어보려고 남겨둬요("나 그날 이겼는데요").
_matches = _db["scrim_matches"]

SCOPE_ALL = "all"
SEASON_SETTING_KEY = "scrimSeason"
DEFAULT_SEASON = "S1"

# 한 경기로 인정할 최소 인원이에요. 2명(1대1)부터 쳐요.
MIN_PLAYERS = 2


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def current_season() -> str:
    """지금 시즌 이름. `/내전시즌` 으로 서버 소유자가 바꿔요."""
    return get_setting(SEASON_SETTING_KEY) or DEFAULT_SEASON


def set_season(name: str):
    set_setting(SEASON_SETTING_KEY, name)


def _update_pipeline(won: bool, scope: str, user_id: str) -> list[dict]:
    """이겼는지에 따라 승/패·연승을 DB 안에서 계산하는 파이프라인이에요.

    연승(streak)은 이기면 양수, 지면 음수로 이어져요. 3연승이면 3, 2연패면 -2예요.
    한 필드로 둘 다 표현하면 "연승이 끊겼다"를 부호가 바뀌는 것만으로 알 수 있어요."""
    prev = {"$ifNull": ["$streak", 0]}
    if won:
        # 이겼을 때: 직전이 양수(연승 중)면 이어서 +1, 아니면 1부터 다시 시작해요.
        next_streak = {"$cond": [{"$gt": [prev, 0]}, {"$add": [prev, 1]}, 1]}
    else:
        # 졌을 때: 직전이 음수(연패 중)면 이어서 -1, 아니면 -1부터 다시 시작해요.
        next_streak = {"$cond": [{"$lt": [prev, 0]}, {"$add": [prev, -1]}, -1]}

    return [
        {
            "$set": {
                "userId": user_id,
                "scope": scope,
                "wins": {"$add": [{"$ifNull": ["$wins", 0]}, 1 if won else 0]},
                "losses": {"$add": [{"$ifNull": ["$losses", 0]}, 0 if won else 1]},
                "streak": next_streak,
                "lastAt": _now_iso(),
            }
        },
        {
            # 위에서 streak를 확정한 뒤라야 최고/최저 기록을 비교할 수 있어서 단계를 나눠요.
            "$set": {
                "bestStreak": {"$max": [{"$ifNull": ["$bestStreak", 0]}, "$streak"]},
                "worstStreak": {"$min": [{"$ifNull": ["$worstStreak", 0]}, "$streak"]},
            }
        },
    ]


def _apply_sync(user_id, won: bool, season: str):
    uid = str(user_id)
    for scope in (SCOPE_ALL, season):
        _records.update_one(
            {"_id": f"{scope}:{uid}"},
            _update_pipeline(won, scope, uid),
            upsert=True,
        )


def _record_match_sync(
    guild_id, winners: list, losers: list, reported_by, note: str, map_name: str | None
) -> str:
    season = current_season()

    for user_id in winners:
        _apply_sync(user_id, True, season)
    for user_id in losers:
        _apply_sync(user_id, False, season)

    result = _matches.insert_one({
        "guildId": str(guild_id) if guild_id else None,
        "season": season,
        "winners": [str(u) for u in winners],
        "losers": [str(u) for u in losers],
        "reportedBy": str(reported_by) if reported_by else None,
        "note": note,
        # 맵은 **선택**이에요. 안 고르고 넘어간 경기는 None으로 남고, 맵별 집계에서만 빠져요.
        # (맵을 필수로 만들면 경기 기록 자체가 안 남는 쪽이 더 큰 손실이에요)
        "map": map_name or None,
        "at": _now_iso(),
    })
    return str(result.inserted_id)


def _set_match_map_sync(match_id: str, map_name: str | None) -> bool:
    """이미 기록된 경기에 맵을 나중에 채워 넣어요(승리 보고 뒤에 고를 수 있게)."""
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        key = ObjectId(match_id)
    except (InvalidId, TypeError):
        return False
    result = _matches.update_one({"_id": key}, {"$set": {"map": map_name or None}})
    return result.matched_count > 0


def _attach_stats_sync(match_id: str, stats: dict) -> bool:
    """경기 문서에 실제 경기 기록(KDA 등)을 붙여요. 맵이 비어 있으면 같이 채워요."""
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        key = ObjectId(match_id)
    except (InvalidId, TypeError):
        return False

    update: dict = {"$set": {"stats": stats}}
    doc = _matches.find_one({"_id": key}, {"map": 1})
    if doc is None:
        return False
    # 사람이 고른 맵이 있으면 **건드리지 않아요.** API가 준 맵과 다를 수 있는데(엉뚱한 경기를
    # 물어온 경우), 그때 사람이 고른 쪽을 덮어쓰면 조용히 틀린 기록이 돼요.
    if not doc.get("map") and stats.get("map"):
        update["$set"]["map"] = stats["map"]
    return _matches.update_one({"_id": key}, update).matched_count > 0


def _kda_summary_sync(user_id, scope: str | None) -> dict:
    """그 사람의 내전 누적 KDA예요. 경기 기록이 붙은 경기만 셉니다.

    `stats.players`가 배열이라 `$unwind`로 펼친 뒤 본인 줄만 골라서 더해요."""
    uid = str(user_id)
    match: dict = {"stats.players.userId": uid}
    if scope and scope != SCOPE_ALL:
        match["season"] = scope
    pipeline = [
        {"$match": match},
        {"$unwind": "$stats.players"},
        {"$match": {"stats.players.userId": uid}},
        {"$group": {
            "_id": None,
            "matches": {"$sum": 1},
            "kills": {"$sum": "$stats.players.kills"},
            "deaths": {"$sum": "$stats.players.deaths"},
            "assists": {"$sum": "$stats.players.assists"},
            "damage": {"$sum": "$stats.players.damage"},
            "headshots": {"$sum": "$stats.players.headshots"},
            "shots": {"$sum": "$stats.players.shots"},
            "rounds": {"$sum": "$stats.roundsPlayed"},
            "bestKills": {"$max": "$stats.players.kills"},
        }},
    ]
    rows = list(_matches.aggregate(pipeline))
    if not rows:
        return {"matches": 0}
    row = rows[0]
    row.pop("_id", None)
    return row


def _map_stats_sync(user_id, scope: str | None) -> list[dict]:
    """맵별 승/패를 세요. 맵이 안 적힌 경기는 빠져요.

    집계는 `scrim_records`(통산 카운터)가 아니라 **경기 원본(`scrim_matches`)**에서 해요.
    그래야 맵 기능을 켠 뒤에 쌓인 경기만 자연스럽게 잡히고, 맵을 나중에 채워 넣어도
    바로 반영돼요. 카운터를 맵별로 또 두면 둘이 어긋날 때 고칠 방법이 없어요."""
    uid = str(user_id)
    match: dict = {
        "$or": [{"winners": uid}, {"losers": uid}],
        "map": {"$exists": True, "$ne": None},
    }
    if scope and scope != SCOPE_ALL:
        match["season"] = scope
    pipeline = [
        {"$match": match},
        {"$group": {
            "_id": "$map",
            "wins": {"$sum": {"$cond": [{"$in": [uid, "$winners"]}, 1, 0]}},
            "losses": {"$sum": {"$cond": [{"$in": [uid, "$losers"]}, 1, 0]}},
        }},
    ]
    return [
        {"map": row["_id"], "wins": row["wins"], "losses": row["losses"]}
        for row in _matches.aggregate(pipeline)
        if row["_id"]
    ]


def _blank(user_id, scope: str) -> dict:
    return {
        "_id": f"{scope}:{user_id}", "userId": str(user_id), "scope": scope,
        "wins": 0, "losses": 0, "streak": 0, "bestStreak": 0, "worstStreak": 0,
    }


def _get_sync(user_id, scope: str) -> dict:
    uid = str(user_id)
    return _records.find_one({"_id": f"{scope}:{uid}"}) or _blank(uid, scope)


def _top_sync(scope: str, limit: int, min_matches: int) -> list[dict]:
    """승수 내림차순 랭킹이에요. 승수가 같으면 패가 적은 쪽이 위로 가요."""
    docs = list(
        _records.find({"scope": scope})
        .sort([("wins", -1), ("losses", 1)])
        .limit(max(limit * 3, 30))  # 최소 경기 수로 걸러낼 걸 감안해 넉넉히 읽어요
    )
    filtered = [d for d in docs if (d.get("wins", 0) + d.get("losses", 0)) >= min_matches]
    return filtered[:limit]


def _recent_matches_sync(user_id, limit: int) -> list[dict]:
    uid = str(user_id)
    return list(
        _matches.find({"$or": [{"winners": uid}, {"losers": uid}]})
        .sort([("at", -1)])
        .limit(limit)
    )


def _latest_matches_sync(limit: int, with_stats: bool) -> list[dict]:
    return list(_matches.find({}, None if with_stats else {"stats": 0}).sort([("at", -1)]).limit(limit))


def win_rate(doc: dict) -> float | None:
    """승률(0~100). 한 판도 안 했으면 None."""
    total = doc.get("wins", 0) + doc.get("losses", 0)
    if total == 0:
        return None
    return doc["wins"] / total * 100


def streak_text(doc: dict) -> str:
    """지금 연승/연패를 사람이 읽는 말로. 기록이 없으면 '-'."""
    streak = doc.get("streak", 0)
    if streak > 0:
        return f"{streak}연승 중"
    if streak < 0:
        return f"{-streak}연패 중"
    return "-"


# ------------------------------------------------------------------
# 바깥에서 쓰는 async 함수들
#
# pymongo는 동기라서 그대로 부르면 이벤트 루프가 멈춰요(2026-09-04 먹통 사고의 원인).
# coin_wallet과 똑같이 asyncio.to_thread로 넘겨요.
# ------------------------------------------------------------------
async def record_match(
    guild_id, winners: list, losers: list, *,
    reported_by=None, note: str = "", map_name: str | None = None,
) -> str | None:
    """한 경기 결과를 양 팀 전원에게 반영해요. 인원이 너무 적으면 아무것도 안 하고 None."""
    if len(winners) + len(losers) < MIN_PLAYERS or not winners or not losers:
        return None
    match_id = await asyncio.to_thread(
        _record_match_sync, guild_id, winners, losers, reported_by, note, map_name
    )
    log.info(
        "🏅 내전 결과 기록: 승 %s명 / 패 %s명 · 맵 %s (%s)",
        len(winners), len(losers), map_name or "미기록", note or "-",
    )
    return match_id


async def set_match_map(match_id: str, map_name: str | None) -> bool:
    """승리 보고를 한 뒤에 맵을 채워 넣거나 지워요. 그 경기를 못 찾으면 False."""
    changed = await asyncio.to_thread(_set_match_map_sync, match_id, map_name)
    if changed:
        log.info("🗺️ 내전 경기 %s 의 맵을 '%s'로 기록했어요.", match_id, map_name or "미기록")
    return changed


async def map_stats(user_id, scope: str | None = SCOPE_ALL) -> list[dict]:
    """맵별 `{"map", "wins", "losses"}` 목록. 맵이 안 적힌 경기는 빠져요."""
    return await asyncio.to_thread(_map_stats_sync, user_id, scope)


async def attach_stats(match_id: str, stats: dict) -> bool:
    """경기 문서에 실제 경기 기록(KDA 등)을 붙여요. 그 경기를 못 찾으면 False."""
    changed = await asyncio.to_thread(_attach_stats_sync, match_id, stats)
    if changed:
        log.info(
            "🗡️ 경기 %s 에 KDA를 붙였어요 (참가자 %d명)",
            match_id, len(stats.get("players") or []),
        )
    return changed


async def kda_summary(user_id, scope: str | None = SCOPE_ALL) -> dict:
    """그 사람의 내전 누적 KDA. 기록이 붙은 경기가 없으면 `{"matches": 0}`."""
    return await asyncio.to_thread(_kda_summary_sync, user_id, scope)


async def get_record(user_id, scope: str = SCOPE_ALL) -> dict:
    """그 사람의 전적 문서. 기록이 없으면 전부 0인 문서를 돌려줘요(None 아니에요)."""
    return await asyncio.to_thread(_get_sync, user_id, scope)


async def get_season_record(user_id) -> dict:
    return await asyncio.to_thread(_get_sync, user_id, current_season())


async def top(scope: str = SCOPE_ALL, limit: int = 10, min_matches: int = 1) -> list[dict]:
    return await asyncio.to_thread(_top_sync, scope, limit, min_matches)


async def recent_matches(user_id, limit: int = 5) -> list[dict]:
    return await asyncio.to_thread(_recent_matches_sync, user_id, limit)


async def latest_matches(limit: int = 10, with_stats: bool = False) -> list[dict]:
    """서버 전체의 최근 경기(누구 것이든). 악귀 내전 사이트가 써요."""
    return await asyncio.to_thread(_latest_matches_sync, limit, with_stats)


async def find_by_note(note: str) -> dict | None:
    """`note`가 똑같은 경기. 경매 사이트가 같은 경기를 두 번 보냈는지 볼 때 써요."""
    return await asyncio.to_thread(_matches.find_one, {"note": note})
