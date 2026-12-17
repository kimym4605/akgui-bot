# -*- coding: utf-8 -*-
"""🔫 무기 칭호(`utils/weapon_titles.py`) 검증. DB·API·디스코드 없이 돌아요.

    python scripts/test_weapon_titles.py

  [1] 칭호 고르기 — 서버 평균 2배↑ · 묶음 10킬↑ · 전체 30킬↑ · 배수 가장 큰 하나
  [2] 모으기 — 20판씩 · 등록자만 사람별 · 서버는 전원
  [3] 역할 맞추기 — 이름 정확히 일치 · 없으면 만들기 · 바뀐 사람 빼기 · 🚨 위치는 안 건드림
  [4] 보여주기 — /전적 한 줄 · 프로필 카드 배지(그려지는지) · 주간 🔫 무기왕
"""
import asyncio
import os
import sys
from collections import Counter

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_weapon_titles_test"

from utils import weapon_titles as wt  # noqa: E402

# 🪪 이름→puuid 조회도 가짜로(2026-12-17) — 이 테스트는 DB 없이 돌아요.
wt.match_store.puuids_for_keys_sync = lambda keys: {}

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail else ''}")
    if not ok:
        failures.append(label)


# 서버: 밴달 40% · 팬텀 20% · 오퍼 5% · 셰리프 5% · 스킬 10% · 고스트 10% · 스펙터 10%
SERVER = Counter({"밴달": 400, "팬텀": 200, "오퍼레이터": 50, "셰리프": 50, "스킬": 100, "고스트": 100, "스펙터": 100})

print("[1] 칭호 고르기")
t = wt.pick_title(Counter({"오퍼레이터": 15, "밴달": 25}), SERVER)          # 오퍼 37.5% = 7.5배
check("오퍼 37.5% (서버 5%) → 오퍼 장인", t and t["key"] == "operator" and round(t["ratio"], 1) == 7.5, t)
check("   └ 칭호 이름", wt.role_name("operator") == "🎯 오퍼 장인")
check("전체 킬이 30 미만이면 없음", wt.pick_title(Counter({"오퍼레이터": 15, "밴달": 10}), SERVER) is None)
check("그 묶음 10킬 미만이면 없음 (비중이 높아도)",
      wt.pick_title(Counter({"오퍼레이터": 9, "밴달": 21}), SERVER) is None)
check("서버 평균 2배 미만이면 없음 (밴달 70% = 1.75배)",
      wt.pick_title(Counter({"밴달": 70, "팬텀": 30}), SERVER) is None)
t = wt.pick_title(Counter({"밴달": 85, "스펙터": 15}), SERVER)               # 밴달 2.1배 · 스펙터 1.5배
check("밴달 85% (2.1배) → 밴달 장인", t and t["key"] == "vandal", t)
t = wt.pick_title(Counter({"셰리프": 20, "오퍼레이터": 15, "밴달": 65}), SERVER)   # 셰리프 4배 · 오퍼 3배
check("둘 다 넘으면 배수 큰 쪽 (셰리프 4배 > 오퍼 3배)", t and t["key"] == "sheriff", t)
t = wt.pick_title(Counter({"마샬": 6, "아웃로": 6, "밴달": 28}), SERVER | Counter({"마샬": 10, "아웃로": 10}))
check("묶음은 합쳐 셈 (마샬 6 + 아웃로 6 = 저격수 12킬)", t and t["key"] == "sniper" and t["kills"] == 12, t)
check("묶음 없는 무기(워든·가디언)는 칭호 후보 아님",
      wt.pick_title(Counter({"워든": 40}), SERVER | Counter({"워든": 10})) is None)
check("서버 기록이 없으면 없음", wt.pick_title(Counter({"오퍼레이터": 40}), Counter()) is None)
check("무기 이름 → 묶음", wt.group_of("오퍼레이터") == "operator" and wt.group_of("스킬") == "ability"
      and wt.group_of("워든") is None)


print("\n[2] 모으기")


def match(mid, me_weapons, other_weapons=("밴달",)):
    """me(KR1)와 상대 b1. me의 킬마다 무기 이름(영어)을 붙여요."""
    en = {v: k for k, v in wt.match_highlights.WEAPON_KO.items()}
    players = [{"puuid": "me", "name": "Me", "tag": "KR1", "team": "Red"},
               {"puuid": "b1", "name": "Bee", "tag": "0", "team": "Blue"}]
    kills = [{"round": 0, "killer_puuid": "me", "victim_puuid": "b1", "damage_weapon_name": en.get(w, w)}
             for w in me_weapons]
    kills += [{"round": 0, "killer_puuid": "b1", "victim_puuid": "me", "damage_weapon_name": en.get(w, w)}
              for w in other_weapons]
    return {"metadata": {"mode_id": "competitive", "matchid": mid}, "players": {"all_players": players},
            "rounds": [{}], "kills": kills}


class FakeCol:
    def __init__(self, docs):
        self.docs, self.q = docs, None

    def find(self, q, proj=None):
        self.q = q
        return iter(self.docs)


docs = [{"summary": {**match(f"m{i}", ["Operator", "Vandal"]), "kills": None}} for i in range(45)]
batches = []


def fake_details(batch):
    batches.append(len(batch))
    return [match(m["metadata"]["matchid"], ["오퍼레이터", "밴달"]) for m in batch]


wt.match_store._matches = FakeCol(docs)
wt.match_store._with_details_sync = fake_details
from datetime import datetime, timezone  # noqa: E402

server, people = wt.collect_sync({"me#kr1"}, datetime(2026, 12, 1, tzinfo=timezone.utc))
check(f"🚨 {wt.BATCH}판씩 상세를 푼다", batches == [20, 20, 5], batches)
check("서버 = 전원 킬 (me 90 + 상대 45)", sum(server.values()) == 135, server)
check("사람별은 등록자만", set(people) == {"me#kr1"} and people["me#kr1"]["오퍼레이터"] == 45, people)
check("라운드제 모드만 조회", "deathmatch" not in wt.match_store._matches.q["mode"]["$in"])
_, grouped = wt.collect_sync({"me#kr1"}, datetime(2026, 12, 1, tzinfo=timezone.utc), per_group=True)
check("per_group이면 묶음 키로", grouped["me#kr1"]["operator"] == 45, grouped)


print("\n[3] 역할 맞추기")


class Role:
    def __init__(self, name, guild):
        self.name, self.guild, self.edits = name, guild, []

    @property
    def members(self):
        return [m for m in self.guild.members_ if self in m.roles]

    async def edit(self, **kw):              # 🚨 불리면 안 돼요
        self.edits.append(kw)


class Member:
    def __init__(self, uid):
        self.id, self.roles = uid, []

    async def add_roles(self, role, reason=None):
        self.roles.append(role)

    async def remove_roles(self, role, reason=None):
        self.roles.remove(role)


class Guild:
    id = 1
    name = "test"

    def __init__(self):
        self.members_ = [Member(i) for i in (1, 2, 3)]
        self.roles = []
        self.created = []

    def get_member(self, uid):
        return next((m for m in self.members_ if m.id == uid), None)

    async def create_role(self, name, **kw):
        r = Role(name, self)
        self.roles.append(r)
        self.created.append((name, kw))
        return r


g = Guild()
old = Role("🤠 셰리프 장인", g)
g.roles.append(old)
g.members_[2].roles.append(old)                        # 3번은 원래 셰리프 장인
res = asyncio.run(wt.sync_roles(g, {1: "operator", 2: "operator", 3: "sniper"}))
names = {m.id: [r.name for r in m.roles] for m in g.members_}
check("오퍼 장인 1·2번, 저격수 3번", names == {1: ["🎯 오퍼 장인"], 2: ["🎯 오퍼 장인"], 3: ["🔭 저격수"]}, names)
check("칭호 바뀐 사람의 옛 역할은 뺀다 (셰리프 → 저격수)", res["removed"] == 1, res)
check("없던 역할만 만든다 (오퍼·저격수 2개, 아무도 없는 칭호는 안 만듦)", res["created"] == 2
      and {n for n, _ in g.created} == {"🎯 오퍼 장인", "🔭 저격수"}, g.created)
check("만들 때 색·띄우기 없음", all(kw.get("hoist") is False and "color" not in kw for _, kw in g.created), g.created)
check("🚨 역할 위치·설정은 안 건드림", all(not r.edits for r in g.roles))
res2 = asyncio.run(wt.sync_roles(g, {1: "operator", 2: "operator", 3: "sniper"}))
check("두 번 돌려도 그대로 (추가·제거 0)", res2 == {"added": 0, "removed": 0, "created": 0}, res2)
asyncio.run(wt.sync_roles(g, {}))
check("칭호가 다 없어지면 역할만 빼고 역할 자체는 둔다", all(not m.roles for m in g.members_) and len(g.roles) == 3)


print("\n[4] 보여주기")
line = wt.title_line({"key": "operator", "kills": 42, "share": 0.31, "ratio": 6.7})
check("/전적 한 줄", line == "🏷️ 무기 칭호 **🎯 오퍼 장인** · 42킬 (31%, 서버 평균의 6.7배)", line)
check("칭호 없으면 None", wt.title_line(None) is None and wt.title_line({"key": "없는키"}) is None)

from utils import profile_card  # noqa: E402

base = {"name": "테스트", "title": None, "tier": None, "coin": 10, "record": {"wins": 0, "losses": 0},
        "voice": {}, "fishing": {}, "riot_id": "아주아주긴이름의플레이어#KR1",
        "achievements": 3, "achievements_total": 58, "attendance": 10, "attendance_streak": 2,
        "valorant": {"matches": 20, "kd": 1.2, "winRate": 55, "wins": 11, "losses": 9, "hs": 25, "adr": 150,
                     "agents": ["Jett"], "recent": [True, False]}}
png0 = asyncio.run(profile_card.render_card(base))
png1 = asyncio.run(profile_card.render_card({**base, "weapon_title": "샷건 문지기"}))
check("프로필 카드: 배지 있을 때도 그려진다", bool(png1) and png1[:4] == b"\x89PNG")
check("   └ 배지가 실제로 그림을 바꾼다", png0 != png1)
if png1:
    out = os.path.join(BOT_DIR, "..", "전적그림", "미리보기_무기칭호_프로필.png")
    try:
        with open(out, "wb") as f:
            f.write(png1)
        print("     미리보기:", os.path.abspath(out))
    except OSError:
        pass

from utils import week_records as wr  # noqa: E402


def T(**k):
    t = wr._empty()
    t.update(k)
    t["games"] = 1
    return t


tot = {"a": T(weapons=Counter({"operator": 12, "vandal": 30})), "b": T(weapons=Counter({"operator": 4, "vandal": 50})),
       "c": T(weapons=Counter({"shotgun": 3}))}
r = wr.rank(tot)
check("무기왕: 묶음마다 1등, 5킬 미만은 없음 (오퍼 a · 밴달 b · 샷건 3킬 빠짐)",
      [(gk, k, n) for gk, k, n in r["weapons"]] == [("operator", "a", 12), ("vandal", "b", 50)], r["weapons"])
lines = wr.field_lines({**r, "first_kills": [], "clutches": [], "aces": [], "spike": [],
                        "weapons": [("operator", 7, 12), ("vandal", 8, 50)]})
check("무기왕 칸", lines[-1] == ("🔫 무기왕", "🎯 오퍼 · <@7> **12킬**\n🔥 밴달 · <@8> **50킬**"), lines[-1])

print("\n" + "=" * 50)
if failures:
    print(f"❌ 실패 {len(failures)}건")
    for f_ in failures:
        print(f"   - {f_}")
    sys.exit(1)
print("✅ 무기 칭호 전부 정상")
