"""📣 파티 구인 모집 글 저장소 (2026-12-05).

## 왜 DB에 두나
모집 글은 1시간 살아 있어요. 그 사이 배포·재시작이 나면 메모리에 둔 참가자 목록이 날아가서
버튼이 엉뚱하게 굴어요. 그래서 글 하나 = 문서 하나로 `party_posts`에 둬요.
출시 1~2주 뒤 이 컬렉션 건수로 **실제로 쓰는지** 확인해요(투표에서 쓰겠다 6명·충분하다 4명이라
작게 낸 기능이에요. 안 쓰면 패널을 거둬요).

    party_posts {_id: 모집 글 메시지 id, guild_id, channel_id, host_id,
                 game: 키, size: 모집 인원(모집한 사람 포함), note: 한마디,
                 members: [uid, ...] (첫 칸은 항상 모집한 사람),
                 status: "open" | "launching" | "done" | "closed" | "expired",
                 created_at, expires_at, room_id}

## 🚨 두 사람이 동시에 마지막 자리를 눌러도 한 명만
참가는 "열려 있고 · 내가 없고 · `members.<size-1>` 칸이 아직 없을 때"만 넣어요(원자적).
다 찬 뒤 방 열기는 `open → launching`을 먼저 바꾼 쪽 하나만 해요.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument

from utils.pokemon_store import _db

_posts = _db["party_posts"]

OPEN_MINUTES = 60   # 모집 시간 (사용자 결정 2026-12-05: 1시간)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _host_open_sync(host_id: int) -> dict | None:
    return _posts.find_one({"host_id": host_id, "status": "open", "expires_at": {"$gt": _now()}})


def _create_sync(message_id: int, guild_id: int, channel_id: int, host_id: int,
                 game: str, size: int, note: str) -> dict:
    now = _now()
    doc = {"_id": message_id, "guild_id": guild_id, "channel_id": channel_id, "host_id": host_id,
           "game": game, "size": size, "note": note, "members": [host_id], "status": "open",
           "created_at": now, "expires_at": now + timedelta(minutes=OPEN_MINUTES), "room_id": None}
    _posts.insert_one(doc)
    return doc


def _get_sync(message_id: int) -> dict | None:
    return _posts.find_one({"_id": message_id})


def _join_sync(message_id: int, user_id: int) -> dict | None:
    doc = _posts.find_one({"_id": message_id}, {"size": 1})
    if not doc:
        return None
    return _posts.find_one_and_update(
        {"_id": message_id, "status": "open", "expires_at": {"$gt": _now()},
         "members": {"$ne": user_id}, f"members.{doc['size'] - 1}": {"$exists": False}},
        {"$push": {"members": user_id}},
        return_document=ReturnDocument.AFTER,
    )


def _leave_sync(message_id: int, user_id: int) -> dict | None:
    # 모집한 사람은 빠지기로 못 나가요(❌ 마감을 써요) — host_id가 아닌 경우만.
    return _posts.find_one_and_update(
        {"_id": message_id, "status": "open", "members": user_id, "host_id": {"$ne": user_id}},
        {"$pull": {"members": user_id}},
        return_document=ReturnDocument.AFTER,
    )


def _set_status_sync(message_id: int, frm: str, to: str, **extra) -> dict | None:
    return _posts.find_one_and_update(
        {"_id": message_id, "status": frm},
        {"$set": {"status": to, **extra}},
        return_document=ReturnDocument.AFTER,
    )


def _due_expired_sync() -> list[dict]:
    return list(_posts.find({"status": "open", "expires_at": {"$lte": _now()}}).limit(20))


async def host_open(host_id: int) -> dict | None:
    return await asyncio.to_thread(_host_open_sync, host_id)


async def create(message_id: int, guild_id: int, channel_id: int, host_id: int,
                 game: str, size: int, note: str) -> dict:
    return await asyncio.to_thread(_create_sync, message_id, guild_id, channel_id, host_id, game, size, note)


async def get(message_id: int) -> dict | None:
    return await asyncio.to_thread(_get_sync, message_id)


async def join(message_id: int, user_id: int) -> dict | None:
    """넣었으면 바뀐 문서, 못 넣었으면(다 참·이미 있음·끝남) None."""
    return await asyncio.to_thread(_join_sync, message_id, user_id)


async def leave(message_id: int, user_id: int) -> dict | None:
    return await asyncio.to_thread(_leave_sync, message_id, user_id)


async def set_status(message_id: int, frm: str, to: str, **extra) -> dict | None:
    """`frm` 상태일 때만 바꿔요. 바꿨으면 바뀐 문서, 이미 다른 상태면 None."""
    return await asyncio.to_thread(_set_status_sync, message_id, frm, to, **extra)


async def due_expired() -> list[dict]:
    return await asyncio.to_thread(_due_expired_sync)
