"""🗺️ 맵·공수 성적 — `/전적`에 강한 맵·약한 맵과 공격/수비 라운드 승률 (2026-12-14, 전적 저장소 활용).

## 어디서 오나

전적 저장소(`utils/match_store.py`)에 쌓인 그 계정의 최근 `WINDOW_DAYS`일 경기(요약 + 압축 상세). **HenrikDev 호출 0회.**
`/전적`이 보여주는 모드(경쟁전 / 일반전만)와 같은 모드로만 세요.

## 공격·수비 판정 (2026-12-14 저장 경기로 확인)

설치한 사람의 팀 = 그 라운드 공격 팀으로 라운드 번호별로 세어 보니 예외가 하나도 없었어요.
- 전반(`i < half`)은 **Red 공격**, 후반(`half ≤ i < 2·half`)은 **Blue 공격**
- 연장(`i ≥ 2·half`)은 한 라운드씩 바뀌고 첫 연장 라운드는 Red 공격
- half = 12 (신속 플레이는 4 — `match_highlights.HALF_AT`)

## 정한 것

- 맵은 `MIN_MAP_GAMES`판 이상 한 맵만 강한/약한 맵 후보. 무승부는 승패에 안 넣어요.
- 공수는 라운드가 `MIN_SIDE_ROUNDS` 이상일 때만 보여줘요.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from utils import match_highlights, match_store, valorant_maps

WINDOW_DAYS = 30
LIMIT = 60
MIN_GAMES = 3
MIN_MAP_GAMES = 3
MIN_SIDE_ROUNDS = 20


def _lower(s) -> str:
    return str(s or "").lower()


def attacker(round_index: int, half: int) -> str:
    """그 라운드 공격 팀 ('red'/'blue')."""
    if round_index < half:
        return "red"
    if round_index < 2 * half:
        return "blue"
    return "red" if (round_index - 2 * half) % 2 == 0 else "blue"


def summarize(matches: list, name: str, tag: str) -> dict:
    """`{"games", "maps": {맵: [승, 패]}, "atk": [이긴 라운드, 라운드], "def": [...]}`"""
    out = {"games": 0, "maps": defaultdict(lambda: [0, 0]), "atk": [0, 0], "def": [0, 0]}
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        meta = m.get("metadata") or {}
        players = (m.get("players") or {}).get("all_players") or []
        me = next((p for p in players if isinstance(p, dict) and _lower(p.get("name")) == _lower(name)
                   and _lower(p.get("tag")) == _lower(tag)), None)
        team = _lower((me or {}).get("team"))
        if team not in ("red", "blue"):
            continue
        out["games"] += 1
        teams = m.get("teams") or {}
        mine = teams.get(team) or {}
        other = teams.get("blue" if team == "red" else "red") or {}
        map_name = valorant_maps.to_korean(meta.get("map")) or meta.get("map")
        if map_name and (mine.get("has_won") or other.get("has_won")):
            out["maps"][map_name][0 if mine.get("has_won") else 1] += 1
        mode = _lower(meta.get("mode_id") or meta.get("mode"))
        half = match_highlights.HALF_AT.get(mode, match_highlights.HALF_AT_DEFAULT)
        for i, r in enumerate(m.get("rounds") or []):
            if not isinstance(r, dict) or not r.get("winning_team"):
                continue
            side = out["atk"] if attacker(i, half) == team else out["def"]
            side[1] += 1
            side[0] += _lower(r.get("winning_team")) == team
    out["maps"] = dict(out["maps"])
    return out


def text(s: dict | None, mode_label: str = "경쟁전") -> str | None:
    """`/전적` 칸 본문. 보여줄 게 없으면 None."""
    if not s or s["games"] < MIN_GAMES:
        return None
    lines = []

    def wl(name):
        w, l = s["maps"][name]
        return f"**{name}** {w}승 {l}패"

    ok = [(n, w / (w + l), w + l) for n, (w, l) in s["maps"].items() if w + l >= MIN_MAP_GAMES]
    if len(ok) >= 2:
        best = max(ok, key=lambda x: (x[1], x[2]))
        worst = min(ok, key=lambda x: (x[1], -x[2]))
        if best[1] > worst[1]:
            lines.append(f"🗺️ 강한 맵 {wl(best[0])} · 약한 맵 {wl(worst[0])}")
        else:
            lines.append(f"🗺️ 맵마다 비슷해요 · 가장 많이 한 맵 {wl(max(ok, key=lambda x: x[2])[0])}")
    elif ok:
        lines.append(f"🗺️ 가장 많이 한 맵 {wl(ok[0][0])}")
    a_w, a_n = s["atk"]
    d_w, d_n = s["def"]
    if a_n + d_n >= MIN_SIDE_ROUNDS and a_n and d_n:
        lines.append(f"⚔️ 공격 라운드 승률 **{round(a_w / a_n * 100)}%** · "
                     f"🛡️ 수비 **{round(d_w / d_n * 100)}%**")
    if not lines:
        return None
    lines.append(f"-# 최근 {WINDOW_DAYS}일 {mode_label} {s['games']}판 기준 (저장된 경기)")
    return "\n".join(lines)


def _load_sync(name: str, tag: str, modes: list[str]) -> list:
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    owner, puuid = match_store.owner_query_sync(name, tag)   # 🪪 아이디를 바꾼 사람도(2026-12-17)
    docs = match_store._matches.find(
        {**owner, "mode": {"$in": modes}, "at": {"$gte": since}},
        {"summary": 1}).sort("at", -1).limit(LIMIT)
    return match_store._with_details_sync(match_store.align([d["summary"] for d in docs], name, tag, puuid))


async def field_text(name: str, tag: str, unrated_only: bool = False) -> str | None:
    """`/전적`에서 바로 부르는 것. 실패하면 None(칸만 빠져요)."""
    modes = ["unrated"] if unrated_only else ["competitive"]
    matches = await asyncio.to_thread(_load_sync, name, tag, modes)
    return text(summarize(matches, name, tag), "일반전" if unrated_only else "경쟁전")
