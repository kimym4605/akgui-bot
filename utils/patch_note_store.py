"""📰 올린 패치노트 기록 (2026-12-16).

    patch_notes {_id: 공식 글 주소, game, title, published, status: "posting" | "posted",
                 claimed_at, posted_at, channel_id, message_id, agents: [영문 이름], summary: AI 요약 있었나}

## 🚨 같은 패치노트를 두 번 올리지 않게

올리기 **전에** 문서를 먼저 넣어요(`claim`, `_id`가 주소라 두 번째는 DuplicateKeyError). 15분 루프와
`/패널`을 박은 직후의 확인이 겹쳐도, 배포로 재시작돼도 한 번만 올라가요. 보내다 실패하면 `release`로
지워서 다음 루프가 다시 해요.

출시 뒤엔 이 컬렉션 건수와 알림 역할 인원으로 실제로 쓰이는지 봐요.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from utils.pokemon_store import _db

_posts = _db["patch_notes"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _claim_sync(url: str, game: str, title: str, published: datetime) -> bool:
    try:
        _posts.insert_one({"_id": url, "game": game, "title": title, "published": published,
                           "status": "posting", "claimed_at": _now()})
        return True
    except DuplicateKeyError:
        return False


def _done_sync(url: str, channel_id: int, message_id: int, agents: list[str], summary: bool) -> None:
    _posts.update_one({"_id": url}, {"$set": {
        "status": "posted", "posted_at": _now(), "channel_id": channel_id, "message_id": message_id,
        "agents": agents, "summary": summary}})


def _release_sync(url: str) -> None:
    _posts.delete_one({"_id": url, "status": "posting"})


def _has_any_sync(game: str) -> bool:
    return _posts.count_documents({"game": game}, limit=1) > 0


async def has_any(game: str) -> bool:
    """이 게임 패치노트를 한 번이라도 올렸나(올리는 중 포함). 처음이면 최신 글 하나는 날짜와 상관없이 올려요."""
    return await asyncio.to_thread(_has_any_sync, game)


async def claim(url: str, game: str, title: str, published: datetime) -> bool:
    """처음 보는 글이면 True(이제 내가 올려요), 이미 올렸거나 올리는 중이면 False."""
    return await asyncio.to_thread(_claim_sync, url, game, title, published)


async def done(url: str, channel_id: int, message_id: int, agents: list[str], summary: bool) -> None:
    await asyncio.to_thread(_done_sync, url, channel_id, message_id, agents, summary)


async def release(url: str) -> None:
    """올리다 실패했어요 — 다음 루프가 다시 하게 지워요."""
    await asyncio.to_thread(_release_sync, url)
