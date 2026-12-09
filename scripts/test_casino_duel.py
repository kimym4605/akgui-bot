# -*- coding: utf-8 -*-
"""⚔️ 블랙잭 대결(`utils/casino_duel.py`) 테스트 — DB·디스코드 없이 가짜로 돌려요.

    python scripts/test_casino_duel.py

보는 것: 배당(수수료 10%) · 차례 번갈기 · 상대가 스탠드하면 혼자 계속 · 버스트 즉시 패배 ·
21 자동 스탠드 · 무승부 반환 · 차례 시간 초과 = 자동 스탠드 · 도전 취소/시간 초과 환불 · 남의 차례 막기.
"""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import discord  # noqa: E402

from utils import casino_duel as duel  # noqa: E402

failed: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {name}" + (f" - {detail}" if detail and not ok else ""))
    if not ok:
        failed.append(name)


# ── 가짜들 ──
wallet: list[tuple[int, int, str]] = []          # (user, amount, reason)


async def _add(uid, amount, reason=""):
    wallet.append((uid, amount, reason))
    return 100


async def _no_art(*a, **k):
    return None


duel.coin_wallet.add = _add
duel.casino_art.blackjack_card = _no_art


def user(uid: int, name: str):
    return SimpleNamespace(id=uid, name=name, display_name=name, mention=f"<@{uid}>", bot=False)


class FakeResponse:
    def __init__(self):
        self.sent = []

    async def defer(self, **k):
        pass

    async def send_message(self, *a, **k):
        self.sent.append((a, k))


class FakeInteraction:
    def __init__(self, u):
        self.user = u
        self.response = FakeResponse()
        self.edits = []
        self.type = None

    async def edit_original_response(self, **k):
        self.edits.append(k)


A, B, C = user(1, "도전자"), user(2, "수락자"), user(3, "구경꾼")


def game(deck_draws: list[int], a_hand, b_hand) -> duel.DuelView:
    """덱은 뒤에서 뽑아요. 시작 패를 직접 넣고, 이후 뽑을 카드를 순서대로 줘요."""
    v = duel.DuelView(A, B, 10, deck=[9] * 8)
    v.hands = [list(a_hand), list(b_hand)]
    v.stood = [False, False]
    v.turn = 0
    v.deck = list(reversed(deck_draws))
    return v


async def press(v: duel.DuelView, who, hit: bool):
    it = FakeInteraction(who)
    if await v.interaction_check(it):
        await (v.hit if hit else v.stand).callback(it)
    return it


async def main():
    print("⚔️ 배당")
    check("10코인씩 → 이긴 사람 18코인", duel.prize(10) == 18)
    check("5코인씩 → 9코인", duel.prize(5) == 9)
    check("판정: 버스트·크기·같음", duel.judge([10, 9], [10, 8]) == 1 and duel.judge([10, 5, 9], [2, 3]) == -1
          and duel.judge([10, 7], [9, 8]) == 0)

    print("⚔️ 진행")
    wallet.clear()
    v = game([2, 3, 9], a_hand=[10, 5], b_hand=[10, 6])
    await press(v, A, True)                         # A 17
    check("히트하면 차례가 상대로 넘어간다", v.turn == 1 and v.hands[0] == [10, 5, 2])
    it = await press(v, A, True)
    check("🚨 남의 차례엔 못 누른다", v.hands[0] == [10, 5, 2] and it.response.sent)
    it = await press(v, C, True)
    check("🚨 구경꾼은 못 누른다", it.response.sent and len(v.hands[1]) == 2)
    await press(v, B, True)                         # B 19
    await press(v, A, False)                        # A 스탠드 17
    check("상대가 스탠드하면 남은 사람이 계속한다", v.turn == 1 and v.stood == [True, False])
    await press(v, B, True)                         # B 19 + 9 = 28 버스트
    check("버스트하면 바로 끝나고 상대가 이긴다", v.done and wallet == [(1, 18, "도박 대결")], str(wallet))

    wallet.clear()
    v = game([], a_hand=[10, 7], b_hand=[9, 8])
    await press(v, A, False)
    await press(v, B, False)
    check("둘 다 스탠드 · 같은 점수 = 둘 다 판돈 반환",
          v.done and sorted(wallet) == [(1, 10, "도박 대결 무승부"), (2, 10, "도박 대결 무승부")], str(wallet))

    wallet.clear()
    v = game([4], a_hand=[10, 7], b_hand=[10, 8])
    await press(v, A, True)                         # A 21 → 자동 스탠드
    check("21이 되면 자동 스탠드, 상대 차례", v.stood[0] and v.turn == 1 and not v.done)
    await press(v, B, False)
    check("21 vs 18 → 도전자 승리", v.done and wallet == [(1, 18, "도박 대결")], str(wallet))

    print("⚔️ 시간 초과")
    wallet.clear()
    duel.TURN_SECONDS = 0.05
    v = game([], a_hand=[10, 9], b_hand=[10, 7])
    v._arm_timer()
    await asyncio.sleep(0.12)                        # A 자동 스탠드 → B 차례 → B도 자동 스탠드
    await asyncio.sleep(0.12)
    check("차례 시간 초과는 지는 게 아니라 자동 스탠드 (19 vs 17 → 도전자 승)",
          v.done and wallet == [(1, 18, "도박 대결")], str(wallet))

    print("⚔️ 도전 글")
    refunds = []

    async def _refund(uid, amount):
        refunds.append((uid, amount))
    import cogs.casino as cas
    cas.refund_bet = _refund
    cv = duel.ChallengeView(A, 10, None)
    check("상대를 안 정하면 거절 버튼이 없다", cv.decline not in cv.children)
    it = FakeInteraction(B)
    await cv.cancel.callback(it)
    check("🚨 신청한 사람만 취소한다", not refunds and it.response.sent)
    await cv.cancel.callback(FakeInteraction(A))
    check("취소하면 도전자 판돈 환불", refunds == [(1, 10)] and cv.closed)
    refunds.clear()
    cv2 = duel.ChallengeView(A, 10, B)
    it = FakeInteraction(C)
    await cv2.accept.callback(it)
    check("🚨 지목된 사람이 아니면 수락 못 한다", it.response.sent and not cv2.closed)
    await cv2.on_timeout()
    check("시간 초과면 도전자 판돈 환불", refunds == [(1, 10)] and cv2.closed)
    await cv2.on_timeout()
    check("🚨 두 번 닫혀도 환불은 한 번", refunds == [(1, 10)])


asyncio.run(main())
print()
if failed:
    print(f"❌ 실패 {len(failed)}개: {failed}")
    sys.exit(1)
print("✅ 전부 통과")
