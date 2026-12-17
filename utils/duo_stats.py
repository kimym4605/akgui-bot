"""🤝 듀오 궁합 — 서버 사람끼리 **같은 파티로 큐를 돌린 판**과 승률 (2026-12-14, 전적 저장소 활용).

## 어디서 오나

`val_matches`(📦 `utils/match_store.py`)의 경기 요약에 선수마다 `party_id`가 있어요. 같은 경기에서
`party_id`가 같으면 같이 큐를 돌린 거예요. **HenrikDev 호출 0회** — 이미 쌓인 것만 읽어요.

## 어디에 쓰나

- `/전적` '🤝 함께한 사람': 최근 `PARTNER_DAYS`일 이 계정과 같이 한 **서버 등록자** 상위 3명
- 🏆 주간결산(월요일 11:00, `cogs/weekly_mvp.py`): 지난주 **최고의 듀오**

## 정한 것

- **서버에 라이엇 계정을 등록한 사람끼리만** 짝으로 쳐요. 모르는 사람 이름은 안 내보내요.
- 이긴 판 = 그 팀 `has_won`. 무승부는 이긴 판이 아니에요(판 수엔 들어가요).
- 팀이 없는 모드(데스매치)는 `teams`가 비어 있어서 저절로 빠져요.
- 같은 경기는 한 번만 저장돼 있어서(경기 ID가 `_id`) 두 사람이 다 등록돼 있어도 두 번 안 세요.
- 주간 최고의 듀오는 `MIN_DUO_GAMES`판 이상 같이 한 짝 중 **이긴 판 → 승률 → 판 수** 순이에요.
  판 수만 보면 "많이 진 듀오"가 1등이 될 수 있고, 승률만 보면 1판 1승이 1등이 돼요.
"""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations

from utils import match_store

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
PARTNER_DAYS = 30        # /전적 '함께한 사람'은 최근 이만큼
PARTNER_TOP = 3
PARTNER_MIN_GAMES = 2    # 한 판 같이 한 건 우연일 수 있어서 빼요
MIN_DUO_GAMES = 3        # 주간 최고의 듀오 후보가 되려면
WEEK_TOP = 3


def _key(p: dict) -> str:
    return match_store.riot_key(p.get("name") or "", p.get("tag") or "")


def party_pairs(summary: dict, keys: set[str] | None = None) -> list[tuple[str, str, bool]]:
    """경기 하나에서 같은 파티였던 두 사람 `(a, b, 이겼나)` — `a < b`.

    `keys`를 주면 둘 다 거기 든 짝만(= 서버 등록자끼리)."""
    teams = {str(k).lower(): v for k, v in ((summary or {}).get("teams") or {}).items() if isinstance(v, dict)}
    if not teams:
        return []
    parties: dict[str, list[dict]] = defaultdict(list)
    for p in ((summary.get("players") or {}).get("all_players") or []):
        if isinstance(p, dict) and p.get("party_id") and p.get("name"):
            if keys is None or _key(p) in keys:
                parties[p["party_id"]].append(p)
    out = []
    for members in parties.values():
        for a, b in combinations(sorted(members, key=_key), 2):
            team = str(a.get("team") or "").lower()
            if team != str(b.get("team") or "").lower() or team not in teams:
                continue
            out.append((_key(a), _key(b), bool(teams[team].get("has_won"))))
    return out


def _tally(summaries, keys: set[str] | None) -> dict[tuple[str, str], list[int]]:
    tally: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for s in summaries:
        for a, b, won in party_pairs(s, keys):
            tally[(a, b)][0] += 1
            tally[(a, b)][1] += int(won)
    return tally


# ------------------------------------------------------------------
# /전적 — 이 계정과 함께한 사람
# ------------------------------------------------------------------
def _partners_sync(me: str, keys: set[str], since: datetime) -> list[dict]:
    # 🪪 아이디를 바꾼 사람의 옛 이름 경기도(2026-12-17) — 나는 이름 또는 puuid로 찾고, 모두 지금 이름으로 맞춰요.
    owner, _ = match_store.owner_query_sync(*match_store.split_key(me))
    _, names = match_store.owners_query_sync(keys | {me})
    docs = match_store._matches.find({**owner, "at": {"$gte": since}}, {"summary": 1})
    tally = _tally((match_store.rename_players(d["summary"], names) for d in docs), keys | {me})
    rows = []
    for (a, b), (games, wins) in tally.items():
        if me not in (a, b):
            continue
        rows.append({"key": b if a == me else a, "games": games, "wins": wins})
    rows = [r for r in rows if r["games"] >= PARTNER_MIN_GAMES]
    rows.sort(key=lambda r: (r["games"], r["wins"]), reverse=True)
    return rows[:PARTNER_TOP]


async def partners(name: str, tag: str, accounts: dict[str, int], days: int = PARTNER_DAYS) -> list[dict]:
    """`[{"user_id", "games", "wins"}]` 많이 한 순. `accounts` = {riot_key: 디스코드 ID}(서버 등록자).
    실패하면 빈 목록(그 칸만 빠져요)."""
    me = match_store.riot_key(name, tag)
    others = {k for k in accounts if k != me}
    if not others:
        return []
    since = datetime.now(timezone.utc) - timedelta(days=days)
    try:
        rows = await asyncio.to_thread(_partners_sync, me, others, since)
    except Exception:  # noqa: BLE001
        log.warning("🤝 함께한 사람 계산 실패 (%s#%s)", name, tag, exc_info=True)
        return []
    return [{"user_id": accounts[r["key"]], "games": r["games"], "wins": r["wins"]} for r in rows]


def partners_text(rows: list[dict]) -> str | None:
    if not rows:
        return None
    lines = [f"<@{r['user_id']}> · {r['games']}판 {r['wins']}승 ({round(r['wins'] / r['games'] * 100)}%)"
             for r in rows]
    lines.append(f"-# 최근 {PARTNER_DAYS}일 · 같은 파티로 큐를 돌린 판 · 서버 등록자만")
    return "\n".join(lines)


# ------------------------------------------------------------------
# 주간결산 — 지난주 최고의 듀오
# ------------------------------------------------------------------
def week_bounds(week: str) -> tuple[datetime, datetime]:
    """'2026-W51' → (그 주 월요일 00:00 KST, 다음 월요일 00:00 KST)를 UTC로."""
    year, w = week.split("-W")
    start = datetime.fromisocalendar(int(year), int(w), 1).replace(tzinfo=KST)
    return start.astimezone(timezone.utc), (start + timedelta(days=7)).astimezone(timezone.utc)


def _week_pairs_sync(keys: set[str], start: datetime, end: datetime) -> list[dict]:
    owners, names = match_store.owners_query_sync(keys)   # 🪪 아이디를 바꾼 사람도(2026-12-17)
    docs = match_store._matches.find({**owners, "at": {"$gte": start, "$lt": end}}, {"summary": 1})
    tally = _tally((match_store.rename_players(d["summary"], names) for d in docs), keys)
    return [{"a": a, "b": b, "games": g, "wins": w} for (a, b), (g, w) in tally.items()]


def rank_duos(pairs: list[dict], min_games: int = MIN_DUO_GAMES, top: int = WEEK_TOP) -> list[dict]:
    """이긴 판 → 승률 → 판 수. 모듈 설명 참고.

    🚨 **한 사람은 한 번만** 나와요. 셋이 같이 하면 짝이 셋(A+B·A+C·B+C) 생기고 숫자도 똑같아서,
    그대로 두면 1~3등이 한 파티로 다 차요(2026-12-14 W50 실데이터에서 그랬어요)."""
    ok = [p for p in pairs if p["games"] >= min_games]
    ok.sort(key=lambda p: (p["wins"], p["wins"] / p["games"], p["games"], p["a"], p["b"]), reverse=True)
    picked, used = [], set()
    for p in ok:
        if p["a"] in used or p["b"] in used:
            continue
        picked.append(p)
        used.update((p["a"], p["b"]))
        if len(picked) >= top:
            break
    return picked


async def best_duos(week: str, accounts: dict[str, int]) -> list[dict]:
    """`[{"a_id", "b_id", "games", "wins"}]` 1등부터. 실패·없음이면 빈 목록."""
    if len(accounts) < 2:
        return []
    start, end = week_bounds(week)
    try:
        pairs = await asyncio.to_thread(_week_pairs_sync, set(accounts), start, end)
    except Exception:  # noqa: BLE001
        log.warning("🤝 주간 듀오 계산 실패 (%s)", week, exc_info=True)
        return []
    out = []
    for p in rank_duos(pairs):
        a_id, b_id = accounts.get(p["a"]), accounts.get(p["b"])
        if a_id and b_id and a_id != b_id:      # 한 사람이 두 계정을 등록한 경우는 빼요
            out.append({"a_id": a_id, "b_id": b_id, "games": p["games"], "wins": p["wins"]})
    return out


def registered_accounts(member_ids: set[int] | None = None) -> dict[str, int]:
    """{riot_key: 디스코드 ID} — 라이엇 계정을 등록한 사람. `member_ids`를 주면 그 안의 사람만(서버에 있는 사람)."""
    from utils import riot_account_store
    out = {}
    for uid in riot_account_store.all_discord_ids():
        if member_ids is not None and uid not in member_ids:
            continue
        acc = riot_account_store.get_account(uid)
        if acc:
            out[match_store.riot_key(*acc)] = uid
    return out
