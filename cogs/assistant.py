"""❓ 봇 매니저 — 전용 채널에 질문을 적으면 봇 쓰는 법을 알려줘요.

## 왜 만들었나 (2026-10-18)

기능은 쌓였는데 **사람들이 못 쓰고 있었어요.** 실측으로 `/악귀상점` 구매 0건(열흘),
카드 거래 1건, 낚시 수혜자 12명. 구매력이 아니라 발견·사용법 문제예요.
`#🤖-봇-사용법` 글은 길어서 안 읽어요. 그래서 **물어보면 답하는 창구**를 하나 둬요.

## 두 갈래로 답해요 (하이브리드 — 사용자 결정)

1. 🆓 **규칙 매칭** — 키워드가 또렷하면 `utils/faq_knowledge.py`의 주제를 그대로 보여줘요.
   돈이 안 들고 즉시 답해요. 실측상 흔한 질문의 3/4이 여기서 끝나요.
2. 🤖 **Claude (Haiku 4.5)** — 규칙이 못 잡은 자연어 질문만 넘겨요. 지식 베이스를
   시스템 프롬프트로 먹이고, 거기 없는 건 모른다고 답하게 해요.

## 🚨 MESSAGE CONTENT INTENT가 필요해요 (전용 채널 쪽만)

메시지 **내용**을 읽는 건 특권 인텐트예요. 개발자 포털에서 안 켜고 코드에서만 켜면
**봇이 로그인에서 죽어요**(members 인텐트와 같아요). 그래서 `bot.py`가 환경변수
`ASSISTANT_READ_MESSAGES`로 잠가 뒀어요. 순서를 지켜주세요.

  1. 개발자 포털 > Bot > Privileged Gateway Intents > **MESSAGE CONTENT INTENT** 켜기
  2. `flyctl secrets set ASSISTANT_READ_MESSAGES=1`

인텐트를 안 켜도 `/도움` 명령어는 그냥 돼요. 전용 채널만 안 듣는 거예요.

## 비용 안전장치

- `utils/assistant_store.py`가 **사람별·서버별 하루 한도**를 세요. 넘으면 규칙 답변만 해요.
- 같은 사람이 연달아 긁지 못하게 쿨다운이 있어요.
- Claude 호출이 실패하면 세어둔 자리를 돌려줘요(돈이 안 나갔으니까요).
- 🚨 **`anthropic` 패키지나 API 키가 없어도 cog는 떠야 해요.** 안내 기능이 통째로
  사라지면 그게 더 나빠요. 그 경우 규칙 매칭만으로 동작해요.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

import discord
from discord import app_commands
from discord.ext import commands

from utils import assistant_store, faq_knowledge
from utils.channel_check import get_allowed_channel_id

log = logging.getLogger(__name__)

CHANNEL_GROUP = "assistant"
CHANNEL_ENV = "ASSISTANT_CHANNEL_ID"
# 💡 건의함의 채널 그룹이에요. `cogs/suggestion.py`의 `CHANNEL_GROUP`과 같은 값이어야 해요.
# 🚨 그 모듈을 import하지 않아요 — 건의함 쪽이 매니저를 다시 참조해서 순환이 생겨요.
SUGGEST_GROUP = "suggestion"

# 모델은 사용자가 Haiku 4.5로 정했어요(2026-10-18). 질문 하나에 몇 원 수준이에요.
# ⚠️ Haiku 4.5는 `output_config.effort`와 adaptive thinking을 안 받아요(400). 보내지 마세요.
MODEL = os.getenv("ASSISTANT_MODEL", "claude-haiku-4-5")
MAX_TOKENS = 600
API_TIMEOUT = 25.0

MIN_QUESTION_LEN = 2
MAX_QUESTION_LEN = 300
USER_COOLDOWN = 6.0        # 같은 사람이 Claude를 다시 부를 수 있는 간격(초)

RULE_COLOR = 0x3B82F6
AI_COLOR = 0x8B5CF6
MISS_COLOR = 0x6B7280

AI_FOOTER = "-# 🤖 AI가 쓴 답이라 틀릴 수 있어요. 이상하면 매니저에게 물어봐 주세요."


def _is_enabled_for_messages() -> bool:
    """전용 채널 듣기가 켜져 있나. (포털 인텐트를 켠 뒤 secrets로 올리는 스위치예요)"""
    return os.getenv("ASSISTANT_READ_MESSAGES", "").strip() in {"1", "true", "True", "yes"}


def suggest_hint() -> str:
    """"바라는 것"을 `/건의`로 보내는 한 줄. 채널이 지정돼 있으면 멘션으로 걸어요.

    🚨 **이 다리가 없으면 바람이 아무 데도 안 남아요.** 2026-10-18에 누가 낚시 값
    조정을 물었는데 AI가 "매니저분께 직접 말씀해 주세요"로 끝냈어요. 그날 건의함은
    0건이었고, 정작 `💡｜기능-추천방`에는 **평문 건의가 다섯 건 넘게** 쌓여 있었어요.
    두 기능이 서로를 몰라서 둘 다 안 쓰인 거예요."""
    channel_id = get_allowed_channel_id(SUGGEST_GROUP)
    where = f"<#{channel_id}>" if channel_id else "`💡｜기능-추천방`"
    return (
        f"{where} 에서 **`/건의`** 로 올려주세요. 번호가 붙어서 "
        "**반영됐는지 추적**돼요.\n"
        "-# 그 채널에 그냥 적고, 봇이 달아주는 💡 를 눌러도 똑같이 올라가요."
    )


class Assistant(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._client = None
        self._client_ready = False
        self._last_call: dict[int, float] = {}
        self._channel_cache: tuple[float, int | None] = (0.0, None)

    async def cog_load(self):
        # 🚨 "막히는 자리"에 뿌린 ❓ 버튼은 봇이 재시작돼도 살아 있어야 해요.
        #    여기서 등록하지 않으면 재시작 뒤에 누른 사람이 "상호작용 실패"를 봐요.
        #    버튼을 보내는 쪽은 `utils/channel_check.py`예요.
        from utils.ask_hint import AskHintView
        self.bot.add_view(AskHintView())

    # ── Claude 클라이언트 (있으면 쓰고 없으면 규칙만) ──────────────────────
    def _claude(self):
        """lazy 초기화. 패키지나 키가 없으면 None이고, 그땐 규칙 매칭만 돌아가요."""
        if self._client_ready:
            return self._client
        self._client_ready = True

        if not os.getenv("ANTHROPIC_API_KEY"):
            log.info("❓ 매니저: ANTHROPIC_API_KEY가 없어서 규칙 매칭만 써요.")
            return None
        try:
            from anthropic import AsyncAnthropic
        except ImportError:
            log.warning("❓ 매니저: anthropic 패키지가 없어서 규칙 매칭만 써요.")
            return None

        self._client = AsyncAnthropic(timeout=API_TIMEOUT, max_retries=1)
        log.info("❓ 매니저: Claude(%s) 준비됐어요.", MODEL)
        return self._client

    # ── 채널 판정 ────────────────────────────────────────────────────────
    def _assistant_channel_id(self) -> int | None:
        """허용 채널 ID. `/채널설정`은 파일을 읽으니 **30초 캐시**를 둬요.

        ⚠️ `on_message`는 서버의 모든 메시지마다 불려요. 매번 파일을 읽으면
        채팅이 활발할 때 이벤트 루프에 디스크 I/O가 계속 끼어들어요."""
        now = time.monotonic()
        cached_at, value = self._channel_cache
        if now - cached_at < 30.0:
            return value
        value = get_allowed_channel_id(CHANNEL_GROUP, CHANNEL_ENV)
        self._channel_cache = (now, value)
        return value

    # ── 답변 만들기 ──────────────────────────────────────────────────────
    def _rule_embed(self, topic: faq_knowledge.Topic) -> discord.Embed:
        embed = discord.Embed(
            title=topic.title,
            description=topic.text(),
            color=RULE_COLOR,
        )
        if topic.commands:
            embed.add_field(
                name="관련 명령어",
                value=" · ".join(f"`{c}`" for c in topic.commands),
                inline=False,
            )
        return embed

    def _miss_embed(self, related: list[faq_knowledge.Topic], note: str) -> discord.Embed:
        embed = discord.Embed(
            title="❓ 정확히는 잘 모르겠어요",
            description=note,
            color=MISS_COLOR,
        )
        if related:
            embed.add_field(
                name="혹시 이거 찾으셨나요?",
                value="\n".join(f"· {t.title} — {' · '.join(t.commands[:3])}" for t in related),
                inline=False,
            )
        # 🚨 못 답한 질문의 상당수는 "바라는 것"이에요(2026-10-18에 실제로 낚시 값 조정
        #    얘기가 들어왔는데 "매니저에게 물어보세요"로 끝나 아무 데도 안 남았어요).
        #    여기서 `/건의`로 다리를 놓어 둬요. → feedback/건의함 0건 문제와 같은 줄기예요.
        embed.add_field(name="바라는 게 있어서 물으신 거면", value=suggest_hint(), inline=False)
        return embed

    async def _ask_claude(self, question: str) -> str | None:
        """Claude에게 물어 답 텍스트를 받아요. 실패하면 None (부른 쪽이 폴백해요)."""
        client = self._claude()
        if client is None:
            return None

        system = faq_knowledge.build_system_prompt(self.bot)
        try:
            message = await client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=[
                    {
                        "type": "text",
                        "text": system,
                        # 연달아 질문이 들어오면 지식 베이스를 캐시에서 읽어요(입력값 90% 절약).
                        # ⚠️ Haiku 4.5는 캐시가 붙는 최소 길이가 4096토큰이에요. 그보다 짧으면
                        #    에러 없이 **조용히 캐시가 안 걸려요**(동작은 정상이고 값만 못 깎아요).
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": question}],
            )
        except asyncio.TimeoutError:
            log.warning("❓ 매니저: Claude 응답이 늦어서 끊었어요.")
            return None
        except Exception:  # noqa: BLE001
            log.warning("❓ 매니저: Claude 호출 실패", exc_info=True)
            return None

        # 💰 이 cog 는 `utils/ai.ask()` 를 안 거치고 직접 불러요. 사용량 기록만은 같은 곳에 남겨요
        #    (빠뜨리면 브리핑의 'AI 사용량' 탭에서 봇 매니저 몫이 조용히 빠져요).
        try:
            from utils.ai import _usage_put_sync
            await asyncio.to_thread(_usage_put_sync, "봇매니저", message)
        except Exception:  # noqa: BLE001
            log.warning("❓ 매니저: 사용량 기록 실패 (답변은 그대로 써요)")

        if message.stop_reason == "refusal":
            log.info("❓ 매니저: Claude가 답변을 거절했어요.")
            return None

        parts = [b.text for b in message.content if getattr(b, "type", None) == "text"]
        answer = "\n".join(parts).strip()
        if not answer:
            return None

        usage = message.usage
        log.info(
            "❓ 매니저 Claude 응답 (입력 %s · 캐시읽기 %s · 출력 %s)",
            usage.input_tokens,
            getattr(usage, "cache_read_input_tokens", 0),
            usage.output_tokens,
        )
        return answer

    async def answer(self, question: str, user_id: int) -> tuple[discord.Embed, bool]:
        """(보낼 임베드, Claude를 썼나). 규칙 → Claude → 폴백 순이에요."""
        question = question.strip()
        topic, related = faq_knowledge.search(question)

        # ⒜ 규칙으로 또렷하면 거기서 끝. 돈이 안 들어요.
        if topic is not None:
            return self._rule_embed(topic), False

        # ⒝ 쿨다운 — 같은 사람이 연달아 긁는 걸 막아요.
        now = time.monotonic()
        last = self._last_call.get(user_id, 0.0)
        if now - last < USER_COOLDOWN:
            return self._miss_embed(
                related,
                f"잠깐만요, {USER_COOLDOWN:.0f}초쯤 뒤에 다시 물어봐 주세요. "
                "(연달아 물으면 비용이 커져서 조금 쉬어요)",
            ), False

        # ⒞ 하루 한도 — 자리를 **먼저** 잡아요(부른 뒤에 세면 한도를 넘겨요).
        allowed, reason = await assistant_store.take(user_id)
        if not allowed:
            note = (
                "오늘 제가 답할 수 있는 양을 다 썼어요. 내일 다시 물어봐 주세요."
                if reason == "guild"
                else f"오늘 하루 {assistant_store.PER_USER_DAILY}번까지만 답할 수 있어요. "
                "아래에서 찾아보거나 내일 다시 물어봐 주세요."
            )
            return self._miss_embed(related, note), False

        self._last_call[user_id] = now
        answer = await self._ask_claude(question)

        if answer is None:
            await assistant_store.refund(user_id)  # 돈이 안 나갔으니 한도도 돌려줘요
            return self._miss_embed(
                related,
                "지금은 제가 답을 만들지 못했어요. 아래에서 찾아봐 주세요.",
            ), False

        embed = discord.Embed(
            description=f"{answer}\n\n{AI_FOOTER}",
            color=AI_COLOR,
        )
        return embed, True

    # ── 듣는 자리 ────────────────────────────────────────────────────────
    def _in_assistant_channel(self, message: discord.Message) -> bool:
        channel_id = self._assistant_channel_id()
        if channel_id is None:
            return False  # 아직 `/채널설정 봇 매니저`를 안 했어요 → 조용한 기본값
        # 그 채널 안의 스레드도 허용해요(다른 명령어의 채널 제한과 같은 규칙이에요).
        parent_id = getattr(message.channel, "parent_id", None)
        return message.channel.id == channel_id or parent_id == channel_id

    def _question_from_mention(self, message: discord.Message) -> str | None:
        """봇을 멘션한 글에서 질문만 떼어내요. 멘션이 아니면 None이에요.

        ⭐ **어디서든 답하는 자리**(2026-10-23). 전용 채널에만 뒀더니 닷새 동안 실사용이
        1건이었어요. 멘션은 **불러야만 반응**하니까 채널이 시끄러워지지 않아요.

        🚨 `@everyone`·`@here`로는 안 불려요. 공지 한 줄에 봇이 끼어들면 최악이에요.
        🚨 역할 멘션도 아니에요 — `message.mentions`는 **사용자 멘션만** 담아요."""
        if self.bot.user is None or message.mention_everyone:
            return None
        if self.bot.user not in message.mentions:
            return None

        # `<@123>`·`<@!123>` 두 형태를 다 떼어내요(옛 클라이언트가 `!`를 붙여요).
        text = (message.content or "")
        for form in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
            text = text.replace(form, " ")
        return text.strip()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or message.guild is None:
            return
        if not message.content:
            return

        # ⒜ 멘션은 **어느 채널에서나** 받아요. 인텐트가 꺼져 있어도 디스코드가
        #    "봇을 멘션한 글"의 내용은 보내주기 때문에 이 길은 그대로 돼요.
        question = self._question_from_mention(message)
        # 🚫 2026-12-09 사용자 결정: **❓봇에게-질문 채널 밖에선 멘션해도 답하지 않아요.**
        #    일반 채팅에서 봇을 부르거나 봇 글에 답장(답장도 멘션으로 잡혀요)하면 AI 답이
        #    끼어들어서 대화가 끊겼어요. 다른 채널에선 `/도움`을 쓰면 돼요.
        if question is not None and not self._in_assistant_channel(message):
            return

        # ⒝ 전용 채널에서는 멘션 없이 그냥 적어도 돼요(내용을 읽어야 하니 인텐트 필요).
        mentioned = question is not None
        if question is None:
            if not _is_enabled_for_messages() or not self._in_assistant_channel(message):
                return
            question = message.content.strip()

        if len(question) < MIN_QUESTION_LEN:
            # 멘션만 하고 아무것도 안 적은 경우예요. 부른 건 분명하니까 **답은 해요**
            # (조용히 무시하면 "봇이 고장났나" 싶어서 다시 안 불러요). AI는 안 써요.
            if mentioned:
                await message.reply(
                    "네, 불렀어요? **하고 싶은 걸 말로 적어주세요.** 명령어 이름은 몰라도 돼요.\n"
                    f"> @{self.bot.user.display_name} 코인 어떻게 모아?\n"
                    "> 낚시대 어디서 사?",
                    mention_author=False,
                )
            return
        if len(question) > MAX_QUESTION_LEN:
            await message.reply(
                f"질문이 너무 길어요. {MAX_QUESTION_LEN}자 안쪽으로 줄여서 다시 물어봐 주세요.",
                mention_author=False,
            )
            return

        async with message.channel.typing():
            embed, _used_ai = await self.answer(question, message.author.id)
        await message.reply(embed=embed, mention_author=False)

    # ── 명령어 (인텐트 없이도 되는 쪽) ───────────────────────────────────
    @app_commands.command(
        name="도움",
        description="봇 쓰는 법을 물어보세요. (예: 코인 어떻게 모아?)",
    )
    @app_commands.describe(질문="궁금한 점을 그냥 한국어로 적어주세요.")
    async def help_command(self, interaction: discord.Interaction, 질문: str):
        """🚨 Claude 호출은 3초를 넘길 수 있어서 **먼저 `defer()`로 토큰을 받아둬요.**
        (이 저장소의 상호작용 만료 사고가 전부 이 순서를 어겨서 났어요)"""
        await interaction.response.defer(thinking=True)

        question = 질문.strip()
        if len(question) < MIN_QUESTION_LEN:
            await interaction.followup.send("질문을 조금 더 자세히 적어주세요.", ephemeral=True)
            return
        if len(question) > MAX_QUESTION_LEN:
            await interaction.followup.send(
                f"질문이 너무 길어요. {MAX_QUESTION_LEN}자 안쪽으로 줄여주세요.", ephemeral=True
            )
            return

        embed, _used_ai = await self.answer(question, interaction.user.id)
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Assistant(bot))
