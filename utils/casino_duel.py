"""⚔️ 블랙잭 대결 — 사람끼리 번갈아 뽑는 21 승부 (2026-12-09).

`/도박 대결 금액 [상대]` (`/도박` 그룹 안 하위 명령이라 전역 슬래시 100개 한도에 안 늘어요).

## 흐름
1. 도전 글: 도전자 판돈은 **이때 미리 걷어요**(`take_bet` — 한도·잔액·🎯 도박 미션 그대로).
   상대를 지목하면 그 사람만, 비우면 누구나 ✅ 수락. 지목된 사람은 🙅 거절, 도전자는 ❌ 취소.
   `OPEN_SECONDS` 안에 안 받으면 도전자 판돈을 돌려줘요(`refund_bet` — 코인 + 하루 한도).
2. 수락하면 수락자 판돈도 걷고 둘 다 2장씩, **패는 다 공개**. 도전자부터 ➕ 히트 / ✋ 스탠드를 **번갈아**.
   한 사람이 스탠드하면 남은 사람만 계속 뽑아요. 21이 되면 자동 스탠드.
3. 버스트하면 그 자리에서 짐. 둘 다 스탠드하면 21에 가까운 쪽 승리, 같으면 둘 다 판돈 반환.
4. 차례에서 `TURN_SECONDS` 동안 안 누르면 **자동 스탠드**(지는 게 아니에요).

## 정산 (사용자 결정: 수수료 10%)
이긴 사람이 `prize(bet)` = 판돈 합계의 90%(10코인씩 → 18코인). 나머지 10%는 소각.
coin_log reason: 승리 `도박 대결`, 무승부 반환 `도박 대결 무승부`.

## 🚨 알고 있는 한계
판돈은 메모리(View)에 잡혀 있어요. 도전·대결 중에 **봇이 재시작되면 그 판돈은 돌아오지 않아요**
(기존 블랙잭도 같아요). 재시작은 배포 때뿐이라 드물지만, 생기면 coin_log `도박`으로 찾아 수동 환불.
"""
from __future__ import annotations

import asyncio
import io
import logging

import discord

from utils import casino_art, coin_wallet
from utils import casino_games as games
from utils.interaction_ack import ack

log = logging.getLogger(__name__)

DUEL_FEE_PERCENT = 10        # 사용자 결정(2026-12-09)
OPEN_SECONDS = 300           # 도전 글 유효 시간
TURN_SECONDS = 60            # 한 차례 시간(지나면 자동 스탠드)
DUEL_FILE = "duel.jpg"
DUEL_COLOR = 0xFF4655        # 발로란트 빨강(도박장 네온 테마)
WIN_COLOR = 0x57F287
PUSH_COLOR = 0x95A5A6


def prize(bet: int) -> int:
    """이긴 사람이 받는 돈(판돈 합계에서 수수료를 뺀 것, 내림)."""
    return (bet * 2 * (100 - DUEL_FEE_PERCENT)) // 100


def judge(a: list[int], b: list[int]) -> int:
    """1 = a 승, -1 = b 승, 0 = 무승부. 버스트는 그 자리에서 판정되지만 여기서도 지켜요."""
    av, bv = games.hand_value(a), games.hand_value(b)
    if av > 21 and bv > 21:
        return 0
    if av > 21:
        return -1
    if bv > 21:
        return 1
    return (av > bv) - (av < bv)


def _name(user: discord.abc.User) -> str:
    return getattr(user, "display_name", None) or user.name


# ── 1) 도전 글 ───────────────────────────────────────────────────────
class ChallengeView(discord.ui.View):
    def __init__(self, challenger: discord.Member, bet: int, target: discord.Member | None):
        super().__init__(timeout=OPEN_SECONDS)
        self.challenger = challenger
        self.bet = bet
        self.target = target
        self.message: discord.Message | None = None
        self.closed = False
        self.lock = asyncio.Lock()
        if target is None:
            self.remove_item(self.decline)

    def embed(self) -> discord.Embed:
        who = self.target.mention if self.target else "**아무나** (먼저 누른 사람)"
        e = discord.Embed(
            title="⚔️ 블랙잭 대결 신청!",
            description=(f"{self.challenger.mention} 님이 **{self.bet}코인**을 걸고 대결을 신청했어요.\n"
                         f"상대: {who}\n\n"
                         f"이기면 **{prize(self.bet)}코인** (판돈 {self.bet * 2} - 수수료 {DUEL_FEE_PERCENT}%)\n"
                         f"-# 둘이 번갈아 한 장씩 · 21에 가까운 쪽 승리 · 비기면 판돈 반환"),
            color=DUEL_COLOR,
        )
        e.set_footer(text=f"{OPEN_SECONDS // 60}분 안에 아무도 안 받으면 판돈을 돌려드려요")
        return e

    async def _close(self, interaction: discord.Interaction | None, text: str) -> None:
        """도전을 끝내고 도전자 판돈을 돌려줘요(부르는 쪽이 lock을 잡고 있어야 해요)."""
        from cogs.casino import refund_bet   # 함수 안 import: cogs.casino가 이 파일을 불러요
        self.closed = True
        self.stop()
        await refund_bet(self.challenger.id, self.bet)
        e = self.embed()
        e.description = text
        e.color = PUSH_COLOR
        try:
            if interaction is not None:
                await interaction.edit_original_response(embed=e, view=None)
            elif self.message is not None:
                await self.message.edit(embed=e, view=None)
        except discord.HTTPException:
            pass

    @discord.ui.button(label="수락", emoji="✅", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        from cogs.casino import _is_adult, send_bet_error, take_bet
        user = interaction.user
        if user.id == self.challenger.id:
            await interaction.response.send_message("자기 자신과는 대결할 수 없어요.", ephemeral=True)
            return
        if self.target is not None and user.id != self.target.id:
            await interaction.response.send_message(f"이 대결은 {self.target.display_name}님만 받을 수 있어요.",
                                                    ephemeral=True)
            return
        if not _is_adult(user):
            await interaction.response.send_message(
                "🔞 `/도박`은 **성인 인증을 받은 분**만 할 수 있어요. (`/성인인증`)", ephemeral=True)
            return
        await interaction.response.defer()
        async with self.lock:
            if self.closed:
                await interaction.followup.send("이미 끝난 대결이에요.", ephemeral=True)
                return
            ok, error, limit_reached = await take_bet(interaction, self.bet)
            if not ok:
                await send_bet_error(interaction, error, limit_reached)
                return
            self.closed = True
            self.stop()
        game = DuelView(self.challenger, user, self.bet)
        game.message = self.message
        await game.start(interaction)

    @discord.ui.button(label="거절", emoji="🙅", style=discord.ButtonStyle.secondary)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.target is None or interaction.user.id != self.target.id:
            await interaction.response.send_message("지목된 사람만 거절할 수 있어요.", ephemeral=True)
            return
        await interaction.response.defer()
        async with self.lock:
            if not self.closed:
                await self._close(interaction, f"🙅 {self.target.mention} 님이 대결을 거절했어요. "
                                               f"{self.challenger.mention} 님 판돈은 돌려드렸어요.")

    @discord.ui.button(label="취소", emoji="❌", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.challenger.id:
            await interaction.response.send_message("신청한 사람만 취소할 수 있어요.", ephemeral=True)
            return
        await interaction.response.defer()
        async with self.lock:
            if not self.closed:
                await self._close(interaction, "❌ 대결 신청을 취소했어요. 판돈은 돌려드렸어요.")

    async def on_timeout(self):
        async with self.lock:
            if not self.closed:
                await self._close(None, f"⏰ 아무도 안 받아서 대결이 끝났어요. "
                                        f"{self.challenger.mention} 님 판돈은 돌려드렸어요.")


# ── 2) 대결 판 ───────────────────────────────────────────────────────
class DuelView(discord.ui.View):
    def __init__(self, a: discord.abc.User, b: discord.abc.User, bet: int, deck: list[int] | None = None):
        # ⚠️ View 자체 타임아웃은 안 써요 — 차례마다 새로 재야 해서 `_turn_timer`로 직접 재요.
        super().__init__(timeout=None)
        self.players = [a, b]            # 0 = 도전자(먼저), 1 = 수락자
        self.bet = bet
        self.deck = deck if deck is not None else games.new_deck()
        self.hands: list[list[int]] = [[self.deck.pop(), self.deck.pop()], [self.deck.pop(), self.deck.pop()]]
        self.suits: list[list[str]] = [[], []]
        self.suit_book = casino_art.SuitBook()
        self.stood = [False, False]
        self.turn = 0
        self.done = False
        self.lock = asyncio.Lock()
        self.message: discord.Message | None = None
        self._timer: asyncio.Task | None = None
        # 🚨 디스코드 상호작용 토큰은 15분짜리예요. 시간 초과(누른 사람 없음)로 화면을 고칠 땐
        #    **마지막으로 버튼을 누른 상호작용**으로 고쳐요(첫 도전 글 토큰은 긴 판에서 만료돼요).
        self.last_interaction: discord.Interaction | None = None
        self.log: list[str] = []         # 최근 행동 한 줄씩(글에 보여줘요)
        for i in (0, 1):                 # 처음부터 21이면 바로 스탠드
            if games.hand_value(self.hands[i]) == 21:
                self.stood[i] = True
        if self.stood[0] and not self.stood[1]:
            self.turn = 1

    # ── 보여주기 ──
    def _line(self, i: int) -> str:
        h = self.hands[i]
        mark = " ✋" if self.stood[i] and games.hand_value(h) <= 21 else ""
        turn = " ⬅️ **차례**" if not self.done and i == self.turn else ""
        return f"{games.hand_label(h)}  (**{games.hand_value(h)}**){mark}{turn}"

    def embed(self, note: str = "", color: int = DUEL_COLOR) -> discord.Embed:
        a, b = self.players
        e = discord.Embed(title="⚔️ 블랙잭 대결", color=color)
        e.add_field(name=f"🅰️ {_name(a)}", value=self._line(0), inline=False)
        e.add_field(name=f"🅱️ {_name(b)}", value=self._line(1), inline=False)
        if note:
            e.description = note
        elif not self.done:
            e.description = f"{self.players[self.turn].mention} 님 차례예요 · {TURN_SECONDS}초 안에 안 누르면 자동 스탠드"
        if self.log:
            e.add_field(name="최근", value="\n".join(self.log[-3:]), inline=False)
        e.set_footer(text=f"판돈 {self.bet}코인씩 · 이기면 {prize(self.bet)}코인 (수수료 {DUEL_FEE_PERCENT}%)")
        return e

    async def art(self, note: str = "", outcome: int | None = None) -> bytes | None:
        try:
            for i in (0, 1):
                self.suit_book.extend(self.suits[i], self.hands[i])
            # 위 줄 = 수락자(🅱️), 아래 줄 = 도전자(🅰️)
            return await casino_art.blackjack_card(
                self.hands[1], self.hands[0], dealer_suits=list(self.suits[1]), player_suits=list(self.suits[0]),
                reveal=True, note=note, outcome=outcome, bet=self.bet,
                labels=(_name(self.players[1]), _name(self.players[0])))
        except Exception:                                    # noqa: BLE001
            log.exception("⚔️ 대결 그림 실패 - 글만 보내요")
            return None

    async def show(self, interaction: discord.Interaction | None, embed: discord.Embed,
                   card: bytes | None) -> None:
        from cogs.casino import art_files
        files = art_files(embed, card, DUEL_FILE)
        if interaction is not None:
            self.last_interaction = interaction
        src = interaction or self.last_interaction
        edit = src.edit_original_response if src is not None else (
            self.message.edit if self.message is not None else None)
        if edit is None:
            return
        view = None if self.done else self
        try:
            await edit(embed=embed, view=view, attachments=files)
        except discord.HTTPException:
            if not files:
                raise
            await edit(embed=embed, view=view, attachments=art_files(embed, None, DUEL_FILE))

    # ── 진행 ──
    async def start(self, interaction: discord.Interaction) -> None:
        a, b = self.players
        self.log.append(f"⚔️ {_name(b)} 님이 수락! 카드를 2장씩 나눠요")
        if all(self.stood):
            await self.finish(interaction)
            return
        await self.show(interaction, self.embed(), await self.art())
        self._arm_timer()

    def _arm_timer(self) -> None:
        if self._timer is not None and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = asyncio.create_task(self._turn_timeout(self.turn))

    async def _turn_timeout(self, turn: int) -> None:
        try:
            await asyncio.sleep(TURN_SECONDS)
        except asyncio.CancelledError:
            return
        async with self.lock:
            if self.done or self.turn != turn:
                return
            self.log.append(f"⏰ {_name(self.players[turn])} 님 시간 초과 → 자동 스탠드")
            await self._act(None, hit=False)

    def _advance(self) -> None:
        other = 1 - self.turn
        if not self.stood[other]:
            self.turn = other
        # 상대가 이미 스탠드했으면 지금 사람이 계속해요

    async def _act(self, interaction: discord.Interaction | None, *, hit: bool) -> None:
        """⚠️ lock을 잡은 채로 불러요."""
        i = self.turn
        who = _name(self.players[i])
        if hit:
            self.hands[i].append(self.deck.pop())
            v = games.hand_value(self.hands[i])
            if v > 21:
                self.log.append(f"💥 {who} 님 히트 → {v} 버스트!")
                await self.finish(interaction)
                return
            self.log.append(f"➕ {who} 님 히트 → {v}")
            if v == 21:
                self.stood[i] = True
        else:
            self.stood[i] = True
            self.log.append(f"✋ {who} 님 스탠드 ({games.hand_value(self.hands[i])})")
        if all(self.stood):
            await self.finish(interaction)
            return
        self._advance()
        await self.show(interaction, self.embed(), await self.art())
        self._arm_timer()

    async def finish(self, interaction: discord.Interaction | None) -> None:
        if self.done:
            return
        self.done = True
        self.stop()
        if self._timer is not None and self._timer is not asyncio.current_task():
            self._timer.cancel()
        a, b = self.players
        r = judge(self.hands[0], self.hands[1])
        av, bv = games.hand_value(self.hands[0]), games.hand_value(self.hands[1])
        if r == 0:
            for p in self.players:
                await coin_wallet.add(p.id, self.bet, reason="도박 대결 무승부")
            note, color, outcome = f"무승부 ({av} vs {bv}) — 판돈은 돌려드려요", PUSH_COLOR, games.BJ_PUSH_PAYOUT
            result = "⚪ 둘 다 판돈을 돌려받았어요"
        else:
            winner, loser = (a, b) if r > 0 else (b, a)
            got = prize(self.bet)
            balance = await coin_wallet.add(winner.id, got, reason="도박 대결")
            note = f"{_name(winner)} 승리! ({av} vs {bv})"
            color, outcome = WIN_COLOR, games.BJ_WIN_PAYOUT
            result = (f"🏆 {winner.mention} **+{got - self.bet}코인** (받은 돈 {got} · 남은 코인 {balance}개)\n"
                      f"💸 {loser.mention} **-{self.bet}코인**")
        log.info("⚔️ 블랙잭 대결: %s vs %s · %d코인 · %d vs %d", a.id, b.id, self.bet, av, bv)
        embed = self.embed(note=note, color=color)
        embed.add_field(name="결과", value=result, inline=False)
        try:
            await self.show(interaction, embed, await self.art(note=note, outcome=outcome))
        except discord.HTTPException:
            pass     # 정산은 이미 끝났어요

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        ids = [p.id for p in self.players]
        if interaction.user.id not in ids:
            await interaction.response.send_message("대결하는 두 사람만 누를 수 있어요.", ephemeral=True)
            return False
        if interaction.user.id != self.players[self.turn].id:
            await interaction.response.send_message(f"지금은 {_name(self.players[self.turn])} 님 차례예요.",
                                                    ephemeral=True)
            return False
        return True

    @discord.ui.button(label="히트", emoji="➕", style=discord.ButtonStyle.primary)
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await ack(interaction):
            return
        async with self.lock:
            if self.done or interaction.user.id != self.players[self.turn].id:
                return
            await self._act(interaction, hit=True)

    @discord.ui.button(label="스탠드", emoji="✋", style=discord.ButtonStyle.secondary)
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await ack(interaction):
            return
        async with self.lock:
            if self.done or interaction.user.id != self.players[self.turn].id:
                return
            await self._act(interaction, hit=False)


async def open_challenge(interaction: discord.Interaction, bet: int, target: discord.Member | None) -> None:
    """`/도박 대결`에서 불러요. ⚠️ defer 뒤, `take_bet` 성공 뒤에 불러요(도전자 판돈은 이미 걷힘)."""
    view = ChallengeView(interaction.user, bet, target)
    content = target.mention if target is not None else None
    view.message = await interaction.followup.send(
        content=content, embed=view.embed(), view=view, wait=True,
        allowed_mentions=discord.AllowedMentions(users=[target] if target else False))
