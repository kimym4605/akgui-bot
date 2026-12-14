"""🎞️ 라운드 다시 보기 — 한 라운드를 미니맵 위 움직이는 GIF로 (2026-12-15 사용자 요청).

경기 알림 '🗺️ 이 판 자세히 보기'(`cogs/match_map.py`) 밑의 라운드 고르기 메뉴에서 불러요.

## 어디서 오나

- 위치: `val_match_pos`(`match_store.pos_blob`) — **킬·설치·해체 순간마다 살아 있는 사람 전원의 위치와
  시선**. HenrikDev가 주는 위치는 이 순간들뿐이에요. 그래서 그 사이 움직임은 **직선으로 이은 추정**이에요
  (화면 아래에 그렇게 적어요). 2026-12-15 배포 전 경기는 위치가 없어서 다시 보기가 안 돼요(30일 보관).
- 선수·요원: 경기 요약(`val_matches.summary`), 라운드 승패: 상세(`val_match_detail`).
- 요원 그림: valorant-api(`tactics.agents`, 하루 캐시). HenrikDev 호출 0회.

## 정한 것

- 색은 **보는 사람 기준**: 우리 팀 청록, 상대 빨강. 경기 주인은 흰 테두리.
- 시선(`view_radians`)은 월드 좌표 `atan2(dy, dx)`와 같아요 — 실경기 123킬에서 킬러 시선이 희생자 쪽과
  모두 0.3rad 안으로 맞았어요(2026-12-15 확인).
- 🚨 크기: 디스코드 첨부 한도(10MB) 안에 넣으려고 사건마다 사이 프레임 `TWEEN`장 + 멈춤 1장(길게)만 그려요.
"""
from __future__ import annotations

import io
import math

from PIL import Image, ImageDraw

from utils import map_stats, match_highlights, tactics

SIZE = 600
HEAD = 50
FEED = 4               # 아래 킬 기록 줄 수
FEED_H = 22
FOOT = FEED * FEED_H + 26
TWEEN = 4
TWEEN_MS = 80
HOLD_MS = 1000
FIRST_MS = 900
LAST_MS = 2500
ICON = 22
DOT = 13

MINE = (60, 214, 198)
ENEMY = (255, 84, 100)
SPIKE = (255, 206, 70)
BG = (14, 16, 24)

END_KO = {
    "Eliminated": "전멸", "Bomb detonated": "스파이크 폭발", "Bomb defused": "해체",
    "Round timer expired": "시간 종료", "Surrendered": "항복",
}


def _lower(s) -> str:
    return str(s or "").lower()


def _clock(ms: int) -> str:
    s = max(0, int(ms)) // 1000
    return f"{s // 60}:{s % 60:02d}"


def _weapon(name: str) -> str:
    if not name:
        return match_highlights.ABILITY
    return match_highlights.WEAPON_KO.get(name, name)


# ---------------------------------------------------------------------------
# 데이터 → 라운드별 사건
# ---------------------------------------------------------------------------
def roster(match: dict, pos: dict) -> list[dict]:
    """`pos["p"]` 순서대로 `{"puuid", "name", "team", "agent"}`."""
    by = {p.get("puuid"): p for p in (match.get("players") or {}).get("all_players") or [] if isinstance(p, dict)}
    out = []
    for pu in pos.get("p") or []:
        p = by.get(pu) or {}
        out.append({"puuid": pu, "name": p.get("name") or "?", "team": _lower(p.get("team")),
                    "agent": p.get("character") or ""})
    return out


def round_events(pos: dict, r_idx: int) -> list[dict]:
    """그 라운드의 사건을 시간순으로. 각 사건 `{"t", "kind", "locs": {번호: (x, y, 시선|None)}, ...}`."""
    out = []
    for k in pos.get("k") or []:
        rnd, t, killer, victim, weapon, vx, vy, locs = k
        if rnd != r_idx:
            continue
        out.append({"t": t, "kind": "kill", "killer": killer, "victim": victim, "weapon": weapon,
                    "at": (vx, vy) if vx is not None and vy is not None else None,
                    "locs": {i: (x, y, None if vr is None else vr / 100) for i, x, y, vr in locs}})
    for e in pos.get("e") or []:
        rnd, kind, t, who, x, y, site, locs = e
        if rnd != r_idx:
            continue
        out.append({"t": t, "kind": kind, "who": who, "site": site,
                    "at": (x, y) if x is not None and y is not None else None,
                    "locs": {i: (lx, ly, None if vr is None else vr / 100) for i, lx, ly, vr in locs}})
    out.sort(key=lambda e: (e["t"], 0 if e["kind"] == "kill" else 1))
    return out


def round_rows(match: dict, pos: dict, puuid: str) -> list[dict]:
    """라운드 고르기 메뉴용 — `{"index", "won", "kills", "died", "end"}`. 위치 기록이 있는 라운드만."""
    players = roster(match, pos)
    me = next((i for i, p in enumerate(players) if p["puuid"] == puuid), None)
    my_team = players[me]["team"] if me is not None else ""
    rounds = match.get("rounds") or []
    have = sorted({k[0] for k in pos.get("k") or []})
    out = []
    for r in have:
        rd = rounds[r] if 0 <= r < len(rounds) and isinstance(rounds[r], dict) else {}
        kills = sum(1 for k in pos["k"] if k[0] == r and k[2] == me and k[3] is not None
                    and players[k[3]]["team"] != my_team)
        died = any(k[0] == r and k[3] == me for k in pos["k"])
        winner = _lower(rd.get("winning_team"))
        out.append({"index": r, "won": (winner == my_team) if winner else None, "kills": kills, "died": died,
                    "end": END_KO.get(rd.get("end_type") or "", rd.get("end_type") or "")})
    return out


def pick_rounds(rows: list[dict], limit: int = 25) -> list[dict]:
    """메뉴는 25칸이 한도예요. 넘으면 **내가 킬하거나 죽은 라운드**를 먼저 남기고 라운드 순으로."""
    if len(rows) <= limit:
        return rows
    ranked = sorted(rows, key=lambda r: (-(r["kills"] * 2 + r["died"]), r["index"]))[:limit]
    return sorted(ranked, key=lambda r: r["index"])


# ---------------------------------------------------------------------------
# 그리기
# ---------------------------------------------------------------------------
def _lerp(a, b, f):
    return a + (b - a) * f


def _angle_lerp(a, b, f):
    if a is None or b is None:
        return b if a is None else a
    d = (b - a + math.pi) % (2 * math.pi) - math.pi
    return a + d * f


def _circle_icon(img: Image.Image | None) -> Image.Image | None:
    if img is None:
        return None
    icon = img.resize((ICON, ICON), Image.LANCZOS)
    mask = Image.new("L", (ICON, ICON), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, ICON - 1, ICON - 1), fill=255)
    out = Image.new("RGBA", (ICON, ICON), (0, 0, 0, 0))
    out.paste(icon, (0, 0), mask)
    return out


def render(mapinfo: dict, minimap: Image.Image | None, match: dict, pos: dict, r_idx: int, puuid: str,
           icons: dict[str, Image.Image]) -> tuple[bytes, dict]:
    """GIF 바이트와 요약 `{"events", "kills", "died", "won"}`. 사건이 없으면 ValueError."""
    from utils.tactics_render import _font

    players = roster(match, pos)
    events = round_events(pos, r_idx)
    if not events:
        raise ValueError("no events")
    me = next((i for i, p in enumerate(players) if p["puuid"] == puuid), None)
    my_team = players[me]["team"] if me is not None else "blue"
    color = [MINE if p["team"] == my_team else ENEMY for p in players]
    agent_icon = [_circle_icon(icons.get(p["agent"].lower())) for p in players]

    meta = match.get("metadata") or {}
    mode = _lower(meta.get("mode_id") or meta.get("mode"))
    half = match_highlights.HALF_AT.get(mode, match_highlights.HALF_AT_DEFAULT)
    attacking = map_stats.attacker(r_idx, half) == my_team
    rounds = match.get("rounds") or []
    rd = rounds[r_idx] if 0 <= r_idx < len(rounds) and isinstance(rounds[r_idx], dict) else {}
    winner = _lower(rd.get("winning_team"))
    won = (winner == my_team) if winner else None
    end = END_KO.get(rd.get("end_type") or "", "")

    W, H = SIZE, HEAD + SIZE + FOOT
    base = Image.new("RGBA", (W, H), BG + (255,))
    if minimap is not None:
        base.alpha_composite(minimap.resize((SIZE, SIZE), Image.LANCZOS), (0, HEAD))
        base.alpha_composite(Image.new("RGBA", (SIZE, SIZE), BG + (120,)), (0, HEAD))
    f_title = _font("bold", 20)
    f_small = _font("bold", 13)
    f_feed = _font("regular", 14)
    f_feed_b = _font("bold", 14)
    hd = ImageDraw.Draw(base)
    side = "공격" if attacking else "수비"
    hd.text((16, 12), f"라운드 {r_idx + 1} · {side}", font=f_title, fill=(240, 242, 250))
    if won is not None:
        res = ("승리" if won else "패배") + (f" ({end})" if end else "")
        hd.text((W - 16, 14), res, font=_font("bold", 17), fill=MINE if won else ENEMY, anchor="ra")
    hd.text((16, H - 20), "※ 위치는 킬·설치·해체 순간 기록이에요. 사이 움직임은 직선으로 이은 추정이에요.",
            font=_font("regular", 11), fill=(130, 136, 156))

    def px(x, y):
        u, v = tactics.to_uv(mapinfo, {"x": x, "y": y})
        return u * SIZE, HEAD + v * SIZE

    def name_of(i):
        return players[i]["name"] if i is not None and 0 <= i < len(players) else "?"

    feed_lines: list[tuple[str, tuple, bool]] = []
    dead: dict[int, tuple] = {}            # 번호 → 죽은 자리(픽셀)
    spike_at = None
    last: dict[int, tuple] = {}            # 번호 → (x, y, 시선) 마지막으로 안 자리
    frames: list[Image.Image] = []
    durations: list[int] = []

    def draw_frame(state: dict, t_ms: int, flash: dict | None) -> Image.Image:
        img = base.copy()
        d = ImageDraw.Draw(img)
        if spike_at:
            sx, sy = spike_at
            d.polygon([(sx, sy - 9), (sx + 8, sy), (sx, sy + 9), (sx - 8, sy)], fill=SPIKE, outline=(60, 40, 0))
        for i, (dx, dy) in dead.items():
            c = color[i]
            d.line((dx - 6, dy - 6, dx + 6, dy + 6), fill=c + (200,), width=3)
            d.line((dx - 6, dy + 6, dx + 6, dy - 6), fill=c + (200,), width=3)
        if flash and flash.get("line"):
            (ax, ay), (bx, by), c = flash["line"]
            d.line((ax, ay, bx, by), fill=c, width=3)
        for i, (x, y, vr) in state.items():
            if i in dead:
                continue
            cx, cy = px(x, y)
            c = color[i]
            if vr is not None:
                ex, ey = px(x + math.cos(vr) * 700, y + math.sin(vr) * 700)
                ang = math.atan2(ey - cy, ex - cx)
                d.line((cx, cy, cx + math.cos(ang) * 24, cy + math.sin(ang) * 24), fill=c, width=3)
            ring = (255, 255, 255) if i == me else (10, 12, 18)
            d.ellipse((cx - DOT, cy - DOT, cx + DOT, cy + DOT), fill=c, outline=ring, width=3 if i == me else 2)
            ic = agent_icon[i]
            if ic is not None:
                img.alpha_composite(ic, (int(cx - ICON / 2), int(cy - ICON / 2)))
        # 머리줄: 시각·살아 있는 수
        alive_mine = sum(1 for i, p in enumerate(players) if p["team"] == my_team and i not in dead)
        alive_enemy = sum(1 for i, p in enumerate(players) if p["team"] != my_team and i not in dead)
        d.text((W / 2, 15), f"{_clock(t_ms)}", font=_font("bold", 17), fill=(220, 224, 236), anchor="ma")
        d.text((W / 2 - 40, 17), f"우리 {alive_mine}", font=f_small, fill=MINE, anchor="ra")
        d.text((W / 2 + 40, 17), f"{alive_enemy} 상대", font=f_small, fill=ENEMY, anchor="la")
        # 아래 킬 기록
        y0 = HEAD + SIZE + 6
        for n, (txt, c, mine) in enumerate(feed_lines[-FEED:]):
            d.text((16, y0 + n * FEED_H), txt, font=f_feed_b if mine else f_feed, fill=c)
        return img

    prev_state: dict[int, tuple] = {}
    prev_t = 0
    for n, ev in enumerate(events):
        target = dict(last)
        target.update(ev["locs"])
        # 사이 프레임: 지난 자리 → 이번 자리
        if n > 0 and prev_state:
            for s in range(1, TWEEN + 1):
                f = s / (TWEEN + 1)
                st = {}
                for i, (x, y, vr) in target.items():
                    if i in prev_state:
                        ax, ay, avr = prev_state[i]
                        st[i] = (_lerp(ax, x, f), _lerp(ay, y, f), _angle_lerp(avr, vr, f))
                    else:
                        st[i] = (x, y, vr)
                frames.append(draw_frame(st, int(_lerp(prev_t, ev["t"], f)), None))
                durations.append(TWEEN_MS)
        flash = None
        if ev["kind"] == "kill":
            k_i, v_i = ev["killer"], ev["victim"]
            if v_i is not None:
                vloc = ev["at"] or (target.get(v_i) or (None, None))[:2]
                if vloc[0] is not None:
                    dead[v_i] = px(*vloc)
                    if k_i is not None and k_i in target and k_i != v_i:
                        kx, ky, _ = target[k_i]
                        flash = {"line": (px(kx, ky), dead[v_i], color[k_i])}
            mine = me is not None and me in (k_i, v_i)
            c = color[k_i] if k_i is not None else (200, 200, 200)
            feed_lines.append((f"{_clock(ev['t'])}  {name_of(k_i)} [{_weapon(ev['weapon'])}] → {name_of(v_i)}",
                               c, mine))
        else:
            if ev["kind"] == "plant" and ev["at"]:
                spike_at = px(*ev["at"])
            who = ev.get("who")
            site = f" ({ev['site']})" if ev.get("site") else ""
            what = f"스파이크 설치{site}" if ev["kind"] == "plant" else "스파이크 해체"
            if ev["kind"] == "defuse":
                spike_at = None
            feed_lines.append((f"{_clock(ev['t'])}  {name_of(who)} · {what}", SPIKE, me is not None and who == me))
        frames.append(draw_frame(target, ev["t"], flash))
        durations.append(FIRST_MS if n == 0 else HOLD_MS)
        prev_state, prev_t = target, ev["t"]
        last = {i: v for i, v in target.items() if i not in dead}
    durations[-1] = LAST_MS

    pal_src = frames[len(frames) // 2].convert("RGB").quantize(colors=192, method=Image.Quantize.MEDIANCUT)
    out_frames = [f.convert("RGB").quantize(palette=pal_src, dither=Image.Dither.NONE) for f in frames]
    buf = io.BytesIO()
    out_frames[0].save(buf, "GIF", save_all=True, append_images=out_frames[1:], duration=durations,
                       loop=0, optimize=True, disposal=1)
    my_kills = sum(1 for e in events if e["kind"] == "kill" and e["killer"] == me and e["victim"] is not None
                   and players[e["victim"]]["team"] != my_team)
    return buf.getvalue(), {"events": len(events), "kills": my_kills,
                            "died": any(e["kind"] == "kill" and e["victim"] == me for e in events), "won": won}


async def make(session, match: dict, pos: dict, r_idx: int, puuid: str) -> tuple[bytes, dict] | None:
    """(GIF, 요약). 맵을 못 찾거나 그 라운드 기록이 없으면 None."""
    import asyncio

    from utils import tactics_render

    map_key = _lower((match.get("metadata") or {}).get("map"))
    mapinfo = (await tactics.maps(session)).get(map_key)
    if mapinfo is None:
        return None
    agents = {a["en"].lower(): a.get("icon") for a in await tactics.agents(session)}
    names = {p["agent"].lower() for p in roster(match, pos) if p["agent"]}
    urls = [mapinfo.get("minimap")] + [agents[n] for n in names if agents.get(n)]
    images = await tactics_render.fetch_images(session, urls)
    icons = {n: images.get(agents.get(n)) for n in names}
    try:
        return await asyncio.to_thread(render, mapinfo, images.get(mapinfo.get("minimap")), match, pos, r_idx,
                                       puuid, icons)
    except ValueError:
        return None
