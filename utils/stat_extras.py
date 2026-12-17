"""📊 `/전적` 더 보기 — 저장된 경기로 만드는 추가 통계 (2026-12-14, 전적 저장소 활용).

| 이름 | 어디에 | 무엇 |
|---|---|---|
| 🎭 요원별 성적 | `/전적` 본문 칸 | 요원마다 판·승률·K/D (2판↑, 많이 한 순 3개) |
| ⏰ 시간대별 승률 | 📊 더 보기 메뉴 | 새벽·오전·오후·저녁 승률 (KST, 3판↑) |
| ⚔️ 천적·먹잇감 | 📊 더 보기 메뉴 | 여러 판에서 만난 상대 중 나를 가장 많이 잡은 / 내가 가장 많이 잡은 사람 |
| ✨ 스킬 사용 | 📊 더 보기 메뉴 | 라운드당 C·Q·E·궁 사용을 **같은 요원 서버 평균**과 비교 |
| 🙊 매너 기록 | 📊 더 보기 메뉴 (**계정 주인만**) | 팀킬·아군 피해·AFK·스폰 대기 라운드 |

전부 **HenrikDev 호출 0회** — `utils/match_store.py`에 쌓인 최근 `WINDOW_DAYS`일 같은 모드 경기만 읽어요.
계산은 순수 함수(테스트는 여기를 봐요), DB 읽기는 `load`/`agent_baseline`만.
"""
from __future__ import annotations

import asyncio
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from utils import match_store

WINDOW_DAYS = 30
LIMIT = 60
KST = timezone(timedelta(hours=9))

MIN_AGENT_GAMES = 2
TOP_AGENTS = 3
MIN_HOUR_GAMES = 3
HOUR_BUCKETS = [("🌙 새벽", 0, 6), ("🌅 오전", 6, 12), ("☀️ 오후", 12, 18), ("🌆 저녁", 18, 24)]
MIN_RIVAL_MATCHES = 2          # 천적·먹잇감은 최소 두 판에서 만난 상대만
MIN_RIVAL_KILLS = 4
MIN_SKILL_GAMES = 3            # 요원별 스킬 비교는 그 요원으로 3판↑
MIN_BASELINE_GAMES = 10        # 서버 평균은 그 요원 10판↑일 때만 믿어요
SLOTS = [("c_cast", "C"), ("q_cast", "Q"), ("e_cast", "E"), ("x_cast", "궁")]


def _lower(s) -> str:
    return str(s or "").lower()


def _me(match: dict, name: str, tag: str) -> dict | None:
    for p in (match.get("players") or {}).get("all_players") or []:
        if isinstance(p, dict) and _lower(p.get("name")) == _lower(name) and _lower(p.get("tag")) == _lower(tag):
            return p
    return None


def _result(match: dict, team: str) -> bool | None:
    """이겼으면 True, 졌으면 False, 무승부·모름은 None."""
    teams = match.get("teams") or {}
    mine = teams.get(team) or {}
    other = teams.get("blue" if team == "red" else "red") or {}
    if mine.get("has_won"):
        return True
    if other.get("has_won"):
        return False
    return None


def _agent_ko(agent: str) -> str:
    try:
        from cogs.rank import AGENT_KOREAN_NAMES      # cogs.rank가 이 모듈을 부르므로 함수 안에서
        return AGENT_KOREAN_NAMES.get(agent, agent)
    except Exception:  # noqa: BLE001
        return agent


# ---------------------------------------------------------------------------
# 🎭 요원별
# ---------------------------------------------------------------------------
def agent_rows(matches: list, name: str, tag: str) -> list[dict]:
    rows: dict = defaultdict(lambda: {"games": 0, "wins": 0, "losses": 0, "kills": 0, "deaths": 0})
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = _me(m, name, tag)
        if not me or not me.get("character"):
            continue
        r = rows[me["character"]]
        r["games"] += 1
        res = _result(m, _lower(me.get("team")))
        r["wins"] += res is True
        r["losses"] += res is False
        st = me.get("stats") or {}
        r["kills"] += int(st.get("kills") or 0)
        r["deaths"] += int(st.get("deaths") or 0)
    out = [{"agent": a, **r} for a, r in rows.items()]
    out.sort(key=lambda r: (r["games"], r["wins"]), reverse=True)
    return out


def agent_text(rows: list[dict]) -> str | None:
    shown = [r for r in rows if r["games"] >= MIN_AGENT_GAMES][:TOP_AGENTS]
    if not shown:
        return None
    lines = []
    for r in shown:
        decided = r["wins"] + r["losses"]
        rate = f"{round(r['wins'] / decided * 100)}%" if decided else "-"
        kd = r["kills"] / r["deaths"] if r["deaths"] else float(r["kills"])
        lines.append(f"**{_agent_ko(r['agent'])}** {r['games']}판 · 승률 {rate} · K/D {kd:.2f}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# ⏰ 시간대
# ---------------------------------------------------------------------------
def hour_rows(matches: list, name: str, tag: str) -> list[dict]:
    rows = {label: {"label": label, "wins": 0, "losses": 0} for label, _, _ in HOUR_BUCKETS}
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = _me(m, name, tag)
        try:
            start = datetime.fromtimestamp(float((m.get("metadata") or {}).get("game_start")), tz=KST)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        res = _result(m, _lower((me or {}).get("team"))) if me else None
        if res is None:
            continue
        label = next(lb for lb, a, b in HOUR_BUCKETS if a <= start.hour < b)
        rows[label]["wins" if res else "losses"] += 1
    return list(rows.values())


def hour_text(rows: list[dict]) -> str | None:
    ok = [r for r in rows if r["wins"] + r["losses"] >= MIN_HOUR_GAMES]
    if not ok:
        return None
    lines = []
    for r in rows:
        n = r["wins"] + r["losses"]
        if n >= MIN_HOUR_GAMES:
            lines.append(f"{r['label']} **{round(r['wins'] / n * 100)}%** ({r['wins']}승 {r['losses']}패)")
        elif n:
            lines.append(f"-# {r['label']} {r['wins']}승 {r['losses']}패 (판이 적어요)")
    if len(ok) >= 2:
        best = max(ok, key=lambda r: r["wins"] / (r["wins"] + r["losses"]))
        worst = min(ok, key=lambda r: r["wins"] / (r["wins"] + r["losses"]))
        if best is not worst:
            lines.append(f"\n👉 **{best['label'].split(' ')[1]}**에 가장 잘하고 **{worst['label'].split(' ')[1]}**에 가장 약해요")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# ⚔️ 천적·먹잇감
# ---------------------------------------------------------------------------
def rivals(matches: list, name: str, tag: str) -> dict:
    """`{"nemesis": {...}|None, "prey": {...}|None}` — 각 `{"name", "kills", "deaths", "matches"}`.

    상대 팀일 때만 세요(같은 팀이던 판의 팀킬은 안 셈)."""
    seen: dict = defaultdict(lambda: {"name": "", "kills": 0, "deaths": 0, "matches": set()})
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = _me(m, name, tag)
        if not me or not me.get("puuid"):
            continue
        my_id, my_team = me["puuid"], _lower(me.get("team"))
        mid = (m.get("metadata") or {}).get("matchid")
        team_of = {}
        for p in (m.get("players") or {}).get("all_players") or []:
            if isinstance(p, dict) and p.get("puuid"):
                team_of[p["puuid"]] = _lower(p.get("team"))
                if _lower(p.get("team")) != my_team:
                    seen[p["puuid"]]["name"] = f"{p.get('name')}#{p.get('tag')}"
                    seen[p["puuid"]]["matches"].add(mid)
        for k in m.get("kills") or []:
            if not isinstance(k, dict):
                continue
            killer, victim = k.get("killer_puuid"), k.get("victim_puuid")
            if killer == my_id and victim in team_of and team_of[victim] != my_team:
                seen[victim]["kills"] += 1
            elif victim == my_id and killer in team_of and team_of[killer] != my_team:
                seen[killer]["deaths"] += 1
    met = [dict(v, matches=len(v["matches"])) for v in seen.values() if len(v["matches"]) >= MIN_RIVAL_MATCHES]
    nem = max((v for v in met if v["deaths"] >= MIN_RIVAL_KILLS), key=lambda v: (v["deaths"], -v["kills"]), default=None)
    prey = max((v for v in met if v["kills"] >= MIN_RIVAL_KILLS), key=lambda v: (v["kills"], -v["deaths"]), default=None)
    return {"nemesis": nem, "prey": prey, "met": len(met)}


def rivals_text(r: dict) -> str | None:
    lines = []
    nem, prey = r.get("nemesis"), r.get("prey")
    if nem and prey and nem["name"] == prey["name"]:
        # 같은 사람이 천적이자 먹잇감이면 한 줄로 (2026-12-14 실데이터에서 나옴)
        return (f"🤜🤛 라이벌 **{nem['name']}** · {nem['matches']}판 만나서 "
                f"내가 **{nem['kills']}번** 잡고 **{nem['deaths']}번** 잡힘")
    if r.get("nemesis"):
        n = r["nemesis"]
        lines.append(f"😈 천적 **{n['name']}** · {n['matches']}판 만나서 나를 **{n['deaths']}번** 잡음 (나는 {n['kills']}번)")
    if r.get("prey"):
        p = r["prey"]
        lines.append(f"🍖 먹잇감 **{p['name']}** · {p['matches']}판 만나서 내가 **{p['kills']}번** 잡음 (나는 {p['deaths']}번 죽음)")
    if not lines:
        if r.get("met"):
            return f"-# 두 판 이상 만난 상대가 {r['met']}명 있지만, 아직 {MIN_RIVAL_KILLS}번 넘게 주고받은 사람은 없어요"
        return None
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# ✨ 스킬 사용
# ---------------------------------------------------------------------------
def _casts_per_round(p: dict, rounds: int) -> dict | None:
    casts = p.get("ability_casts") or {}
    if rounds <= 0 or not isinstance(casts, dict):
        return None
    return {slot: float(casts.get(slot) or 0) / rounds for slot, _ in SLOTS}


def skill_rows(matches: list, name: str, tag: str) -> dict[str, dict]:
    """`{요원: {"games", "rounds", "c_cast": 합, ...}}`"""
    out: dict = defaultdict(lambda: {"games": 0, "rounds": 0, **{s: 0.0 for s, _ in SLOTS}})
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = _me(m, name, tag)
        rounds = int((m.get("metadata") or {}).get("rounds_played") or 0)
        if not me or not me.get("character") or rounds <= 0 or not isinstance(me.get("ability_casts"), dict):
            continue
        r = out[me["character"]]
        r["games"] += 1
        r["rounds"] += rounds
        for s, _ in SLOTS:
            r[s] += float(me["ability_casts"].get(s) or 0)
    return dict(out)


def baseline_from(summaries: list) -> dict[str, dict]:
    """서버 전원(상대 포함) 요원별 라운드당 평균. `{요원: {"games", "c_cast": 라운드당, ...}}`"""
    acc: dict = defaultdict(lambda: {"games": 0, "rounds": 0, **{s: 0.0 for s, _ in SLOTS}})
    for m in summaries or []:
        rounds = int(((m or {}).get("metadata") or {}).get("rounds_played") or 0)
        if rounds <= 0:
            continue
        for p in ((m.get("players") or {}).get("all_players") or []):
            if not isinstance(p, dict) or not p.get("character") or not isinstance(p.get("ability_casts"), dict):
                continue
            a = acc[p["character"]]
            a["games"] += 1
            a["rounds"] += rounds
            for s, _ in SLOTS:
                a[s] += float(p["ability_casts"].get(s) or 0)
    return {agent: {"games": a["games"], **{s: a[s] / a["rounds"] for s, _ in SLOTS}}
            for agent, a in acc.items() if a["rounds"]}


def skill_text(rows: dict[str, dict], base: dict[str, dict]) -> str | None:
    picks = sorted((r for r in rows.items() if r[1]["games"] >= MIN_SKILL_GAMES),
                   key=lambda r: r[1]["games"], reverse=True)[:2]
    if not picks:
        return None
    lines = []
    for agent, r in picks:
        b = base.get(agent)
        trusted = b and b["games"] >= MIN_BASELINE_GAMES
        parts = []
        for s, label in SLOTS:
            mine = r[s] / r["rounds"]
            parts.append(f"{label} {mine:.2f}" + (f" ({b[s]:.2f})" if trusted else ""))
        line = f"**{_agent_ko(agent)}** {r['games']}판 · " + " · ".join(parts)
        if trusted:
            notes = []
            ult_ratio = (r["x_cast"] / r["rounds"]) / b["x_cast"] if b["x_cast"] else None
            if ult_ratio is not None and ult_ratio < 0.8:
                notes.append("궁을 아끼는 편")
            elif ult_ratio is not None and ult_ratio > 1.2:
                notes.append("궁을 자주 쓰는 편")
            total_mine = sum(r[s] for s, _ in SLOTS[:3]) / r["rounds"]
            total_base = sum(b[s] for s, _ in SLOTS[:3])
            if total_base and total_mine / total_base < 0.8:
                notes.append("스킬을 덜 쓰는 편")
            elif total_base and total_mine / total_base > 1.2:
                notes.append("스킬을 많이 쓰는 편")
            if notes:
                line += "\n-# 👉 " + " · ".join(notes)
        lines.append(line)
    lines.append("-# 라운드당 사용 횟수 · (괄호)는 같은 요원 서버 평균")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 🙊 매너
# ---------------------------------------------------------------------------
def manner(matches: list, name: str, tag: str) -> dict:
    out = {"games": 0, "team_kills": 0, "ff_out": 0.0, "ff_in": 0.0, "afk_rounds": 0.0, "spawn_rounds": 0.0}
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = _me(m, name, tag)
        if not me:
            continue
        out["games"] += 1
        b = me.get("behavior") or {}
        ff = b.get("friendly_fire") or {}
        out["ff_out"] += float(ff.get("outgoing") or 0)
        out["ff_in"] += float(ff.get("incoming") or 0)
        out["afk_rounds"] += float(b.get("afk_rounds") or 0)
        out["spawn_rounds"] += float(b.get("rounds_in_spawn") or 0)
        team_of = {p.get("puuid"): _lower(p.get("team"))
                   for p in (m.get("players") or {}).get("all_players") or [] if isinstance(p, dict)}
        my_team = _lower(me.get("team"))
        for k in m.get("kills") or []:
            if (isinstance(k, dict) and k.get("killer_puuid") == me.get("puuid")
                    and k.get("victim_puuid") != me.get("puuid") and team_of.get(k.get("victim_puuid")) == my_team):
                out["team_kills"] += 1
    return out


def manner_text(r: dict) -> str | None:
    if not r.get("games"):
        return None
    clean = not (r["team_kills"] or r["ff_out"] or r["afk_rounds"])
    lines = [
        f"🔫 팀킬 **{r['team_kills']}** · 아군에게 준 피해 **{r['ff_out']:.0f}** · 받은 피해 {r['ff_in']:.0f}",
        f"💤 AFK 라운드 **{r['afk_rounds']:.0f}** · 스폰에 머문 라운드 {r['spawn_rounds']:.0f}",
    ]
    lines.append("😇 깨끗해요!" if clean else "-# 라이엇이 기록한 숫자예요 (스킬 오폭도 아군 피해에 들어가요)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# DB 읽기
# ---------------------------------------------------------------------------
def _load_sync(name: str, tag: str, modes: list[str], details: bool) -> list:
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    owner, puuid = match_store.owner_query_sync(name, tag)   # 🪪 아이디를 바꾼 사람도(2026-12-17)
    docs = match_store._matches.find(
        {**owner, "mode": {"$in": modes}, "at": {"$gte": since}},
        {"summary": 1}).sort("at", -1).limit(LIMIT)
    summaries = match_store.align([d["summary"] for d in docs], name, tag, puuid)
    return match_store._with_details_sync(summaries) if details else summaries


async def load(name: str, tag: str, unrated_only: bool = False, details: bool = False) -> list:
    modes = ["unrated"] if unrated_only else ["competitive"]
    return await asyncio.to_thread(_load_sync, name, tag, modes, details)


_baseline_cache: dict = {"at": 0.0, "data": None}
BASELINE_TTL = 6 * 3600


def _baseline_sync() -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    docs = match_store._matches.find(
        {"at": {"$gte": since}, "mode": {"$in": ["competitive", "unrated", "premier", "swiftplay"]}},
        {"summary.metadata.rounds_played": 1, "summary.players.all_players.character": 1,
         "summary.players.all_players.ability_casts": 1})
    return baseline_from([d.get("summary") or {} for d in docs])


async def agent_baseline() -> dict:
    """요원별 서버 평균(6시간 캐시)."""
    if _baseline_cache["data"] is None or time.monotonic() - _baseline_cache["at"] > BASELINE_TTL:
        _baseline_cache["data"] = await asyncio.to_thread(_baseline_sync)
        _baseline_cache["at"] = time.monotonic()
    return _baseline_cache["data"]
