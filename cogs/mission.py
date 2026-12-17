"""일일 미션 - `/미션`으로 확인하고, 깨면 악귀코인을 줘요.

미션 정의와 진행도 저장은 utils/mission_store.py에 있어요. 여기서는 "언제 진행도를 올릴지"와
"어떻게 보여줄지"만 다뤄요.

## 진행도를 올리는 세 가지 경로

1. **명령어 사용** - `on_app_command_completion` 하나로 전부 잡아요. 각 cog를 건드릴 필요가
   없어요(`mission_store.COMMAND_MISSIONS` 표만 고치면 미션을 추가할 수 있어요).
2. **통화방 체류** - 음성 상태 변화 + 5분마다 중간 정산. 통화를 길게 켜놔도 나갈 때까지
   기다리지 않아요(봇이 중간에 재시작돼도 그때까지 있던 시간은 반영돼요).
3. **발로란트 전적** - `/미션`을 칠 때만 조회해요. 상시 조회하면 API 호출량이 감당이 안 돼요.
"""
import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs import voice_rank
from cogs.rank import _extract_player_match_stats
from utils import (
    adult_check,
    coin_wallet,
    henrik_api,
    match_feed,
    mission_store,
    notify_prefs,
    riot_account_store,
)
from utils.channel_check import restrict_to_channel
from utils.mission_store import MISSIONS, ONE_TIME_MISSIONS

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))

VOICE_FLUSH_MINUTES = 5   # 통화 중이어도 5분마다 중간 정산해요
# 전적은 최근 10경기만 봐요. 미션 판정은 여기서 **오늘 것만** 다시 걸러 쓰고,
# 🔔 경기 알림은 **안 걸러진 전체**를 받아요(자정 유실 방지 — `utils/match_feed.py`).
MATCH_FETCH_SIZE = 10
DEFAULT_REGION = "kr"

# ── 발로란트 미션 자동 판정 ────────────────────────────────────────────────
# 발로란트 미션(오늘 1판·1승·한 경기 N킬·KD 1.0·경쟁전)은 원래 유저가 `/미션`을 직접 쳐야만
# 판정됐어요. 게임 끝나고 굳이 디스코드에 와서 `/미션`을 칠 이유가 없다 보니 실제로는
# 거의 안 깨졌고(2026-09-22 실측: 하루 3개 중 평균 0.35개, 3개를 다 깬 날은 0일),
# 코인이 설계대로 안 돌았어요. 그래서 봇이 주기적으로 대신 확인해줘요.
AUTO_CHECK_MINUTES = 30      # 한 판이 보통 30~40분이라 이 정도면 충분해요
# 사람마다 쉬는 간격이에요. 2초로 뒀더니 연동자 18명 기준 36초에 18번을 불러서
# 게이트웨이 한도(분당 28회)를 `/전적`·`/오상`과 나눠 쓰다가 429가 났어요(2026-09-22 실측).
# 5초면 18명에 90초가 걸리는데, 30분 주기라 전혀 촉박하지 않아요.
AUTO_CHECK_GAP_SECONDS = 5
# HenrikDev가 통째로 죽는 일이 있어요(2026-09-22에 겪음: 모든 엔드포인트가 500).
# 그때 끝까지 도는 건 헛호출이고 로그만 수백 줄 쌓여요. 연속으로 이만큼 실패하면 접어요.
AUTO_CHECK_ABORT_AFTER = 3

# 조회 실패 사유를 문자열로 구분해야 해서 상수로 뒀어요(호출하는 쪽이 문구를 그대로 비교해요).
NOT_LINKED_NOTE = "라이엇 계정이 연동되어 있지 않아요. `/전적`에서 본인 계정을 등록해주세요."
ACCOUNT_NOT_FOUND_NOTE = (
    "등록해둔 라이엇 계정을 찾을 수 없어요. 이름이나 태그가 바뀌었다면 "
    "`/티어 계정등록`으로 다시 등록해주세요."
)


def _is_today_kst(unix_seconds: int | None) -> bool:
    if not unix_seconds:
        return False
    played = datetime.fromtimestamp(unix_seconds, KST).date()
    return played == datetime.now(KST).date()


def best_win_streak(matches: list, name: str, tag: str) -> int:
    """⚔️ 주어진 경기들에서 **가장 길게 연달아 이긴 수** (`val_streak2` 판정, 2026-11-24).

    🚨 HenrikDev는 **최신 경기가 앞**이에요. 순서를 그대로 쓰면 연승이 거꾸로 세어져도
       결과는 같지만, 시작 시각이 없는 판이 섞이면 어긋나니 **`game_start`로 정렬**해요.
    ⚠️ 내 스탯을 못 뽑는 판(데스매치처럼 팀 정보가 없는 판 · 닉네임 변경)은 **건너뛰어요** —
       끊지도 잇지도 않아요. 무승부는 `won=False`라 연승을 끊어요."""
    ordered = sorted(
        (m for m in matches if m),
        key=lambda m: int((m.get("metadata") or {}).get("game_start") or 0),
    )
    best = run = 0
    for m in ordered:
        s = _extract_player_match_stats(m, name, tag)
        if s is None:
            continue
        run = run + 1 if s["won"] else 0
        best = max(best, run)
    return best


# ------------------------------------------------------------------
# 미션 완료 처리 (모듈 함수)
#
# ⭐ **왜 클래스 밖에 있나**: 다른 cog(출석·낚시·도박)가 "행동이 성립했다"고 알려줘야
#    하는데, cog 인스턴스를 가져오려면 `bot.get_cog("Mission")`을 거쳐야 해요. 이 함수들은
#    `self`를 하나도 안 쓰니 모듈 함수로 두면 `from cogs import mission` 한 줄로 끝나요.
#    (`cogs/mission.py`가 `cogs/voice_rank.py`의 `on_minutes_added`를 그렇게 부르고 있어요 -
#     같은 방식이에요.)
#
# 🚨 **`COMMAND_MISSIONS`(명령어 완료 감지)로 처리하면 안 되는 것들이에요.**
#    `on_app_command_completion`은 명령어가 **에러 없이 끝나면** 발동해요. 그래서
#    "낚시대가 없어요"·"이미 출석했어요"·"코인이 부족해요" 안내를 띄우고 정상 종료한
#    경우까지 전부 완료로 잡혀서 **공짜로 깨져요.** 반드시 아래처럼 실제로 행동이
#    성립한 지점에서 불러야 해요.
# ------------------------------------------------------------------
async def _send_private(where, content: str, user_id: int | None = None) -> bool:
    """미션 완료 알림을 **본인에게만** 보여줘요 (2026-11-08 사용자 요청: 채팅창이 혼잡해져서).

    - `Interaction`이면 나만 보이는(ephemeral) followup으로 보내요.
      🚨 **응답이 아직 안 된 상호작용엔 아무것도 안 보내요.** 여기서 `response`를 써버리면
         호출한 쪽(출석·낚시·도박)의 본 응답이 "이미 응답함"으로 터져요. 지금 호출부는
         전부 defer를 먼저 하니 실제로는 거의 안 걸려요.
    - 🔒 **채널이 넘어오면 채널에 올리지 않고 본인 DM으로** 보내요 (2026-12-09 사용자 요청
      "미션완료는 개인으로"). 파티 방 자동 개설·노래방·`/미션`의 발로 확인처럼 상호작용을
      못 넘기는 경로가 남아서 모두에게 보이는 알림이 새고 있었어요. DM을 막은 사람은 조용히
      넘어가요(코인은 이미 들어갔고 `/미션`에서 보여요).
    """
    # 덕 타이핑으로 봐요(테스트의 가짜 Interaction도 같은 길을 타게).
    if hasattr(where, "followup") and hasattr(where, "response"):
        if not where.response.is_done():
            log.info("미션 알림 생략: 아직 응답 안 된 상호작용 (user=%s)", where.user.id)
            return False
        await where.followup.send(content, ephemeral=True)
        return True
    guild = getattr(where, "guild", None)
    member = guild.get_member(user_id) if guild is not None and user_id is not None else None
    if member is None:
        log.info("미션 알림 생략: 받을 사람을 못 찾음 (user=%s)", user_id)
        return False
    try:
        await member.send(content)
    except discord.HTTPException:
        log.info("미션 알림 DM 실패(DM 차단 등) (user=%s)", user_id)
        return False
    return True


FULL_CLEAR_REASON = "미션완주"


async def pay_full_clear(user_id: int) -> str:
    """🏁 오늘 미션을 전부 깼으면 완주 보너스를 주고 알림에 덧붙일 문구를 돌려줘요(아니면 "").

    🚨 미션 코인을 주는 **모든 경로**(`complete()`·통화 미션)에서 지급 직후 불러요.
    하루 1회는 `claim_full_clear`가 보장해요. reason을 `미션:`으로 시작하게 하지 않은 건
    리포트들이 `미션:<키>`를 미션 키로 해석하기 때문이에요."""
    try:
        if not await mission_store.claim_full_clear(user_id):
            return ""
        bonus = mission_store.FULL_CLEAR_BONUS
        await coin_wallet.add(user_id, bonus, reason=FULL_CLEAR_REASON)
        log.info("🏁 미션 완주: %s (+%d코인)", user_id, bonus)
        return f"\n🏁 오늘 미션 **완주!** 보너스 **+{bonus}개**"
    except Exception:  # noqa: BLE001 — 보너스 때문에 본 지급 흐름이 깨지면 안 돼요
        log.warning("완주 보너스 지급 실패 (user=%s)", user_id, exc_info=True)
        return ""


async def complete(user_id: int, key: str, channel=None):
    """이번에 새로 깼으면 코인을 주고 알려줘요. 이미 깬 미션이면 아무 일도 안 해요.

    ⭐ `channel`에는 **`interaction`을 넘기세요** — 그래야 본인만 보이는 알림이 돼요.
       채널을 넘기면 모두에게 보이는 메시지가 돼서 채팅창이 지저분해져요."""
    if not await mission_store.progress(user_id, key):
        return

    # 🚨 지급액은 **희귀도마다 달라요**(🟢2 · 🔵5 · 🟣8). 상수를 쓰지 말고 반드시
    #    `reward_of`로 꺼내요 - 안 그러면 알림 문구와 실제 지급액이 어긋나요.
    reward = mission_store.reward_of(key)
    balance = await coin_wallet.add(user_id, reward, reason=f"미션:{key}")
    bonus_line = await pay_full_clear(user_id)
    if bonus_line:
        balance += mission_store.FULL_CLEAR_BONUS
    info = MISSIONS[key]
    rarity = mission_store.rarity_of(key)
    log.info("🎯 미션 완료: %s / %s (%s +%d코인)", user_id, key, rarity["label"], reward)

    if channel is None:
        return
    # 끈 사람에겐 알림만 생략해요. 코인은 위에서 이미 들어갔어요.
    if not await notify_prefs.is_enabled(user_id, "mission_channel"):
        return
    try:
        await _send_private(
            channel,
            f"🎯 {rarity['emoji']} **{info['title']}** 미션 완료! "
            f"악귀코인 **+{reward}개** (보유 {balance}개) · 남은 미션은 `/미션`"
            f"{bonus_line}",
            user_id,
        )
    except discord.HTTPException:
        # 알림 실패로 코인 지급을 되돌리진 않아요. 코인은 이미 들어갔어요.
        log.warning("미션 완료 알림 전송 실패 (user=%s key=%s)", user_id, key, exc_info=True)


async def on_action(
    user_id: int,
    key: str,
    channel=None,
    member: discord.abc.User | discord.Member | None = None,
) -> None:
    """다른 cog가 "이 행동이 성립했다"고 알려주는 입구. 🎣 낚시·📅 출석·🎰 도박이 써요.

    🚨 **예외를 여기서 삼켜요.** 미션 적립 때문에 낚시나 출석 본 흐름이 깨지면 안 돼요.
    호출부마다 try를 붙이라고 하면 언젠가 하나를 빠뜨리니 입구에서 막아요.
    (`_add_voice_minutes`가 음성 레벨을 감싸는 것과 같은 이유예요.)

    ⚠️ `member`는 🔞 미션 배정 판정에만 써요. 안 넘기면 도박 미션이 배정에서 빠지는데,
    그건 "못 깨는 미션을 배정하는" 쪽보다 안전해요.
    """
    try:
        linked = riot_account_store.get_account(user_id) is not None
        # 오늘 미션을 아직 안 받았을 수 있으니 먼저 배정해둬요.
        await mission_store.ensure_today(user_id, linked, adult_check.is_adult(member))
        await complete(user_id, key, channel)
    except Exception:  # noqa: BLE001
        log.warning("미션 적립 실패 (user=%s key=%s)", user_id, key, exc_info=True)


class Mission(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: aiohttp.ClientSession | None = None
        # {user_id: 이 채널에 들어온 시각} - 통화방 체류 시간 계산용
        self._voice_since: dict[int, datetime] = {}
        # {user_id: 날짜} - 그 계정을 라이엇에서 못 찾은 날이에요. 같은 날은 다시 안 불러요.
        self._account_missing: dict[int, str] = {}
        self.flush_voice.start()
        self.auto_check_valorant.start()

    def cog_unload(self):
        self.flush_voice.cancel()
        self.auto_check_valorant.cancel()
        if self.session and not self.session.closed:
            self.bot.loop.create_task(self.session.close())

    async def _get_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession()
        return self.session

    # ------------------------------------------------------------------
    # 공통: 미션 완료 처리 + 코인 지급
    # ⭐ 본체는 모듈 함수 `complete()`예요 (다른 cog도 써야 해서 클래스 밖에 뒀어요).
    #    여기는 기존 호출부를 그대로 두기 위한 얇은 위임이에요.
    # ------------------------------------------------------------------
    async def _complete(self, user_id: int, key: str, channel=None):
        await complete(user_id, key, channel)

    async def _is_linked(self, user_id: int) -> bool:
        return riot_account_store.get_account(user_id) is not None

    # ------------------------------------------------------------------
    # 1. 명령어 사용 감지
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_app_command_completion(
        self, interaction: discord.Interaction, command: app_commands.Command
    ):
        key = mission_store.COMMAND_MISSIONS.get(command.name)
        if key is None or interaction.user.bot:
            return
        # 오늘 미션을 아직 안 받았을 수 있으니 먼저 배정해둬요.
        await mission_store.ensure_today(
            interaction.user.id,
            await self._is_linked(interaction.user.id),
            adult_check.is_adult(interaction.user),
        )
        # 본인만 보이게 interaction을 넘겨요 (명령어가 끝난 뒤라 followup이 가능해요).
        await self._complete(interaction.user.id, key, interaction)

    # ------------------------------------------------------------------
    # 2. 통화방 체류 시간
    # ------------------------------------------------------------------
    def _countable(self, channel: discord.VoiceChannel | None) -> bool:
        """봇을 뺀 사람이 2명 이상인 채널만 인정해요 (혼자 접속해두는 어뷰징 차단).

        😴 숙면방은 사람 수와 상관없이 안 세요(2026-11-26) — 통화레벨·음성랭킹·통화 미션이
        전부 여길 거쳐서, 이 한 줄로 셋 다 빠져요(`mission_store.is_sleep_room`)."""
        if channel is None:
            return False
        if mission_store.is_sleep_room(getattr(channel, "name", None)):
            return False
        return len([m for m in channel.members if not m.bot]) >= mission_store.VOICE_MIN_MEMBERS

    async def _settle_voice(self, member: discord.Member, channel: discord.VoiceChannel | None):
        """지금까지 머문 시간을 미션 진행도에 반영해요."""
        started = self._voice_since.pop(member.id, None)
        if started is None or not self._countable(channel):
            return

        minutes = int((datetime.now(timezone.utc) - started).total_seconds() // 60)
        if minutes <= 0:
            return

        await mission_store.ensure_today(
            member.id, await self._is_linked(member.id), adult_check.is_adult(member)
        )
        # ⚠️ 여기서 _complete()를 쓰면 안 돼요. 그건 진행도를 1씩만 올려서, 30분짜리 미션이
        # 5분 정산 한 번에 1분만 오르거든요. 실제로 머문 분만큼 올려야 해요.
        await self._add_voice_minutes(member, channel, minutes)

    async def _add_voice_minutes(self, member: discord.Member, channel, minutes: int):
        # 🎙️ 음성 레벨 적립 (2026-10-18)
        #
        # 🚨 **여기에 붙이는 이유**: 입·퇴장 감지와 5분 중간 정산, 혼자 접속 어뷰징 차단이
        #    전부 이 cog에 이미 있어요. 레벨 쪽에서 또 추적하면 두 벌이 되어 어긋나요.
        # 🚨 레벨 때문에 **코인 지급이 막히면 안 돼요.** 통째로 감싸요.
        try:
            await voice_rank.on_minutes_added(member, minutes, channel)
        except Exception:  # noqa: BLE001
            log.warning("🎙️ 음성 레벨 적립 중 오류 (user=%s)", member.id, exc_info=True)

        if await mission_store.progress(member.id, "voice_together", minutes):
            # ⚠️ 여기도 `reward_of`를 써요. `complete()`를 못 쓰는 이유는 진행도를
            #    분 단위로 올려야 해서 `progress`를 직접 부르기 때문이에요.
            reward = mission_store.reward_of("voice_together")
            rarity = mission_store.rarity_of("voice_together")
            balance = await coin_wallet.add(
                member.id, reward, reason="미션:voice_together"
            )
            bonus_line = await pay_full_clear(member.id)
            if bonus_line:
                balance += mission_store.FULL_CLEAR_BONUS
            if not await notify_prefs.is_enabled(member.id, "mission_channel"):
                return
            # 🔒 통화방은 상호작용이 없어서 "나만 보이는 메시지"를 못 써요 → **DM**으로 보내요.
            #    (예전엔 통화방 채팅에 모두 보이게 올라가서 혼잡했어요. 2026-11-08)
            try:
                await member.send(
                    f"🎯 {rarity['emoji']} "
                    f"**{MISSIONS['voice_together']['title']}** 미션 완료! "
                    f"악귀코인 **+{reward}개** (보유 {balance}개){bonus_line}"
                )
            except (discord.HTTPException, AttributeError):
                log.info("통화 미션 DM 실패(DM 차단 등) (user=%s)", member.id)

    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ):
        if member.bot:
            return
        if before.channel == after.channel:
            return  # 음소거 등 채널 이동이 아닌 변화는 무시해요

        if before.channel is not None:
            await self._settle_voice(member, before.channel)
        if after.channel is not None:
            self._voice_since[member.id] = datetime.now(timezone.utc)

    @tasks.loop(minutes=VOICE_FLUSH_MINUTES)
    async def flush_voice(self):
        """통화를 계속 켜놓고 있는 사람들의 시간을 중간 정산해요."""
        for guild in self.bot.guilds:
            for channel in guild.voice_channels:
                if not self._countable(channel):
                    continue
                for member in channel.members:
                    if member.bot or member.id not in self._voice_since:
                        continue
                    await self._settle_voice(member, channel)
                    self._voice_since[member.id] = datetime.now(timezone.utc)

    @flush_voice.error
    async def _flush_voice_error(self, error: BaseException):
        """🚨 **이게 멈추면 🎤 통화 미션(`voice_together`)이 조용히 죽어요.**
        서버 미션 완료의 절반 이상이 그 미션인데(14일 63건 중 압도적 1위) 로그 한 줄
        말고는 티가 안 나요.

        2026-11-01에 루프 11개 중 **3개에 이 핸들러가 없던 걸** 찾아 채웠어요.
        여기선 DB·디스코드 캐시만 만지지만, `_settle_voice`가 미션 적립·코인 지급을
        타니 그쪽에서 예외가 올라올 수 있어요."""
        log.error("🚨 통화 시간 정산 루프가 멈췄어요 — 다시 켤게요: %r", error, exc_info=error)
        self.flush_voice.restart()

    @flush_voice.before_loop
    async def _before_flush(self):
        await self.bot.wait_until_ready()
        # 봇이 켜질 때 이미 통화 중인 사람들의 타이머를 시작해요.
        for guild in self.bot.guilds:
            for channel in guild.voice_channels:
                for member in channel.members:
                    if not member.bot:
                        self._voice_since[member.id] = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # 3. 발로란트 전적 판정
    # ------------------------------------------------------------------
    async def _fetch_recent_matches(
        self, name: str, tag: str, *, user_id: int | None = None
    ) -> tuple[list[dict] | None, int | None]:
        """(최근 경기 전체, 응답 상태코드). 조회 실패면 경기는 None이에요.

        🚨 **여기서 날짜로 걸러내지 않아요**(2026-10-19). 전엔 `_fetch_today_matches`로
        "오늘(KST)"만 돌려줬는데, 그 목록을 🔔 경기 알림이 그대로 받아 써서 **자정을
        넘긴 경기가 영구히 유실**됐어요(루프가 30분마다 도니까, 23:30~24:00 경기는
        다음 실행 때 이미 '오늘'이 아니에요). 실측으로 `피카츄#PXG1` 님의 10-18
        23:28·23:55 **승리 2건**이 그렇게 날아갔어요(그날 실제 3승 3패 → 채널엔 1승 3패).
        날짜 필터는 **그걸 필요로 하는 미션 판정 쪽에만** 둬요.

        상태코드까지 돌려주는 건 **404(그런 계정 없음)와 나머지 실패를 갈라야** 하기 때문이에요.
        404는 몇 번을 다시 불러도 똑같아서(이름·태그가 바뀐 계정), 자동 확인 루프가 그날은
        그 사람을 건너뛰게 해요. 안 그러면 30분마다 영원히 헛호출이 나가요."""
        api_key = os.getenv("HENRIKDEV_API_KEY")
        if not api_key:
            return None, None

        session = await self._get_session()
        headers = {"Authorization": api_key}

        # 🌏 등록해둔 지역을 써요. 전엔 `DEFAULT_REGION`("kr")이 박혀 있어서 **아시아(ap)
        #    계정은 발로란트 미션이 영원히 0%**였어요. 아래 주석대로 **에러도 안 나서**
        #    아무도 몰랐어요(`ACCOUNT_NOT_FOUND_NOTE`는 이 경우엔 안 떠요 — 404가 아니거든요).
        region = (
            riot_account_store.get_region(user_id) if user_id is not None else None
        ) or DEFAULT_REGION

        async def ask(region: str):
            # /전적·/오늘의번들과 같은 API 키를 나눠 쓰고 있어서, 호출량 조절은 게이트웨이에 맡겨요.
            # (utils/henrik_api.py 주석 참고)
            return await henrik_api.request(
                session,
                f"/valorant/v3/matches/{region}/{name}/{tag}",
                headers=headers,
                params={"size": MATCH_FETCH_SIZE},
                # 이건 30분마다 백그라운드로 도는 거라 사람이 앞에서 기다리지 않아요.
                # 기본값(15초)으로 두면 "60초 뒤에 오라"는 429에서 그냥 포기해버려서,
                # 2026-10-05 실측 기준 전적 조회의 64%가 이렇게 실패하고 있었어요.
                max_retry_wait=90.0,
            )

        try:
            status, payload = await ask(region)

            # 🚨🚨 **여기서 404를 기다리면 안 돼요.** `/전적`이 쓰는 mmr 엔드포인트는 지역이
            #    틀리면 404를 주는데, **matches는 `200`에 빈 목록을 줘요**(2026-11-03 실측:
            #    같은 ap 계정이 `matches/ap` 3건 · `matches/kr` **0건·HTTP 200**).
            #    그래서 아시아 계정은 "그냥 오늘 경기가 없는 사람"처럼 보였어요 —
            #    에러도 로그도 없이 발로란트 미션이 영원히 안 깨졌어요.
            #
            # 🚨 그렇다고 빈 목록마다 지역을 물어보면 안 돼요. 안 한 날은 원래 비거든요.
            #    **지역을 아직 모르는 사람에게만, 그것도 알아낸 순간 저장**해서 다시는
            #    안 묻게 해요. 계정 하나당 평생 한 번이라 한도에 부담이 없어요.
            unknown_region = user_id is not None and riot_account_store.get_region(user_id) is None
            looks_empty = status == 404 or (status == 200 and not (payload.get("data") or []))
            if unknown_region and looks_empty:
                real_region, _ = await henrik_api.detect_region(session, headers, name, tag)
                if real_region:
                    # 같은 값이어도 저장해요 — 그래야 "모름"에서 빠져나와 다시 안 물어봐요.
                    riot_account_store.set_region(user_id, real_region)
                    if real_region != region:
                        log.info("🌏 %s#%s 지역을 %s -> %s로 고쳤어요.", name, tag, region, real_region)
                        region = real_region
                        status, payload = await ask(region)
        except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError):
            log.warning("전적 조회 중 네트워크 오류 (%s#%s)", name, tag, exc_info=True)
            return None, None

        if status != 200:
            log.info("전적 조회 실패 (%s#%s region=%s status=%s)", name, tag, region, status)
            return None, status

        # 🪪 아이디를 바꾼 사람(2026-12-17): 바꾸기 전 판은 경기 안에 옛 이름이라, 이름으로 '나'를 찾는
        #    미션 판정·🔔 경기 알림이 그 판을 못 봐요. 그 계정 칸 이름을 지금 이름으로 맞춰 둬요.
        from utils import match_store
        matches = [m for m in (payload.get("data") or []) if m]
        return await match_store.align_fetched(matches, name, tag), status

    async def _check_valorant(self, user_id: int, keys: list[str], channel) -> str | None:
        """🔔 경기 알림을 올리고, `keys`에 든 발로란트 미션을 **오늘** 전적으로 판정해요.
        조회를 못 하면 사유 문구를 돌려줘요.

        🚨 **`keys`가 비어 있어도 불러야 해요.** 알림이 이 함수 안에 있어서, 미션이
        다 끝났다고 호출을 건너뛰면 **알림도 같이 멈춰요**(2026-10-19 신고된 버그).
        그게 "패배만 올라온다"로 보였어요 — `val_win`(승리하기)이 배정돼 있으면
        **이기는 순간** 발로 미션이 끝나서, 그 뒤의 경기(대개 승리)가 안 올라갔어요.
        → `_auto_check_one`은 이제 `pending`이 비어도 이 함수를 불러요."""
        account = riot_account_store.get_account(user_id)
        if account is None:
            return NOT_LINKED_NOTE

        name, tag = account
        # user_id를 넘겨야 그 사람의 등록 지역을 쓰고, 404일 때 지역을 고쳐 저장할 수 있어요.
        matches, status = await self._fetch_recent_matches(name, tag, user_id=user_id)
        if matches is None:
            if status == 404:
                return ACCOUNT_NOT_FOUND_NOTE
            return "전적을 불러오지 못했어요. 잠시 뒤에 다시 시도해주세요."
        if not matches:
            return None  # 최근 경기가 없을 뿐 - 정상이에요

        # 🔔 경기 결과 자동 알림 (2026-10-18)
        #
        # 🚨 **여기에 붙이는 이유**: HenrikDev는 분당 30회를 키 하나로 나눠 써요. 알림을
        #    위해 루프를 따로 돌리면 호출이 두 배가 돼서 429가 나요. 방금 가져온 `matches`를
        #    그대로 넘겨서 **추가 호출 0회**로 끝내요.
        # ⭐ **날짜로 안 걸러진 목록**을 줘요(자정 유실 방지). 오래된 경기가 되살아나지
        #    않게 하는 건 `match_feed`가 자기 쪽 시간 가드로 해요.
        # 🚨 알림이 터져도 **미션 판정은 계속돼야** 해요. 코인 지급이 부가 기능 때문에
        #    막히면 안 되니 통째로 감싸요.
        async def rr_lookup() -> dict:
            # 📈 올릴 경쟁전이 있을 때만 `match_feed`가 불러요(2026-12-14). 받은 응답은
            #    전적 저장소(`val_rr`)에도 쌓여요 — henrik_api 고리가 알아서 넘겨요.
            api_key = os.getenv("HENRIKDEV_API_KEY")
            if not api_key:
                return {}
            region = riot_account_store.get_region(user_id) or DEFAULT_REGION
            status, payload = await henrik_api.request(
                await self._get_session(),
                f"/valorant/v1/mmr-history/{region}/{name}/{tag}",
                headers={"Authorization": api_key},
                max_retry_wait=90.0,
            )
            if status != 200:
                return {}
            return {e.get("match_id"): e for e in (payload.get("data") or []) if isinstance(e, dict)}

        try:
            await match_feed.post_new_matches(
                self.bot, user_id, f"{name}#{tag}", matches,
                lambda m: _extract_player_match_stats(m, name, tag),
                rr_lookup=rr_lookup,
            )
        except Exception:  # noqa: BLE001
            log.warning("🔔 경기 알림 중 오류 (user=%s)", user_id, exc_info=True)
        # 📉 경쟁전 3·5연패 DM (본인에게만, 2026-12-14). 경기 알림을 꺼 둔 사람도 따로 받아요(설정은 따로).
        await match_feed.check_lose_streak(
            self.bot, user_id, matches, lambda m: _extract_player_match_stats(m, name, tag))

        if not keys:
            return None  # 알림만 올리러 들어온 경우예요 (미션은 다 깼거나 배정이 없어요)

        # ⚠️ 미션은 **오늘 것만**으로 판정해요. 일일 미션이라 어제 경기로 깨지면 안 돼요.
        matches = [
            m for m in matches
            if _is_today_kst((m.get("metadata") or {}).get("game_start"))
        ]
        if not matches:
            return None  # 오늘 한 경기가 없을 뿐 - 정상이에요

        stats = [s for s in (_extract_player_match_stats(m, name, tag) for m in matches) if s]

        for key in keys:
            achieved = False
            if key == "val_play":
                achieved = len(stats) >= 1
            elif key == "val_win":
                achieved = any(s["won"] for s in stats)
            elif key == "val_kills15":
                # 🚨 킬 수를 여기에 숫자로 적지 않아요. 안내문(`MISSIONS[...]["desc"]`)과 같은
                #    상수를 봐야 "20킬이라고 써놓고 15킬에 깨지는" 일이 없어요.
                achieved = any(s["kills"] >= mission_store.KILLS_TARGET for s in stats)
            elif key == "val_streak2":
                achieved = best_win_streak(matches, name, tag) >= 2
            elif key == "val_kd1":
                achieved = any(s["kills"] / max(s["deaths"], 1) >= 1.0 for s in stats)
            elif key == "val_comp":
                achieved = any(
                    ((m.get("metadata") or {}).get("mode") or "").lower() == "competitive"
                    for m in matches
                )
            if achieved:
                await self._complete(user_id, key, channel)
        return None

    # ------------------------------------------------------------------
    # 발로란트 미션 자동 판정 (30분마다)
    # ------------------------------------------------------------------
    @tasks.loop(minutes=AUTO_CHECK_MINUTES)
    async def auto_check_valorant(self):
        """연동해둔 사람들의 오늘 전적을 봇이 대신 확인해서 발로란트 미션을 깨줘요.

        예전엔 `/미션`을 직접 쳐야만 판정돼서 사실상 안 깨지는 미션이었어요."""
        user_ids = riot_account_store.all_discord_ids()
        if not user_ids:
            return

        valorant_keys = {key for key, info in MISSIONS.items() if info["kind"] == "valorant"}
        looked_up = completed = 0
        consecutive_failures = 0
        aborted = False
        for user_id in user_ids:
            # 🚪 서버를 나간 사람은 전적 조회부터 건너뛰어요(2026-12-07). 라이엇 연동은 나가도
            #    남아 있어서, 나간 사람 몫으로 30분마다 Henrik 호출을 쓰고 경기 카드까지 올렸어요.
            if not self._still_in_server(user_id):
                continue
            # 한 사람에서 예외가 새어나가면 나머지가 통째로 밀리고 루프까지 죽어요.
            try:
                # 🧍 사람 먼저(2026-12-13): 이 루프의 조회는 `/전적` 몫을 남겨두고만 나가요.
                #    배포 직후 이 루프가 도는 중에 `/전적`이 21.7초 걸린 게 실측이에요.
                #    `/미션`(사람이 직접 누름)은 같은 함수를 써도 여기를 안 거쳐서 그대로 빨라요.
                with henrik_api.background_priority():
                    newly, fetched = await self._auto_check_one(user_id, valorant_keys)
            except Exception as error:  # noqa: BLE001
                log.warning("⚠️ 발로란트 미션 자동 확인 실패(이 사람만 건너뜀): %s — %r", user_id, error)
                continue
            if newly is None:
                continue  # 확인할 미션이 없어서 API를 아예 안 불렀어요

            looked_up += 1
            completed += newly
            # 전적을 못 불러온 게 연달아 이어지면 개인 문제가 아니라 API가 죽은 거예요.
            consecutive_failures = 0 if fetched else consecutive_failures + 1
            if consecutive_failures >= AUTO_CHECK_ABORT_AFTER:
                aborted = True
                break
            await asyncio.sleep(AUTO_CHECK_GAP_SECONDS)

        if aborted:
            log.warning(
                "🎯 발로란트 미션 자동 확인을 중단했어요 — 전적 조회가 %d명 연속 실패했어요 "
                "(HenrikDev 장애로 보여요). %d분 뒤에 다시 시도해요.",
                consecutive_failures, AUTO_CHECK_MINUTES,
            )
        elif looked_up:
            log.info("🎯 발로란트 미션 자동 확인: %d명 조회, %d개 완료", looked_up, completed)

    def _still_in_server(self, user_id: int) -> bool:
        """봇이 있는 서버 중 하나라도 이 사람이 있으면 True.

        ⚠️ 확실할 때만 False예요. 봇이 아직 서버 목록·멤버 목록을 다 못 받았으면
        (막 켜졌을 때) 나간 걸로 치지 않아요 — 전원이 빠지는 것보다 낫거든요."""
        guilds = list(getattr(self.bot, "guilds", None) or [])
        if not guilds or not all(getattr(g, "chunked", True) for g in guilds):
            return True
        return any(g.get_member(user_id) is not None for g in guilds)

    async def _auto_check_one(
        self, user_id: int, valorant_keys: set[str]
    ) -> tuple[int | None, bool]:
        """한 사람 몫이에요. (이번에 깬 미션 수, 전적을 실제로 불러왔는지).

        🚨 **미션이 다 끝나도 조회해요**(2026-10-19). 전엔 `pending`이 비면 여기서 바로
        돌아가 API를 안 불렀는데, 🔔 경기 알림이 `_check_valorant` 안에 있어서
        **알림까지 같이 멈췄어요.** `val_win`이 배정돼 있으면 **이기는 순간** 발로 미션이
        끝나니, 그 뒤의 경기가 안 올라가서 "패배만 올라온다"로 보였어요.
        실측(10-19): `che0ngi1#0101` 님이 `val_play`·`val_comp`를 다 깨서 그 상태였어요.

        📉 호출량: 사람당 30분에 **최대 1회로 전과 같아요**(늘어나는 건 미션을 다 깬
        사람 몫뿐이에요). 연동 17명이면 분당 +0.6회고 한도는 키당 30회/분이에요.
        🚨 그래도 **루프를 따로 돌리진 말 것** — 그러면 사람당 2회가 되어 429가 나요.

        `ensure_today`를 여기서 부르는 건, 미션 문서가 `/미션`을 쳐야 생기기 때문이에요.
        문서가 없으면 자동 판정 대상에서 빠져버려요. 뽑히는 미션은 `user_id:날짜` 시드로
        정해져서, 봇이 미리 만들어도 유저가 직접 만들 때와 **똑같은 미션**이 나와요.

        ⚠️ **여기만 `adult`를 안 넘겨요**(2026-10-23). 이 루프엔 `user_id`밖에 없어서
        길드 멤버를 따로 찾아야 역할을 볼 수 있는데, 그만큼의 값이 없어요 - 이 루프가
        문서를 **처음 만드는** 경우에만 영향이 있고, 대상은 전부 연동자라 **발로 1 +
        서버 2**를 받아요. 즉 서버 슬롯이 🔞을 뺀 7종에서 뽑힐 뿐이고, 그 사람은
        어차피 다른 미션을 받으니 손해가 없어요. 반대로 여기서 `adult=True`로 두면
        **인증 없는 사람에게 못 깨는 미션이 깔려요.**"""
        today = mission_store.today_iso()
        if self._account_missing.get(user_id) == today:
            return None, False  # 오늘 이미 "그런 계정 없음"을 확인했어요

        doc = await mission_store.ensure_today(user_id, linked=True)
        done = set(doc.get("done") or [])
        pending = [
            key for key in (doc.get("picks") or [])
            if key in valorant_keys and key not in done
        ]
        # note가 None이면 정상 조회예요(오늘 경기가 없었을 뿐인 경우도 포함).
        # 문구가 돌아오면 전적을 못 불러온 거예요.
        # ⭐ `pending`이 비어 있어도 부르고, 그때는 🔔 알림만 올라가요(위 주석 참고).
        note = await self._check_valorant(user_id, pending, None)  # 알림은 아래에서 묶어 보내요
        fetched = note is None

        if note == ACCOUNT_NOT_FOUND_NOTE:
            # 이름·태그가 바뀐 계정이에요. 다시 불러도 계속 404라서 오늘은 건너뛰고,
            # 본인은 이유를 모르면 미션을 영영 못 깨니 하루 한 번만 알려줘요.
            self._account_missing[user_id] = today
            log.info("등록된 라이엇 계정을 못 찾았어요(오늘은 건너뛸게요): %s", user_id)
            await self._notify_account_missing(user_id)
            return 0, False

        after = await mission_store.ensure_today(user_id, linked=True)
        done_after = set(after.get("done") or [])
        newly = [key for key in pending if key in done_after]
        if newly:
            # 🏁 이번 묶음 직전엔 `newly`가 미완료였으니, 지금 전부 깼고 보너스 표시가 있으면
            #    그 보너스는 이번 묶음에서 나간 거예요(`complete()`가 이미 지급했어요).
            full_clear = bool(after.get("fullClear")) and set(after.get("picks") or []) <= done_after
            await self._notify_auto_complete(user_id, newly, full_clear)
        return len(newly), fetched

    async def _notify_account_missing(self, user_id: int):
        """연동해둔 계정을 라이엇에서 못 찾을 때 본인에게만 한 번 알려줘요."""
        user = self.bot.get_user(user_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(user_id)
            except discord.HTTPException:
                return
        try:
            await user.send(
                f"⚠️ {ACCOUNT_NOT_FOUND_NOTE}\n"
                "그때까지 발로란트 미션은 자동으로 확인되지 않아요."
            )
        except discord.HTTPException:
            pass  # DM을 막아둔 사람이에요. 로그에는 위에서 이미 남겼어요.

    async def _notify_auto_complete(self, user_id: int, keys: list[str], full_clear: bool = False):
        """자동으로 깬 미션은 본인에게만 DM으로 알려줘요.

        채널에 뿌리면 30분마다 알림이 쌓여서 시끄러워요. DM을 막아둔 사람은 그냥 넘어가요
        (코인은 이미 들어갔고, `/미션`에서 확인할 수 있어요).

        ⚠️ 이 DM은 게임이 끝난 직후에 와요. 다음 판 중이면 오버레이 알림으로 떠서 방해되니까
        `/알림설정`에서 끌 수 있어요(끄면 조용히 코인만 들어가요)."""
        if not await notify_prefs.is_enabled(user_id, "mission_dm"):
            return

        user = self.bot.get_user(user_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(user_id)
            except discord.HTTPException:
                return

        # 🚨 `len(keys) * 고정보상`으로 세면 안 돼요 — 희귀도마다 다르니 키별로 더해요.
        titles = " · ".join(
            f"{mission_store.rarity_of(key)['emoji']} {MISSIONS[key]['title']}" for key in keys
        )
        reward = mission_store.total_reward(keys)
        try:
            balance = await coin_wallet.get_balance(user_id)
            await user.send(
                f"🎯 발로란트 미션이 자동으로 완료됐어요 — **{titles}**\n"
                f"악귀코인 **+{reward}개** (보유 **{balance}개**) · 남은 미션은 `/미션`에서 볼 수 있어요"
                + (f"\n🏁 오늘 미션 **완주!** 보너스 **+{mission_store.FULL_CLEAR_BONUS}개**"
                   if full_clear else "")
            )
        except discord.HTTPException:
            log.info("자동 완료 DM을 못 보냈어요(차단/DM 비허용): %s", user_id)

    @auto_check_valorant.before_loop
    async def _before_auto_check(self):
        await self.bot.wait_until_ready()

    @auto_check_valorant.error
    async def _auto_check_error(self, error: BaseException):
        """루프가 예외로 멈추면 조용히 끝나버려요(로그 한 줄 말고는 티가 안 나요). 다시 켜둬요."""
        log.error("🚨 발로란트 미션 자동 확인 루프가 멈췄어요 — 다시 켤게요: %r", error, exc_info=error)
        self.auto_check_valorant.restart()

    # ------------------------------------------------------------------
    # /미션
    # ------------------------------------------------------------------
    @app_commands.command(name="미션", description="오늘의 미션과 진행 상황을 확인해요.")
    # ⚠️ 그룹이 "attendance"(=#포켓몬)에서 "mission"으로 바뀌었어요.
    #
    # 미션은 발로란트 미션이 핵심인데 정작 #포켓몬에 묶여 있었어요. `#🎯-미션-내용` 전용
    # 채널이 따로 있는데도요. 2026-09-29 기준 #포켓몬은 마지막 글이 9일 전인 죽은 채널이라,
    # 미션 완료율이 낮았던 이유 중 하나일 수 있어요. 설정값이 없으면 제한이 없어요.
    @restrict_to_channel("mission")
    async def show(self, interaction: discord.Interaction):
        await interaction.response.defer()

        user_id = interaction.user.id
        linked = await self._is_linked(user_id)
        adult = adult_check.is_adult(interaction.user)

        # ⚠️ 순서 주의: 1회성 미션 기록은 미션 문서 안에 들어가니, 문서를 먼저 만들어야 해요.
        doc = await mission_store.ensure_today(user_id, linked, adult)

        # 연동만 해두고 아직 보상을 못 받았으면 1회성 미션을 여기서 챙겨줘요.
        if linked and await mission_store.claim_one_time(user_id, "link_riot"):
            reward = ONE_TIME_MISSIONS["link_riot"]["reward"]
            await coin_wallet.add(user_id, reward, reason="미션:link_riot")
            await interaction.followup.send(
                f"🎉 **라이엇 계정 연동** 미션 완료! 악귀코인 **+{reward}개**",
                ephemeral=True,  # 미션 완료는 본인만 보이게 (2026-11-08)
            )

        # 발로란트 미션이 배정돼 있으면 지금 전적을 조회해서 판정해요.
        note = None
        valorant_keys = [k for k in doc["picks"] if MISSIONS[k]["kind"] == "valorant"]
        if valorant_keys:
            note = await self._check_valorant(user_id, valorant_keys, None)
            doc = await mission_store.ensure_today(user_id, linked, adult)  # 판정 결과 반영해서 다시 읽기

        lines = []
        for key in doc["picks"]:
            info = MISSIONS[key]
            done = key in doc.get("done", [])
            current = doc.get("progress", {}).get(key, 0)
            target = info["target"]
            # 🏅 희귀도와 보상을 **줄마다** 보여줘요. 이게 없으면 "왜 어떤 건 5코인이고
            #    어떤 건 1코인인지"를 설명할 자리가 없어서 차등이 버그처럼 보여요.
            rarity = mission_store.rarity_of(key)
            tag = f"{rarity['emoji']} `{rarity['label']} {rarity['reward']}코인`"

            if done:
                lines.append(f"✅ {tag} ~~**{info['title']}** — {info['desc']}~~")
            elif target > 1:
                lines.append(
                    f"⬜ {tag} **{info['title']}** — {info['desc']}\n"
                    f"　　진행 {min(current, target)}/{target}{info['unit']}"
                )
            else:
                lines.append(f"⬜ {tag} **{info['title']}** — {info['desc']}")

        # 🚨 `done`에는 오늘 깬 키만 들어 있어요(날짜가 바뀌면 비워져요). 그래도
        #    혹시 모르는 옛 키가 섞여 있으면 `reward_of`가 KeyError를 내니 걸러요.
        done_keys = [k for k in doc.get("done", []) if k in MISSIONS]
        done_count = len(done_keys)
        bonus = mission_store.FULL_CLEAR_BONUS
        earned = mission_store.total_reward(done_keys) + (bonus if doc.get("fullClear") else 0)
        # 오늘 배정된 걸 전부 깼을 때 받을 수 있는 총액(🏁 완주 보너스 포함). 사람마다 달라요.
        possible = mission_store.total_reward(doc["picks"]) + bonus
        embed = discord.Embed(
            title="🎯 오늘의 미션",
            description="\n".join(lines),
            color=0x57F287 if done_count == len(doc["picks"]) else 0x5865F2,
        )
        embed.add_field(
            name="오늘 획득",
            value=f"악귀코인 **{earned}개** / 전부 깨면 **{possible}개** "
                  f"({done_count}/{len(doc['picks'])} 완료 · 🏁 완주 보너스 {bonus}코인 포함)",
            inline=False,
        )
        if not linked:
            embed.add_field(
                name="💡 발로란트 미션도 받고 싶다면",
                value="`/전적`에서 본인 라이엇 계정을 등록하면 발로란트 미션이 배정되고, "
                      f"연동 보상으로 **{ONE_TIME_MISSIONS['link_riot']['reward']}코인**을 드려요.",
                inline=False,
            )
        if note:
            embed.set_footer(text=note)
        else:
            # 알림을 끄는 방법은 여기서 알려주는 게 제일 눈에 띄어요(미션 화면이니까요).
            embed.set_footer(text="미션 알림이 방해되면 /알림설정 에서 끌 수 있어요.")

        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Mission(bot))
