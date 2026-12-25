"""🤖 서버 주인 전용 자동 출석 테스트 — DB·디스코드에 쓰지 않아요(출석·미션·역할·DM 전부 가짜)."""
import asyncio
import os
import sys
import types

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

import discord  # noqa: E402

from cogs import auto_attend as mod  # noqa: E402

failed = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if not cond else ""))
    if not cond:
        failed.append(name)


OWNER, OTHER, GUILD = 111, 222, 999


def http_error(status=500):
    return discord.HTTPException(types.SimpleNamespace(status=status, reason="x"), "x")


def forbidden():
    return discord.Forbidden(types.SimpleNamespace(status=403, reason="Forbidden"), "x")


class FakeMember:
    def __init__(self, uid, tag=True, dm_error=None):
        self.id = uid
        self.primary_guild = types.SimpleNamespace(identity_enabled=tag, id=GUILD)
        self.dm_error = dm_error
        self.sent = []

    async def send(self, content, **kw):
        if self.dm_error:
            raise self.dm_error
        self.sent.append((content, kw))


class FakeGuild:
    def __init__(self, fetched=None, cached=None, fetch_error=None, owner_id=OWNER):
        self.id = GUILD
        self.owner_id = owner_id
        self._fetched, self._cached, self._fetch_error = fetched, cached, fetch_error
        self.fetch_calls = []

    async def fetch_member(self, uid):
        self.fetch_calls.append(uid)
        if self._fetch_error:
            raise self._fetch_error
        return self._fetched

    def get_member(self, uid):
        return self._cached


INFO = {"streak": 123, "attendance": 123, "coinGain": 4, "coin": 378,
        "usedProtect": False, "brokenPrev": 0}


async def run(guild, *, done_today=False, attend_ok=True, info=None, badge=None, role_error=False):
    """가짜를 끼우고 run_once를 한 번 돌려요. (결과, 불린 것들)"""
    calls = {"status": [], "attend": [], "mission": [], "role": []}

    async def status(uid):
        calls["status"].append(uid)
        return {"done_today": done_today}

    async def attend(uid, *, tag_bonus=False):
        calls["attend"].append((uid, tag_bonus))
        return attend_ok, dict(info or INFO)

    async def on_action(uid, key, channel=None, member=None):
        calls["mission"].append((uid, key, channel, member))

    async def sync_role(member, total):
        calls["role"].append((member.id, total))
        if role_error:
            raise RuntimeError("역할 실패")
        return badge

    old = (mod.attend_service.status, mod.attend_service.attend, mod.mission.on_action,
           mod.attend_tier.sync_role, mod.ops_alert.home_guild)
    mod.attend_service.status, mod.attend_service.attend = status, attend
    mod.mission.on_action, mod.attend_tier.sync_role = on_action, sync_role
    mod.ops_alert.home_guild = lambda bot: guild
    try:
        cog = mod.AutoAttend.__new__(mod.AutoAttend)   # __init__을 건너뛰어 루프를 안 켜요
        cog.bot = types.SimpleNamespace()
        result = await cog.run_once()
    finally:
        (mod.attend_service.status, mod.attend_service.attend, mod.mission.on_action,
         mod.attend_tier.sync_role, mod.ops_alert.home_guild) = old
    return result, calls


print("[1] 아직 출석 전이면 대신 출석")
me = FakeMember(OWNER)
g = FakeGuild(fetched=me)
result, calls = asyncio.run(run(g))
check("출석 정보를 돌려준다", result is not None and result["streak"] == 123)
check("서버 주인으로만 출석한다", calls["attend"] == [(OWNER, True)], str(calls["attend"]))
check("다른 사람은 건드리지 않는다", OTHER not in [c[0] for c in calls["attend"]] and g.fetch_calls == [OWNER])
check("출석 미션을 적립한다(알림 없이, 멤버와 함께)",
      calls["mission"] == [(OWNER, "attend_check", None, me)], str(calls["mission"]))
check("출석 메달 역할을 누적 일수로 맞춘다", calls["role"] == [(OWNER, 123)], str(calls["role"]))
check("DM 한 줄", len(me.sent) == 1 and "연속 **123일째**" in me.sent[0][0] and "+4개" in me.sent[0][0],
      str(me.sent))
check("DM은 알림 소리 없이", me.sent and me.sent[0][1].get("silent") is True)

print("[2] 할 일이 없을 때")
me = FakeMember(OWNER)
g = FakeGuild(fetched=me)
result, calls = asyncio.run(run(g, done_today=True))
check("이미 출석했으면 아무것도 안 한다",
      result is None and not calls["attend"] and not calls["mission"] and not me.sent and not g.fetch_calls)
me = FakeMember(OWNER)
result, calls = asyncio.run(run(FakeGuild(fetched=me), attend_ok=False))
check("그 찰나에 직접 출석했으면 미션·역할·DM 없음",
      result is None and not calls["mission"] and not calls["role"] and not me.sent)
result, calls = asyncio.run(run(None))
check("서버를 못 찾으면 조용히 끝", result is None and not calls["status"])

print("[3] 서버 주인을 못 찾을 때")
cached = FakeMember(OWNER, tag=False)
result, calls = asyncio.run(run(FakeGuild(cached=cached, fetch_error=http_error())))
check("조회가 실패하면 캐시로 대신한다", result is not None and len(cached.sent) == 1)
check("서버 태그를 안 달았으면 보너스 없이", calls["attend"] == [(OWNER, False)], str(calls["attend"]))
result, calls = asyncio.run(run(FakeGuild(fetch_error=http_error())))
check("캐시에도 없으면 출석을 미룬다(미션 배정이 틀어지지 않게)",
      result is None and not calls["attend"] and not calls["mission"])

print("[4] 곁가지가 실패해도 출석은 된다")
me = FakeMember(OWNER, dm_error=forbidden())
result, calls = asyncio.run(run(FakeGuild(fetched=me)))
check("DM이 막혀 있어도 출석", result is not None and calls["attend"] and calls["mission"])
me = FakeMember(OWNER)
result, calls = asyncio.run(run(FakeGuild(fetched=me), role_error=True))
check("역할 동기화가 터져도 출석·DM", result is not None and len(me.sent) == 1)

print("[5] DM 문구")
check("기본", "자동 출석 완료" in mod.receipt(INFO) and "보유 378개" in mod.receipt(INFO), mod.receipt(INFO))
check("메달이 올랐으면 알린다", "📆 출석 200일" in mod.receipt(INFO, "📆 출석 200일", "💠"))
check("메달이 안 올랐으면 메달 줄 없음", "메달" not in mod.receipt(INFO))
check("보호권을 썼으면 알린다", "보호권으로 메웠어요" in mod.receipt({**INFO, "usedProtect": True}))
broken = mod.receipt({**INFO, "streak": 1, "brokenPrev": 130})
check("끊겼으면 오늘 안에 살릴 수 있다고 알린다", "130일" in broken and "오늘 안에" in broken, broken)
me = FakeMember(OWNER)
asyncio.run(run(FakeGuild(fetched=me), badge="📆 출석 200일", info={**INFO, "attendance": 200}))
check("메달이 오른 날 DM에 메달 줄", me.sent and "출석 200일" in me.sent[0][0], str(me.sent))

print("[6] 도는 시각")
first = mod.RUN_AT[0]
check("첫 실행은 자정 직후(정각 아님)", (first.hour, first.minute) == (0, 0) and 0 < first.second <= 30,
      str(first))
check("전부 한국 시간", all(t.utcoffset().total_seconds() == 9 * 3600 for t in mod.RUN_AT))
check("놓쳤을 때 다시 보는 시각이 있다", len(mod.RUN_AT) >= 3 and len(set(mod.RUN_AT)) == len(mod.RUN_AT))

print("\n실패:" if failed else "\n전부 통과", *failed)
sys.exit(bool(failed))
