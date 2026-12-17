"""🏆 📊 전적 업적용 숫자 — 저장된 경기(`val_matches` + `val_match_detail`)에서 세요 (2026-12-15).

`utils/achievement_store._collect_sync`가 부르고, 업적 정의는 `achievement_data`의 `match` 분야예요.

## 왜 캐시를 두나

업적 판정은 `/프로필`·`/업적`을 열 때마다 돌아요. 그때마다 그 사람 경기 수백 판의 상세를 풀면 느리고
RAM(512MB)도 써요. 그래서 계정마다 `match_ach` 문서에 **이미 센 경기 ID**와 합계를 두고, 새로 저장된
경기만 더해요(한 번에 최대 `MAX_NEW`판 — 첫 계산이 길어지지 않게, 나머지는 다음 번에).

## 세는 법

- 라운드제 모드만(`match_highlights.ROUND_MODES`), 하이라이트 숫자는 경기 알림·주간 기록과 같은 계산
  (`match_highlights.player_highlights`) — 에이스·4킬·클러치·첫킬·설치·해체가 서로 어긋나지 않게.
- 상세가 지워진 경기(120일)는 요약에서 나오는 것(판수·킬·MVP·승패)만 세요.
- 🏅 MVP = 그 판 10명 중 전투 점수 1등. 🔥 연승 = **경쟁전만**, 시작 시각 순으로 이어진 승리(무승부는 끊지 않고 건너뜀).
- 계정은 라이엇 `이름#태그` 기준(저장소 열쇠와 같음). 이름을 바꾸면 새 이름 경기부터 다시 세요.
"""
from __future__ import annotations

import logging
from datetime import datetime

from utils import match_highlights, match_store
from utils.pokemon_store import _db

log = logging.getLogger(__name__)

_cache = _db["match_ach"]
MAX_NEW = 120
BATCH = 20
FORMAT = 1

KEYS = ("mt_games", "mt_quads", "mt_aces", "mt_clutches", "mt_clutch_max", "mt_first_kills", "mt_spike",
        "mt_best_kills", "mt_mvp", "mt_win_streak")


def _lower(s) -> str:
    return str(s or "").lower()


def _game_row(match: dict, key: str) -> dict | None:
    """한 판에서 이 계정의 숫자. 이 계정이 없거나 라운드제가 아니면 None."""
    meta = match.get("metadata") or {}
    mode = _lower(meta.get("mode_id") or meta.get("mode"))
    if mode not in match_highlights.ROUND_MODES:
        return None
    players = [p for p in (match.get("players") or {}).get("all_players") or [] if isinstance(p, dict)]
    me = next((p for p in players if match_store.riot_key(p.get("name") or "", p.get("tag") or "") == key), None)
    if me is None:
        return None
    stats = me.get("stats") or {}
    scores = [int((p.get("stats") or {}).get("score") or 0) for p in players]
    my_score = int(stats.get("score") or 0)
    team = _lower(me.get("team"))
    teams = match.get("teams") or {}
    mine, other = teams.get(team) or {}, teams.get("blue" if team == "red" else "red") or {}
    result = 1 if mine.get("has_won") else (-1 if other.get("has_won") else 0)
    row = {"mode": mode, "at": meta.get("game_start") or 0, "result": result,
           "kills": int(stats.get("kills") or 0),
           "mvp": 1 if my_score > 0 and len(players) >= 10 and my_score >= max(scores) else 0,
           "quads": 0, "aces": 0, "clutches": 0, "clutch_max": 0, "first_kills": 0, "spike": 0}
    if match.get("rounds") and match.get("kills"):
        try:
            h = match_highlights.player_highlights(match, me.get("name") or "", me.get("tag") or "")
        except Exception:  # noqa: BLE001
            h = None
        if h:
            row.update(quads=h["quads"] + h["aces"], aces=h["aces"], clutches=len(h["clutches"]),
                       clutch_max=max(h["clutches"] or [0]), first_kills=h["first_kills"],
                       spike=h.get("plants", 0) + h.get("defuses", 0))
    return row


def _best_streak(games: list[list]) -> int:
    """`games` = [[시작시각, 결과], ...] (경쟁전). 시각 순 최고 연승."""
    best = cur = 0
    for _, res in sorted(games):
        if res == 1:
            cur += 1
            best = max(best, cur)
        elif res == -1:
            cur = 0
    return best


def _empty() -> dict:
    return {"games": 0, "quads": 0, "aces": 0, "clutches": 0, "clutch_max": 0, "first_kills": 0, "spike": 0,
            "best_kills": 0, "mvp": 0}


def collect_sync(key: str) -> dict:
    """`{mt_*: 숫자}` — `achievement_store`가 그대로 stats에 합쳐요."""
    doc = _cache.find_one({"_id": key}) or {}
    if doc.get("v") != FORMAT:
        doc = {}
    done = set(doc.get("done") or [])
    tot = {**_empty(), **(doc.get("tot") or {})}
    comp = list(doc.get("comp") or [])
    # 🪪 아이디를 바꾼 사람의 옛 이름 경기도(2026-12-17). `split_key`는 소문자지만 `_game_row`는 `key`로만 비교해요.
    name, tag = match_store.split_key(key)
    owner, puuid = match_store.owner_query_sync(name, tag)
    new_docs = list(match_store._matches.find(
        {**owner, "mode": {"$in": sorted(match_highlights.ROUND_MODES)}, "_id": {"$nin": list(done)}},
        {"summary": 1}).sort("at", -1).limit(MAX_NEW))
    if new_docs:
        for i in range(0, len(new_docs), BATCH):
            chunk = new_docs[i:i + BATCH]
            summaries = match_store.align([d["summary"] for d in chunk], name, tag, puuid)
            for d, m in zip(chunk, match_store._with_details_sync(summaries)):
                done.add(d["_id"])
                row = _game_row(m, key)
                if row is None:
                    continue
                tot["games"] += 1
                for k in ("quads", "aces", "clutches", "first_kills", "spike", "mvp"):
                    tot[k] += row[k]
                tot["clutch_max"] = max(tot["clutch_max"], row["clutch_max"])
                tot["best_kills"] = max(tot["best_kills"], row["kills"])
                if row["mode"] == "competitive" and row["result"]:
                    comp.append([row["at"], row["result"]])
        _cache.update_one({"_id": key}, {"$set": {"v": FORMAT, "done": sorted(done), "tot": tot, "comp": comp,
                                                 "at": datetime.utcnow()}}, upsert=True)
    return {"mt_games": tot["games"], "mt_quads": tot["quads"], "mt_aces": tot["aces"],
            "mt_clutches": tot["clutches"], "mt_clutch_max": tot["clutch_max"],
            "mt_first_kills": tot["first_kills"], "mt_spike": tot["spike"], "mt_best_kills": tot["best_kills"],
            "mt_mvp": tot["mvp"], "mt_win_streak": _best_streak(comp)}
