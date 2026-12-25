"""🪪 프로필 카드를 내전 경매 사이트(naejeon-auction.fly.dev)에 내줘요 (2026-12-26).

경매에 나온 선수·팀장의 `/프로필` 카드를 사이트가 그대로 띄우려고 불러요. 사람이 여는 주소가 아니에요.

  - `GET /api/profile/{디스코드 ID}/card` → 카드 그림(WebP, 1000×630)
  - `GET /api/profile/{디스코드 ID}/info` → `{"tier": "다이아몬드 2", "staff": false}` (티어 역할이 없으면 null,
    staff는 운영진인지 — 사이트에서 경기 결과를 기록할 수 있는 사람)

🚨 `PROFILE_TOKEN`(Fly secret, 경매 사이트와 같은 값)을 아는 쪽만 받을 수 있어요. 비어 있으면 늘 거절해요.
🚨 업적은 판정하지 않아요(`evaluate_achievements=False`) — 남이 경매에서 카드를 봤다고 업적이 열리고
   코인이 들어가면 안 돼요.
카드는 메모리를 많이 써서 한 번에 하나만 그려요. 사이트도 30분 동안은 다시 부르지 않아요.
"""
import asyncio
import hmac
import io
import logging
import os

from aiohttp import web

log = logging.getLogger(__name__)

WEBP_QUALITY = 86
_LOCK = asyncio.Lock()


def _allowed(request: web.Request) -> bool:
    token = os.getenv("PROFILE_TOKEN", "")
    given = request.headers.get("Authorization", "")
    return bool(token) and hmac.compare_digest(given.encode(), f"Bearer {token}".encode())


def _to_webp(png: bytes) -> bytes:
    from PIL import Image
    out = io.BytesIO()
    with Image.open(io.BytesIO(png)) as image:
        image.convert("RGB").save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
    return out.getvalue()


async def make_card(member) -> bytes | None:
    """`/프로필`과 똑같은 카드를 WebP로. 못 그리면 None."""
    from utils import profile_card, profile_service
    data = await profile_service.collect(member, evaluate_achievements=False)
    png = await profile_card.render_card(data, await profile_service.avatar_for(member))
    return await asyncio.to_thread(_to_webp, png) if png else None


def tier_of(member) -> str | None:
    from utils import tier_roles
    index = tier_roles.member_tier_index(member)
    return tier_roles.tier_name_from_index(index) if index is not None else None


def is_staff(member) -> bool:
    from utils import staff_check
    return staff_check.is_staff(member)


def add_routes(app: web.Application, find_member, card_maker=make_card, tier_getter=tier_of,
               staff_getter=is_staff) -> None:
    """`find_member(uid) -> discord.Member | None` (서버 멤버가 아니면 None)."""

    async def handler(request: web.Request) -> web.Response:
        if not _allowed(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        member = await find_member(int(request.match_info["uid"]))
        if member is None:
            return web.json_response({"error": "not a member"}, status=404)
        if request.match_info["what"] == "info":
            return web.json_response({"tier": tier_getter(member), "staff": staff_getter(member)},
                                     headers={"Cache-Control": "no-store"})
        card = None
        async with _LOCK:
            try:
                card = await card_maker(member)
            except Exception:  # noqa: BLE001 — 카드 하나 때문에 웹 서버가 500을 내지 않게
                log.warning("🪪 경매 사이트용 카드를 못 만들었어요 (user=%s)", member.id, exc_info=True)
        if card is None:
            return web.json_response({"error": "no card"}, status=503)
        return web.Response(body=card, content_type="image/webp", headers={"Cache-Control": "no-store"})

    app.router.add_get(r"/api/profile/{uid:\d{1,20}}/{what:card|info}", handler)
