"""😴 숙면방에 **언제 들어왔는지** 기억해요 (2026-12-15, cogs/sleep_room.py가 써요).

DB에 두는 이유: 메모리에만 두면 배포·재시작 때마다 2시간이 처음부터 다시 세져요.
문서 하나 = 지금 숙면방에 있는 사람 한 명. 나가면 지워요(쌓이지 않아요).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from utils.pokemon_store import _db

_col = _db["sleep_room"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _joined_sync(user_id: int, guild_id: int, channel_id: int, since: datetime | None) -> None:
    # 🚨 $setOnInsert — 숙면방끼리 옮겨 다녀도 **처음 들어온 시각**을 그대로 둬요.
    _col.update_one(
        {"_id": user_id},
        {"$setOnInsert": {"since": since or _now()},
         "$set": {"guild_id": guild_id, "channel_id": channel_id}},
        upsert=True,
    )


def _left_sync(user_id: int) -> None:
    _col.delete_one({"_id": user_id})


def _due_sync(cutoff: datetime) -> list[dict]:
    return list(_col.find({"since": {"$lte": cutoff}}))


def _all_sync() -> list[dict]:
    return list(_col.find())


async def joined(user_id: int, guild_id: int, channel_id: int, since: datetime | None = None) -> None:
    await asyncio.to_thread(_joined_sync, user_id, guild_id, channel_id, since)


async def left(user_id: int) -> None:
    await asyncio.to_thread(_left_sync, user_id)


async def due(cutoff: datetime) -> list[dict]:
    return await asyncio.to_thread(_due_sync, cutoff)


async def all_docs() -> list[dict]:
    return await asyncio.to_thread(_all_sync)


# ── 🌙 잠든 것 같아요 신고 (2026-12-21, 원래 12-15의 '마이크 끈 채 3시간' 자동 감지를 바꿈) ──
# 문서 하나 = 같은 방 사람이 신고한 사람 한 명.
#   channel_id: 신고 때 있던 통화방(다른 방으로 가거나 나가면 지워요)
#   asked_at: 확인 메시지를 보낸 시각 — 있으면 '확인 기다리는 중'
#   cooldown_until: 깨어 있다고 확인된 뒤 이 시각까지는 다시 신고 못 해요(asked_at은 None)
#   reporter_id · ask_channel/ask_message(나중에 글을 고쳐요)
_watch = _db["sleep_watch"]


def _watch_get_sync(user_id: int) -> dict | None:
    return _watch.find_one({"_id": user_id})


def _watch_report_sync(user_id: int, guild_id: int, channel_id: int, reporter_id: int,
                       ask_channel: int | None, ask_message: int | None, report_id=None) -> None:
    _watch.update_one({"_id": user_id},
                      {"$set": {"guild_id": guild_id, "channel_id": channel_id, "reporter_id": reporter_id,
                                "asked_at": _now(), "ask_channel": ask_channel, "ask_message": ask_message,
                                "report_id": report_id},
                       "$unset": {"cooldown_until": ""}},
                      upsert=True)


def _watch_stop_sync(user_id: int) -> dict | None:
    return _watch.find_one_and_delete({"_id": user_id})


def _watch_move_due_sync(cutoff: datetime) -> list[dict]:
    return list(_watch.find({"asked_at": {"$ne": None, "$lte": cutoff}}))


def _watch_awake_sync(user_id: int, until: datetime) -> dict | None:
    """깨어 있음(✅ 또는 마이크를 만짐) — 확인 대기를 끝내고 잠깐 다시 신고 못 하게.
    확인 기다리는 중이 아니면(이미 옮겼거나 이미 확인됨) None."""
    return _watch.find_one_and_update({"_id": user_id, "asked_at": {"$ne": None}},
                                      {"$set": {"asked_at": None, "cooldown_until": until}})


def _watch_all_sync() -> list[dict]:
    return list(_watch.find())


async def watch_get(user_id: int) -> dict | None:
    return await asyncio.to_thread(_watch_get_sync, user_id)


async def watch_report(user_id: int, guild_id: int, channel_id: int, reporter_id: int,
                       ask_channel: int | None, ask_message: int | None, report_id=None) -> None:
    await asyncio.to_thread(_watch_report_sync, user_id, guild_id, channel_id, reporter_id,
                            ask_channel, ask_message, report_id)


async def watch_stop(user_id: int) -> dict | None:
    return await asyncio.to_thread(_watch_stop_sync, user_id)


async def watch_move_due(cutoff: datetime) -> list[dict]:
    return await asyncio.to_thread(_watch_move_due_sync, cutoff)


async def watch_awake(user_id: int, until: datetime) -> dict | None:
    return await asyncio.to_thread(_watch_awake_sync, user_id, until)


async def watch_all() -> list[dict]:
    return await asyncio.to_thread(_watch_all_sync)


# ── 🗂️ 신고 이력 (2026-12-21, 사용자: "남용할 수 있으니 매니저가 확인할 수 있게") ──
# 문서 하나 = 신고 한 건. 지우지 않아요(이력). 행정반 기록 채널 글은 이걸로 다시 그려요.
#   reporter_id · target_id · guild_id · channel_id · channel_name · at · delivered(DM/채널/못 보냄)
#   result: None(기다리는 중) | "awake_button" | "awake_voice" | "moved" | "cancelled" | "failed"
#   done_at · log_channel/log_message(행정반 글)
_reports = _db["sleep_reports"]


def _report_add_sync(doc: dict) -> object:
    return _reports.insert_one({**doc, "at": _now(), "result": None}).inserted_id


def _report_set_sync(report_id, fields: dict) -> dict | None:
    from pymongo import ReturnDocument
    return _reports.find_one_and_update({"_id": report_id}, {"$set": fields},
                                        return_document=ReturnDocument.AFTER)


def _report_stats_sync(reporter_id: int, since: datetime) -> tuple[int, int]:
    """이 사람이 since 뒤로 알린 횟수, 그중 상대가 깨어 있던 횟수."""
    base = {"reporter_id": reporter_id, "at": {"$gte": since}}
    total = _reports.count_documents(base)
    awake = _reports.count_documents({**base, "result": {"$in": ["awake_button", "awake_voice"]}})
    return total, awake


async def report_add(doc: dict):
    return await asyncio.to_thread(_report_add_sync, doc)


async def report_set(report_id, **fields) -> dict | None:
    return await asyncio.to_thread(_report_set_sync, report_id, fields)


async def report_stats(reporter_id: int, since: datetime) -> tuple[int, int]:
    return await asyncio.to_thread(_report_stats_sync, reporter_id, since)

