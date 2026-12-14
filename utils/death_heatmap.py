"""🗺️ 데스 히트맵 — 내가 자주 죽는 위치를 미니맵 위에 (2026-12-14, 전적 저장소 활용).

- 위치: 저장된 킬 기록의 `victim_death_location`(게임 좌표). 압축 상세에 남겨 둔 칸이에요(`match_store.detail_blob`).
- 좌표 → 미니맵: 작전판과 같은 식 `tactics.to_uv`(valorant-api 맵 배율, 2026-11-25 실제 경기로 검증).
- 미니맵 그림·콜아웃 이름: `tactics.maps()`(valorant-api, 하루 캐시) — 디스코드 HenrikDev 호출은 0회.
- 가장 많이 죽은 곳 = 죽은 자리마다 가장 가까운 콜아웃으로 세요.
"""
from __future__ import annotations

import io
from collections import Counter, defaultdict

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from utils import tactics

SIZE = 760
HEAD = 56
BLOB_R = 34
MIN_DEATHS = 5           # 이보다 적게 죽은 맵은 메뉴에 안 올려요
TOP_SPOTS = 3


def _lower(s) -> str:
    return str(s or "").lower()


def deaths_by_map(matches: list, name: str, tag: str) -> dict[str, list[dict]]:
    """`{영문 맵 이름 소문자: [게임 좌표 {"x","y"}, ...]}`"""
    out: dict = defaultdict(list)
    for m in matches or []:
        if not isinstance(m, dict):
            continue
        me = next((p for p in (m.get("players") or {}).get("all_players") or []
                   if isinstance(p, dict) and _lower(p.get("name")) == _lower(name)
                   and _lower(p.get("tag")) == _lower(tag)), None)
        map_name = _lower((m.get("metadata") or {}).get("map"))
        if not me or not me.get("puuid") or not map_name:
            continue
        for k in m.get("kills") or []:
            if not isinstance(k, dict):
                continue
            loc = k.get("victim_death_location")
            if (k.get("victim_puuid") == me["puuid"] and isinstance(loc, dict)
                    and isinstance(loc.get("x"), (int, float)) and isinstance(loc.get("y"), (int, float))
                    and (loc["x"], loc["y"]) != (0, 0)):
                out[map_name].append({"x": loc["x"], "y": loc["y"]})
    return dict(out)


def top_spots(mapinfo: dict, points: list[dict], n: int = TOP_SPOTS) -> list[tuple[str, int]]:
    callouts = mapinfo.get("callouts") or []
    if not callouts:
        return []
    c = Counter()
    for p in points:
        u, v = tactics.to_uv(mapinfo, p)
        near = min(callouts, key=lambda co: (co["u"] - u) ** 2 + (co["v"] - v) ** 2)
        c[near["name"]] += 1
    return c.most_common(n)


def _blob() -> Image.Image:
    size = BLOB_R * 2
    b = Image.new("L", (size, size), 0)
    ImageDraw.Draw(b).ellipse((BLOB_R // 2, BLOB_R // 2, size - BLOB_R // 2, size - BLOB_R // 2), fill=70)
    return b.filter(ImageFilter.GaussianBlur(BLOB_R / 3))


def render(mapinfo: dict, minimap: Image.Image | None, points: list[dict], title: str, subtitle: str) -> bytes:
    from utils.tactics_render import _font     # 작전판 글꼴(나눔고딕) 그대로

    canvas = Image.new("RGBA", (SIZE, SIZE + HEAD), (14, 16, 24, 255))
    if minimap is not None:
        mini = minimap.resize((SIZE, SIZE), Image.LANCZOS)
        dim = Image.new("RGBA", mini.size, (14, 16, 24, 90))
        canvas.alpha_composite(mini, (0, HEAD))
        canvas.alpha_composite(dim, (0, HEAD))

    heat = Image.new("L", (SIZE, SIZE), 0)
    blob = _blob()
    spots = []
    for p in points:
        u, v = tactics.to_uv(mapinfo, p)
        x, y = int(u * SIZE), int(v * SIZE)
        if not (0 <= x < SIZE and 0 <= y < SIZE):
            continue
        spots.append((x, y))
        box = (x - BLOB_R, y - BLOB_R, x + BLOB_R, y + BLOB_R)
        region = heat.crop(box)
        heat.paste(ImageChops.add(region, blob), box)
    peak = max(heat.getextrema()[1], 1)
    norm = heat.point(lambda val: min(255, int(val * 255 / peak)))
    r = Image.new("L", norm.size, 255)
    g = norm.point(lambda val: max(0, 230 - int(val * 0.9)))
    b = Image.new("L", norm.size, 40)
    a = norm.point(lambda val: min(215, int(val * 1.1)))
    canvas.alpha_composite(Image.merge("RGBA", (r, g, b, a)), (0, HEAD))
    d = ImageDraw.Draw(canvas)
    for x, y in spots:
        d.ellipse((x - 2, HEAD + y - 2, x + 2, HEAD + y + 2), fill=(255, 255, 255, 200))

    d.text((18, 10), title, font=_font("bold", 22), fill=(240, 242, 250))
    d.text((SIZE - 18, 16), subtitle, font=_font("regular", 16), fill=(170, 176, 196), anchor="ra")
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


async def make(session, map_key: str, points: list[dict], riot_id: str) -> tuple[bytes, list] | None:
    """미니맵을 받아 그림까지. 모르는 맵이면 None."""
    import asyncio

    from utils import tactics_render

    mapinfo = (await tactics.maps(session)).get(map_key)
    if mapinfo is None:
        return None
    images = await tactics_render.fetch_images(session, [mapinfo.get("minimap")])
    title = f"{mapinfo.get('name') or map_key} 데스 히트맵"
    png = await asyncio.to_thread(render, mapinfo, images.get(mapinfo.get("minimap")), points, title,
                                  f"{riot_id} · {len(points)}번 죽음")
    return png, top_spots(mapinfo, points)
