"""🏆 주간 기록 순위 — 지난주 ⚡첫킬왕·🧊클러치왕·🔥에이스 (2026-12-14, 전적 저장소 활용).

월요일 11:00 🏆 주간결산에 MVP·🤝 최고의 듀오 다음으로 올라가요(`cogs/weekly_mvp.py`).

## 어디서 오나

`val_matches`(요약) + `val_match_detail`(압축한 라운드·킬)을 합쳐 **경기 하이라이트와 같은 계산**
(`utils/match_highlights.player_highlights`)을 등록자마다 돌려요. **HenrikDev 호출 0회.**

## 정한 것

- 서버에 라이엇 계정을 등록한 사람만. 한 경기에 등록자가 여럿이면 각자 따로 세요.
- 라운드제 모드만(경쟁전·일반전·신속플레이 등 — `match_highlights.ROUND_MODES`).
- ⚡ 첫킬왕 = 첫킬 **횟수**(같으면 첫 교전 승률). 판을 많이 한 사람이 유리하지만, "이번 주 가장 많이
  먼저 들어가서 이긴 사람"이라 그게 맞아요. 대신 첫 교전 승률을 옆에 적어요.
- 🧊 클러치왕 = 1대2 이상 클러치 **횟수**(같으면 가장 큰 N).
- 🔥 에이스 = 에이스 횟수. 아무도 없으면 💥 4킬로 대신해요.
- 🔫 무기왕 = 무기 묶음(`weapon_titles.GROUPS`)마다 그 주 킬 1등, `WEAPON_KING_MIN`킬 이상. (2026-12-14 추가)
- 💣 스파이크 장인 = 설치+해체 **횟수**(같으면 해체가 많은 쪽 — 해체가 더 어려워요). (2026-12-14 추가)
- 상세가 없는 경기(120일 지남·저장 실패)는 건너뛰어요.
- 🚨 메모리: 한 주 경기 상세를 한꺼번에 풀지 않고 `BATCH`개씩 풀고 버려요(봇 RAM 512MB).
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter, defaultdict

from utils import duo_stats, match_highlights, match_store, weapon_titles

log = logging.getLogger(__name__)

BATCH = 20
TOP = 3
WEAPON_KING_MIN = 5      # 🔫 무기왕은 그 주 그 무기로 이만큼은 잡아야 해요


def _empty() -> dict:
    return {"games": 0, "rounds": 0, "first_kills": 0, "first_deaths": 0, "aces": 0, "quads": 0, "clutches": [],
            "plants": 0, "defuses": 0, "weapons": Counter()}


def tally_match(match: dict, keys: set[str], totals: dict) -> None:
    """경기 하나(요약+상세 합친 것)에서 등록자마다 하이라이트를 더해요."""
    players = (match.get("players") or {}).get("all_players") or []
    for p in players:
        if not isinstance(p, dict):
            continue
        key = match_store.riot_key(p.get("name") or "", p.get("tag") or "")
        if key not in keys:
            continue
        try:
            h = match_highlights.player_highlights(match, p.get("name") or "", p.get("tag") or "")
        except Exception:  # noqa: BLE001 — 이상한 판 하나로 전체를 버리진 않아요
            h = None
        if not h:
            continue
        t = totals[key]
        t["games"] += 1
        for k in ("rounds", "first_kills", "first_deaths", "aces", "quads", "plants", "defuses"):
            t[k] += h.get(k, 0)
        t["clutches"] += h["clutches"]
        try:
            wk = match_highlights._weapon_kills(match, p.get("name") or "", p.get("tag") or "")
            t.setdefault("weapons", Counter()).update(weapon_titles.group_counts(wk))
        except Exception:  # noqa: BLE001
            pass


def _collect_sync(keys: set[str], start, end) -> dict:
    totals: dict = defaultdict(_empty)
    owners, names = match_store.owners_query_sync(keys)   # 🪪 아이디를 바꾼 사람도(2026-12-17)
    cursor = match_store._matches.find(
        {**owners, "at": {"$gte": start, "$lt": end},
         "mode": {"$in": sorted(match_highlights.ROUND_MODES)}},
        {"summary": 1},
    )
    batch: list = []
    for doc in cursor:
        batch.append(match_store.rename_players(doc["summary"], names))
        if len(batch) >= BATCH:
            for m in match_store._with_details_sync(batch):
                tally_match(m, keys, totals)
            batch = []
    if batch:
        for m in match_store._with_details_sync(batch):
            tally_match(m, keys, totals)
    return dict(totals)


def rank(totals: dict, top: int = TOP) -> dict:
    """`{"first_kills": [(key, t)...], "clutches": [...], "aces": [...], "aces_label": "에이스"|"4킬"}`"""
    def fk_rate(t):
        n = t["first_kills"] + t["first_deaths"]
        return t["first_kills"] / n if n else 0

    rows = list(totals.items())
    fk = sorted((r for r in rows if r[1]["first_kills"] > 0),
                key=lambda r: (r[1]["first_kills"], fk_rate(r[1])), reverse=True)[:top]
    cl = sorted((r for r in rows if r[1]["clutches"]),
                key=lambda r: (len(r[1]["clutches"]), max(r[1]["clutches"])), reverse=True)[:top]
    ace_key, label = ("aces", "에이스") if any(t["aces"] for _, t in rows) else ("quads", "4킬")
    ac = sorted((r for r in rows if r[1][ace_key] > 0), key=lambda r: r[1][ace_key], reverse=True)[:top]
    sp = sorted((r for r in rows if r[1].get("plants", 0) + r[1].get("defuses", 0) > 0),
                key=lambda r: (r[1]["plants"] + r[1]["defuses"], r[1]["defuses"]), reverse=True)[:top]
    # 🔫 무기왕: 묶음마다 그 주 킬 1등(`WEAPON_KING_MIN`킬 이상). 한 사람이 여러 묶음을 가져가도 돼요.
    wk = []
    for gkey in weapon_titles.GROUP_BY_KEY:
        best = max(rows, key=lambda r: (r[1].get("weapons") or {}).get(gkey, 0), default=None)
        n = (best[1].get("weapons") or {}).get(gkey, 0) if best else 0
        if n >= WEAPON_KING_MIN:
            wk.append((gkey, best[0], n))
    return {"first_kills": fk, "clutches": cl, "aces": ac, "aces_key": ace_key, "aces_label": label, "spike": sp,
            "weapons": wk}


async def weekly(week: str, accounts: dict[str, int]) -> dict | None:
    """지난주 순위. 보여줄 게 하나도 없거나 실패하면 None. `accounts` = {riot_key: 디스코드 ID}."""
    if not accounts:
        return None
    start, end = duo_stats.week_bounds(week)
    try:
        totals = await asyncio.to_thread(_collect_sync, set(accounts), start, end)
    except Exception:  # noqa: BLE001
        log.warning("🏆 주간 기록 계산 실패 (%s)", week, exc_info=True)
        return None
    r = rank(totals)
    if not (r["first_kills"] or r["clutches"] or r["aces"] or r["spike"] or r.get("weapons")):
        return None
    for cat in CATEGORIES:
        r[cat] = [(accounts[k], t) for k, t in r[cat] if k in accounts]
    r["weapons"] = [(g, accounts[k], n) for g, k, n in r.get("weapons") or [] if k in accounts]
    r["players"] = sum(1 for t in totals.values() if t["games"])
    return r


CATEGORIES = ("first_kills", "clutches", "aces", "spike")
MEDALS = ("🥇", "🥈", "🥉")


def field_lines(r: dict) -> list[tuple[str, str]]:
    """임베드 칸 `(이름, 내용)` 목록. 빈 부문은 빼요."""
    out = []

    def lines(rows, fmt):
        return "\n".join(f"{MEDALS[i]} <@{uid}> · {fmt(t)}" for i, (uid, t) in enumerate(rows))

    if r["first_kills"]:
        def fk(t):
            n = t["first_kills"] + t["first_deaths"]
            return f"**{t['first_kills']}회** (첫 교전 {round(t['first_kills'] / n * 100)}%)"
        out.append(("⚡ 첫킬왕", lines(r["first_kills"], fk)))
    if r["clutches"]:
        out.append(("🧊 클러치왕", lines(
            r["clutches"], lambda t: f"**{len(t['clutches'])}회** (최고 1대{max(t['clutches'])})")))
    if r["aces"]:
        icon = "🔥" if r["aces_key"] == "aces" else "💥"
        out.append((f"{icon} {r['aces_label']}", lines(r["aces"], lambda t: f"**{t[r['aces_key']]}회**")))
    if r.get("spike"):
        out.append(("💣 스파이크 장인", lines(
            r["spike"], lambda t: f"**{t['plants'] + t['defuses']}회** (설치 {t['plants']} · 해체 {t['defuses']})")))
    if r.get("weapons"):
        out.append(("🔫 무기왕", "\n".join(
            f"{weapon_titles.GROUP_BY_KEY[g][2]} {WEAPON_SHORT.get(g, g)} · <@{uid}> **{n}킬**"
            for g, uid, n in r["weapons"])))
    return out


# 무기왕 줄에 쓰는 짧은 이름 (칭호 이름 말고 무기 이름으로)
WEAPON_SHORT = {
    "operator": "오퍼", "sniper": "마샬·아웃로", "sheriff": "셰리프", "pistol": "권총", "shotgun": "샷건",
    "smg": "SMG", "heavy": "오딘·아레스", "ability": "스킬", "vandal": "밴달", "phantom": "팬텀",
}
