"""🎯 랭크 목표 트래커 (2026-12-15 사용자 요청).

`/전적` 밑 '🎯 랭크 목표' 버튼(`cogs/rank.py` RankDetailView)으로 목표 티어를 정하면,
지금 티어·RR에서 **몇 RR·대략 몇 판 남았는지**, 지금 흐름이면 승률이 얼마나 돼야 하는지 보여줘요.
목표에 닿으면 경기 알림 카드에 "🎯 목표 달성" 줄이 붙고(`utils/match_feed.py`), 📊 전적 업적
'목표 달성'이 열려요(`achievement_data` `rank_goal`).

## 어디서 오나 (HenrikDev 호출 0회)

- 지금 티어·RR: `val_rr`(경기 알림이 받아 둔 경쟁전 판마다 RR) 중 최신, 없거나 더 오래됐으면 `val_mmr`(`/전적`).
- 판당 RR: `val_rr` 최근 `RECENT`판. 이긴 판 평균·진 판 평균으로 **본전 승률** = 진 판 평균 / (이긴 판 + 진 판).

## 정한 것

- 티어 번호는 `tier_roles` 기준(아이언 1 = 1 … 불멸 1 = 22 … 레디언트 = 25). HenrikDev 번호 = 이것 + 2.
- 🚨 목표는 **불멸 1까지만**. 불멸부터는 RR이 단계마다 100씩 끊기지 않고 지역 순위로 갈려서 "몇 RR 남았다"를
  셀 수 없어요. 이미 불멸 이상이면 버튼이 그렇게 알려줘요.
- 목표는 사람(디스코드)마다 하나. 바꾸면 시작점이 지금으로 다시 잡혀요.
- 보상 코인은 따로 없어요 — 업적('목표 달성', 골드 3코인)으로 한 번만.
"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone

from utils import match_store, tier_roles
from utils.pokemon_store import _db

_goals = _db["rank_goals"]

MAX_GOAL = 22          # 불멸 1
RECENT = 20
HENRIK_OFFSET = 2      # HenrikDev 티어 번호 = tier_roles 번호 + 2
BAR = 12


def points(index: int, rr: int) -> int:
    return (int(index) - 1) * 100 + max(0, min(100, int(rr or 0)))


def tier_name(index: int) -> str:
    return tier_roles.tier_name_from_index(index)


def _naive(dt):
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _current_sync(riot: str) -> dict | None:
    """`{"index", "rr", "at"}` — 가장 최근에 안 티어·RR."""
    best = None
    rr = match_store._rr.find_one({"riot": riot}, sort=[("at", -1)])
    if rr and isinstance(rr.get("tier"), int) and rr["tier"] > HENRIK_OFFSET:
        best = {"index": rr["tier"] - HENRIK_OFFSET, "rr": int(rr.get("rr") or 0), "at": _naive(rr.get("at"))}
    mmr = match_store._mmr.find_one({"_id": riot})
    cur = (mmr or {}).get("current") or {}
    tid = (cur.get("tier") or {}).get("id")
    if isinstance(tid, int) and tid > HENRIK_OFFSET:
        cand = {"index": tid - HENRIK_OFFSET, "rr": int(cur.get("rr") or 0), "at": _naive(mmr.get("at"))}
        if best is None or (cand["at"] and best["at"] and cand["at"] > best["at"]):
            best = cand
    return best


def _trend_sync(riot: str) -> dict:
    rows = list(match_store._rr.find({"riot": riot}, {"change": 1}).sort("at", -1).limit(RECENT))
    ch = [int(r.get("change") or 0) for r in rows]
    wins = [c for c in ch if c > 0]
    losses = [-c for c in ch if c < 0]
    return {"games": len(ch), "avg": (sum(ch) / len(ch)) if ch else None,
            "win_avg": (sum(wins) / len(wins)) if wins else None,
            "loss_avg": (sum(losses) / len(losses)) if losses else None,
            "win_rate": (len(wins) / len(ch)) if ch else None}


def _get_sync(uid: int) -> dict | None:
    return _goals.find_one({"_id": str(uid)})


def _set_sync(uid: int, riot: str, goal: int, cur: dict | None) -> None:
    _goals.update_one({"_id": str(uid)}, {"$set": {
        "riot": riot, "goal": int(goal), "set_at": datetime.now(timezone.utc),
        "start": points(cur["index"], cur["rr"]) if cur else None, "reached_at": None,
    }}, upsert=True)


def _clear_sync(uid: int) -> None:
    _goals.delete_one({"_id": str(uid)})


def _mark_reached_sync(uid: int) -> bool:
    """처음 닿았을 때만 True (두 번 알리지 않게)."""
    r = _goals.update_one({"_id": str(uid), "reached_at": None}, {"$set": {"reached_at": datetime.now(timezone.utc)}})
    return r.modified_count == 1


def ever_reached_sync(uid) -> int:
    """업적 판정용: 목표를 이룬 적이 있으면 1."""
    doc = _goals.find_one({"_id": str(uid)}, {"reached_at": 1, "reached_count": 1})
    return 1 if doc and (doc.get("reached_at") or doc.get("reached_count")) else 0


async def get(uid: int) -> dict | None:
    return await asyncio.to_thread(_get_sync, uid)


async def set_goal(uid: int, riot: str, goal: int) -> None:
    cur = await asyncio.to_thread(_current_sync, riot)
    await asyncio.to_thread(_set_sync, uid, riot, goal, cur)


async def clear(uid: int) -> None:
    await asyncio.to_thread(_clear_sync, uid)


async def current(riot: str) -> dict | None:
    return await asyncio.to_thread(_current_sync, riot)


async def _mark_reached(uid: int) -> bool:
    ok = await asyncio.to_thread(_mark_reached_sync, uid)
    if ok:
        await asyncio.to_thread(lambda: _goals.update_one({"_id": str(uid)}, {"$inc": {"reached_count": 1}}))
    return ok


def goal_options(cur_index: int | None) -> list[int]:
    """고를 수 있는 목표 티어 번호 — 지금보다 위, 불멸 1까지(최대 25칸)."""
    start = (cur_index or 0) + 1
    return list(range(max(1, start), MAX_GOAL + 1))[:25]


def _bar(ratio: float) -> str:
    n = max(0, min(BAR, round(ratio * BAR)))
    return "▰" * n + "▱" * (BAR - n)


def progress(goal_doc: dict, cur: dict | None, trend: dict) -> dict:
    """화면에 쓸 숫자. `{"goal", "cur", "need", "ratio", "games", "breakeven", "reached"}`."""
    goal = int(goal_doc["goal"])
    target = points(goal, 0)
    out = {"goal": goal, "cur": cur, "need": None, "ratio": None, "games": None, "breakeven": None,
           "reached": False}
    if cur:
        now = points(cur["index"], cur["rr"])
        out["need"] = max(0, target - now)
        out["reached"] = cur["index"] >= goal
        start = goal_doc.get("start")
        if start is not None and target > start:
            out["ratio"] = max(0.0, min(1.0, (now - start) / (target - start)))
        elif out["reached"]:
            out["ratio"] = 1.0
    if trend.get("avg") and trend["avg"] > 0 and out["need"]:
        out["games"] = math.ceil(out["need"] / trend["avg"])
    if trend.get("win_avg") and trend.get("loss_avg"):
        out["breakeven"] = trend["loss_avg"] / (trend["win_avg"] + trend["loss_avg"])
    return out


def text(p: dict, trend: dict) -> str:
    goal_name = tier_name(p["goal"])
    cur = p["cur"]
    if cur is None:
        return (f"🎯 목표: **{goal_name}**\n"
                "아직 봇에 저장된 랭크 정보가 없어요. 경쟁전을 한 판 하거나 `/전적`을 한 번 보면 채워져요.")
    lines = [f"🎯 목표: **{goal_name}**",
             f"📍 지금: **{tier_name(cur['index'])}** · {cur['rr']} RR"]
    if p["reached"]:
        lines.append("🎉 **목표 달성!** 새 목표를 정해 보세요.")
        return "\n".join(lines)
    if p["ratio"] is not None:
        lines.append(f"{_bar(p['ratio'])} {p['ratio'] * 100:.0f}% (목표 정한 때부터)")
    lines.append(f"남은 RR: **{p['need']}**")
    if trend.get("games"):
        wr = f" · 승률 {trend['win_rate'] * 100:.0f}%" if trend.get("win_rate") is not None else ""
        lines.append(f"📈 최근 {trend['games']}판 흐름: 판당 **{trend['avg']:+.1f} RR**{wr}")
        if trend.get("win_avg") and trend.get("loss_avg"):
            lines.append(f"　이기면 평균 +{trend['win_avg']:.0f} · 지면 평균 -{trend['loss_avg']:.0f}")
    if p["games"]:
        lines.append(f"⏳ 지금 흐름이면 **약 {p['games']}판** 남았어요")
    elif trend.get("games"):
        lines.append("⏳ 지금 흐름은 RR이 줄고 있어요 — 흐름이 바뀌어야 닿아요")
    if p["breakeven"] is not None:
        lines.append(f"⚖️ 본전 승률 **{p['breakeven'] * 100:.0f}%** — 이보다 많이 이기면 RR이 올라가요")
    return "\n".join(lines)


async def view_data(uid: int) -> tuple[dict | None, dict | None, dict]:
    """(목표 문서, 지금 티어, 흐름). 목표가 없으면 문서가 None."""
    doc = await get(uid)
    riot = (doc or {}).get("riot")
    if not riot:
        return doc, None, {}
    cur = await current(riot)
    trend = await asyncio.to_thread(_trend_sync, riot)
    return doc, cur, trend


async def check_after_match(uid: int, entry: dict | None) -> str | None:
    """경기 알림용 — 이 판 RR 기록으로 목표에 닿았으면 축하 줄(처음 한 번만), 아니면 None."""
    if not isinstance(entry, dict) or not isinstance(entry.get("currenttier"), int):
        return None
    doc = await get(uid)
    if not doc or doc.get("reached_at"):
        return None
    if entry["currenttier"] - HENRIK_OFFSET < int(doc["goal"]):
        return None
    if not await _mark_reached(uid):
        return None
    return f"🎯 **랭크 목표 {tier_name(int(doc['goal']))} 달성!** 🎉"
