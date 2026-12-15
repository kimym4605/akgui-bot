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


# ── 🌙 다른 방에서 잠든 사람 찾기 (2026-12-15) ─────────────────────────────────
# 문서 하나 = 지금 숙면방 아닌 통화방에서 마이크를 끄고 있는 사람 한 명.
#   since: 마이크를 끈 시각 · asked_at: 확인 메시지를 보낸 시각(None이면 아직)
#   ask_channel/ask_message: 그 메시지(나중에 글을 고쳐요)
# 마이크를 켜거나 통화에서 나가면 지워요.
_watch = _db["sleep_watch"]


def _watch_start_sync(user_id: int, guild_id: int) -> None:
    _watch.update_one({"_id": user_id},
                      {"$setOnInsert": {"since": _now(), "asked_at": None},
                       "$set": {"guild_id": guild_id}},
                      upsert=True)


def _watch_stop_sync(user_id: int) -> dict | None:
    return _watch.find_one_and_delete({"_id": user_id})


def _watch_ask_due_sync(cutoff: datetime) -> list[dict]:
    return list(_watch.find({"asked_at": None, "since": {"$lte": cutoff}}))


def _watch_asked_sync(user_id: int, channel_id: int | None, message_id: int | None) -> None:
    _watch.update_one({"_id": user_id}, {"$set": {"asked_at": _now(), "ask_channel": channel_id,
                                                  "ask_message": message_id}})


def _watch_move_due_sync(cutoff: datetime) -> list[dict]:
    return list(_watch.find({"asked_at": {"$ne": None, "$lte": cutoff}}))


def _watch_snooze_sync(user_id: int) -> dict | None:
    """'아직 있어요' — 처음부터 다시 세요. 문서가 없으면(이미 옮겼거나 마이크를 켬) None."""
    return _watch.find_one_and_update({"_id": user_id},
                                      {"$set": {"since": _now(), "asked_at": None}})


def _watch_all_sync() -> list[dict]:
    return list(_watch.find())


async def watch_start(user_id: int, guild_id: int) -> None:
    await asyncio.to_thread(_watch_start_sync, user_id, guild_id)


async def watch_stop(user_id: int) -> dict | None:
    return await asyncio.to_thread(_watch_stop_sync, user_id)


async def watch_ask_due(cutoff: datetime) -> list[dict]:
    return await asyncio.to_thread(_watch_ask_due_sync, cutoff)


async def watch_asked(user_id: int, channel_id: int | None, message_id: int | None) -> None:
    await asyncio.to_thread(_watch_asked_sync, user_id, channel_id, message_id)


async def watch_move_due(cutoff: datetime) -> list[dict]:
    return await asyncio.to_thread(_watch_move_due_sync, cutoff)


async def watch_snooze(user_id: int) -> dict | None:
    return await asyncio.to_thread(_watch_snooze_sync, user_id)


async def watch_all() -> list[dict]:
    return await asyncio.to_thread(_watch_all_sync)
