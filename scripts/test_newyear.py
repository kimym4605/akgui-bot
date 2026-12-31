"""🧧 새해 복주머니 테스트 — 테스트 DB에만 쓰고, 디스코드에는 접속하지 않아요."""
import asyncio
import io
import os
import random
import sys
import types
from collections import Counter
from datetime import timedelta

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))
TEST_DB = "agwi_newyear_test"
os.environ["MONGODB_DB_NAME"] = TEST_DB

import discord  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from cogs import newyear as cog_mod  # noqa: E402
from utils import coin_wallet, newyear as ny, newyear_art  # noqa: E402
from utils.balodle_data import AGENTS  # noqa: E402
from utils.pokemon_store import _db  # noqa: E402
from utils.profile_card import _font  # noqa: E402

assert _db.name == TEST_DB, f"🚨 운영 DB({_db.name})에 붙었어요 - 중단"

failed = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


def clean():
    for c in ("newyear_2027", "trainers", "coin_reset_backup", "coin_log"):
        _db[c].delete_many({})


class FakeInteraction:
    def __init__(self, uid, channel_error=None, room=True):
        self.user = types.SimpleNamespace(id=uid, display_name=f"악귀{uid}", mention=f"<@{uid}>")
        self.public, self.private = [], []

        async def pub(content=None, **kw):
            if channel_error:
                raise channel_error
            self.public.append((content, kw))
            return types.SimpleNamespace(jump_url="https://discord.com/x")

        async def priv(content=None, **kw):
            self.private.append((content, kw))
        async def wrong(*a, **kw):
            raise AssertionError("패널 채널에 올렸어요")
        # room=False면 운세 방이 없는 상황 → 누른 채널로
        self.channel = types.SimpleNamespace(send=wrong if room else pub)
        self.client = types.SimpleNamespace(
            get_channel=lambda cid: types.SimpleNamespace(send=pub) if room and cid == cog_mod.CARD_CHANNEL_ID else None)
        self.followup = types.SimpleNamespace(send=priv)


def at(when):
    """cog가 보는 '지금'을 바꿔요."""
    cog_mod.datetime = types.SimpleNamespace(now=lambda tz=None: when)


def test_roll():
    print("\n[1] 운세·세뱃돈 뽑기")
    rng = random.Random(1)
    rows = [ny.roll(rng) for _ in range(20000)]
    coins = Counter(r["coins"] for r in rows)
    mean = sum(r["coins"] for r in rows) / len(rows)
    check("비율 합이 100", sum(ny.COINS.values()) == 100 and sum(g[1] for g in ny.GRADES) == 100)
    check("세뱃돈 3~10코인", set(coins) == set(range(3, 11)))
    check(f"세뱃돈 평균 {mean:.2f}", 5.0 < mean < 5.6)
    check("총운 5종이 다 나옴", len({r["grade"] for r in rows}) == len(ny.GRADES))
    check("별은 1~5", all(1 <= n <= 5 for r in rows for n in r["stars"].values()))
    bad = [m for m in {r["map"] for r in rows} if m in ("사격장", "기초 훈련") or m.startswith("난투")]
    check("실제 맵만", not bad, str(bad))
    check("요원 그림이 다 있음", all(os.path.exists(f"assets/valorant/agents/{k}.webp") for k in AGENTS))


def test_fit():
    print("\n[2] 카드 칸에 글이 다 들어가는지 (…로 안 잘림)")
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    for label, items, size, width in (("조심할 것", ny.CAUTIONS, 25, 316 - 32), ("무기", ny.WEAPONS, 25, 236 - 32),
                                      ("맵", ny.MAPS, 25, 236 - 32), ("한마디", [f"“{s}”" for s in ny.SAYINGS], 24, 800)):
        long = [t for t in items if d.textlength(t, font=_font("bold", size)) > width]
        check(label, not long, str(long))


async def test_store():
    print("\n[3] 한 사람 한 번만")
    clean()
    res = await asyncio.gather(*(ny.open_bag(1) for _ in range(12)))      # 연타
    check("12번 연타해도 처음은 한 번", sum(r[1] for r in res) == 1)
    check("코인도 한 번만 지급", sum(r[2] is not None for r in res) == 1)
    doc = await ny.get(1)
    check("지갑 = 세뱃돈", await coin_wallet.get_balance(1) == doc["coins"])
    logs = list(_db["coin_log"].find({"to": "1"}))
    check("코인 기록 1건", len(logs) == 1 and logs[0]["note"] == ny.COIN_NOTE)
    check("다시 열어도 같은 운세", (await ny.open_bag(1))[0]["saying"] == doc["saying"])

    print("\n[4] 지급이 실패하면 다음에 받음")
    real = coin_wallet.add

    async def boom(*a, **k):
        raise RuntimeError("DB 끊김")
    coin_wallet.add = boom
    try:
        await ny.open_bag(2)
        raised = False
    except RuntimeError:
        raised = True
    finally:
        coin_wallet.add = real
    check("실패가 위로 올라옴", raised)
    check("paid가 되돌아감", (await ny.get(2))["paid"] is False)
    doc, first, balance = await ny.open_bag(2)
    check("다시 누르면 받음", not first and balance == doc["coins"])


async def test_screen():
    print("\n[5] 화면")
    clean()
    mid = ny.START + timedelta(hours=5)
    at(mid)
    it = FakeInteraction(10)
    await cog_mod.open_for(it)
    check("운세 방에 카드 1개", len(it.public) == 1 and "file" in it.public[0][1])
    check("본인에게도 카드와 링크", "file" in it.private[0][1] and "https://discord.com/x" in it.private[0][0])
    alone = FakeInteraction(14, room=False)
    await cog_mod.open_for(alone)
    check("운세 방이 없으면 누른 채널에", len(alone.public) == 1)
    kw = it.public[0][1]
    check("무음 + 멘션 알림 없음", kw["silent"] is True and kw["allowed_mentions"].users is False)
    check("'나도 열기' 버튼", kw["view"].to_components()[0]["components"][0]["custom_id"] == "akgui:ny27:open:me")
    check("본인에게 잔액", it.private[0][1]["ephemeral"] and "지금" in it.private[0][0])
    it2 = FakeInteraction(10)
    await cog_mod.open_for(it2)
    check("다시 누르면 채널엔 안 올라감", not it2.public and "file" in it2.private[0][1])
    err = discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "x")
    it3 = FakeInteraction(11, channel_error=err)
    await cog_mod.open_for(it3)
    check("채널에 못 올려도 본인은 받음", "file" in it3.private[0][1] and await coin_wallet.get_balance(11) > 0)

    at(ny.END)
    late, again = FakeInteraction(12), FakeInteraction(10)
    await cog_mod.open_for(late)
    await cog_mod.open_for(again)
    check("끝난 뒤 새로 열기는 안 됨", await ny.get(12) is None and not late.public)
    check("끝난 뒤에도 내 운세는 다시 봄", "file" in again.private[0][1])
    check("마지막 1초까지는 열림", ny.is_open(ny.END - timedelta(seconds=1)))

    real = newyear_art.fortune_card

    async def none(*a):
        return None
    newyear_art.fortune_card = none
    at(mid)
    it4 = FakeInteraction(13)
    await cog_mod.open_for(it4)
    newyear_art.fortune_card = real
    check("그림이 안 되면 글로", "총운" in it4.public[0][0] and "file" not in it4.public[0][1])


async def test_goal():
    print("\n[6] 새해 목표")
    check("복주머니를 안 열면 저장 안 됨", await ny.set_goal(99, "x") is False)
    await ny.set_goal(10, "다이아 가기")
    await ny.set_goal(10, "불멸 가기")
    await ny.set_goal(11, "일찍 자기")
    check("고치면 바뀜", (await ny.get(10))["goal"] == "불멸 가기")
    check("12/31 전에는 안 보냄", await ny.due_goals(ny.REMIND_FROM - timedelta(minutes=1)) == [])
    now = ny.REMIND_FROM + timedelta(hours=20)
    sent = []

    class User:
        def __init__(self, uid):
            self.uid = uid

        async def send(self, text, **kw):
            if self.uid == 11:
                raise discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "x")
            sent.append((self.uid, text))
    fake = types.SimpleNamespace(bot=types.SimpleNamespace(get_user=User))
    n = await cog_mod.NewYear.remind_once(fake, now)
    check("목표 적은 사람에게 DM", n == 1 and sent[0][0] == 10 and "불멸 가기" in sent[0][1])
    await cog_mod.NewYear.remind_once(fake, now + timedelta(days=1))
    check("두 번 보내지 않음", len(sent) == 1)
    check("막힌 사람은 다음 날 다시 시도", len(await ny.due_goals(now)) == 1)
    check("1/8부터는 안 보냄", await ny.due_goals(ny.REMIND_UNTIL) == [])


async def test_notice():
    print("\n[8] 10시 공지")
    clean()
    posted, broken = [], {"send": False, "art": False}

    class Channel:
        async def send(self, text, **kw):
            if broken["send"]:
                raise RuntimeError("디스코드 오류")
            posted.append((text, kw))
            return types.SimpleNamespace(id=1)

        async def fetch_message(self, mid):
            if broken["art"]:
                raise RuntimeError("없음")

            async def to_file():
                return "그림"
            return types.SimpleNamespace(attachments=[types.SimpleNamespace(to_file=to_file)])
    fake = types.SimpleNamespace(bot=types.SimpleNamespace(get_channel=lambda cid: Channel()))
    run = lambda when: cog_mod.NewYear.notice_once(fake, when)  # noqa: E731
    await run(ny.NOTICE_FROM - timedelta(seconds=1))
    check("10시 전에는 안 올림", not posted)
    await run(ny.NOTICE_UNTIL)
    check("밤 9시가 지나면 안 올림", not posted)
    broken["send"] = True
    try:
        await run(ny.NOTICE_FROM)
    except RuntimeError:
        pass
    broken["send"] = False
    results = await asyncio.gather(*(run(ny.NOTICE_FROM) for _ in range(5)))
    check("실패하면 다시 해서 올림, 여러 번 불려도 한 번만", len(posted) == 1 and sum(results) == 1)
    text, kw = posted[0]
    check("@everyone 알림이 울림", text.startswith("@everyone") and kw["allowed_mentions"].everyone is True
          and not kw.get("silent"))
    check("그림이 붙고 2000자 안", kw["file"] == "그림" and len(text) < 2000)
    clean()
    broken["art"] = True
    await run(ny.NOTICE_FROM)
    check("그림이 없어도 글은 올림", len(posted) == 2 and "file" not in posted[1][1])


async def test_art():
    print("\n[7] 그림")
    panel = await newyear_art.panel_card()
    check("패널 그림", panel and Image.open(io.BytesIO(panel)).size == (1000, 360))
    cog_mod.panel_embed(True)
    doc = ny.roll(random.Random(3))
    for name in ("악", "아주아주아주긴닉네임을가진악귀입니다정말로길어요", "🎀꾸밈🎀", "🔥"):
        check(f"카드: {name}", await newyear_art.fortune_card(doc, name) is not None)


async def main():
    test_roll()
    test_fit()
    try:
        await test_store()
        await test_screen()
        await test_goal()
        await test_art()
        await test_notice()
    finally:
        clean()
    print("\n" + ("❌ 실패: " + ", ".join(failed) if failed else "✅ 전부 통과"))
    sys.exit(1 if failed else 0)


asyncio.run(main())
