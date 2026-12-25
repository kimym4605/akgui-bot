"""🚪 서버 나간 사람 알림 테스트 — DB·디스코드에 쓰지 않아요(명단·기록·채널 전부 가짜)."""
import asyncio
import os
import sys
import types
from datetime import datetime, timedelta, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

import discord  # noqa: E402

from cogs import member_leave as mod  # noqa: E402
from utils import member_leave as ml  # noqa: E402

failed = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if not cond else ""))
    if not cond:
        failed.append(name)


UTC = timezone.utc
NOW = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)
GUILD_ID, CHANNEL_ID = 999, mod.DEFAULT_CHANNEL_ID

# ── 1. 글 만들기 (디스코드 없이) ─────────────────────────────────────
print("\n[1] 있던 기간")
check("들어온 날과 일수", ml.stay_text(datetime(2026, 3, 1, 15, 0, tzinfo=UTC), NOW)
      == "2026-03-02에 들어와 **299일** 있었어요", ml.stay_text(datetime(2026, 3, 1, 15, 0, tzinfo=UTC), NOW))
check("DB에서 읽은 시각(시간대 없음)도 UTC로 봐요",
      ml.stay_text(datetime(2026, 3, 1, 15, 0), NOW).startswith("2026-03-02에"))
check("들어온 날 바로 나감", "바로 나갔어요" in ml.stay_text(NOW - timedelta(hours=1), NOW))
check("들어온 날을 모르면 그렇게 적어요", ml.stay_text(None, NOW) == "들어온 날을 몰라요")

print("\n[2] 역할")
check("역할이 없으면 '없음'", ml.roles_text([]) == "없음")
many = [f"역할{i}" for i in range(15)]
check("많으면 줄이고 남은 수를 적어요", ml.roles_text(many).endswith("외 3개"), ml.roles_text(many))
check("별표·밑줄이 서식으로 안 먹어요", ml.roles_text(["a*b_c"]) == "a\\*b\\_c", ml.roles_text(["a*b_c"]))

print("\n[3] 추방·차단 구분")
since = NOW - timedelta(seconds=30)
kick = {"kind": "kick", "target_id": 5, "at": NOW - timedelta(seconds=3), "by": "부방장", "reason": "도배"}
old_kick = {"kind": "kick", "target_id": 5, "at": NOW - timedelta(days=20), "by": "부방장", "reason": "예전"}
ban = {"kind": "ban", "target_id": 5, "at": NOW - timedelta(seconds=1), "by": "방장", "reason": None}
check("기록이 없으면 스스로 나감", ml.pick_reason([], 5, since) == ("leave", None, None))
check("방금 추방됐으면 추방", ml.pick_reason([kick], 5, since) == ("kick", "부방장", "도배"))
check("예전 추방 기록은 이번 일이 아니에요", ml.pick_reason([old_kick], 5, since)[0] == "leave")
check("다른 사람 기록은 안 봐요", ml.pick_reason([kick], 6, since)[0] == "leave")
check("둘 다 있으면 더 새 것", ml.pick_reason([kick, ban], 5, since)[0] == "ban")
check("시간대 없는 기준 시각도 돼요", ml.pick_reason([kick], "5", since.replace(tzinfo=None))[0] == "kick")

print("\n[4] 알림 글")
base = {"uid": "5", "name": "피츄*민영", "account": "swoori", "bot": False,
        "joined_at": datetime(2026, 3, 1, 15, 0, tzinfo=UTC), "roles": ["😈 악귀"],
        "kind": "leave", "by": None, "reason": None, "at": NOW, "offline": False}
c = ml.card(base, 59)
names = [n for n, _ in c["fields"]]
check("스스로 나감 제목", c["title"] == ml.TITLES["leave"])
check("별명은 서식 글자를 막고 계정 이름을 붙여요", c["description"] == "**피츄\\*민영** (`swoori`)", c["description"])
check("스스로 나갔으면 처리한 사람 칸이 없어요", "처리한 사람" not in names and "사유" not in names)
check("서버 인원 칸", ("서버 인원", "59명") in c["fields"])
check("꼬리말에 ID", c["footer"] == "ID 5")
c = ml.card({**base, "kind": "kick", "by": "부방장", "reason": None, "offline": True})
names = [n for n, _ in c["fields"]]
check("추방 제목·처리한 사람·사유", c["title"] == ml.TITLES["kick"]
      and ("처리한 사람", "부방장") in c["fields"] and ("사유", "적지 않음") in c["fields"])
check("인원을 모르면 칸을 뺘요", "서버 인원" not in names)
check("뒤늦게 알릴 땐 꼬리말에 적어요", "뒤늦게" in c["footer"])
c = ml.card({**base, "name": "swoori", "bot": True})
check("별명이 계정과 같으면 한 번만, 봇 표시", c["description"] == "**swoori** · 🤖 봇", c["description"])
check("모든 칸에 값이 있어요(빈 값은 디스코드가 거절)", all(v for _, v in ml.card(base)["fields"]))


# ── 2. cog 흐름 (가짜 서버) ──────────────────────────────────────────
class FakeRole:
    def __init__(self, name, default=False):
        self.name, self._default = name, default

    def is_default(self):
        return self._default


class FakeMember:
    def __init__(self, uid, nick="별명", account="acct", roles=("😈 악귀", "📆 출석 30일")):
        self.id, self.display_name, self.name, self.bot = uid, nick, account, False
        self.joined_at = datetime(2026, 3, 1, 15, 0, tzinfo=UTC)
        self.roles = [FakeRole("@everyone", True)] + [FakeRole(r) for r in roles]
        self.display_avatar = types.SimpleNamespace(url="https://cdn.example/a.png")
        self.guild = types.SimpleNamespace(id=GUILD_ID)


class FakeUser:
    """캐시에 없던 사람 — 계정 정보만 있어요."""
    def __init__(self, uid, account="acct", global_name="표시이름"):
        self.id, self.name, self.global_name, self.bot = uid, account, global_name, False


class FakeChannel:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    async def send(self, **kw):
        if self.error:
            raise self.error
        self.sent.append(kw)


class FakeAudit:
    def __init__(self, action, target_id, created_at, by="부방장", reason=None):
        self.action, self.created_at, self.reason = action, created_at, reason
        self.target = types.SimpleNamespace(id=target_id)
        self.user = types.SimpleNamespace(display_name=by)


def http_error(status=500):
    return discord.HTTPException(types.SimpleNamespace(status=status, reason="x"), "x")


def not_found():
    return discord.NotFound(types.SimpleNamespace(status=404, reason="Not Found"), "x")


class FakeGuild:
    def __init__(self, channel=None, audits=(), audit_error=None, members=(), gone_ids=(),
                 chunked=True, chunk_error=None):
        self.id, self.member_count = GUILD_ID, 59
        self.channel, self.audits, self.audit_error = channel, list(audits), audit_error
        self.members, self.gone_ids = list(members), set(gone_ids)
        self.chunked, self.chunk_error = chunked, chunk_error
        self.fetched = []

    def get_channel(self, cid):
        return self.channel if cid == CHANNEL_ID else None

    def audit_logs(self, *, limit, action):
        async def gen():
            if self.audit_error:
                raise self.audit_error
            for e in self.audits:
                if e.action == action:
                    yield e
        return gen()

    async def fetch_member(self, uid):
        self.fetched.append(uid)
        if uid in self.gone_ids:
            raise not_found()
        return object()

    async def chunk(self):
        if self.chunk_error:
            raise self.chunk_error
        self.chunked = True


def setup(guild, *, saved=None, gone=()):
    """가짜 저장소를 끼우고 cog를 만들어요. (cog, 불린 것들)"""
    calls = {"record": [], "forget": [], "remember": [], "sync": []}

    async def record(entry):
        calls["record"].append(entry)

    async def forget(uid):
        calls["forget"].append(str(uid))

    async def remember(snap):
        calls["remember"].append(snap)

    async def lookup(uid):
        return saved

    async def sync_roster(current):
        calls["sync"].append(current)
        return list(gone)

    for name, fn in (("record", record), ("forget", forget), ("remember", remember),
                     ("lookup", lookup), ("sync_roster", sync_roster)):
        setattr(ml, name, fn)
    mod.ops_alert.home_guild = lambda bot: guild
    mod.AUDIT_WAIT = 0
    mod.OFFLINE_GAP = 0
    return mod.MemberLeave(types.SimpleNamespace()), calls


def payload(user, guild_id=GUILD_ID):
    return types.SimpleNamespace(user=user, guild_id=guild_id)


def fields_of(embed):
    return {f.name: f.value for f in embed.fields}


async def main():
    print("\n[5] 나가는 순간 — 캐시에 있던 멤버")
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch))
    await cog.on_raw_member_remove(payload(FakeMember(5, "피츄민영", "swoori")))
    check("매니저방에 한 번 올려요", len(ch.sent) == 1, str(len(ch.sent)))
    kw = ch.sent[0]
    e = kw["embed"]
    check("무음·멘션 없음", kw.get("silent") is True and kw["allowed_mentions"].everyone is False
          and kw["allowed_mentions"].users is False)
    check("스스로 나감으로 적어요", e.title == ml.TITLES["leave"], e.title)
    check("별명과 계정", e.description == "**피츄민영** (`swoori`)", e.description)
    f = fields_of(e)
    check("역할은 높은 것부터, @everyone 없이", f["역할"] == "📆 출석 30일, 😈 악귀", f["역할"])
    check("있던 기간·서버 인원", "2026-03-02에 들어와" in f["있던 기간"] and f["서버 인원"] == "59명")
    check("프로필 사진", e.thumbnail.url == "https://cdn.example/a.png")
    check("올라간 뒤 기록하고 명단에서 지워요", len(calls["record"]) == 1 and calls["forget"] == ["5"])
    check("기록에 종류·시각", calls["record"][0]["kind"] == "leave" and calls["record"][0]["offline"] is False)

    print("\n[6] 추방·차단")
    now = datetime.now(UTC)
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch, audits=[
        FakeAudit(discord.AuditLogAction.kick, 5, now - timedelta(seconds=2), "부방장", "도배")]))
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    e = ch.sent[0]["embed"]
    f = fields_of(e)
    check("추방으로 적어요", e.title == ml.TITLES["kick"], e.title)
    check("처리한 사람·사유", f.get("처리한 사람") == "부방장" and f.get("사유") == "도배", str(f))
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch, audits=[
        FakeAudit(discord.AuditLogAction.ban, 5, now - timedelta(seconds=2), "방장"),
        FakeAudit(discord.AuditLogAction.kick, 5, now - timedelta(days=30), "부방장")]))
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    check("차단으로 적어요(예전 추방 기록은 무시)", ch.sent[0]["embed"].title == ml.TITLES["ban"])
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch, audit_error=http_error(403)))
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    check("감사 로그를 못 읽어도 알림은 가요", len(ch.sent) == 1 and ch.sent[0]["embed"].title == ml.TITLES["leave"])

    print("\n[7] 캐시에 없던 사람 — 명단에서 별명·역할을 꺼내요")
    ch = FakeChannel()
    saved = {"_id": "7", "name": "서버별명", "account": "old", "joined_at": datetime(2026, 9, 1, 0, 0),
             "roles": ["🔫 타격대"]}
    cog, calls = setup(FakeGuild(ch), saved=saved)
    await cog.on_raw_member_remove(payload(FakeUser(7, "acct7")))
    e = ch.sent[0]["embed"]
    f = fields_of(e)
    check("명단의 별명 + 지금 계정 이름", e.description == "**서버별명** (`acct7`)", e.description)
    check("명단의 역할·들어온 날", f["역할"] == "🔫 타격대" and "2026-09-01에 들어와" in f["있던 기간"], str(f))
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch), saved=None)
    await cog.on_raw_member_remove(payload(FakeUser(8, "acct8", "표시이름")))
    e = ch.sent[0]["embed"]
    check("명단에도 없으면 표시 이름으로", e.description == "**표시이름** (`acct8`)", e.description)
    check("그래도 칸은 채워요", fields_of(e)["역할"] == "없음" and fields_of(e)["있던 기간"] == "들어온 날을 몰라요")

    print("\n[8] 알리지 않는 경우")
    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch))
    await cog.on_raw_member_remove(payload(FakeMember(5), guild_id=12345))
    check("다른 서버 일은 무시", ch.sent == [] and calls["record"] == [])
    ch = FakeChannel(error=http_error())
    cog, calls = setup(FakeGuild(ch))
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    check("전송 실패면 기록도 명단 삭제도 안 해요(다음에 다시)", calls["record"] == [] and calls["forget"] == [])
    cog, calls = setup(FakeGuild(None))
    check("채널이 없으면 조용히 넘어가요", await cog.handle_leave(FakeGuild(None), FakeMember(5)) is False
          and calls["forget"] == [])

    print("\n[9] 봇이 못 본 사이 나간 사람")
    ch = FakeChannel()
    seen = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
    gone = [{"_id": "21", "name": "나간사람", "account": "left21", "roles": ["😈 악귀"],
             "joined_at": datetime(2026, 5, 1, 0, 0), "seen_at": seen},
            {"_id": "22", "name": "남은사람", "account": "stay22", "roles": [], "seen_at": seen}]
    guild = FakeGuild(ch, members=[FakeMember(1), FakeMember(2)], gone_ids={21})
    cog, calls = setup(guild, gone=gone)
    n = await cog.sync()
    check("명단을 지금 멤버로 맞춰요", len(calls["sync"]) == 1 and [m["_id"] for m in calls["sync"][0]] == ["1", "2"])
    check("정말 없는 사람만 알려요", n == 1 and len(ch.sent) == 1, f"n={n} sent={len(ch.sent)}")
    check("한 명씩 직접 확인했어요", guild.fetched == [21, 22], str(guild.fetched))
    e = ch.sent[0]["embed"]
    check("뒤늦게 알림 표시", "뒤늦게" in e.footer.text and e.description == "**나간사람** (`left21`)")
    check("확인된 사람만 명단에서 지워요", calls["forget"] == ["21"] and calls["record"][0]["offline"] is True)

    ch = FakeChannel()
    guild = FakeGuild(ch, members=[FakeMember(1)], gone_ids={21}, audits=[
        FakeAudit(discord.AuditLogAction.kick, 21, datetime.now(UTC) - timedelta(minutes=2), "부방장", "규칙 위반")])
    cog, calls = setup(guild, gone=gone[:1])
    await cog.sync()
    check("못 본 사이의 추방도 구분해요", ch.sent[0]["embed"].title == ml.TITLES["kick"])

    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch, members=[FakeMember(1)]), gone=[])
    check("처음 돌 때(명단이 비어 있음)는 아무도 안 알려요", await cog.sync() == 0 and ch.sent == [])

    ch = FakeChannel()
    guild = FakeGuild(ch, members=[FakeMember(1)], chunked=False, chunk_error=RuntimeError("x"))
    cog, calls = setup(guild, gone=gone)
    check("멤버 목록을 다 못 받았으면 비교하지 않아요", await cog.sync() == 0 and calls["sync"] == [] and ch.sent == [])

    ch = FakeChannel()
    cog, calls = setup(FakeGuild(ch, members=[]), gone=gone)
    check("멤버가 0명으로 보이면 비교하지 않아요", await cog.sync() == 0 and calls["sync"] == [])

    print("\n[10] 두 경로가 겹쳐도 한 번만")
    ch = FakeChannel()
    guild = FakeGuild(ch, members=[FakeMember(1)], gone_ids={5})
    cog, calls = setup(guild, gone=[{"_id": "5", "name": "별명", "account": "acct", "seen_at": seen}])
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    n = await cog.sync()
    check("방금 알린 사람은 명단 비교에서 건너뛰어요", n == 0 and len(ch.sent) == 1, f"n={n} sent={len(ch.sent)}")
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    check("같은 사람 이벤트가 또 와도 한 번", len(ch.sent) == 1)
    await cog.on_member_join(FakeMember(5))
    check("다시 들어오면 명단에 넣어요", len(calls["remember"]) == 1 and calls["remember"][0]["_id"] == "5")
    await cog.on_raw_member_remove(payload(FakeMember(5)))
    check("다시 들어왔다 나가면 또 알려요", len(ch.sent) == 2, str(len(ch.sent)))


asyncio.run(main())

print()
if failed:
    print(f"❌ 실패 {len(failed)}개: {failed}")
    sys.exit(1)
print("✅ 전부 통과")
