"""💯 누적 출석 100일이 다가온 사람을 서버 주인에게 미리 알려줘요.

## 왜 (2026-12-24, 방장 요청)

출석 100일이면 그 사람을 모티프로 전설 카드를 만들어요. 그림은 방장이 직접 그려서 시간이
필요한데, 100일이 지난 뒤에야 알아채는 일이 있었어요(3명 중 2명 카드가 밀림).

## 규칙

- 7일 전 · 3일 전 · 달성, 사람마다 단계별로 **한 번씩만**. 여러 명이면 DM 한 통으로 묶어요.
- 다가오는 사람은 최근 `ACTIVE_WITHIN_DAYS`일 안에 출석한 사람만 봐요(멈춘 사람 제외).
- 달성 알림은 **미리 알린 적이 있는 사람만** — 기능이 생기기 전에 이미 넘긴 사람은 안 알려요.
- 🚨 보낸 기록(`attend_soon`)은 DM이 **성공한 뒤에** 남겨요. 실패하면 다음 날 다시 보내요.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

from utils.pokemon_store import _db

KST = timezone(timedelta(hours=9))
GOAL = 100
STAGES = (7, 3)            # 며칠 전에 알릴지
ACTIVE_WITHIN_DAYS = 3

_sent = _db["attend_soon"]


def plan(rows: list[dict], sent: dict[str, int], today: date) -> list[dict]:
    """알릴 사람 목록. rows: {uid, total, last}, sent: uid → 마지막으로 알린 단계(7·3·0)."""
    cutoff = (today - timedelta(days=ACTIVE_WITHIN_DAYS)).isoformat()
    out = []
    for r in rows:
        left = max(0, GOAL - r["total"])
        before = sent.get(r["uid"])
        if left == 0:
            if before is None or before == 0:
                continue
            stage = 0
        else:
            hit = [s for s in STAGES if left <= s]
            if not hit or (r["last"] or "") < cutoff:
                continue
            stage = min(hit)
            if before is not None and before <= stage:
                continue
        # 오늘 이미 출석했으면 다음 출석은 내일부터예요.
        wait = left if r["last"] == today.isoformat() else left - 1
        out.append({**r, "left": left, "stage": stage, "eta": today + timedelta(days=max(0, wait))})
    out.sort(key=lambda r: (r["left"], r["uid"]))
    return out


def message_for(items: list[dict], names: dict[str, str]) -> str:
    lines = []
    for r in items:
        who = f"**{names.get(r['uid']) or r['uid']}** (<@{r['uid']}>)"
        if r["left"] == 0:
            lines.append(f"🎉 {who} — 누적 **{r['total']}일** 달성!")
        else:
            lines.append(f"⏳ {who} — 누적 {r['total']}일, **{r['left']}일 남음** "
                         f"(매일 출석하면 {r['eta'].month}/{r['eta'].day})")
    return "\n".join(lines) + "\n-# 전설 카드 그림을 준비할 때예요."


def _due_sync() -> list[dict]:
    today = datetime.now(KST).date()
    sent = {str(d["_id"]): int(d["stage"]) for d in _sent.find({}, {"stage": 1})}
    rows: dict[str, dict] = {}
    for col in (_db["trainers"], _db["attendance_guest"]):
        for d in col.find({"attendance": {"$gte": GOAL - max(STAGES)}},
                          {"attendance": 1, "lastAttendanceDate": 1}):
            row = {"uid": str(d["_id"]), "total": int(d.get("attendance") or 0),
                   "last": d.get("lastAttendanceDate")}
            old = rows.get(row["uid"])
            if old is None or row["total"] > old["total"]:
                rows[row["uid"]] = row
    return plan(list(rows.values()), sent, today)


async def due() -> list[dict]:
    return await asyncio.to_thread(_due_sync)


def _mark_sync(items: list[dict]) -> None:
    now = datetime.now(timezone.utc)
    for r in items:
        _sent.update_one({"_id": r["uid"]}, {"$set": {"stage": r["stage"], "at": now}}, upsert=True)


async def mark(items: list[dict]) -> None:
    await asyncio.to_thread(_mark_sync, items)
