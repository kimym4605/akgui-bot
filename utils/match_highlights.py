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
| 💰 피스톨·에코·풀바이 | 라운드 승패를 우리 팀 평균 장비값으로 나눠 셈 (`_economy_and_spike`, 12/14 추가) |
| 💣 설치 / ✂️ 해체 | `plant_events.planted_by` / `defuse_events.defused_by`가 나 (12/14 추가) |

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

# 💰 경제 (2026-12-14) — 라운드마다 선수별 `player_stats[].economy.loadout_value`(그 라운드 장비값)가 와요.
# 피스톨 = 첫 라운드와 후반 첫 라운드. 후반은 대부분 13라운드(인덱스 12)부터, 신속 플레이는 5라운드부터.
HALF_AT = {"swiftplay": 4}
HALF_AT_DEFAULT = 12
NO_ECONOMY_MODES = frozenset({"spikerush"})   # 모두 같은 무기를 받아서 경제가 없어요
# 우리 팀 **평균** 장비값으로 나눠요. (밴달+풀실드 ≈ 3,900 · 클래식+라이트실드 ≈ 1,000)
ECO_MAX = 2000          # 이 미만이면 에코
FULL_MIN = 3900         # 이 이상이면 풀바이 (사이는 하프바이·포스라 따로 안 셈)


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
    out.update(_economy_and_spike(rounds, mode, my_id, my_team, team_of))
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
        rd = rounds[r_idx] if 0 <= r_idx < len(rounds) else None
        winner = _lower(rd.get("winning_team") if isinstance(rd, dict) else "")
        if clutch_n and clutch_n >= MIN_CLUTCH and winner == my_team:
            out["clutches"].append(clutch_n)
    out["clutches"].sort(reverse=True)
    return out


ECON_KEYS = ("pistol_played", "pistol_won", "eco_played", "eco_won", "full_played", "full_won",
             "plants", "defuses")


def _economy_and_spike(rounds: list, mode: str, my_id: str, my_team: str, team_of: dict) -> dict:
    """💰 피스톨·에코·풀바이 라운드 승패와 💣 스파이크 설치·해체 횟수 (2026-12-14).

    - 피스톨 라운드는 장비값과 상관없이 피스톨로만 세요(에코·풀바이에 안 넣음).
    - 에코·풀바이는 **우리 팀 평균 장비값**으로 나눠요. 장비값이 없는 라운드는 건너뛰어요.
    - 설치·해체는 `plant_events.planted_by` / `defuse_events.defused_by`가 나인 라운드 수."""
    out = dict.fromkeys(ECON_KEYS, 0)
    half = HALF_AT.get(mode, HALF_AT_DEFAULT)
    economy = mode not in NO_ECONOMY_MODES
    for i, r in enumerate(rounds):
        if not isinstance(r, dict):
            continue
        plant = r.get("plant_events") if isinstance(r.get("plant_events"), dict) else {}
        defuse = r.get("defuse_events") if isinstance(r.get("defuse_events"), dict) else {}
        if (plant.get("planted_by") or {}).get("puuid") == my_id:
            out["plants"] += 1
        if (defuse.get("defused_by") or {}).get("puuid") == my_id:
            out["defuses"] += 1
        if not economy:
            continue
        won = _lower(r.get("winning_team")) == my_team
        if i in (0, half):
            out["pistol_played"] += 1
            out["pistol_won"] += won
            continue
        vals = []
        for ps in r.get("player_stats") or []:
            if isinstance(ps, dict) and team_of.get(ps.get("player_puuid")) == my_team:
                v = (ps.get("economy") or {}).get("loadout_value")
                if isinstance(v, (int, float)):
                    vals.append(v)
        if not vals:
            continue
        avg = sum(vals) / len(vals)
        if avg < ECO_MAX:
            out["eco_played"] += 1
            out["eco_won"] += won
        elif avg >= FULL_MIN:
            out["full_played"] += 1
            out["full_won"] += won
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
    small = f"-# ⚡ 첫킬 {h['first_kills']} · 💀 첫데스 {h['first_deaths']}"
    if h.get("plants"):
        small += f" · 💣 설치 {h['plants']}"
    if h.get("defuses"):
        small += f" · ✂️ 해체 {h['defuses']}"
    lines.append(small)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 🎬 플레이 스타일 — 여러 판을 합쳐 `/전적`에 보여줘요 (2026-12-14)
# ---------------------------------------------------------------------------

# 한국 클라이언트 이름. 없는 무기(새 무기)는 영어 이름 그대로 나가요.
WEAPON_KO = {
    "Vandal": "밴달", "Phantom": "팬텀", "Operator": "오퍼레이터", "Sheriff": "셰리프", "Ghost": "고스트",
    "Classic": "클래식", "Shorty": "쇼티", "Frenzy": "프렌지", "Spectre": "스펙터", "Stinger": "스팅어",
    "Bucky": "버키", "Judge": "저지", "Bulldog": "불독", "Guardian": "가디언", "Marshal": "마샬",
    "Outlaw": "아웃로", "Bandit": "밴딧", "Ares": "아레스", "Odin": "오딘", "Warden": "워든", "Melee": "칼", "Knife": "칼",
}
ABILITY = "스킬"          # 킬 기록에 무기 이름이 없으면 스킬(궁극기 포함)로 잡은 킬이에요
MIN_STYLE_ROUNDS = 30     # 라운드가 이보다 적으면 비율이 너무 출렁여서 안 보여줘요


def _weapon_kills(match: dict, name: str, tag: str) -> dict[str, int]:
    """이 판에서 적을 잡은 킬을 무기별로. (팀킬 제외 — 하이라이트와 같은 기준)"""
    players = (match.get("players") or {}).get("all_players") or []
    me = next((p for p in players
               if _lower(p.get("name")) == _lower(name) and _lower(p.get("tag")) == _lower(tag)), None)
    if me is None:
        return {}
    team_of = {p.get("puuid"): _lower(p.get("team")) for p in players if p.get("puuid")}
    my_id, my_team = me.get("puuid"), _lower(me.get("team"))
    out: dict[str, int] = defaultdict(int)
    for k in match.get("kills") or []:
        if not isinstance(k, dict) or k.get("killer_puuid") != my_id:
            continue
        if team_of.get(k.get("victim_puuid")) in (None, my_team):
            continue
        w = k.get("damage_weapon_name")
        out[WEAPON_KO.get(w, w) if w else ABILITY] += 1
    return out


def style_summary(matches: list, name: str, tag: str) -> dict | None:
    """여러 판의 하이라이트를 합쳐요. 계산할 수 있는 판(라운드제 + 킬 기록 있음)이 없으면 None.

    `{"games", "rounds", "first_kills", "first_deaths", "aces", "quads", "triples",
      "clutches": [N, ...], "weapons": [(이름, 킬), ...] 많은 순, "kills"}`"""
    total = {"games": 0, "rounds": 0, "first_kills": 0, "first_deaths": 0, "aces": 0, "quads": 0,
             "triples": 0, "clutches": [], "kills": 0, **dict.fromkeys(ECON_KEYS, 0)}
    weapons: dict[str, int] = defaultdict(int)
    for m in matches or []:
        try:
            h = player_highlights(m, name, tag)
            if not h:
                continue
            wk = _weapon_kills(m, name, tag)
        except Exception:  # noqa: BLE001 — 이상한 판 하나 때문에 전체를 버리진 않아요
            continue
        total["games"] += 1
        for key in ("rounds", "first_kills", "first_deaths", "aces", "quads", "triples", *ECON_KEYS):
            total[key] += h[key]
        total["clutches"] += h["clutches"]
        for w, n in wk.items():
            weapons[w] += n
            total["kills"] += n
    if not total["games"]:
        return None
    total["clutches"].sort(reverse=True)
    total["weapons"] = sorted(weapons.items(), key=lambda kv: kv[1], reverse=True)
    return total


def style_text(s: dict | None) -> str | None:
    """`/전적` 필드 본문. 라운드가 `MIN_STYLE_ROUNDS`보다 적으면 None(안 보여줌)."""
    if not s or s["rounds"] < MIN_STYLE_ROUNDS:
        return None
    lines = []
    fk, fd = s["first_kills"], s["first_deaths"]
    if fk + fd:
        rate = round(fk / (fk + fd) * 100)
        lines.append(f"⚡ 첫 교전 승률 **{rate}%** · 첫킬 {fk} / 첫데스 {fd}")
    big = []
    if s["clutches"]:
        best = s["clutches"][0]
        big.append(f"🧊 클러치 **{len(s['clutches'])}번** (최고 1대{best})")
    for key, label in (("aces", "🔥 에이스"), ("quads", "💥 4킬"), ("triples", "✨ 3킬")):
        if s[key]:
            big.append(f"{label} {s[key]}")
    lines.append(" · ".join(big) if big else "-# 클러치·멀티킬은 아직 없어요")
    econ = []
    if s.get("pistol_played"):
        econ.append(f"💰 피스톨 승률 **{round(s['pistol_won'] / s['pistol_played'] * 100)}%** "
                    f"({s['pistol_won']}/{s['pistol_played']})")
    if s.get("eco_played"):
        econ.append(f"에코 {s['eco_won']}승/{s['eco_played']}판")
    if s.get("full_played"):
        econ.append(f"풀바이 승률 {round(s['full_won'] / s['full_played'] * 100)}%")
    if econ:
        lines.append(" · ".join(econ))
    if s.get("plants") or s.get("defuses"):
        lines.append(f"💣 스파이크 설치 **{s.get('plants', 0)}** · ✂️ 해체 **{s.get('defuses', 0)}**")
    if s["kills"]:
        top = [(w, n) for w, n in s["weapons"] if w != ABILITY][:2]
        if top:
            parts = [f"**{w}** {round(n / s['kills'] * 100)}%" for w, n in top]
            lines.append("🔫 주력 무기 " + " · ".join(parts))
    lines.append(f"-# 최근 {s['games']}경기 · {s['rounds']}라운드 기준")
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
