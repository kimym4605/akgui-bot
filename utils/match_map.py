"""🗺️ 경기 알림 '이 판 자세히 보기' — 한 판에서 **어디서 킬했고 어디서 죽었는지** 미니맵에 (2026-12-14 사용자 요청).

- 경기 알림 카드(`utils/match_feed.py`) 밑 버튼 → `cogs/match_map.py`의 DynamicItem이 받아요(재시작 뒤에도 작동).
  **누구나** 누를 수 있고 그림은 누른 사람에게만 보여요(카드 자체가 공개라서 — 사용자 결정).
- 데이터: 전적 저장소의 그 경기(`val_matches` 요약 + `val_match_detail` 킬 기록). HenrikDev 호출 0회.
  - 🔴 죽은 곳 = `victim_death_location`
  - 🟢 킬한 곳 = 내 자리 `killer_location`(2026-12-14부터 저장 — `match_store.detail_blob`) → 적이 쓰러진 곳으로 선.
    그 전에 저장된 경기는 내 자리가 없어서 **적이 쓰러진 곳만** 찍어요.
- 좌표 → 미니맵은 작전판과 같은 `tactics.to_uv`. 미니맵·콜아웃은 `tactics.maps()`(valorant-api, 하루 캐시).
"""
from __future__ import annotations

import io
from collections import Counter

from PIL import Image, ImageDraw

from utils import tactics

SIZE = 760
HEAD = 56
KILL = (80, 220, 140)
DEATH = (255, 80, 95)
TOP_SPOTS = 3


def _lower(s) -> str:
    return str(s or "").lower()


def _xy(loc) -> dict | None:
    if (isinstance(loc, dict) and isinstance(loc.get("x"), (int, float)) and isinstance(loc.get("y"), (int, float))
            and (loc["x"], loc["y"]) != (0, 0)):
        return {"x": loc["x"], "y": loc["y"]}
    return None


def find_player(match: dict, name: str, tag: str) -> dict | None:
    for p in (match.get("players") or {}).get("all_players") or []:
        if isinstance(p, dict) and _lower(p.get("name")) == _lower(name) and _lower(p.get("tag")) == _lower(tag):
            return p
    return None


def events(match: dict, puuid: str) -> dict:
    """`{"kills": [{"round", "me", "victim", "weapon"}], "deaths": [{"round", "at", "weapon"}]}` (팀킬·자살 제외)"""
    team_of = {p.get("puuid"): _lower(p.get("team"))
               for p in (match.get("players") or {}).get("all_players") or [] if isinstance(p, dict)}
    my_team = team_of.get(puuid)
    out = {"kills": [], "deaths": []}
    for k in match.get("kills") or []:
        if not isinstance(k, dict):
            continue
        killer, victim = k.get("killer_puuid"), k.get("victim_puuid")
        rnd = k.get("round") if isinstance(k.get("round"), int) else -1
        weapon = k.get("damage_weapon_name") or "스킬"
        if killer == puuid and victim != puuid and team_of.get(victim) not in (None, my_team):
            v = _xy(k.get("victim_death_location"))
            if v:
                out["kills"].append({"round": rnd + 1, "me": _xy(k.get("killer_location")), "victim": v, "weapon": weapon})
        elif victim == puuid and killer != puuid:
            at = _xy(k.get("victim_death_location"))
            if at:
                out["deaths"].append({"round": rnd + 1, "at": at, "weapon": weapon})
    return out


def spots(mapinfo: dict, points: list[dict], n: int = TOP_SPOTS) -> list[tuple[str, int]]:
    callouts = mapinfo.get("callouts") or []
    if not callouts or not points:
        return []
    c = Counter()
    for p in points:
        u, v = tactics.to_uv(mapinfo, p)
        c[min(callouts, key=lambda co: (co["u"] - u) ** 2 + (co["v"] - v) ** 2)["name"]] += 1
    return c.most_common(n)


def render(mapinfo: dict, minimap: Image.Image | None, ev: dict, title: str, subtitle: str) -> bytes:
    from utils.tactics_render import _font     # 작전판 글꼴(나눔고딕)

    canvas = Image.new("RGBA", (SIZE, SIZE + HEAD), (14, 16, 24, 255))
    if minimap is not None:
        canvas.alpha_composite(minimap.resize((SIZE, SIZE), Image.LANCZOS), (0, HEAD))
        canvas.alpha_composite(Image.new("RGBA", (SIZE, SIZE), (14, 16, 24, 110)), (0, HEAD))
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    small = _font("bold", 13)

    def px(p):
        u, v = tactics.to_uv(mapinfo, p)
        return u * SIZE, HEAD + v * SIZE

    # 킬: 내 자리(작은 원) → 적이 쓰러진 곳(초록 원)
    for k in ev["kills"]:
        vx, vy = px(k["victim"])
        if k["me"]:
            mx, my = px(k["me"])
            d.line((mx, my, vx, vy), fill=KILL + (150,), width=2)
            d.ellipse((mx - 4, my - 4, mx + 4, my + 4), fill=KILL + (255,), outline=(10, 30, 20, 255))
        d.ellipse((vx - 9, vy - 9, vx + 9, vy + 9), outline=KILL + (255,), width=3)
    # 죽음: 빨간 X + 라운드 번호
    for x in ev["deaths"]:
        cx, cy = px(x["at"])
        d.line((cx - 9, cy - 9, cx + 9, cy + 9), fill=DEATH + (255,), width=4)
        d.line((cx - 9, cy + 9, cx + 9, cy - 9), fill=DEATH + (255,), width=4)
        d.text((cx + 11, cy - 8), str(x["round"]), font=small, fill=(255, 220, 225, 255),
               stroke_width=2, stroke_fill=(0, 0, 0, 220))
    canvas.alpha_composite(layer)

    hd = ImageDraw.Draw(canvas)
    hd.text((18, 10), title, font=_font("bold", 22), fill=(240, 242, 250))
    lf = _font("bold", 16)
    death_txt = f"데스 {len(ev['deaths'])}"
    hd.text((SIZE - 18, 8), death_txt, font=lf, fill=DEATH, anchor="ra")
    hd.text((SIZE - 18 - hd.textlength(death_txt, font=lf) - 14, 8), f"킬 {len(ev['kills'])}",
            font=lf, fill=KILL, anchor="ra")
    hd.text((SIZE - 18, 32), subtitle, font=_font("regular", 13), fill=(160, 166, 186), anchor="ra")
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


async def make(session, match: dict, name: str, tag: str) -> tuple[bytes, dict, dict] | None:
    """(PNG, 이벤트, 맵 정보). 선수·맵을 못 찾으면 None."""
    import asyncio

    from utils import tactics_render

    me = find_player(match, name, tag)
    map_key = _lower((match.get("metadata") or {}).get("map"))
    if me is None or not me.get("puuid") or not map_key:
        return None
    mapinfo = (await tactics.maps(session)).get(map_key)
    if mapinfo is None:
        return None
    ev = events(match, me["puuid"])
    images = await tactics_render.fetch_images(session, [mapinfo.get("minimap")])
    title = f"{mapinfo.get('name') or map_key} · {name}#{tag}"
    sub = "선 = 내 자리 → 적이 쓰러진 곳" if any(k["me"] for k in ev["kills"]) else "초록 원 = 적이 쓰러진 곳"
    png = await asyncio.to_thread(render, mapinfo, images.get(mapinfo.get("minimap")), ev, title, sub)
    return png, ev, mapinfo
