"""📦 전적 저장소 — HenrikDev에서 받아 온 경기를 **버리지 않고** 쌓아 둬요 (2026-12-14).

## 왜

1. **`/전적`이 HenrikDev에 묶여 있었어요.** 2026-12-14 실측: 일주일 22번 중 **8번이 시간 초과**
   (00:30~01:45에 몰림, HenrikDev 한 번 왕복이 15초를 넘김). 그동안 사람은 16초를 기다리고
   "시간 초과" 한 줄만 받았어요. 저장해 두면 HenrikDev가 멈춰도 **마지막으로 받아 둔 기록**을
   바로 보여 줄 수 있어요(`cogs/rank.py`).
2. **받은 걸 대부분 버리고 있었어요.** v3 경기 목록 응답 하나에 경기마다 라운드 기록(첫킬·설치
   위치·라운드별 무기와 돈)과 킬 기록(무기·죽은 위치·어시)이 통째로 들어 있어요(한 경기 750KB).
   우리는 선수별 합계 몇 칸만 읽고 버렸어요. 쌓아 두면 첫킬왕·클러치·무기 칭호·데스 위치
   히트맵 같은 걸 나중에 만들 수 있어요.

## 🚨 API 호출을 늘리지 않아요

새로 부르는 곳이 없어요. `utils/henrik_api.request`가 **실제로 받아 온 200 응답**을 여기에
넘겨줘요(`on_response`, 캐시 적중은 안 넘어와요). 그래서 미션 자동확인(30분마다 등록자 전원 ·
최근 10경기)·`/전적`·내전 KDA·작전판이 받아 오는 경기가 전부 저절로 쌓여요.

## 무엇을 어디에

| 컬렉션 | 하나 = | 내용 | 보관 |
|---|---|---|---|
| `val_matches` | 경기 1개 | `summary`: 메타·선수 10명 합계·팀 승패 (v3 모양 그대로, 약 10KB) | 계속 |
| `val_match_detail` | 경기 1개 | 라운드·킬 기록을 zlib로 압축(약 15KB) | `DETAIL_KEEP_DAYS`일 (TTL) |
| `val_mmr` | 라이엇 계정 1개 | 마지막으로 받은 티어·RR·최고 티어 | 덮어씀 |
| `val_rr` | 경쟁전 1판 × 계정 | 그 판 RR 변화·판 뒤 티어 (v1 mmr-history, 📈 2026-12-14) | 덮어씀 |
| `val_match_pos` | 경기 1개 | 🎞️ 킬·설치·해체 순간 **10명 전원의 위치**(압축, 약 6KB) — 라운드 다시 보기 | `POS_KEEP_DAYS`일 (TTL) |

- 🚨 `summary`는 **v3 응답과 같은 모양**이에요(`metadata`·`players.all_players`·`teams`).
  그래서 `cogs.rank._extract_player_match_stats`·`aggregate_match_stats`가 **고치지 않고**
  저장된 경기를 그대로 읽어요. 모양을 바꾸면 거기도 같이 봐야 해요.
- 상세에서 빼는 것: 그림 주소(`assets`·`*_assets`), 라운드 안에 한 번 더 들어 있는
  `kill_events`(최상위 `kills`와 같은 내용), **킬·설치·해체 순간 10명 전원의 위치**
  (`player_locations_on_*` — 가장 커요. 🎞️ 2026-12-15부터는 `val_match_pos`에 따로, 더 짧게 보관해요). 죽은 위치(`victim_death_location`)와
  설치 위치(`plant_location`)는 남겨요 — 히트맵은 그걸로 그려요.
- 계정 찾기는 `riots`(소문자 `이름#태그`)로 해요. 등록 정보(`riot_account_store`)가 이름·태그만
  들고 있어서예요. 이름을 바꾸면 옛 경기는 옛 이름으로 남아요 — 그래서 `puuids`도 같이 적어 둬요.

## 🪪 라이엇 아이디를 바꾼 사람 (2026-12-17)

**경기 기록엔 그 판을 할 때의 이름이 박혀 있어요.** 2026-12-17 신고: `언니 연하녀 어때요#010` →
`뜨르므즈 므르그#싫은뒈`로 바꾼 사람이 `/전적`에서 "최근 경기 기록을 찾지 못했어요"만 봤어요.
HenrikDev는 새 이름으로 물어도 그 계정 경기를 잘 주는데, 경기 안의 선수 이름은 전부 옛 이름이라
**이름으로 '나'를 찾는 곳**(`/전적` 집계·하이라이트·히트맵·업적·듀오·미션…)이 다 헛돌았어요.

그래서 이름 대신 **계정 고유 ID(puuid)** 로 '나'를 찾아요. 방법은 하나예요 — 경기를 읽는 쪽이
`align`·`rename_players`로 **그 사람 칸의 이름을 지금 이름으로 맞춘 복사본**을 받아요. 그러면
이름으로 찾는 기존 코드(수십 군데)를 안 고쳐도 돼요. 킬 기록은 원래 puuid로 따라가요.

- 이름 → puuid는 `val_ids`에 기억해요(`remember_puuid_sync`). 랭크 응답(`v3/mmr`에 puuid가 있어요)과
  `align_fetched`(그 이름으로 받아 온 경기 목록)에서 배워요. 없으면 `val_mmr`도 봐요.
- 저장소에서 꺼낼 땐 `owner_query_sync`/`owners_query_sync`로 **이름 또는 puuid**로 찾아요.

## 실패해도 아무것도 막지 않아요

저장은 **뒤에서**(별도 태스크·스레드) 해요. 실패하면 경고 로그만 남기고, 응답을 기다리던
`/전적`·미션 판정은 그대로 진행돼요.
"""
from __future__ import annotations

import asyncio
import json
import logging
import zlib
from datetime import datetime, timedelta, timezone

from bson import Binary
from pymongo.errors import DuplicateKeyError

from utils.pokemon_store import _db

log = logging.getLogger(__name__)

_matches = _db["val_matches"]
_detail = _db["val_match_detail"]
_mmr = _db["val_mmr"]
_rr = _db["val_rr"]          # 📈 경기마다 RR 변화 (v1 mmr-history, 2026-12-14)
_pos = _db["val_match_pos"]  # 🎞️ 킬 순간 전원 위치 (라운드 다시 보기, 2026-12-15)
_ids = _db["val_ids"]        # 🪪 이름#태그 → 계정 고유 ID(puuid) (아이디 바꾼 사람, 2026-12-17)

# 라운드·킬 상세 보관 기간. 경기 요약(`val_matches`)은 계속 둬요.
# 하루 30경기 × 15KB × 120일 ≈ 54MB. Atlas 용량을 보고 늘리거나 줄여요.
DETAIL_KEEP_DAYS = 120
# 상세를 어떤 모양으로 압축했는지. 모양을 바꾸면 올리고, 읽는 쪽이 이 값을 보고 갈라요.
DETAIL_FORMAT = 1
# 🎞️ 전원 위치는 상세보다 짧게(한 판 약 6KB 더). 다시 보기는 최근 경기를 보는 기능이라 30일이면 돼요.
POS_KEEP_DAYS = 30
POS_FORMAT = 1

# `/전적`이 쓰는 v3 응답 경로. henrik_api가 넘겨주는 path는 쿼리스트링이 없어요.
MATCHES_PREFIX = "/valorant/v3/matches/"
MMR_PREFIX = "/valorant/v3/mmr/"
RR_PREFIX = "/valorant/v1/mmr-history/"

# 선수 칸에서 빼는 것 — 그림 주소·OS 버전 같은, 앞으로도 쓸 일 없는 것들이에요.
_DROP_PLAYER_KEYS = frozenset({"assets", "platform", "session_playtime", "player_card", "player_title"})

_index_ready = False
# 띄워두고 안 기다리는 저장 태스크가 GC로 사라지지 않게 잡아둬요.
_tasks: set[asyncio.Task] = set()


def riot_key(name: str, tag: str) -> str:
    """계정 찾기 열쇠. `/전적`의 이름 비교(`_extract_player_match_stats`)처럼 대소문자를 안 가려요."""
    return f"{(name or '').strip()}#{(tag or '').strip()}".lower()


# ------------------------------------------------------------------
# 🪪 계정 고유 ID(puuid) — 아이디를 바꾼 사람 (모듈 설명 참고)
# ------------------------------------------------------------------
_puuid_cache: dict[str, str] = {}   # riot_key → puuid (찾은 것만. 없는 건 매번 DB에 물어요)


def split_key(key: str) -> tuple[str, str]:
    """`riot_key` → (이름, 태그). 소문자예요 — 비교용으로만 써요."""
    name, _, tag = (key or "").rpartition("#")
    return name, tag


def remember_puuid_sync(name: str, tag: str, puuid: str | None) -> None:
    """이 이름의 지금 주인을 기억해요. 같은 값이면 DB에 안 써요."""
    key = riot_key(name, tag)
    if not puuid or key == "#" or _puuid_cache.get(key) == puuid:
        return
    _puuid_cache[key] = puuid
    _ids.update_one({"_id": key}, {"$set": {"puuid": puuid, "at": datetime.now(timezone.utc)}}, upsert=True)


def puuids_for_keys_sync(keys) -> dict[str, str]:
    """`{riot_key: puuid}` — 아는 것만. `val_ids`를 먼저, 없으면 `val_mmr`(랭크를 받아 둔 계정)을 봐요."""
    want = {k for k in keys if k and k != "#"}
    out = {k: _puuid_cache[k] for k in want if k in _puuid_cache}
    for col in (_ids, _mmr):
        missing = want - set(out)
        if not missing:
            break
        for d in col.find({"_id": {"$in": sorted(missing)}, "puuid": {"$type": "string"}}, {"puuid": 1}):
            out[d["_id"]] = _puuid_cache[d["_id"]] = d["puuid"]
    return out


def puuid_of_sync(name: str, tag: str) -> str | None:
    key = riot_key(name, tag)
    return puuids_for_keys_sync([key]).get(key)


async def puuid_of(name: str, tag: str) -> str | None:
    """모르거나 실패하면 None — 부르는 쪽은 예전처럼 이름으로만 찾게 돼요."""
    try:
        return await asyncio.to_thread(puuid_of_sync, name, tag)
    except Exception:  # noqa: BLE001
        log.warning("🪪 puuid 찾기 실패 (%s#%s)", name, tag, exc_info=True)
        return None


def rename_players(match: dict, names: dict) -> dict:
    """경기 안에서 `names`(`{puuid: (이름, 태그)}`)에 든 사람 칸의 이름을 **지금 이름**으로 맞춘 복사본.

    🚨 원본은 안 바꿔요 — henrik_api 캐시가 같은 객체를 1분간 다른 호출에 다시 내줘요.
    바꿀 게 없으면 원본을 그대로 돌려줘요. 그 판에 이미 그 이름인 사람이 있으면 안 건드려요."""
    if not names or not isinstance(match, dict) or not isinstance(match.get("players"), dict):
        return match
    players = match["players"]
    all_p = [p for p in (players.get("all_players") or []) if isinstance(p, dict)]
    present = {riot_key(p.get("name"), p.get("tag")) for p in all_p}
    changed = {}
    for p in all_p:
        want = names.get(p.get("puuid"))
        if want and riot_key(*want) not in present:
            changed[p["puuid"]] = want
    if not changed:
        return match

    def fix(lst):
        return [{**p, "name": changed[p["puuid"]][0], "tag": changed[p["puuid"]][1]}
                if isinstance(p, dict) and p.get("puuid") in changed else p for p in lst]

    return {**match, "players": {k: fix(v) if isinstance(v, list) else v for k, v in players.items()}}


def align(matches, name: str, tag: str, puuid: str | None) -> list:
    """경기 목록에서 이 계정(`puuid`) 칸의 이름을 `name#tag`로 맞춘 목록. `puuid`가 없으면 그대로."""
    if not puuid:
        return list(matches or [])
    return [rename_players(m, {puuid: (name, tag)}) for m in matches or []]


def puuid_from_matches(matches, name: str, tag: str, hint: str | None = None) -> str | None:
    """**이 계정 이름으로 받아 온** 경기 목록에서 이 계정의 puuid.

    1. 이름이 같은 선수가 있으면 그 사람(가장 확실해요).
    2. 없으면(아이디를 바꿈) `hint`·기억해 둔 값 — 단 **모든 판에 나온 사람**이어야 해요.
    3. 그것도 없으면 모든 판에 나온 사람이 딱 한 명일 때 그 사람(듀오로만 했으면 둘이라 못 정해요)."""
    key = riot_key(name, tag)
    common: set | None = None
    for m in matches or []:
        ps = [p for p in ((m.get("players") or {}).get("all_players") or [])
              if isinstance(p, dict) and p.get("puuid")] if isinstance(m, dict) else []
        for p in ps:
            if riot_key(p.get("name"), p.get("tag")) == key:
                return p["puuid"]
        if ps:
            ids = {p["puuid"] for p in ps}
            common = ids if common is None else common & ids
    if not common:
        return None
    for cand in (hint, _puuid_cache.get(key)):
        if cand and cand in common:
            return cand
    known = puuid_of_sync(name, tag)
    if known and known in common:
        return known
    if len(common) == 1 and len(matches) >= 2:
        return next(iter(common))
    return None


def _align_fetched_sync(matches: list, name: str, tag: str, hint: str | None) -> list:
    puuid = puuid_from_matches(matches, name, tag, hint)
    if puuid:
        remember_puuid_sync(name, tag, puuid)
    return align(matches, name, tag, puuid)


async def align_fetched(matches, name: str, tag: str, puuid: str | None = None) -> list:
    """HenrikDev에서 **이 계정 이름으로** 받아 온 경기 목록 → 이 계정 칸을 지금 이름으로 맞춘 목록.

    `puuid`를 알면(랭크 응답) 넘겨요. 실패하면 받은 목록 그대로예요(예전처럼 이름으로만 찾아요)."""
    matches = list(matches or [])
    if not matches:
        return matches
    try:
        return await asyncio.to_thread(_align_fetched_sync, matches, name, tag, puuid)
    except Exception:  # noqa: BLE001
        log.warning("🪪 경기 이름 맞추기 실패 (%s#%s)", name, tag, exc_info=True)
        return matches


def _safe_lookup(fn, default):
    """🚨 puuid 조회는 덤이에요 — 실패해도 예전처럼 이름으로만 찾게 하고, 본 기능(듀오·주간 기록…)은 그대로 가요."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        log.warning("🪪 puuid 조회 실패 — 이름으로만 찾아요", exc_info=True)
        return default


def owner_query_sync(name: str, tag: str) -> tuple[dict, str | None]:
    """`val_matches`에서 이 계정 경기를 찾는 조건과 puuid. 꺼낸 요약은 `align(…, puuid)`으로 맞춰요."""
    key = riot_key(name, tag)
    puuid = _safe_lookup(lambda: puuid_of_sync(name, tag), None)
    if puuid:
        return {"$or": [{"riots": key}, {"puuids": puuid}]}, puuid
    return {"riots": key}, None


def owners_query_sync(keys) -> tuple[dict, dict]:
    """여러 계정(`riot_key`들) 경기를 찾는 조건과 `rename_players`에 넘길 `{puuid: (이름, 태그)}`.

    이름은 `riot_key`에서 나눠서 소문자예요 — 받는 쪽(듀오·주간 기록·칭호)은 `riot_key`로만 비교해요."""
    keys = sorted({k for k in keys if k})
    found = _safe_lookup(lambda: puuids_for_keys_sync(keys), {})
    names = {p: split_key(k) for k, p in found.items()}
    if found:
        return {"$or": [{"riots": {"$in": keys}}, {"puuids": {"$in": sorted(set(found.values()))}}]}, names
    return {"riots": {"$in": keys}}, names


def _ensure_indexes():
    global _index_ready
    if _index_ready:
        return
    # `/전적`: 이 계정의 경쟁전(또는 일반전)을 최신순으로 N개
    _matches.create_index([("riots", 1), ("mode", 1), ("at", -1)])
    _matches.create_index("puuids")
    _matches.create_index("at")
    _detail.create_index("at", expireAfterSeconds=DETAIL_KEEP_DAYS * 86400)
    _rr.create_index([("riot", 1), ("at", -1)])
    _pos.create_index("at", expireAfterSeconds=POS_KEEP_DAYS * 86400)
    _index_ready = True


# ------------------------------------------------------------------
# 경기 하나 → 저장할 모양
# ------------------------------------------------------------------
def _match_id(match: dict) -> str | None:
    return (match.get("metadata") or {}).get("matchid")


def _mode_of(meta: dict) -> str:
    """'competitive' / 'unrated' / 'custom' / 'deathmatch' ... (HenrikDev `mode_id`, 없으면 `mode`)"""
    return str(meta.get("mode_id") or meta.get("mode") or "").lower()


def _started_at(meta: dict) -> datetime | None:
    raw = meta.get("game_start")
    try:
        return datetime.fromtimestamp(float(raw), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _without_assets(obj):
    """그림 주소(`assets`, `*_assets`)를 뺀 **새** 객체. 🚨 원본은 건드리지 않아요 —
    henrik_api 캐시가 같은 객체를 1분간 다른 호출에 다시 내줘요."""
    if isinstance(obj, dict):
        return {k: _without_assets(v) for k, v in obj.items()
                if k != "assets" and not k.endswith("_assets")}
    if isinstance(obj, list):
        return [_without_assets(v) for v in obj]
    return obj


def summary_of(match: dict) -> dict:
    """`/전적` 집계가 읽는 부분만. **v3 응답과 같은 모양**이에요(모듈 설명 참고)."""
    players = []
    for p in ((match.get("players") or {}).get("all_players") or []):
        if isinstance(p, dict):
            players.append({k: v for k, v in p.items() if k not in _DROP_PLAYER_KEYS})
    return {
        "metadata": match.get("metadata") or {},
        "players": {"all_players": players},
        "teams": match.get("teams") or {},
    }


def detail_blob(match: dict) -> bytes:
    """라운드·킬 기록을 줄여서 zlib로 압축해요. 무엇을 빼는지는 모듈 설명 참고."""
    rounds = []
    for r in match.get("rounds") or []:
        if not isinstance(r, dict):
            continue
        r = _without_assets(r)                       # 여기서부터는 새 객체라 마음대로 빼도 돼요
        for ps in r.get("player_stats") or []:
            if isinstance(ps, dict):
                ps.pop("kill_events", None)          # 최상위 `kills`와 같은 내용
        for key in ("plant_events", "defuse_events"):
            ev = r.get(key)
            if isinstance(ev, dict):
                ev.pop("player_locations_on_plant", None)
                ev.pop("player_locations_on_defuse", None)
        rounds.append(r)
    kills = []
    for kill in match.get("kills") or []:
        if not isinstance(kill, dict):
            continue
        slim = {k: v for k, v in kill.items()
                if k != "player_locations_on_kill" and k != "assets" and not k.endswith("_assets")}
        # 🗺️ 2026-12-14: 전원 위치(`player_locations_on_kill`)는 크니까 버리되 **킬러 자리 하나만** 남겨요 —
        #    경기 알림 '이 판 자세히 보기'가 "어디서 킬했는지"를 그려요(`utils/match_map.py`).
        for p in kill.get("player_locations_on_kill") or []:
            if isinstance(p, dict) and p.get("player_puuid") == kill.get("killer_puuid"):
                loc = p.get("location") or {}
                if isinstance(loc.get("x"), (int, float)) and isinstance(loc.get("y"), (int, float)):
                    slim["killer_location"] = {"x": loc["x"], "y": loc["y"]}
                break
        kills.append(slim)
    raw = json.dumps({"rounds": rounds, "kills": kills}, ensure_ascii=False, separators=(",", ":"))
    return zlib.compress(raw.encode("utf-8"), 6)


def _locs(entries, index: dict) -> list:
    """`player_locations_on_*` → `[[선수번호, x, y, 시선(라디안×100)], ...]`. 모르는 선수·좌표 없는 줄은 빼요."""
    out = []
    for p in entries or []:
        if not isinstance(p, dict):
            continue
        i = index.get(p.get("player_puuid"))
        loc = p.get("location") or {}
        if i is None or not isinstance(loc.get("x"), (int, float)) or not isinstance(loc.get("y"), (int, float)):
            continue
        vr = p.get("view_radians")
        out.append([i, int(loc["x"]), int(loc["y"]), int(round(vr * 100)) if isinstance(vr, (int, float)) else None])
    return out


def pos_blob(match: dict) -> bytes | None:
    """🎞️ 라운드 다시 보기용 — 킬·설치·해체 순간 10명 전원의 위치를 짧은 숫자 배열로 줄여 압축해요.

    `{"p": [puuid, ...], "k": [[라운드, 라운드 안 ms, 킬러번호, 희생자번호, 무기, 죽은x, 죽은y, 위치들], ...],
      "e": [[라운드, "plant"|"defuse", ms, 한 사람번호, x, y, 사이트, 위치들], ...]}`
    선수 번호는 `p`의 자리예요(puuid를 줄마다 쓰면 세 배로 커져요). 위치가 하나도 없으면 None."""
    players = [p.get("puuid") for p in (match.get("players") or {}).get("all_players") or []
               if isinstance(p, dict) and p.get("puuid")]
    index = {pu: i for i, pu in enumerate(players)}
    kills = []
    for k in match.get("kills") or []:
        if not isinstance(k, dict) or not isinstance(k.get("round"), int):
            continue
        locs = _locs(k.get("player_locations_on_kill"), index)
        if not locs:
            continue
        d = k.get("victim_death_location") or {}
        kills.append([k["round"], int(k.get("kill_time_in_round") or 0), index.get(k.get("killer_puuid")),
                      index.get(k.get("victim_puuid")), k.get("damage_weapon_name") or "",
                      d.get("x"), d.get("y"), locs])
    events = []
    for r_idx, r in enumerate(match.get("rounds") or []):
        if not isinstance(r, dict):
            continue
        for kind, ev_key, t_key, who_key, loc_key in (
                ("plant", "plant_events", "plant_time_in_round", "planted_by", "plant_location"),
                ("defuse", "defuse_events", "defuse_time_in_round", "defused_by", "defuse_location")):
            ev = r.get(ev_key)
            if not isinstance(ev, dict) or not ev.get(who_key):
                continue
            locs = _locs(ev.get(f"player_locations_on_{kind}"), index)
            loc = ev.get(loc_key) or {}
            events.append([r_idx, kind, int(ev.get(t_key) or 0), index.get((ev.get(who_key) or {}).get("puuid")),
                           loc.get("x"), loc.get("y"), ev.get("plant_site") or "", locs])
    if not kills:
        return None
    raw = json.dumps({"p": players, "k": kills, "e": events}, ensure_ascii=False, separators=(",", ":"))
    return zlib.compress(raw.encode("utf-8"), 6)


def _save_pos_sync(mid: str, at, match: dict) -> bool:
    blob = pos_blob(match)
    if blob is None:
        return False
    _pos.update_one({"_id": mid}, {"$setOnInsert": {"at": at, "v": POS_FORMAT, "z": Binary(blob)}}, upsert=True)
    return True


def load_pos_sync(match_id: str) -> dict | None:
    """🎞️ 저장해 둔 전원 위치(`pos_blob` 모양). 없으면(30일 지남·저장 전 경기) None."""
    doc = _pos.find_one({"_id": match_id})
    if not doc or doc.get("v") != POS_FORMAT:
        return None
    return json.loads(zlib.decompress(bytes(doc["z"])).decode("utf-8"))


def has_pos_sync(match_id: str) -> bool:
    return _pos.count_documents({"_id": match_id}, limit=1) > 0


def _doc_of(match: dict, now: datetime) -> dict | None:
    """저장할 `val_matches` 문서. 저장할 수 없는 경기(시작 시각·선수 없음)는 None."""
    mid = _match_id(match)
    meta = match.get("metadata") or {}
    at = _started_at(meta)
    if not mid or at is None or match.get("is_available") is False:
        return None
    summary = summary_of(match)
    players = summary["players"]["all_players"]
    if not players:
        return None
    return {
        "_id": mid,
        "at": at,
        "mode": _mode_of(meta),
        "map": meta.get("map"),
        "region": meta.get("region"),
        "riots": sorted({riot_key(p.get("name"), p.get("tag")) for p in players if p.get("name")}),
        "puuids": sorted({p["puuid"] for p in players if p.get("puuid")}),
        "summary": summary,
        "stored_at": now,
    }


# ------------------------------------------------------------------
# 저장
# ------------------------------------------------------------------
def _ingest_sync(matches: list) -> int:
    """새 경기만 저장하고 **새로 넣은 수**를 돌려줘요.

    미션 자동확인이 30분마다 같은 10경기를 또 받아 와서, 대부분은 이미 있어요. 그래서 먼저
    있는지 한 번에 물어보고(`$in`), 없는 것만 압축·저장해요."""
    _ensure_indexes()
    by_id: dict[str, dict] = {}
    for m in matches or []:
        if isinstance(m, dict):
            mid = _match_id(m)
            if mid and mid not in by_id:
                by_id[mid] = m
    if not by_id:
        return 0
    have = {d["_id"]: d.get("at") for d in _matches.find({"_id": {"$in": list(by_id)}}, {"_id": 1, "at": 1})}
    now = datetime.now(timezone.utc)
    added = 0
    # 🎞️ 이미 있는 경기라도 위치 기록이 없으면 채워요(2026-12-15). 미션 자동확인이 30분마다 최근 10경기를
    #    다시 받아 와서, 위치 저장을 켜기 전 경기도 최근 것은 다시 보기가 돼요.
    if have:
        with_pos = {d["_id"] for d in _pos.find({"_id": {"$in": list(have)}}, {"_id": 1})}
        for mid in have:
            m = by_id[mid]
            if mid in with_pos or not m.get("kills") or have[mid] is None:
                continue
            if have[mid].replace(tzinfo=timezone.utc) < now - timedelta(days=POS_KEEP_DAYS):
                continue                # 넣어도 TTL이 바로 지워요
            try:
                _save_pos_sync(mid, have[mid], m)
            except Exception:  # noqa: BLE001
                log.warning("🎞️ 위치 기록 저장 실패 (%s)", mid, exc_info=True)
    for mid, m in by_id.items():
        if mid in have:
            continue
        doc = _doc_of(m, now)
        if doc is None:
            continue
        try:
            _matches.insert_one(doc)
        except DuplicateKeyError:
            continue                    # 다른 호출이 방금 넣었어요
        added += 1
        if m.get("rounds") or m.get("kills"):
            try:
                blob = detail_blob(m)
                _detail.update_one(
                    {"_id": mid},
                    {"$setOnInsert": {"at": doc["at"], "v": DETAIL_FORMAT, "z": Binary(blob)}},
                    upsert=True,
                )
            except Exception:  # noqa: BLE001 — 상세는 덤이에요. 요약은 이미 들어갔어요.
                log.warning("📦 경기 상세 저장 실패 (%s)", mid, exc_info=True)
            try:
                _save_pos_sync(mid, doc["at"], m)
            except Exception:  # noqa: BLE001
                log.warning("🎞️ 위치 기록 저장 실패 (%s)", mid, exc_info=True)
    return added


def _save_mmr_sync(data: dict) -> bool:
    """v3 mmr 응답의 `data`에서 티어·RR·최고 티어만 덮어써요."""
    acc = data.get("account") or {}
    if not acc.get("name") or not acc.get("tag") or not isinstance(data.get("current"), dict):
        return False
    _mmr.update_one(
        {"_id": riot_key(acc["name"], acc["tag"])},
        {"$set": {
            "current": data.get("current"),
            "peak": data.get("peak"),
            "puuid": acc.get("puuid"),
            "at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    # 🪪 랭크 응답엔 지금 이름과 puuid가 같이 와요 — 아이디를 바꿔도 여기서 바로 배워요.
    remember_puuid_sync(acc["name"], acc["tag"], acc.get("puuid"))
    return True


async def ingest(matches: list) -> int:
    try:
        added = await asyncio.to_thread(_ingest_sync, matches)
    except Exception:  # noqa: BLE001
        log.warning("📦 경기 저장 실패", exc_info=True)
        return 0
    if added:
        log.info("📦 경기 %d개를 저장했어요", added)
    return added


def _save_rr_sync(name: str, tag: str, entries: list) -> int:
    """v1 mmr-history의 `data`(경쟁전 최근 20판, 판마다 RR 변화)를 `val_rr`에 덮어써요.

    `_id` = `경기ID|이름#태그` — 같은 판을 또 받아도 한 줄이에요. 돌려주는 건 처음 본 판 수."""
    from pymongo import UpdateOne
    _ensure_indexes()
    key = riot_key(name, tag)
    ops = []
    for e in entries or []:
        if not isinstance(e, dict) or not e.get("match_id") or e.get("mmr_change_to_last_game") is None:
            continue
        raw = e.get("date_raw")
        at = datetime.fromtimestamp(float(raw), tz=timezone.utc) if raw else datetime.now(timezone.utc)
        ops.append(UpdateOne({"_id": f"{e['match_id']}|{key}"}, {"$set": {
            "riot": key, "match_id": e["match_id"], "change": int(e["mmr_change_to_last_game"]),
            "tier": e.get("currenttier"), "tier_name": e.get("currenttierpatched"),
            "rr": e.get("ranking_in_tier"), "map": (e.get("map") or {}).get("name"), "at": at,
        }}, upsert=True))
    if not ops:
        return 0
    return _rr.bulk_write(ops, ordered=False).upserted_count


async def save_rr(name: str, tag: str, entries: list) -> None:
    try:
        added = await asyncio.to_thread(_save_rr_sync, name, tag, entries)
    except Exception:  # noqa: BLE001
        log.warning("📦 RR 기록 저장 실패", exc_info=True)
        return
    if added:
        log.info("📦 RR 기록 %d판을 저장했어요 (%s#%s)", added, name, tag)


async def save_mmr(data: dict) -> None:
    try:
        await asyncio.to_thread(_save_mmr_sync, data)
    except Exception:  # noqa: BLE001
        log.warning("📦 랭크 정보 저장 실패", exc_info=True)


def on_response(path: str, payload) -> None:
    """`henrik_api`가 200 응답을 받을 때마다 불러요(`henrik_api.add_response_sink`).

    🚨 **여기서 기다리지 않아요.** 저장을 태스크로 띄우고 바로 돌아가요 — 응답을 기다리는
    `/전적`이 DB 때문에 늦어지면 안 되니까요."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not data:
        return
    if path.startswith(MATCHES_PREFIX) and isinstance(data, list):
        coro = ingest(data)
    elif path.startswith(MMR_PREFIX) and isinstance(data, dict):
        coro = save_mmr(data)
    elif path.startswith(RR_PREFIX) and isinstance(data, list) and payload.get("name") and payload.get("tag"):
        coro = save_rr(payload["name"], payload["tag"], data)
    else:
        return
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:                 # 이벤트 루프 밖(스크립트 등)이면 그냥 버려요
        coro.close()
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ------------------------------------------------------------------
# 읽기
# ------------------------------------------------------------------
def _load_sync(name: str, tag: str, limit: int) -> dict:
    _ensure_indexes()
    key = riot_key(name, tag)
    owner, puuid = owner_query_sync(name, tag)      # 🪪 옛 이름으로 한 판도
    out: dict = {"last_at": None}
    for mode in ("competitive", "unrated"):
        docs = list(
            _matches.find({**owner, "mode": mode}, {"summary": 1, "at": 1})
            .sort("at", -1).limit(limit)
        )
        out[mode] = align([d["summary"] for d in docs], name, tag, puuid)
        if docs:
            at = docs[0]["at"]
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if out["last_at"] is None or at > out["last_at"]:
                out["last_at"] = at
    out["mmr"] = _mmr.find_one({"_id": key})
    return out


async def load_for_report(name: str, tag: str, limit: int) -> dict | None:
    """`/전적`용으로 이 계정의 저장된 경쟁전·일반전(최신순 `limit`개씩)과 마지막 랭크 정보.

    돌려주는 것: `{"competitive": [...], "unrated": [...], "mmr": 문서|None, "last_at": datetime|None}`
    경기 하나는 v3 모양 그대로예요. **실패하면 None** — 부르는 쪽은 저장된 게 없는 것처럼 하면 돼요."""
    try:
        return await asyncio.to_thread(_load_sync, name, tag, limit)
    except Exception:  # noqa: BLE001
        log.warning("📦 저장된 전적 읽기 실패 (%s#%s)", name, tag, exc_info=True)
        return None


def load_detail_sync(match_id: str) -> dict | None:
    """압축해 둔 라운드·킬 기록 `{"rounds": [...], "kills": [...]}`. 없으면(기간 지남) None."""
    doc = _detail.find_one({"_id": match_id})
    if not doc:
        return None
    return json.loads(zlib.decompress(bytes(doc["z"])).decode("utf-8"))


def _with_details_sync(matches: list) -> list:
    need = [mid for m in matches if isinstance(m, dict) and not m.get("kills")
            for mid in [_match_id(m)] if mid]
    found: dict = {}
    if need:
        for doc in _detail.find({"_id": {"$in": need}}):
            try:
                found[doc["_id"]] = json.loads(zlib.decompress(bytes(doc["z"])).decode("utf-8"))
            except Exception:  # noqa: BLE001 — 하나 깨져도 나머지는 써요
                log.warning("📦 경기 상세 풀기 실패 (%s)", doc.get("_id"))
    out = []
    for m in matches:
        d = found.get(_match_id(m)) if isinstance(m, dict) and not m.get("kills") else None
        out.append({**m, "rounds": d.get("rounds") or [], "kills": d.get("kills") or []} if d else m)
    return out


async def with_details(matches: list) -> list:
    """요약만 있는 경기(저장된 기록)에 라운드·킬 기록을 붙여 돌려줘요. 원본은 안 바꿔요.

    이미 `kills`가 있는 경기(HenrikDev에서 방금 받은 것)는 그대로 둬요. 상세가 없거나(120일 지남)
    읽기에 실패하면 그 경기는 요약만 남아요 — 부르는 쪽(🎬 플레이 스타일)은 그런 경기를 건너뛰어요.
    여러 경기를 `$in` 한 번으로 읽어요."""
    try:
        return await asyncio.to_thread(_with_details_sync, list(matches))
    except Exception:  # noqa: BLE001
        log.warning("📦 경기 상세 읽기 실패", exc_info=True)
        return list(matches)


def _recent_rr_sync(name: str, tag: str, limit: int) -> list:
    _ensure_indexes()
    return list(_rr.find({"riot": riot_key(name, tag)}, {"_id": 0}).sort("at", -1).limit(limit))


async def recent_rr(name: str, tag: str, limit: int = 10) -> list:
    """저장해 둔 경쟁전 RR 변화, 최신순. 실패하면 빈 목록(`/전적`은 그 칸만 빼요)."""
    try:
        return await asyncio.to_thread(_recent_rr_sync, name, tag, limit)
    except Exception:  # noqa: BLE001
        log.warning("📦 RR 기록 읽기 실패 (%s#%s)", name, tag, exc_info=True)
        return []


def stats_sync() -> dict:
    """점검용 숫자(`scripts/report_match_store.py`)."""
    out = {}
    for name, col in (("matches", _matches), ("detail", _detail), ("mmr", _mmr), ("rr", _rr)):
        try:
            s = _db.command("collStats", col.name)
            out[name] = {"count": s.get("count", 0), "size": s.get("size", 0),
                         "storage": s.get("storageSize", 0)}
        except Exception:  # noqa: BLE001 — 아직 컬렉션이 없으면 에러가 나요
            out[name] = {"count": 0, "size": 0, "storage": 0}
    return out
