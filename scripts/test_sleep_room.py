"""😴 숙면방 자동 퇴장 테스트 (2026-12-15).

⚠️ MONGODB_DB_NAME을 `agwi_sleep_test`로 덮어써서 **프로덕션 DB는 건드리지 않아요.**
[1] 저장: 숙면방끼리 옮겨도 처음 시각 유지, 나가면 지움, due는 cutoff 이전만
[2] 입·퇴장 리스너: 들어오면 기록, 나가면 지움, 봇은 무시, 숙면방 아닌 방끼리는 무시
[3] 2시간 지난 사람만 내보내고, 이미 나간 사람은 기록만 지움
[4] 켜질 때 맞추기
[5]~[10] 🌙 잠든 사람 알리기(2026-12-21): 거르기, 대답 없으면 옮김, 깨어 있으면, DM 막힘, 켜질 때, 패널
[7b] 📺 화면 공유·카메라 켠 채 잠든 사람도 신고됨, 저절로 꺼지는 건 깨어 있음으로 안 셈(2026-12-22)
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

sent: list = []


class TalkCh(Ch):
    """채팅을 보낼 수 있는 통화방."""
    async def send(self, text, **kw):
        sent.append(text)
        return Msg(self)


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
        self.display_name = f"사람{uid}"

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
            async def send(self, embed=None, **kw):     # 🗂️ 행정반 신고 기록 채널
                bot.logs.append((cid, embed))
                return Msg(type("LC", (), {"id": cid})())

            def get_partial_message(self, mid):
                class P:
                    async def edit(self, content=None, view=None, embed=None):
                        if embed is not None:
                            bot.log_edits.append(embed)
                        else:
                            bot.edits.append(content)
                return P()
        return PM()

    edits: list = []
    logs: list = []
    log_edits: list = []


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

    print("[5] 🌙 잠든 것 같아요 — 신고 거르기")
    w = _db["sleep_watch"]
    w.delete_many({})
    room = TalkCh(3, "🗣️ 수다")
    other = TalkCh(4, "🎲 일탈게임방")
    rep, sleeper, far, botm = Member(80, room), Member(81, room), Member(82, other), Member(83, room, bot=True)
    nobody = Member(84)
    g = Guild([rep, sleeper, far, botm, nobody], [room, other, SLEEP])
    cog = sleep_room.SleepRoom(Bot(g))
    r = await cog._report(rep, botm)
    check("봇은 안 됨", "봇" in r, r)
    r = await cog._report(rep, rep)
    check("본인은 안 됨", "본인" in r, r)
    r = await cog._report(nobody, sleeper)
    check("신고자가 통화방에 없으면 안 됨", "통화방에 들어가" in r, r)
    r = await cog._report(rep, far)
    check("다른 방 사람은 안 됨", "같은 통화방에 없어요" in r, r)
    check("걸러진 신고는 기록 없음", w.count_documents({}) == 0, str(list(w.find())))

    print("[6] 🌙 신고 → 대답 없으면 숙면방")
    bot = Bot(g)
    bot.edits = []
    cog = sleep_room.SleepRoom(bot)
    r = await cog._report(rep, sleeper)
    check("DM 보냄", len(sleeper.dms) == 1 and "아직 계세요" in sleeper.dms[0], str(sleeper.dms))
    check("신고자 이름은 DM에 없음", "80" not in sleeper.dms[0] and "같이 있는 분" in sleeper.dms[0])
    check("신고자에게 안내", "확인 메시지를 보냈어요" in r, r)
    doc = w.find_one({"_id": 81})
    check("기록(방·신고자·asked_at)", doc and doc["channel_id"] == 3 and doc["reporter_id"] == 80
          and doc["asked_at"] is not None, str(doc))
    r = await cog._report(rep, sleeper)
    check("두 번째 신고는 '이미 물어보는 중'", "이미" in r and len(sleeper.dms) == 1, r)
    await cog._move_due()
    check("10분 전엔 안 옮김", sleeper.moved == "안 옮김")
    w.update_one({"_id": 81}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    await cog._move_due()
    check("대답 없으면 숙면방으로", sleeper.moved is SLEEP, str(sleeper.moved))
    check("기록 지움", w.find_one({"_id": 81}) is None)
    check("확인 메시지 고침", bot.edits and "숙면방으로 옮겼어요" in bot.edits[-1], str(bot.edits))

    print("[7] 🌙 깨어 있으면")
    a1, a2, a3, a4 = Member(90, room), Member(91, room), Member(92, room), Member(93, room)
    g = Guild([rep, a1, a2, a3, a4], [room, other, SLEEP])
    rep.voice = VS(room)
    bot = Bot(g)
    bot.edits = []
    cog = sleep_room.SleepRoom(bot)
    # ✅ 누름
    await cog._report(rep, a1)
    doc = await sleep_room_store.watch_awake(90, datetime.now(timezone.utc) + sleep_room.AWAKE_COOLDOWN)
    after = w.find_one({"_id": 90})
    check("✅ → 확인 대기 끝, 30분 쿨다운", doc is not None and after["asked_at"] is None
          and after.get("cooldown_until") is not None, str(after))
    check("✅ 두 번은 None", await sleep_room_store.watch_awake(90, datetime.now(timezone.utc)) is None)
    r = await cog._report(rep, a1)
    check("쿨다운 중엔 다시 신고 못 함", "방금 깨어 있다고" in r and len(a1.dms) == 1, r)
    w.update_one({"_id": 90}, {"$set": {"cooldown_until": datetime.now(timezone.utc) - timedelta(minutes=1)}})
    r = await cog._report(rep, a1)
    check("쿨다운 지나면 다시 신고됨", len(a1.dms) == 2, r)
    # 마이크를 만짐
    await cog._report(rep, a2)
    await cog.on_voice_state_update(a2, VS(room, mute=True), VS(room))
    after = w.find_one({"_id": 91})
    check("마이크 만지면 깨어 있음", after and after["asked_at"] is None, str(after))
    check("확인 메시지 '깨어 계신'", bot.edits and "깨어 계신" in bot.edits[-1], str(bot.edits))
    # 다른 방으로 감
    await cog._report(rep, a3)
    a3.voice = VS(other)
    await cog.on_voice_state_update(a3, VS(room), VS(other))
    check("다른 방으로 가면 취소", w.find_one({"_id": 92}) is None)
    # 마이크 안 만지고 같은 방(서버 쪽 변화만) → 그대로
    await cog._report(rep, a4)
    await cog.on_voice_state_update(a4, VS(room), VS(room))
    check("변화 없으면 그대로 기다림", w.find_one({"_id": 93})["asked_at"] is not None)
    w.update_one({"_id": 93}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    await cog._move_due()
    check("옮김", a4.moved is SLEEP and a1.moved == "안 옮김" and a3.moved == "안 옮김",
          f"{a4.moved} {a1.moved} {a3.moved}")
    w.delete_many({})

    print("[7b] 📺 화면 공유·카메라 켠 채 잠든 사람 (12/22 건의)")
    s_on, c_on, s_new = Member(94, room), Member(95, room), Member(96, room)
    s_on.voice = VS(room, stream=True)
    c_on.voice = VS(room, video=True)
    g = Guild([rep, s_on, c_on, s_new], [room, other, SLEEP])
    bot = Bot(g)
    bot.edits = []
    cog = sleep_room.SleepRoom(bot)
    r = await cog._report(rep, s_on)
    check("화면 공유 중이어도 신고됨", "확인 메시지를 보냈어요" in r and len(s_on.dms) == 1, r)
    r = await cog._report(rep, c_on)
    check("카메라 켜져 있어도 신고됨", "확인 메시지를 보냈어요" in r and len(c_on.dms) == 1, r)
    # 폰이 잠겨 화면 공유·카메라가 저절로 꺼짐 → 깨어 있는 걸로 안 봄
    await cog.on_voice_state_update(s_on, VS(room, stream=True), VS(room))
    await cog.on_voice_state_update(c_on, VS(room, video=True), VS(room))
    check("화면 공유·카메라 꺼지는 건 안 셈",
          w.find_one({"_id": 94})["asked_at"] is not None and w.find_one({"_id": 95})["asked_at"] is not None)
    # 기다리는 동안 화면 공유를 새로 켬 → 깨어 있음
    await cog._report(rep, s_new)
    await cog.on_voice_state_update(s_new, VS(room), VS(room, stream=True))
    check("화면 공유를 켜면 깨어 있음", w.find_one({"_id": 96})["asked_at"] is None)
    w.update_many({}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    w.update_one({"_id": 96}, {"$set": {"asked_at": None}})
    s_on.voice, c_on.voice = VS(room), VS(room)
    await cog._move_due()
    check("대답 없으면 둘 다 숙면방으로", s_on.moved is SLEEP and c_on.moved is SLEEP and s_new.moved == "안 옮김",
          f"{s_on.moved} {c_on.moved} {s_new.moved}")
    check("목록 표시", sleep_room._voice_tag(VS(room, mute=True, stream=True)) == "🔇 마이크 꺼짐 · 📺 화면 공유 중"
          and "📷 카메라 켜짐" in sleep_room._voice_tag(VS(room, video=True)))
    w.delete_many({})

    print("[8] 🌙 DM 막힌 사람 · 둘 다 실패")
    closed = Member(70, room, dm_ok=False)
    g = Guild([rep, closed], [room, SLEEP])
    cog = sleep_room.SleepRoom(Bot(g))
    sent.clear()
    r = await cog._report(rep, closed)
    check("채널에 멘션으로", sent and sent[0].startswith("<@70>"), str(sent))
    check("메시지 위치 기록", w.find_one({"_id": 70})["ask_channel"] == 3)
    check("신고자에게 '통화방 채팅에'", "통화방 채팅에" in r, r)
    class FailCh(Ch):
        async def send(self, text, **kw):   # 채널에도 못 보냄
            import discord
            raise discord.Forbidden(type("R", (), {"status": 403, "reason": "x"})(), "no perms")
    mute_room = FailCh(5, "🔇 막힌방")
    lost = Member(71, mute_room, dm_ok=False)
    rep2 = Member(72, mute_room)
    g = Guild([rep2, lost], [mute_room, SLEEP])
    cog = sleep_room.SleepRoom(Bot(g))
    r = await cog._report(rep2, lost)
    check("둘 다 실패해도 기록(10분 뒤 옮김)", w.find_one({"_id": 71})["asked_at"] is not None, r)
    check("신고자에게 '못 보냈어요'", "못 보냈어요" in r, r)

    print("[9] 켜질 때 신고 기록 맞추기")
    w.delete_many({})
    stay, gone2 = Member(95, room), Member(96, other)
    g = Guild([stay, gone2], [room, other, SLEEP])
    w.insert_many([
        {"_id": 95, "guild_id": 9, "channel_id": 3, "asked_at": datetime.now(timezone.utc)},
        {"_id": 96, "guild_id": 9, "channel_id": 3, "asked_at": datetime.now(timezone.utc)},  # 다른 방으로 감
        {"_id": 97, "guild_id": 9, "since": datetime.now(timezone.utc), "asked_at": None},     # 옛 '3시간' 문서
    ])
    cog = sleep_room.SleepRoom(Bot(g))
    await cog._sync_on_start()
    check("그 방에 남은 사람만 이어감", sorted(d["_id"] for d in w.find()) == [95], str(list(w.find())))
    w.delete_many({})

    print("[10] 🌙 패널 버튼 → 내 통화방 사람 목록")
    replies = []

    class Resp:
        async def send_message(self, text=None, view=None, ephemeral=False, **kw):
            replies.append((text, view))

        async def edit_message(self, content=None, view=None):
            replies.append((content, view))

    class Inter:
        def __init__(self, user, guild, cog):
            self.user, self.guild, self.response = user, guild, Resp()
            self.client = type("C", (), {"get_cog": lambda _s, n: cog})()

        async def edit_original_response(self, content=None, **kw):
            replies.append((content, None))

    vroom = TalkCh(6, "🗣️ 수다2")
    me, zz, aw, bt = Member(100, vroom), Member(101, vroom, mute=True), Member(102, vroom), Member(103, vroom, bot=True)
    vroom.members = [me, zz, aw, bt]
    alone_room = TalkCh(7, "혼자방")
    solo = Member(104, alone_room)
    alone_room.members = [solo]
    g = Guild([me, zz, aw, bt, solo], [vroom, alone_room, SLEEP])
    cog = sleep_room.SleepRoom(Bot(g))
    btn = sleep_room.SleepReportButton()
    await btn.callback(Inter(Member(105), g, cog))
    check("통화방 밖이면 안내", "통화방에 들어가" in replies[-1][0], str(replies[-1]))
    await btn.callback(Inter(solo, g, cog))
    check("혼자면 안내", "다른 사람이 없어요" in replies[-1][0], str(replies[-1]))
    await btn.callback(Inter(me, g, cog))
    view = replies[-1][1]
    opts = [(o.value, o.description) for o in view.select.options]
    check("목록 = 같은 방 사람(나·봇 빼고), 마이크 끈 사람 먼저",
          opts == [("101", "🔇 마이크 꺼짐"), ("102", "🎙️ 마이크 켜짐")], str(opts))
    view.select._values = ["101"]
    type(view.select).values = property(lambda self: self._values)
    await view._picked(Inter(me, g, cog))
    check("고르면 신고됨", len(zz.dms) == 1 and w.find_one({"_id": 101}) is not None, str(zz.dms))
    check("결과 안내", "확인 메시지를 보냈어요" in replies[-1][0], str(replies[-1]))
    e = sleep_room.panel_embed()
    check("패널 글", "잠든 사람" in e.title and "10분" in e.description)
    w.delete_many({})

    print("[11] 🗂️ 신고 이력 — DB + 행정반 글")
    reps = _db["sleep_reports"]
    reps.delete_many({})
    r1, s1, s2 = Member(110, vroom), Member(111, vroom, mute=True), Member(112, vroom)
    g = Guild([r1, s1, s2], [vroom, SLEEP])
    bot = Bot(g)
    bot.edits, bot.logs, bot.log_edits = [], [], []
    cog = sleep_room.SleepRoom(bot)
    await cog._report(r1, s1)
    doc = reps.find_one({"target_id": 111})
    check("DB에 신고 기록", bool(doc) and doc["reporter_id"] == 110 and doc["result"] is None
          and doc["delivered"] in ("DM", "채널") and doc["channel_name"] == "🗣️ 수다2", str(doc))
    check("행정반 채널에 글", len(bot.logs) == 1 and bot.logs[0][0] == sleep_room.LOG_CHANNEL_ID, str(bot.logs))
    emb = bot.logs[0][1]
    vals = {f.name: f.value for f in emb.fields}
    check("글: 알린 사람·대상·결과·7일 횟수", vals.get("알린 사람") == "<@110>" and vals.get("대상") == "<@111>"
          and "기다리는 중" in vals.get("결과", "") and "1번 알림" in vals.get("알린 사람의 최근 7일", ""), str(vals))
    check("글 위치 저장", reps.find_one({"_id": doc["_id"]}).get("log_message") == 777)
    check("감시 문서에 report_id", w.find_one({"_id": 111}).get("report_id") == doc["_id"])
    # 깨어 있음(마이크) → 결과 고침
    await cog.on_voice_state_update(s1, VS(vroom, mute=True), VS(vroom))
    check("결과 awake_voice", reps.find_one({"_id": doc["_id"]})["result"] == "awake_voice")
    v2 = {f.name: f.value for f in bot.log_edits[-1].fields}
    check("행정반 글 고침(깨어 있었음·깨어 있던 것 1번)", "깨어 있었음" in v2["결과"] and "**1번**" in v2["알린 사람의 최근 7일"], str(v2))
    # 옮김
    await cog._report(r1, s2)
    w.update_one({"_id": 112}, {"$set": {"asked_at": datetime.now(timezone.utc) - timedelta(minutes=11)}})
    await cog._move_due()
    d2 = reps.find_one({"target_id": 112})
    check("결과 moved", d2["result"] == "moved" and d2.get("done_at") is not None, str(d2))
    check("2번 알림으로 셈", "2번 알림" in {f.name: f.value for f in bot.log_edits[-1].fields}["알린 사람의 최근 7일"])
    # 취소(방을 나감)
    s3 = Member(113, vroom)
    g.members[113] = s3
    s3.guild = g
    await cog._report(r1, s3)
    s3.voice = None
    await cog.on_voice_state_update(s3, VS(vroom), VS(None))
    check("결과 cancelled", reps.find_one({"target_id": 113})["result"] == "cancelled")
    # 행정반 글이 실패해도 신고는 계속
    class BadBot(Bot):
        def get_partial_messageable(self, cid):
            raise RuntimeError("채널 없음")
    s4 = Member(114, vroom)
    g2 = Guild([r1, s4], [vroom, SLEEP])
    cog2 = sleep_room.SleepRoom(BadBot(g2))
    r = await cog2._report(r1, s4)
    check("행정반 실패해도 신고됨", "확인 메시지를 보냈어요" in r and w.find_one({"_id": 114}) is not None, r)
    # ✅ 버튼
    s5 = Member(115, vroom)
    g.members[115] = s5
    s5.guild = g
    await cog._report(r1, s5)

    class BtnResp:
        async def defer(self, **kw):
            pass

    class BtnInter:
        user = s5
        response = BtnResp()
        client = type("C", (), {"get_cog": lambda _s, n: cog})()

        async def edit_original_response(self, **kw):
            pass
    await sleep_room.StillHereButton(115).callback(BtnInter())
    check("✅ 버튼 → 결과 awake_button", reps.find_one({"target_id": 115})["result"] == "awake_button")
    reps.delete_many({})
    w.delete_many({})


if __name__ == "__main__":
    asyncio.run(main())
    print()
    print("❌ 실패: " + ", ".join(failures) if failures else "✅ 전부 통과")
    sys.exit(1 if failures else 0)
