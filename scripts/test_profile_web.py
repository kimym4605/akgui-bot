"""🪪 경매 사이트용 프로필 카드 주소 테스트 — DB·디스코드에 붙지 않아요."""
import asyncio
import io
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")
os.environ["MONGODB_DB_NAME"] = "agwi_profile_test"

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from utils import profile_card, profile_service, profile_web

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


class Member:
    def __init__(self, uid):
        self.id = uid


busy = most = 0


async def find(uid):
    return Member(uid) if uid < 100 else None


async def maker(member):
    global busy, most
    if member.id == 13:
        raise RuntimeError("일부러 낸 오류")
    if member.id == 14:
        return None
    busy += 1
    most = max(most, busy)
    await asyncio.sleep(0.02)
    busy -= 1
    return b"RIFFcard"


async def main():
    app = web.Application()
    profile_web.add_routes(app, find, card_maker=maker, tier_getter=lambda m: "다이아몬드 2" if m.id == 1 else None,
                           staff_getter=lambda m: m.id == 1)
    async with TestClient(TestServer(app)) as c:
        async def get(path, token="비밀tok"):
            r = await c.get(path, headers={"Authorization": f"Bearer {token}"} if token is not None else {})
            return r.status, r.content_type, await r.read()

        print("[1] 암호")
        os.environ.pop("PROFILE_TOKEN", None)
        check("서버에 암호가 없으면 늘 거절", (await get("/api/profile/1/card", ""))[0] == 401)
        os.environ["PROFILE_TOKEN"] = "tok"
        check("암호 없이 부르면 401", (await get("/api/profile/1/card", None))[0] == 401)
        check("틀린 암호 401", (await get("/api/profile/1/info", "nope"))[0] == 401)

        print("[2] 응답")
        st, kind, body = await get("/api/profile/1/card", "tok")
        check("카드 그림", (st, kind, body) == (200, "image/webp", b"RIFFcard"), (st, kind))
        check("티어", b"\\ub2e4" in (await get("/api/profile/1/info", "tok"))[2])
        check("티어 역할 없으면 null", (await get("/api/profile/2/info", "tok"))[2] == b'{"tier": null, "staff": false}')
        check("운영진 표시", b'"staff": true' in (await get("/api/profile/1/info", "tok"))[2])
        check("서버 멤버가 아니면 404", (await get("/api/profile/500/card", "tok"))[0] == 404)
        check("그리다 오류 → 503", (await get("/api/profile/13/card", "tok"))[0] == 503)
        check("못 그림 → 503", (await get("/api/profile/14/card", "tok"))[0] == 503)
        check("숫자가 아닌 ID는 없는 주소", (await get("/api/profile/abc/card", "tok"))[0] == 404)
        got = await asyncio.gather(*[get(f"/api/profile/{i}/card", "tok") for i in range(1, 7)])
        check("한 번에 하나만 그림", most == 1 and all(g[0] == 200 for g in got), most)

    print("[3] 진짜 카드 → WebP, 업적은 판정 안 함")
    seen = {}

    async def fake_collect(member, *, evaluate_achievements=True):
        seen["evaluate"] = evaluate_achievements
        return {}

    async def fake_avatar(member):
        return None

    async def fake_render(data, avatar=None):
        out = io.BytesIO()
        Image.new("RGB", (1000, 630), (40, 20, 60)).save(out, format="PNG")
        return out.getvalue()

    keep = profile_service.collect, profile_service.avatar_for, profile_card.render_card
    profile_service.collect, profile_service.avatar_for, profile_card.render_card = fake_collect, fake_avatar, fake_render
    try:
        webp = await profile_web.make_card(Member(1))
    finally:
        profile_service.collect, profile_service.avatar_for, profile_card.render_card = keep
    check("업적 판정을 끄고 모음", seen.get("evaluate") is False)
    with Image.open(io.BytesIO(webp)) as im:
        check("WebP 1000×630", (im.format, im.size) == ("WEBP", (1000, 630)), (im.format, im.size))


asyncio.run(main())
print("\n" + ("❌ 실패: " + ", ".join(failed) if failed else "✅ 전부 통과"))
sys.exit(1 if failed else 0)
