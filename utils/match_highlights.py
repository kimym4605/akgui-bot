"""🎬 경기 하이라이트 — 한 판에서 **에이스·멀티킬·클러치·첫킬**을 뽑아요 (2026-12-14, 전적 저장소 2단계).

## 왜

경기 알림 카드(`utils/match_feed.py`)는 KDA·ACS 같은 **합계**만 보여줬어요. 그런데 HenrikDev v3
응답에는 경기마다 **킬 기록 전부**(몇 라운드 몇 초에 누가 누구를)와 **라운드 승패**가 들어 있어요
(`utils/match_store.py` 설명 참고). 그걸로 "이 판에서 뭐가 터졌는지"를 뽑아 카드 밑에 붙여요.

## 🚨 API 호출 0회

경기 알림이 받는 `matches`는 미션 자동확인이 **방금 받아 온 v3 응답 그대로**라 라운드·킬이 이미
들어 있어요. 여기선 계산만 해요. (저장소를 다시 읽지도 않아요.)

## 무엇을 세나

| 이름 | 기준 |
|---|---|
| 🔥 에이스 / 💥 4킬 / ✨ 3킬 | 한 라운드에 **적을** 5·4·3명 잡음 (팀킬은 안 셈) |
| 🧊 1대N 클러치 | 우리 팀에 **나 혼자** 남은 순간 적이 N명(≥2) 살아 있었고, **그 라운드를 우리 팀이 이김** |
| ⚡ 첫킬 / 💀 첫데스 | 그 라운드에서 **가장 먼저 나온 킬**의 킬러/희생자가 나 |

⚠️ 알고 둔 한계:
- 세이지 부활은 킬 기록에 안 나와요. 부활한 사람이 있으면 "혼자 남음" 판단이 틀릴 수 있어요(드물어요).
- 1대1은 클러치로 안 쳐요(너무 흔해서 하이라이트가 묻혀요). `MIN_CLUTCH`로 바꿔요.
- 라운드가 없는 모드(데스매치·팀 데스매치)는 건너뛰어요.
"""
from __future__ import annotations

from collections import defaultdict

# 라운드제 모드만 봐요. (데스매치·팀 데스매치(hurm)는 라운드·클러치 개념이 달라요)
ROUND_MODES = frozenset({"competitive", "unrated", "swiftplay", "premier", "custom", "spikerush", "newmap"})
MIN_CLUTCH = 2          # 1대N에서 N이 이 이상이어야 하이라이트로 쳐요


def _lower(s) -> str:
    return str(s or "").lower()


def player_highlights(match: dict, name: str, tag: str) -> dict | None:
    """이 사람의 하이라이트 숫자. 계산할 수 없는 경기(모드·기록 없음·선수 못 찾음)면 None.

    `{"aces", "quads", "triples", "clutches": [N, ...], "first_kills", "first_deaths", "rounds"}`"""
    meta = match.get("metadata") or {}
    mode = _lower(meta.get("mode_id") or meta.get("mode"))
    if mode not in ROUND_MODES:
        return None
    players = (match.get("players") or {}).get("all_players") or []
    rounds = match.get("rounds") or []
    kills = match.get("kills") or []
    if not players or not rounds or not kills:
        return None

    me = next((p for p in players
               if _lower(p.get("name")) == _lower(name) and _lower(p.get("tag")) == _lower(tag)), None)
    if me is None or not me.get("puuid"):
        return None
    my_id, my_team = me["puuid"], _lower(me.get("team"))

    roster: dict[str, set] = defaultdict(set)          # 팀 → 그 팀 puuid
    team_of: dict[str, str] = {}
    for p in players:
        if p.get("puuid"):
            team = _lower(p.get("team"))
            roster[team].add(p["puuid"])
            team_of[p["puuid"]] = team
    if len(roster) != 2 or my_team not in roster:
        return None                                    # 두 팀으로 갈리지 않는 모드
    enemy_team = next(t for t in roster if t != my_team)

    by_round: dict[int, list] = defaultdict(list)
    for k in kills:
        if isinstance(k, dict) and isinstance(k.get("round"), int):
            by_round[k["round"]].append(k)

    out = {"aces": 0, "quads": 0, "triples": 0, "clutches": [], "first_kills": 0, "first_deaths": 0,
           "rounds": len(rounds)}
    for r_idx, events in by_round.items():
        events.sort(key=lambda k: k.get("kill_time_in_round") or 0)
        first = events[0]
        if first.get("killer_puuid") == my_id:
            out["first_kills"] += 1
        if first.get("victim_puuid") == my_id:
            out["first_deaths"] += 1

        # 🚨 팀킬은 안 세요 — 희생자 팀을 킬 기록의 `victim_team`이 아니라 **명단**에서 봐요.
        my_kills = sum(1 for k in events
                       if k.get("killer_puuid") == my_id and team_of.get(k.get("victim_puuid")) == enemy_team)
        if my_kills >= 5:
            out["aces"] += 1
        elif my_kills == 4:
            out["quads"] += 1
        elif my_kills == 3:
            out["triples"] += 1

        # 🧊 클러치: 킬을 시간순으로 따라가며 살아 있는 사람을 지워요.
        alive = {t: set(ids) for t, ids in roster.items()}
        clutch_n = None
        for k in events:
            victim = k.get("victim_puuid")
            team = team_of.get(victim)
            if team in alive:
                alive[team].discard(victim)
            if clutch_n is None and alive[my_team] == {my_id}:
                clutch_n = len(alive[enemy_team])      # 혼자 남은 그 순간의 적 수
        winner = _lower((rounds[r_idx] if 0 <= r_idx < len(rounds) else {}).get("winning_team"))
        if clutch_n and clutch_n >= MIN_CLUTCH and winner == my_team:
            out["clutches"].append(clutch_n)
    out["clutches"].sort(reverse=True)
    return out


def highlight_text(h: dict | None) -> str | None:
    """카드 밑에 붙일 글. 큰 것(에이스·멀티킬·클러치)은 굵게 한 줄, 첫킬·첫데스는 작은 글씨 한 줄."""
    if not h:
        return None
    big = []

    def times(n: int) -> str:
        return f" ×{n}" if n > 1 else ""

    if h["aces"]:
        big.append(f"🔥 **에이스**{times(h['aces'])}")
    if h["quads"]:
        big.append(f"💥 **4킬**{times(h['quads'])}")
    if h["clutches"]:
        counts: dict[int, int] = defaultdict(int)
        for n in h["clutches"]:
            counts[n] += 1
        for n in sorted(counts, reverse=True):
            big.append(f"🧊 **1대{n} 클러치**{times(counts[n])}")
    if h["triples"]:
        big.append(f"✨ 3킬{times(h['triples'])}")
    lines = [" · ".join(big)] if big else []
    lines.append(f"-# ⚡ 첫킬 {h['first_kills']} · 💀 첫데스 {h['first_deaths']}")
    return "\n".join(lines)


def text_for(match: dict, riot_id: str) -> str | None:
    """`이름#태그`로 바로 글까지. 경기 알림이 써요. 어떤 이유로든 못 만들면 None(알림은 그대로 나가요)."""
    if "#" not in (riot_id or ""):
        return None
    name, tag = riot_id.rsplit("#", 1)
    try:
        return highlight_text(player_highlights(match, name, tag))
    except Exception:  # noqa: BLE001 — 하이라이트는 덤이에요. 이상한 데이터로 알림이 막히면 안 돼요.
        return None
