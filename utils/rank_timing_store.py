"""⏱️ `/전적` 한 번마다 **얼마나 걸렸고, 시간이 어디서 갔는지** 남겨요(2026-12-13).

왜: "전적검색이 느려진 것 같다"는 말이 나왔는데 Fly 로그는 몇 분치만 남아서 숫자로
판단할 수가 없었어요. 원인 후보는 세 가지라 따로 적어요.
  · HenrikDev 자체가 느림      → `api_max_s`가 큼
  · 분당 30회 한도로 줄 섬    → `queue_s`가 큼
  · 429를 맞고 기다림         → `r429`·`wait429_s`
  · 15초 시간 초과            → `timeouts`

컬렉션 `rank_timing`, 문서 하나 = `/전적` 1회. 30일 지나면 TTL 인덱스가 지워요.
리포트는 `python scripts/report_rank_timing.py`.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from utils.pokemon_store import _db

log = logging.getLogger(__name__)

_col = _db["rank_timing"]
KEEP_DAYS = 30
_index_ready = False


def _ensure_index():
    global _index_ready
    if _index_ready:
        return
    _col.create_index("at", expireAfterSeconds=KEEP_DAYS * 86400)
    _index_ready = True


def _record_sync(doc: dict):
    _ensure_index()
    _col.insert_one(doc)


async def record(
    *,
    user: int,
    total_s: float,
    probe: dict,
    outcome: str,
    region: str,
    source: str,
    slow_notice: bool,
) -> None:
    """실패해도 `/전적`에는 영향을 주지 않아요(로그만 남겨요)."""
    doc = {
        "at": datetime.now(timezone.utc),
        "user": int(user),
        "total_s": round(total_s, 2),
        "outcome": outcome,      # ok / 404 / 429 / timeout / error / http_<code>
        "region": region,
        "source": source,        # command / profile / menu
        "slow_notice": slow_notice,
    }
    for k, v in probe.items():
        if k.startswith("_"):
            continue
        doc[k] = round(v, 2) if isinstance(v, float) else v
    try:
        await asyncio.to_thread(_record_sync, doc)
    except Exception as e:  # noqa: BLE001
        log.warning("⏱️ 전적 시간 기록 실패: %s", e)


def fetch_since_sync(since: datetime) -> list[dict]:
    return list(_col.find({"at": {"$gte": since}}, {"_id": 0}))
