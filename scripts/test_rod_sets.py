"""🎣 낚시대 세트 구매 검증 (2026-12-07). DB·디스코드 없이 돌아가요.

지갑(`coin_wallet`)과 낚시 저장소(`fishing_store`)를 메모리 가짜로 바꿔 끼워요.

확인하는 것:
  1) N세트 = 코인 N×ROD_PRICE 차감 · 내구도 N×ROD_DURABILITY 지급
  2) 코인이 모자라면 아무것도 안 바뀐다(지급 뒤 환불) + "몇 세트까지" 안내
  3) 세트 수가 0·음수·최대 초과여도 1~ROD_SETS_MAX로 막힌다
  4) 소형은 sets를 줘도 늘 1개
  5) ⭐ 추천 = (오늘 남은 횟수 − 가진 내구도)를 세트로 올림, 맨 위에 온다
  6) 세트 고르기 창: 1~ROD_SETS_MAX가 빠짐없이 한 번씩, 25개 한도 안
  7) 상점 act_buy_rod가 큰 낚시대는 창을 띄우고 바로 사지 않는다
"""
import asyncio
import os
import sys

BOT_DIR = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, BOT_DIR)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB_NAME"] = "agwi_rodsets_test"
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import cogs.fishing as fishing  # noqa: E402
from utils.fish_data import (  # noqa: E402
    ROD_DURABILITY, ROD_PRICE, SMALL_ROD_DURABILITY, SMALL_ROD_PRICE,
)

failures = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + detail) if detail else ''}")
    if not ok:
        failures.append(label)


# ── 메모리 가짜 ────────────────────────────────────────────────────────
class FakeWallet:
    def __init__(self):
        self.bal, self.log = {}, []

    async def get_balance(self, uid):
        return self.bal.get(uid, 0)

    async def spend(self, uid, amount, *, reason=""):
        if self.bal.get(uid, 0) < amount:
            return False
        self.bal[uid] -= amount
        self.log.append((uid, amount, reason))
        return True


class FakeStore:
    def __init__(self):
        self.rod, self.quota = {}, {}

    async def rod_state(self, uid):
        return self.rod.get(uid, 0), False

    async def buy_rod(self, uid, d):
        self.rod[uid] = self.rod.get(uid, 0) + d
        return True

    async def refund_rod(self, uid, d):
        self.rod[uid] = self.rod.get(uid, 0) - d

    async def cast_quota(self, uid):
        return self.quota.get(uid, (0, 20))


W, S = FakeWallet(), FakeStore()
fishing.coin_wallet = W
fishing.fishing_store = S
run = asyncio.run
U = 1

print("\n[1] N세트 구매")
W.bal[U] = 100
ok, msg = run(fishing.purchase_rod(U, sets=7))
check("7세트 성공", ok, msg.splitlines()[0])
check("코인 70 차감", W.bal[U] == 100 - ROD_PRICE * 7, f"남은 {W.bal[U]}")
check("내구도 70 지급", S.rod[U] == ROD_DURABILITY * 7, f"{S.rod[U]}")
check("기록은 한 줄·note 낚시대", W.log[-1] == (U, ROD_PRICE * 7, fishing.ROD_NOTE))
check("안내에 세트·횟수가 보인다", "7세트" in msg and f"**{ROD_DURABILITY * 7}번**" in msg)

print("\n[2] 코인 부족")
before_rod, before_bal = S.rod[U], W.bal[U]   # 30코인
ok, msg = run(fishing.purchase_rod(U, sets=5))
check("실패", not ok)
check("내구도 그대로(환불됨)", S.rod[U] == before_rod)
check("코인 그대로", W.bal[U] == before_bal)
check("몇 세트까지 되는지 알려준다", f"**{before_bal // ROD_PRICE}세트**" in msg, msg)

print("\n[3] 세트 수 범위")
W.bal[U], S.rod[U] = 10_000, 0
run(fishing.purchase_rod(U, sets=0))
check("0 → 1세트", S.rod[U] == ROD_DURABILITY, f"{S.rod[U]}")
S.rod[U] = 0
run(fishing.purchase_rod(U, sets=-3))
check("음수 → 1세트(내구도가 깎이지 않음)", S.rod[U] == ROD_DURABILITY, f"{S.rod[U]}")
S.rod[U] = 0
run(fishing.purchase_rod(U, sets=999))
check(f"999 → {fishing.ROD_SETS_MAX}세트",
      S.rod[U] == ROD_DURABILITY * fishing.ROD_SETS_MAX, f"{S.rod[U]}")

print("\n[4] 소형은 늘 1개")
S.rod[U], W.bal[U] = 0, 100
run(fishing.purchase_rod(U, small=True, sets=5))
check("소형 내구도 1개분", S.rod[U] == SMALL_ROD_DURABILITY)
check("소형 값 1개분", W.bal[U] == 100 - SMALL_ROD_PRICE)


async def _prompt(uid):
    return await fishing.rod_sets_prompt(uid)


print("\n[5][6] 추천과 고르기 창")
S.rod[U], S.quota[U] = 0, (0, 70)
content, view = run(_prompt(U))
opts = view._select.options
check("⭐ 추천 7세트가 맨 위", opts[0].value == "7" and "⭐" in opts[0].label, opts[0].label)
vals = sorted(int(o.value) for o in opts)
check("1~최대가 한 번씩", vals == list(range(1, fishing.ROD_SETS_MAX + 1)), str(vals))
check("선택지 25개 이하", len(opts) <= 25)
check("안내에 오늘 남은 횟수", "**70번**" in content, content)

S.rod[U], S.quota[U] = 15, (20, 70)       # 남은 50 − 가진 15 = 35 → 4세트
_, view = run(_prompt(U))
check("가진 내구도를 빼고 올림 → 4세트", view._select.options[0].value == "4",
      view._select.options[0].label)

S.rod[U], S.quota[U] = 80, (0, 70)        # 이미 넉넉
content, view = run(_prompt(U))
check("넉넉하면 추천 없음", "⭐" not in view._select.options[0].label)
check("넉넉하면 '이미 있어요' 안내", "이미 있어요" in content)

S.rod[U], S.quota[U] = 0, (0, 200)        # 추천이 최대를 넘으면 최대에서 멈춤
_, view = run(_prompt(U))
check("추천은 최대 세트에서 멈춘다",
      view._select.options[0].value == str(fishing.ROD_SETS_MAX))

print("\n[7] 상점은 큰 낚시대에 창을 띄운다")
src = open(os.path.join(BOT_DIR, "cogs/akgui_shop.py"), encoding="utf-8").read()
body = src.split("async def act_buy_rod")[1].split("\nasync def ")[0]
check("act_buy_rod가 rod_sets_prompt를 부른다", "rod_sets_prompt(" in body)
check("ack가 여전히 먼저", body.index("await ack(") < body.index("rod_sets_prompt("))
fsrc = open(os.path.join(BOT_DIR, "cogs/fishing.py"), encoding="utf-8").read()
buy_body = fsrc.split("class BuyRodView")[1].split("async def buy_small")[0]
check("낚시대 없음 버튼도 창을 띄운다", "rod_sets_prompt(" in buy_body)

print()
if failures:
    print(f"❌ {len(failures)}개 실패: {failures}")
    sys.exit(1)
print("✅ 전부 통과")
