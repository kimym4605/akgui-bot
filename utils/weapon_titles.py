"""🔫 무기 칭호 — 최근 30일 동안 **서버 평균보다 유난히 많이 쓴 무기**로 칭호를 줘요 (2026-12-14).

## 어디서 오나

전적 저장소(`utils/match_store.py`)의 경기 요약 + 압축 상세(킬 기록)를 읽어요. **HenrikDev 호출 0회.**
킬마다 `damage_weapon_name`이 있어서 무기별 킬을 셀 수 있어요(`match_highlights._weapon_kills`, 팀킬 제외).

## 기준 (2026-12-14, 저장소 첫날 203판·킬 27,901개로 잡음)

- 최근 `WINDOW_DAYS`일 · 라운드제 모드(`match_highlights.ROUND_MODES`)만. 데스매치는 킬이 부풀어서 빼요.
- 대상: 그 기간 킬이 `MIN_TOTAL_KILLS` 이상인 **서버 등록자**.
- 무기 묶음(`GROUPS`)마다 `내 비중 ÷ 서버 비중`(배수)을 재요. 배수가 `MIN_RATIO` 이상이고 그 묶음 킬이
  `MIN_GROUP_KILLS` 이상이면 후보. 후보 중 **배수가 가장 큰 하나**가 칭호예요. 없으면 칭호 없음.
- 서버 비중은 같은 기간 저장된 **모든 선수**(상대 팀 포함)의 킬로 매일 다시 재요 → 메타가 바뀌어도 따라가요.
- 칼 킬은 HenrikDev 기록에서 따로 구분되지 않아(무기 이름이 빈 킬 = 스킬로 잡힘) 칼 칭호는 없어요.

첫날 데이터로 보면 30킬 이상 94명 중 오퍼 2배↑ 19명 · 팬텀 13명 · 밴달 6명쯤이에요.
🔧 1~2주 쌓인 뒤 `python scripts/report_weapon_titles.py`로 분포를 보고 숫자를 다시 맞춰요.

## 보여주는 곳

- `/전적` 🎬 플레이 스타일 칸 맨 위 한 줄 (`title_line`)
- `/프로필` 카드 발로란트 전적 칸 제목 옆 배지 (`profile_service` → `profile_card`)
- 디스코드 역할 `🎯 오퍼 장인` 등 — 색·띄우기 없이, 만들 때 위치 그대로(맨 아래). 🚨 위치는 건드리지 않아요
  (`role.edit(position=)` 사고, CLAUDE.md). 운영진이 손으로 옮겨도 코드가 되돌리지 않아요.
- 월요일 주간 기록 '🔫 무기왕'은 `utils/week_records.py`가 따로 세요(그 주 킬 수 1등).

## 저장

`weapon_titles` 컬렉션: 등록 계정마다 `{_id: riot_key, uid, key, kills, share, ratio, total, at}`.
칭호가 없어진 사람은 문서를 지워요. `_id: "__meta__"`에 마지막 계산 시각.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from utils import match_highlights, match_store

log = logging.getLogger(__name__)

WINDOW_DAYS = 30
MIN_TOTAL_KILLS = 30
MIN_GROUP_KILLS = 10
MIN_RATIO = 2.0
BATCH = 20                     # 🚨 상세는 20판씩 풀고 버려요(봇 RAM 512MB)
META_ID = "__meta__"

# (키, 칭호, 이모지, 무기들) — 무기 이름은 `match_highlights.WEAPON_KO`의 한국어 이름이에요.
GROUPS = [
    ("operator", "오퍼 장인", "🎯", {"오퍼레이터"}),
    ("sniper", "저격수", "🔭", {"마샬", "아웃로"}),
    ("sheriff", "셰리프 장인", "🤠", {"셰리프"}),
    ("pistol", "권총 명사수", "🔫", {"고스트", "클래식", "프렌지", "밴딧"}),
    ("shotgun", "샷건 문지기", "🚪", {"저지", "버키", "쇼티"}),
    ("smg", "SMG 러셔", "💨", {"스펙터", "스팅어"}),
    ("heavy", "기관총 난사", "🌀", {"오딘", "아레스"}),
    ("ability", "스킬 킬러", "✨", {match_highlights.ABILITY}),
    ("vandal", "밴달 장인", "🔥", {"밴달"}),
    ("phantom", "팬텀 장인", "👻", {"팬텀"}),
]
GROUP_BY_KEY = {g[0]: g for g in GROUPS}
_GROUP_OF_WEAPON = {w: g[0] for g in GROUPS for w in g[3]}

_col = match_store._db["weapon_titles"]
_index_ready = False


def _ensure_index():
    global _index_ready
    if not _index_ready:
        _col.create_index("uid")
        _index_ready = True


def group_of(weapon: str) -> str | None:
    return _GROUP_OF_WEAPON.get(weapon)


def role_name(key: str) -> str:
    _, label, emoji, _ = GROUP_BY_KEY[key]
    return f"{emoji} {label}"


def display(key: str) -> str:
    return role_name(key)


# ---------------------------------------------------------------------------
# 계산 (순수 함수 — 테스트는 여기를 봐요)
# ---------------------------------------------------------------------------
def group_counts(weapons: Counter | dict) -> Counter:
    out: Counter = Counter()
    for w, n in weapons.items():
        g = group_of(w)
        if g:
            out[g] += n
    return out


def pick_title(weapons: Counter | dict, server: Counter | dict) -> dict | None:
    """한 사람의 무기별 킬 + 서버 전체 무기별 킬 → 칭호 하나(또는 None).

    `{"key", "kills", "share", "ratio", "total"}` — share는 내 비중(0~1), ratio는 서버 대비 배수."""
    total = sum(weapons.values())
    server_total = sum(server.values())
    if total < MIN_TOTAL_KILLS or server_total <= 0:
        return None
    mine, base = group_counts(weapons), group_counts(server)
    best = None
    for key, kills in mine.items():
        if kills < MIN_GROUP_KILLS or base.get(key, 0) <= 0:
            continue
        share = kills / total
        ratio = share / (base[key] / server_total)
        if ratio >= MIN_RATIO and (best is None or ratio > best["ratio"]):
            best = {"key": key, "kills": kills, "share": share, "ratio": ratio, "total": total}
    return best


def collect_sync(keys: set[str] | None, start: datetime, end: datetime | None = None,
                 per_group: bool = False) -> tuple[Counter, dict]:
    """기간 안 저장된 경기를 BATCH개씩 풀어 `(서버 전체 무기별 킬, {riot_key: 무기별 킬})`.

    `keys`가 None이면 사람별은 안 모아요. `per_group`이면 사람별을 무기 대신 묶음으로 세요."""
    q: dict = {"at": {"$gte": start}, "mode": {"$in": sorted(match_highlights.ROUND_MODES)}}
    if end is not None:
        q["at"]["$lt"] = end
    server: Counter = Counter()
    people: dict = defaultdict(Counter)

    def tally(batch):
        for m in match_store._with_details_sync(batch):
            for p in (m.get("players") or {}).get("all_players") or []:
                if not isinstance(p, dict):
                    continue
                try:
                    wk = match_highlights._weapon_kills(m, p.get("name") or "", p.get("tag") or "")
                except Exception:  # noqa: BLE001 — 이상한 판 하나로 전체를 버리진 않아요
                    continue
                server.update(wk)
                if keys is not None:
                    key = match_store.riot_key(p.get("name") or "", p.get("tag") or "")
                    if key in keys:
                        people[key].update(group_counts(wk) if per_group else wk)

    # 🪪 아이디를 바꾼 사람은 옛 이름 경기도 지금 이름으로 세요(2026-12-17).
    names = match_store.owners_query_sync(keys)[1] if keys else {}
    batch: list = []
    for doc in match_store._matches.find(q, {"summary": 1}):
        batch.append(match_store.rename_players(doc["summary"], names))
        if len(batch) >= BATCH:
            tally(batch)
            batch = []
    if batch:
        tally(batch)
    return server, dict(people)


# ---------------------------------------------------------------------------
# 저장·읽기
# ---------------------------------------------------------------------------
def _refresh_sync(accounts: dict[str, int], now: datetime) -> dict[str, dict]:
    """계산해서 저장까지. `{riot_key: 칭호}` (칭호 있는 사람만)."""
    _ensure_index()
    server, people = collect_sync(set(accounts), now - timedelta(days=WINDOW_DAYS))
    titles = {}
    for key, uid in accounts.items():
        t = pick_title(people.get(key) or {}, server)
        if t:
            titles[key] = t
            _col.replace_one({"_id": key}, {"_id": key, "uid": uid, **t, "at": now}, upsert=True)
    # 칭호가 없어진 사람(또는 등록을 푼 사람)은 지워요.
    _col.delete_many({"_id": {"$nin": list(titles) + [META_ID]}})
    _col.replace_one({"_id": META_ID}, {"_id": META_ID, "at": now, "server_kills": sum(server.values()),
                                        "titled": len(titles)}, upsert=True)
    return titles


async def refresh(accounts: dict[str, int]) -> dict[str, dict]:
    return await asyncio.to_thread(_refresh_sync, accounts, datetime.now(timezone.utc))


async def last_refresh() -> datetime | None:
    doc = await asyncio.to_thread(_col.find_one, {"_id": META_ID})
    at = (doc or {}).get("at")
    if at is not None and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at


async def title_for_riot(name: str, tag: str) -> dict | None:
    return await asyncio.to_thread(_col.find_one, {"_id": match_store.riot_key(name, tag)})


async def title_for_user(uid: int) -> dict | None:
    return await asyncio.to_thread(_col.find_one, {"uid": uid})


def title_line(t: dict | None) -> str | None:
    """`/전적` 플레이 스타일 칸 맨 위 한 줄."""
    if not t or t.get("key") not in GROUP_BY_KEY:
        return None
    return (f"🏷️ 무기 칭호 **{display(t['key'])}** · {t['kills']}킬 "
            f"({round(t['share'] * 100)}%, 서버 평균의 {t['ratio']:.1f}배)")


# ---------------------------------------------------------------------------
# 디스코드 역할
# ---------------------------------------------------------------------------
async def sync_roles(guild, titles_by_uid: dict[int, str]) -> dict:
    """`{디스코드 ID: 묶음 키}` 대로 역할을 맞춰요. 칭호 역할은 한 사람에 하나만.

    🚨 역할은 **이름으로 정확히 일치** 비교해요. 없으면 만들되(색·띄우기 없음) **위치는 건드리지 않아요.**
    아무도 안 가진 칭호 역할은 만들지 않아요(이미 있으면 그대로 둬요 — 지우면 운영진이 옮겨 둔 위치가 날아가요)."""
    import discord  # 지연 import — 계산·테스트는 디스코드 없이 돌아요

    names = {key: role_name(key) for key in GROUP_BY_KEY}
    roles = {key: discord.utils.find(lambda r, n=n: r.name == n, guild.roles) for key, n in names.items()}
    added = removed = created = 0
    for key in set(titles_by_uid.values()):
        if roles.get(key) is None:
            try:
                roles[key] = await guild.create_role(name=names[key], hoist=False, mentionable=False,
                                                     reason="🔫 무기 칭호 역할 자동 생성")
                created += 1
            except discord.Forbidden:
                log.info("🔫 무기 칭호 역할을 만들 권한이 없어요 (guild=%s)", guild.id)
                return {"added": 0, "removed": 0, "created": 0}
    for key, role in roles.items():
        if role is None:
            continue
        should = {uid for uid, k in titles_by_uid.items() if k == key}
        try:
            for member in list(role.members):
                if member.id not in should:
                    await member.remove_roles(role, reason="🔫 무기 칭호 바뀜")
                    removed += 1
            for uid in should:
                member = guild.get_member(uid)
                if member is not None and role not in member.roles:
                    await member.add_roles(role, reason="🔫 무기 칭호")
                    added += 1
        except discord.Forbidden:
            log.info("🔫 무기 칭호 역할을 주거나 뺄 권한이 없어요 (%s)", role.name)
    return {"added": added, "removed": removed, "created": created}
