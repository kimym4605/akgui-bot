"""😴 숙면방 자동 퇴장 테스트 (2026-12-15).

⚠️ MONGODB_DB_NAME을 `agwi_sleep_test`로 덮어써서 **프로덕션 DB는 건드리지 않아요.**
[1] 저장: 숙면방끼리 옮겨도 처음 시각 유지, 나가면 지움, due는 cutoff 이전만
[2] 입·퇴장 리스너: 들어오면 기록, 나가면 지움, 봇은 무시, 숙면방 아닌 방끼리는 무시
[3] 2시간 지난 사람만 내보내고, 이미 나간 사람은 기록만 지움
[4] 켜질 때 맞추기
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
os.environ["MONGODB_DB_NAME"] = "agwi_sleep_test"

from utils import sleep_room_store  # noqa: E402
from utils.pokemon_store import _db  # noqa: E402

assert _db.name == "agwi_sleep_test", _db.name

from cogs import sleep_room  # noqa: E402

failures: list[str] = []


def check(name, ok, detail=""):
    print(f"  {'✅' if ok else '❌'} {name}" + ("" if ok else f" — {detail}"))
    if not ok:
        failures.append(name)


class Ch:
    def __init__(self, cid, name, members=()):
        self.id, self.name, self.members = cid, name, list(members)


class VS:
    def __init__(self, ch, mute=False, deaf=False, stream=False, video=False):
        self.channel = ch
        self.self_mute, self.self_deaf, self.self_stream, self.self_video = mute, deaf, stream, video


SLEEP, SLEEP2, CHAT = Ch(1, "😴 숙면방"), Ch(2, "숙면방 2"), Ch(3, "🗣️ 수다")


class Msg:
    def __init__(self, channel):
        self.id, self.channel = 777, channel


class Member:
    def __init__(self, uid, ch=None, bot=False, mute=False, dm_ok=True):
        self.id, self.bot = uid, bot
        self.voice = VS(ch, mute=mute) if ch else None
        self.guild = None
        self.moved = "안 옮김"
        self.dm_ok = dm_ok
        self.dms = []
        self.mention = f"<@{uid}>"

    async def move_to(self, ch, reason=None):
        self.moved = ch
        self.voice = VS(ch) if ch else None

    async def send(self, text, **kw):
        if not self.dm_ok:
            import discord
            raise discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "dm closed")
        self.dms.append(text)
        return Msg(type("DM", (), {"id": 5})())


class Guild:
    def __init__(self, members, voice_channels):
        self.id = 9
        self.members = {m.id: m for m in members}
        self.voice_channels = voice_channels
        for m in members:
            m.guild = self

    def get_member(self, uid):
        return self.members.get(uid)


class Bot:
    def __init__(self, guild):
        self.guild = guild
        self.guilds = [guild]

    def get_guild(self, gid):
        return self.guild if gid == self.guild.id else None

    def get_partial_messageable(self, cid):
        bot = self

        class PM:
            def get_partial_message(self, mid):
                class P:
                    async def edit(self, content=None, view=None):
                        bot.edits.append(content)
                return P()
        return PM()

    edits: list = []


async def main():
    col = _db["sleep_room"]
    col.delete_many({})

    print("[1] 저장")
    old = datetime.now(timezone.utc) - timedelta(hours=3)
    await sleep_room_store.joined(10, 9, 1, since=old)
    await sleep_room_store.joined(10, 9, 2)          # 숙면방끼리 옮김
    doc = col.find_one({"_id": 10})
    since = doc["since"].replace(tzinfo=timezone.utc)
    check("옮겨도 처음 시각 유지", abs((since - old).total_seconds()) < 1, str(since))
    check("채널은 새 방", doc["channel_id"] == 2)
    await sleep_room_store.joined(11, 9, 1)
    due = await sleep_room_store.due(datetime.now(timezone.utc) - timedelta(hours=2))
    check("due는 2시간 넘은 사람만", [d["_id"] for d in due] == [10], str(due))
    await sleep_room_store.left(10)
    check("나가면 지움", col.find_one({"_id": 10}) is None)
    col.delete_many({})

    print("[2] 리스너")
    a, b = Member(20), Member(21, bot=True)
    g = Guild([a, b], [])
    cog = sleep_room.SleepRoom(Bot(g))
    await cog.on_voice_state_update(a, VS(None), VS(SLEEP))
    check("들어오면 기록", col.find_one({"_id": 20}) is not None)
    await cog.on_voice_state_update(b, VS(None), VS(SLEEP))
    check("봇은 무시", col.find_one({"_id": 21}) is None)
    await cog.on_voice_state_update(a, VS(SLEEP), VS(CHAT))
    check("다른 방으로 가면 지움", col.find_one({"_id": 20}) is None)
    await cog.on_voice_state_update(a, VS(None), VS(CHAT))
    check("숙면방 아닌 방은 기록 안 함", col.find_one({"_id": 20}) is None)
    col.delete_many({})

    print("[3] 2시간 지나면 퇴장")
    long_, short, gone = Member(30, SLEEP), Member(31, SLEEP), Member(32, CHAT)
    g = Guild([long_, short, gone], [])
    cog = sleep_room.SleepRoom(Bot(g))
    three = datetime.now(timezone.utc) - timedelta(hours=3)
    await sleep_room_store.joined(30, 9, 1, since=three)
    await sleep_room_store.joined(31, 9, 1)
    await sleep_room_store.joined(32, 9, 1, since=three)
    await cog._kick_due()
    check("2시간 넘은 사람 내보냄", long_.moved is None, str(long_.moved))
    check("아직인 사람은 그대로", short.moved == "안 옮김")
    check("이미 나간 사람은 안 건드림", gone.moved == "안 옮김")
    check("기록 정리(30·32 지움, 31 남음)", sorted(d["_id"] for d in col.find()) == [31],
          str(list(col.find())))
    col.delete_many({})

    print("[4] 켜질 때 맞추기")
    here = Member(40, SLEEP)
    SLEEP.members = [here, Member(41, SLEEP, bot=True)]
    g = Guild([here], [SLEEP, CHAT])
    await sleep_room_store.joined(40, 9, 1, since=three)   # 재시작 전부터 있던 사람
    await sleep_room_store.joined(42, 9, 1)                 # 재시작 사이에 나간 사람
    cog = sleep_room.SleepRoom(Bot(g))
    await cog._sync_on_start()
    ids = sorted(d["_id"] for d in col.find())
    check("있는 사람만 남고 봇·나간 사람은 없음", ids == [40], str(ids))
    since = col.find_one({"_id": 40})["since"].replace(tzinfo=timezone.utc)
    check("재시작 전 시각 유지", abs((since - three).total_seconds()) < 1)
    col.delete_many({})

    print("[5] 🌙 다른 방에서 잠든 사람")
    w = _db["sleep_watch"]
    w.delete_many({})
    q = sleep_room.is_quiet
    check("마이크 끔 = 조용", q(VS(CHAT, mute=True)))
    check("헤드셋 끔 = 조용", q(VS(CHAT, deaf=True)))
    check("마이크 켬 = 아님", not q(VS(CHAT)))
    check("화면 공유 중 = 아님", not q(VS(CHAT, mute=True, stream=True)))
    check("숙면방 안 = 아님", not q(VS(SLEEP, mute=True)))

    sleeper = Member(50, CHAT, mute=True)
    g = Guild([sleeper], [CHAT, SLEEP])
    bot = Bot(g)
    bot.edits = []
    cog = sleep_room.SleepRoom(bot)
    await cog.on_voice_state_update(sleeper, VS(CHAT), VS(CHAT, mute=True))
    check("마이크 끄면 기록", w.find_one({"_id": 50}) is not None)
    await cog._ask_due()
    check("3시간 전엔 안 물어봄", not sleeper.dms)
    w.update_one({"_id": 50}, {"$set": {"since": datetime.now(timezone.utc) - timedelta(hours=3, minutes=1)}})
    await cog._ask_due()
    check("3시간 지나면 DM", len(sleeper.dms) == 1 and "아직 계세요" in sleeper.dms[0], str(sleeper.dms))
    check("asked_at 기록", w.find_one({"_id": 50})["asked_at"] is not None)
    await cog._ask_due()
    check("두 번 안 물어봄", len(sleeper.dms) == 1)
    await cog._move_due()
    check("10분 전엔 안 옮김", sleeper.moved == "안 옮김")
    w.update_one({"_id": 50}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    await cog._move_due()
    check("대답 없으면 숙면방으로", sleeper.moved is SLEEP, str(sleeper.moved))
    check("기록 지움", w.find_one({"_id": 50}) is None)
    check("확인 메시지 고침", bot.edits and "숙면방으로 옮겼어요" in bot.edits[-1], str(bot.edits))

    print("[6] 🌙 깨어 있으면")
    awake = Member(60, CHAT, mute=True)
    g = Guild([awake], [CHAT, SLEEP])
    bot = Bot(g)
    bot.edits = []
    cog = sleep_room.SleepRoom(bot)
    await sleep_room_store.watch_start(60, 9)
    w.update_one({"_id": 60}, {"$set": {"since": datetime.now(timezone.utc) - timedelta(hours=4)}})
    await cog._ask_due()
    awake.voice = VS(CHAT)                         # 마이크 켬
    await cog.on_voice_state_update(awake, VS(CHAT, mute=True), VS(CHAT))
    check("마이크 켜면 기록 지움", w.find_one({"_id": 60}) is None)
    check("확인 메시지 '확인됐어요'로", bot.edits and "확인됐어요" in bot.edits[-1], str(bot.edits))
    w.update_one({"_id": 60}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=20)}})
    await cog._move_due()
    check("안 옮김", awake.moved == "안 옮김")
    # ✅ 아직 있어요 → 다시 3시간
    await sleep_room_store.watch_start(61, 9)
    w.update_one({"_id": 61}, {"$set": {"since": datetime.now(timezone.utc) - timedelta(hours=4),
                                        "asked_at": datetime.now(timezone.utc)}})
    doc = await sleep_room_store.watch_snooze(61)
    after = w.find_one({"_id": 61})
    fresh = datetime.now(timezone.utc) - after["since"].replace(tzinfo=timezone.utc) < timedelta(minutes=1)
    check("아직 있어요 → 처음부터", doc is not None and after["asked_at"] is None and fresh, str(after))
    check("없는 문서 snooze는 None", await sleep_room_store.watch_snooze(999) is None)

    print("[7] 🌙 DM 막힌 사람은 통화방 채팅")
    sent = []

    class TalkCh(Ch):
        async def send(self, text, **kw):
            sent.append(text)
            return Msg(self)
    room = TalkCh(4, "🎲 일탈게임방")
    closed = Member(70, room, mute=True, dm_ok=False)
    g = Guild([closed], [room, SLEEP])
    cog = sleep_room.SleepRoom(Bot(g))
    await sleep_room_store.watch_start(70, 9)
    w.update_one({"_id": 70}, {"$set": {"since": datetime.now(timezone.utc) - timedelta(hours=4)}})
    await cog._ask_due()
    check("채널에 멘션으로", sent and sent[0].startswith("<@70>"), str(sent))
    check("메시지 위치 기록", w.find_one({"_id": 70})["ask_channel"] == 4)
    w.delete_many({})


if __name__ == "__main__":
    asyncio.run(main())
    print()
    print("❌ 실패: " + ", ".join(failures) if failures else "✅ 전부 통과")
    sys.exit(1 if failures else 0)
