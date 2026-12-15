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
    def __init__(self, ch):
        self.channel = ch


SLEEP, SLEEP2, CHAT = Ch(1, "😴 숙면방"), Ch(2, "숙면방 2"), Ch(3, "🗣️ 수다")


class Member:
    def __init__(self, uid, ch=None, bot=False):
        self.id, self.bot = uid, bot
        self.voice = VS(ch) if ch else None
        self.guild = None
        self.moved = "안 옮김"

    async def move_to(self, ch, reason=None):
        self.moved = ch
        self.voice = None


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


if __name__ == "__main__":
    asyncio.run(main())
    print()
    print("❌ 실패: " + ", ".join(failures) if failures else "✅ 전부 통과")
    sys.exit(1 if failures else 0)
