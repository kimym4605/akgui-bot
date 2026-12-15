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
