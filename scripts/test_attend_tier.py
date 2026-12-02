"""📆 출석 배지(utils/attend_tier.py) 테스트 — DB·디스코드 없이 가짜 객체로 돌려요.

    python scripts/test_attend_tier.py
"""
import asyncio
import os
import sys
from pathlib import Path

BOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BOT_DIR))
os.chdir(BOT_DIR)

import discord  # noqa: E402

from utils import attend_tier  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + detail) if detail else ''}")
    if not ok:
        failures.append(label)


print("1) 단계 계산")
check("6일은 배지 없음", attend_tier.tier_for(6) is None)
check("7일은 첫 단계", attend_tier.tier_for(7)[0] == 7)
check("29일도 첫 단계", attend_tier.tier_for(29)[0] == 7)
check("30일은 두 번째", attend_tier.tier_for(30)[0] == 30)
check("1000일은 맨 위", attend_tier.tier_for(1000)[0] == 365)
check("다음 단계: 0일 → 7일", attend_tier.next_tier(0)[0] == 7)
check("다음 단계: 30일 → 60일", attend_tier.next_tier(30)[0] == 60)
check("365일이면 다음 없음", attend_tier.next_tier(365) is None)
check("단계가 오름차순", [t[0] for t in attend_tier.TIERS] == sorted(t[0] for t in attend_tier.TIERS))
check("역할 이름이 겹치지 않음", len(attend_tier.ROLE_NAMES) == len(attend_tier.TIERS))
for _, _, key in attend_tier.TIERS:
    p = BOT_DIR / "config" / "attend_tier" / f"{key}.png"
    check(f"그림 {key}.png 있음 (256KB 이하)", p.is_file() and p.stat().st_size <= 256 * 1024,
          f"{p.stat().st_size // 1024}KB" if p.is_file() else "없음")


# ---- 가짜 디스코드 ----
class FakeRole:
    def __init__(self, name, position):
        self.name, self.position = name, position

    async def edit(self, position=None, reason=None):
        self.position = position


class FakeGuild:
    def __init__(self, names):
        self.id = 1
        self.roles = [FakeRole(n, i) for i, n in enumerate(names)]
        self.features = ["ROLE_ICONS"]
        self.created = []
        self.me = type("Me", (), {"top_role": FakeRole("봇", 99)})()

    async def create_role(self, **kw):
        role = FakeRole(kw["name"], 0)
        role.icon_given = "display_icon" in kw
        self.roles.append(role)
        self.created.append(role)
        return role


class FakeMember:
    def __init__(self, guild, names=()):
        self.guild = guild
        self.id = 7
        self.roles = [r for r in guild.roles if r.name in names]
        self.log = []

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)
        self.log.append(("-", role.name))

    async def add_roles(self, role, reason=None):
        self.roles.append(role)
        self.log.append(("+", role.name))


attend_tier.discord.utils.find = lambda pred, seq: next((x for x in seq if pred(x)), None)

print("2) 역할 동기화")
g = FakeGuild(["@everyone", "😈 악귀", "타격대", "감시자", "잼민이"])
m = FakeMember(g)
check("6일이면 아무것도 안 붙음", asyncio.run(attend_tier.sync_role(m, 6)) is None and not m.roles)
got = asyncio.run(attend_tier.sync_role(m, 7))
check("7일이면 첫 메달을 붙이고 이름을 돌려줌", got == "📆 출석 7일", str(got))
check("없던 역할을 아이콘과 함께 만듦", len(g.created) == 1 and g.created[0].icon_given)
anchor = max(r.position for r in g.roles if r.name in ("타격대", "감시자"))
check("포지션 역할 바로 위로 옮김", g.created[0].position == anchor + 1,
      f"{g.created[0].position} vs {anchor + 1}")
check("같은 단계면 다시 붙이지 않음(None)", asyncio.run(attend_tier.sync_role(m, 8)) is None)
check("역할을 또 만들지 않음", len(g.created) == 1)
got = asyncio.run(attend_tier.sync_role(m, 30))
names = [r.name for r in m.roles if r.name in attend_tier.ROLE_NAMES]
check("30일이면 업그레이드", got == "📆 출석 30일" and names == ["📆 출석 30일"], str(names))
check("낮은 메달을 먼저 뗌", m.log[-2:] == [("-", "📆 출석 7일"), ("+", "📆 출석 30일")], str(m.log))

m2 = FakeMember(g, names=["📆 출석 7일", "📆 출석 30일"])   # 실패로 두 개 달린 경우
asyncio.run(attend_tier.sync_role(m2, 40))
check("두 개 달려 있으면 맞는 하나만 남김",
      [r.name for r in m2.roles if r.name in attend_tier.ROLE_NAMES] == ["📆 출석 30일"])

print()
if failures:
    print(f"❌ 실패 {len(failures)}건: {failures}")
    sys.exit(1)
print("✅ 출석 배지 테스트 전부 통과")
