"""📣 파티 구인 테스트 (2026-12-05).

⚠️ MONGODB_DB_NAME을 `agwi_party_test`로 덮어써서 **프로덕션 DB는 건드리지 않아요.**

[1] 저장소: 참가·중복·정원·빠지기·모집한 사람 못 빠짐·한 사람 한 글
[2] 마지막 자리를 동시에 눌러도 정원을 안 넘음
[3] 상태 바꾸기는 한 번만 (open→launching 경합)
[4] 만료 대상
[5] 모집 글 그림(임베드) 문구
[6] 영속 뷰 custom_id 고정
[7] launch: 방을 한 번만 열고, 음성방에 있던 사람은 옮기고 아닌 사람은 멘션
[8] launch 실패면 다시 open으로
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
# ★ 프로덕션 DB 보호: 반드시 .env 로드 '뒤에' 덮어써요.
os.environ["MONGODB_DB_NAME"] = "agwi_party_test"

import discord  # noqa: E402

from utils import party_store  # noqa: E402
from utils.pokemon_store import _db  # noqa: E402

assert _db.name == "agwi_party_test", f"테스트 DB가 아니에요: {_db.name}"

import cogs.party as party  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(f"  {'✅' if ok else '❌'} {name}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


HOST, A, B, C, D = 1001, 1002, 1003, 1004, 1005


async def store_tests():
    _db["party_posts"].delete_many({})
    print("[1] 저장소")
    doc = await party_store.create(1, 9, 8, HOST, "val_comp", 3, "골드 이상")
    check("만들면 모집한 사람이 첫 칸", doc["members"] == [HOST] and doc["status"] == "open")
    check("한 사람 한 글: host_open 잡힘", (await party_store.host_open(HOST)) is not None)
    d = await party_store.join(1, A)
    check("참가", d and d["members"] == [HOST, A])
    check("중복 참가 막힘", (await party_store.join(1, A)) is None)
    check("모집한 사람은 빠지기 못 함", (await party_store.leave(1, HOST)) is None)
    d = await party_store.leave(1, A)
    check("빠지기", d and d["members"] == [HOST])
    check("참가 안 한 사람 빠지기 = None", (await party_store.leave(1, B)) is None)
    await party_store.join(1, A)
    d = await party_store.join(1, B)
    check("정원 3 다 참", d and len(d["members"]) == 3)
    check("다 찬 뒤 참가 막힘", (await party_store.join(1, C)) is None)

    print("[2] 마지막 자리 동시 클릭")
    await party_store.create(2, 9, 8, 2001, "lol", 3, "")
    await party_store.join(2, A)
    results = await asyncio.gather(*(party_store.join(2, u) for u in (B, C, D, 2002, 2003)))
    got = [r for r in results if r]
    final = await party_store.get(2)
    check("한 명만 들어감", len(got) == 1 and len(final["members"]) == 3, f"{len(got)} / {final['members']}")

    print("[3] 상태 바꾸기 한 번만")
    r = await asyncio.gather(*(party_store.set_status(2, "open", "launching") for _ in range(4)))
    check("open→launching 성공은 하나", sum(1 for x in r if x) == 1)
    check("launching이면 참가 막힘", (await party_store.join(2, 3001)) is None)

    print("[4] 만료")
    await party_store.create(3, 9, 8, 3001, "etc", 4, "")
    _db["party_posts"].update_one({"_id": 3}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}})
    due = [x["_id"] for x in await party_store.due_expired()]
    check("지난 글만 만료 대상", due == [3], str(due))
    check("만료된 글은 host_open에 안 잡힘", (await party_store.host_open(3001)) is None)
    check("만료된 글 참가 막힘", (await party_store.join(3, A)) is None)


def embed_tests():
    print("[5] 모집 글")
    now = datetime.now(timezone.utc).replace(tzinfo=None)  # pymongo가 주는 모양(시간대 없음)
    doc = {"_id": 1, "game": "val_comp", "size": 5, "note": "마이크 필수", "members": [HOST, A],
           "status": "open", "expires_at": now + timedelta(minutes=30)}
    e = party.post_embed(doc)
    check("제목에 2/5", "(2/5)" in e.title, e.title)
    check("빈자리 3칸", e.description.count("빈자리") == 3)
    check("한마디 보임", "마이크 필수" in e.description)
    check("마감 시각 타임스탬프", "<t:" in e.description)
    e = party.post_embed({**doc, "status": "expired"})
    check("만료면 빈자리 없이", "빈자리" not in e.description and "끝났" in e.title)
    check("방 이름에 게임", party.room_name("lol", type("U", (), {"display_name": "쭈"})()) == "🎮쭈의 롤 파티")


def view_tests():
    print("[6] 영속 뷰")

    async def inner():
        cog = party.Party.__new__(party.Party)
        ids = {c.custom_id for c in party.PartyPostView(cog).children}
        check("모집 글 버튼 4개 고정 id",
              ids == {"akgui:party:join", "akgui:party:leave", "akgui:party:go", "akgui:party:close"}, str(ids))
        pv = party.PartyPanelView(cog)
        check("패널 버튼 고정 id", [c.custom_id for c in pv.children] == ["akgui:party:new"])
        check("timeout 없음", pv.timeout is None and party.PartyPostView(cog).timeout is None)
        # 🎯 일반전 패널(2026-12-15): ID가 따로이고, 설정 화면에 일반전이 미리 골라져요
        cv = party.PartyPanelView(cog, "val_casual")
        check("일반전 패널 id", [c.custom_id for c in cv.children] == ["akgui:party:new:val_casual"])
        all_ids = [party.panel_custom_id(p) for p in party.PANEL_PRESETS]
        check("패널 id 서로 다름", len(set(all_ids)) == len(all_ids), str(all_ids))
        sv = party.SetupView(cog, 1, "val_casual")
        picked = [o.value for o in sv.pick_game.options if o.default]
        check("일반전 미리 골라짐", sv.game == "val_casual" and picked == ["val_casual"], str(picked))
        check("기본 패널은 안 골라짐", party.SetupView(cog, 1).game is None)
        check("일반전 패널 제목", "일반전" in party.panel_embed("val_casual").title)
    asyncio.run(inner())


# ---- [7][8] launch 흉내 ------------------------------------------------------

class FakeVoice:
    def __init__(self, ch):
        self.channel = ch


class FakeMember:
    def __init__(self, uid, in_voice):
        self.id = uid
        self.display_name = f"u{uid}"
        self.mention = f"<@{uid}>"
        self.voice = FakeVoice(type("V", (), {"id": 777})()) if in_voice else None
        self.moved_to = None

    async def move_to(self, room, reason=None):
        self.moved_to = room
        self.voice = FakeVoice(room)


class FakeRoom:
    id = 555
    mention = "<#555>"


class FakeGuild:
    def __init__(self, members):
        self.members = {m.id: m for m in members}

    def get_member(self, uid):
        return self.members.get(uid)


class FakeMessage:
    def __init__(self, guild):
        self.guild = guild
        self.channel = self
        self.category = "CAT_PARTY"   # 모집 글 채널의 카테고리
        self.sent = []
        self.edits = []

    async def reply(self, text, **kw):
        self.sent.append(text)

    async def send(self, text, **kw):
        self.sent.append(text)

    async def edit(self, **kw):
        self.edits.append(kw)


class FakeEngine:
    def __init__(self, ok=True):
        self.calls = 0
        self.ok = ok

    async def open_party_room(self, guild, host, members, name, kind="rank", reason_channel=None,
                              category=None):
        self.calls += 1
        self.category = category
        await asyncio.sleep(0.05)
        return (FakeRoom(), True) if self.ok else (None, False)


async def launch_tests():
    print("[7] launch")
    _db["party_posts"].delete_many({})
    host, a, b = FakeMember(HOST, True), FakeMember(A, True), FakeMember(B, False)
    guild = FakeGuild([host, a, b])
    msg = FakeMessage(guild)
    eng = FakeEngine()
    party._engine_from = lambda bot: eng
    cog = party.Party.__new__(party.Party)
    cog.bot = None
    cog.post_view = None
    await party_store.create(10, 9, 8, HOST, "val_comp", 3, "")
    await party_store.join(10, A)
    doc = await party_store.join(10, B)
    await asyncio.gather(cog.launch(msg, doc), cog.launch(msg, doc))
    final = await party_store.get(10)
    check("방은 한 번만 열림", eng.calls == 1, str(eng.calls))
    check("상태 done + room_id", final["status"] == "done" and final["room_id"] == 555, str(final))
    check("음성방에 있던 사람은 옮김", host.moved_to is not None and a.moved_to is not None)
    check("음성방에 없던 사람은 멘션", msg.sent and "들어와 주세요: <@1003>" in msg.sent[0], str(msg.sent))
    check("완료 글은 버튼 없음", msg.edits and msg.edits[-1].get("view") is None)
    check("방은 모집 글 채널의 카테고리에", eng.category == "CAT_PARTY", str(eng.category))

    print("[8] 방 열기 실패")
    eng2 = FakeEngine(ok=False)
    party._engine_from = lambda bot: eng2
    await party_store.create(11, 9, 8, 4001, "lol", 2, "")
    doc = await party_store.join(11, 4002)
    guild2 = FakeGuild([FakeMember(4001, False), FakeMember(4002, False)])
    msg2 = FakeMessage(guild2)
    await cog.launch(msg2, doc)
    check("실패하면 다시 open", (await party_store.get(11))["status"] == "open")
    check("실패 안내", msg2.sent and "열지 못했어요" in msg2.sent[0])


async def main():
    await store_tests()
    embed_tests()
    await launch_tests()


if __name__ == "__main__":
    asyncio.run(main())
    view_tests()
    _db["party_posts"].delete_many({})
    print()
    print("❌ 실패: " + ", ".join(failures) if failures else "✅ 전부 통과")
    sys.exit(1 if failures else 0)
