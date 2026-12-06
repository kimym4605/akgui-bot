"""`/악귀상점` + 🪙 **상설 패널** - 악귀코인을 쓰는 곳을 한 군데로 모았어요.

## 왜 만들었나 (2026-10-05 실측)

코인은 쌓이기만 했어요. `coin_log` 668건 중 **지급 662건 / 소비 6건**, 지갑 57개에 869코인.
소비처가 `/칭호구매`(30코인) 하나뿐인데 **지갑 중앙값이 3코인**이라, 절반 이상은 코인을
쓸 방법이 아예 없었어요. 그래서 지갑 구간별로 품목을 뒀어요.

| 품목 | 가격 | 노리는 구간 |
|---|---|---|
| 🎲 미션 리롤권 | 2코인 (하루 1회) | 중앙값 3코인 — 거의 전원 |
| 🏷️ 칭호 10일권 | 10코인 | 10코인 이상 22명 |
| 🎨 프로필 카드 테마 | 15코인 (영구) | 30코인 이상 10명 |

리롤권은 **싱크로는 약해요**(2코인 내고 1코인짜리 미션을 깨니 순 소모 1코인). 그쪽 역할은
미션 완료율이고, 코인을 실제로 태우는 건 칭호·테마예요.

🚨 **위 표의 리롤권 2코인은 2026-11-02에 `REROLL_PRICE = 4`로 올랐어요.** 미션 보상이
   희귀도별(🟢1·🔵3·🟣5)로 갈리면서 "2코인 내고 평균 3.5코인짜리를 받는" 발행원이
   됐거든요. 그래서 이제 **순 소모가 아니라 최소 0**이에요 — 자세한 계산은
   `utils/mission_store.REROLL_PRICE` 주석에 있어요.
   ⚠️ 2026-10-05 당시 지갑 중앙값이 3코인이었으니 4코인은 그때 기준으로 비싼 편이에요.
      리롤권은 출시 후 **사용 0건**이라 올려도 잃을 실사용이 없다고 보고 올렸어요.

⚠️ 칭호는 이름·색을 받아야 해서 모달이 필요해요. 그건 `/칭호구매`가 이미 하고 있으니
여기서는 **그 명령어로 안내만** 해요(같은 모달을 두 벌 들고 있으면 한쪽만 고치는 사고가 나요).

## 🪙 상설 패널 (2026-10-27)

🔴 **리롤권·보호권·테마는 22일째 0건이에요.** 10-06 · 10-15 · 10-27 세 번 재봤어요.
구매력 문제가 아니에요 — 그때도 살 수 있는 사람이 수십 명이었고, 같은 날 만든
🔓 한도 연장권은 팔렸어요. 차이는 **막힌 그 자리에서 파는가**였어요.
`/악귀상점`은 **"있는 줄 알고 쳐야" 열려요.** 즉 문턱이 품목이 아니라 **명령어**예요.
→ [[feedback_pickup_plaintext_not_slash_command]]가 💡건의·📅일정·❓매니저에서 같은
   진단을 세 번 찍었어요(슬래시 명령어가 문턱이었다).

그래서 **상점을 방 하나에 꺼내 놓고** 가격표가 늘 보이게 했어요(`ShopPanelView`).
명령어를 몰라도 눈에 들어오고, 누르면 그 자리에서 사져요.
📌 **며칠 뒤 `coin_log`의 `note`로 재볼 것** — `미션리롤` · `출석보호권` · `카드테마:*`
   건수가 0에서 움직이면 진단이 맞은 거예요. 안 움직이면 남은 건 **동기**라서,
   그때는 진열이 아니라 품목 자체를 손봐야 해요.
"""
import logging
import os
import re

import discord
from discord import app_commands
from discord.ext import commands

from utils import (
    adult_check, attend_service, coin_wallet, cosmetic_store, inventory_store,
    mission_store, riot_account_store, theme_request_store,
)
from utils.channel_check import get_allowed_channel_id
from utils.interaction_ack import ack
from utils.inventory_store import PROTECT_MAX, PROTECT_PRICE
from utils.mission_store import MISSIONS, REROLL_LIMIT_PER_DAY, REROLL_PRICE
from utils.fish_data import (
    DAILY_CAST_CAP, ROD_DURABILITY, ROD_PRICE, SMALL_ROD_DURABILITY,
    SMALL_ROD_PRICE, STREAK_CAST_BONUS, STREAK_CAST_EVERY, STREAK_CAST_MAX,
    long_streak_note,
)
from utils.profile_card import (
    ALL_THEMES, CHARACTER_THEME_PRICE, CHARACTER_THEMES, COLOR_THEME_PRICE,
    CUSTOM_THEME, CUSTOM_THEME_KEY, CUSTOM_THEME_PRICE, THEMES, is_character, price_of,
)
from utils.title_store import (
    TITLE_DAYS, TITLE_ICON_EMOJI_PRICE, TITLE_ICON_IMAGE_PRICE, TITLE_PLANS,
)
from utils.custom_emoji import akg_icon

log = logging.getLogger(__name__)

# 리롤 실패 사유별 안내. 사유 문자열은 mission_store._reroll_sync가 정해요.
REROLL_ERRORS = {
    "no_doc": "오늘 미션을 아직 안 받았어요. `/미션`을 한 번 쳐주세요.",
    "not_assigned": "그 미션은 오늘 배정된 게 아니에요. `/미션`으로 다시 확인해주세요.",
    "already_done": "이미 깬 미션은 바꿀 수 없어요.",
    "limit": f"리롤은 하루 **{REROLL_LIMIT_PER_DAY}번**까지예요. 내일 다시 올 수 있어요.",
    "exhausted": "바꿀 수 있는 서버 미션이 더 없어요.",
    "race": "방금 다른 처리가 먼저 들어갔어요. 다시 눌러주세요.",
}


def _item_fields(state: dict | None = None) -> list[tuple[str, str]]:
    """품목 설명 — **진열장 한 벌**이에요.

    `/악귀상점`(본인만 보임)과 🪙 상설 패널(공개)이 둘 다 이걸 써요.
    🚨 **설명·가격을 두 벌 들고 있으면 안 돼요.** 실제로 "(하루 1개)" 라벨이
       한쪽에만 남아서, 제한이 풀린 뒤에도 10명이 88개를 산 뒤까지 거짓으로
       떠 있었어요(2026-10-17).
    🚨 그래서 **숫자를 손으로 적지 않아요** — 상수를 그대로 끼워 넣어서
       `ROD_PRICE`·`DAILY_CAST_CAP` 같은 값만 바꾸면 안내문이 따라와요.

    `state`를 주면 그 사람의 보유·남은 횟수 줄을 덧붙여요. **안 주면 빼요** —
    공개 패널은 봇 전체에 메시지가 하나뿐이라, 누구의 값을 적어도 나머지
    전원에게는 거짓이 돼요.
    """
    fields: list[tuple[str, str]] = []

    fields.append((
        f"🎣 낚시대 — {ROD_PRICE}코인 / 🪝 소형 — {SMALL_ROD_PRICE}코인",
        f"**{ROD_DURABILITY}번** 던질 수 있어요. 다 쓰면 부서져요.\n"
        f"　└ 🪝 **소형**은 {SMALL_ROD_PRICE}코인에 **{SMALL_ROD_DURABILITY}번** — "
        "횟수당 값이 **똑같아요.** 코인이 적을 때 시작용이에요\n"
        "　└ 낚시는 낚시대가 있어야 해요 · 꽝 없이 **반드시 물고기가 나와요**\n"
        + (f"　└ ⏳ 던지는 건 **하루 {DAILY_CAST_CAP}번**까지예요 "
           "(낚시대 개수는 제한 없어요 · 남은 횟수는 다음 날로 넘어가요)\n"
           # ⭐ 7차 연속 출석 보너스. 🚨 **여기도 상수에서 뽑아요** — 공개 패널이라
           #    사람별 값은 못 넣지만, 규칙 자체는 알려줘야 눌러볼 수 있어요.
           + (f"　└ 🔥 `/출석`을 **{STREAK_CAST_EVERY}일 연속**하면 "
              f"**+{STREAK_CAST_BONUS}번** 늘어나요 (최대 +{STREAK_CAST_MAX}번"
              # ⭐ 2026-11-08 2단계(장기 연속). 문구는 fish_data가 만들어요.
              + (f" · 그 뒤로 {long_streak_note()}" if long_streak_note() else "")
              + ")\n"
              if STREAK_CAST_MAX else "")
           if DAILY_CAST_CAP else
           "　└ **몇 개든** 살 수 있어요 (하루 제한 없어요)\n")
        + "　└ 잡은 건 `/어항`에 쌓였다가 `/물고기판매`로 한 번에 팔려요",
    ))

    reroll = (
        "오늘 **아직 못 깬 미션 1개**를 다른 서버 미션으로 바꿔요.\n"
        "　└ 발로란트를 안 하는 날 발로 미션이 뽑혔을 때 쓰면 좋아요\n"
        f"　└ 하루 **{REROLL_LIMIT_PER_DAY}번**까지 쓸 수 있어요"
    )
    if state:
        reroll += (f"\n　└ 오늘 남은 횟수: "
                   f"**{state['rerolls_left']}/{REROLL_LIMIT_PER_DAY}회**")
    fields.append((f"🎲 미션 리롤권 — {REROLL_PRICE}코인", reroll))

    fields.append((
        f"🏷️ 칭호 — {TITLE_PLANS[10]}코인(10일) / {TITLE_PLANS[TITLE_DAYS]}코인({TITLE_DAYS}일)",
        "이름과 색을 직접 정하는 나만의 역할이에요.\n"
        "　└ `/칭호구매` 에서 기간을 골라 사요 (기간이 남았을 때 또 사면 이어붙어요)\n"
        f"　└ 🎖️ `/칭호아이콘` 으로 칭호 옆에 아이콘 — 이모지 **{TITLE_ICON_EMOJI_PRICE}코인** · "
        f"그림 **{TITLE_ICON_IMAGE_PRICE}코인**(방장 승인)",
    ))

    protect = (
        "하루 빠져도 **연속 출석이 안 끊겨요.** 다음 출석 때 자동으로 쓰여요.\n"
        "　└ 살릴 수 있는 건 **하루치**예요 (이틀 이상 빠지면 못 살려요)\n"
        f"　└ 최대 **{PROTECT_MAX}장**까지 가질 수 있어요"
    )
    if state:
        protect += f"\n　└ 지금 가진 보호권: **{state['protects']}/{PROTECT_MAX}장**"
    fields.append((f"🧊 출석 보호권 — {PROTECT_PRICE}코인", protect))

    # 🎴 2026-11-03부터 **색 테마와 캐릭터 테마의 값이 달라요.** 한 가격만 적으면
    #    거짓이 돼요 — 고른 쪽에 따라 다른 금액이 빠지니까요.
    theme = (f"`/프로필` 카드 배경을 바꿔요.\n"
             f"　└ 🎨 **색 테마** {len(THEMES)}종 — {COLOR_THEME_PRICE}코인\n")
    if CHARACTER_THEMES:
        theme += (f"　└ 🎴 **그림 테마** {len(CHARACTER_THEMES)}종 — "
                  f"{CHARACTER_THEME_PRICE}코인 (그림이 배경으로 깔려요)\n")
    # 🖼️ 2026-11-15. 승인제라 "바로 바뀐다"고 적으면 거짓이에요 → 승인·환불을 같이 적어요.
    theme += (f"　└ 🖼️ **내 그림** — {CUSTOM_THEME_PRICE}코인 · `/커스텀테마`로 올리면 "
              "방장 확인 후 적용 (거절 시 전액 환불)\n")
    theme += "　└ 📮 원하는 캐릭터가 없으면 테마 화면에서 **요청**할 수 있어요\n"
    if state:
        owned_extra = [t for t in state["themes"] if t != cosmetic_store.DEFAULT_THEME]
        selected = state["theme"]
        _sel = CUSTOM_THEME if selected == CUSTOM_THEME_KEY else ALL_THEMES.get(selected, THEMES['기본'])
        theme += (
            f"　└ 지금 쓰는 테마: "
            f"**{_sel['emoji']} {selected}**\n"
            f"　└ 가진 테마: "
            f"{('**' + '** · **'.join(owned_extra) + '**') if owned_extra else '기본만'}"
        )
    else:
        theme += "　└ 한 번 사면 **영구히** 남아서 언제든 다시 골라 쓸 수 있어요"
    # 🚨 가격을 손으로 적지 않아요 — 캐릭터 테마가 없으면 범위 표기가 거짓이 돼요.
    _price_label = f"{COLOR_THEME_PRICE}~{CUSTOM_THEME_PRICE}코인"
    fields.append((f"🎨 프로필 카드 테마 — {_price_label} (영구)", theme))

    return fields


def _shop_embed(balance: int, rerolls_left: int, owned: list[str], selected: str,
                protects: int) -> discord.Embed:
    """`/악귀상점` · 🪙 버튼 — **본인에게만** 보이는 화면이에요(잔액·보유 포함)."""
    embed = discord.Embed(
        title="🪙 악귀상점",
        description=f"내 악귀코인: **{balance}개**\n`/출석` · `/미션` · `/업적`으로 모아요.",
        color=0xFFC850,
    )
    state = {
        "rerolls_left": rerolls_left,
        "protects": protects,
        "themes": owned,
        "theme": selected,
    }
    for name, value in _item_fields(state):
        embed.add_field(name=name, value=value, inline=False)
    embed.set_footer(text="아래 버튼으로 바로 쓸 수 있어요. 나에게만 보여요.")
    return embed


def _panel_embed() -> discord.Embed:
    """🪙 상설 패널 — 상점 채널에 **공개로 박아두는** 가격표예요.

    🚨 사람별 값(잔액·보유·남은 횟수)을 **넣지 않아요.** 메시지가 하나뿐이라
       누구의 값을 적어도 나머지 전원에게 거짓이 돼요. 그건 🪙 버튼이
       본인에게만 보이게 띄워줘요.
    """
    embed = discord.Embed(
        title="🪙 악귀상점",
        description=(
            "악귀코인으로 살 수 있는 것들이에요.\n"
            "**아래 버튼을 누르면 그 자리에서 바로 사져요** — 누른 사람에게만 보여요."
        ),
        color=0xFFC850,
    )
    for name, value in _item_fields():
        embed.add_field(name=name, value=value, inline=False)
    embed.add_field(
        name="🪙 악귀코인은 어디서 모아요?",
        value=(
            "`/출석` 매일 · `/미션` 하루 3개 · `/업적` 달성 · 🎣 낚시로 잡아서 팔기\n"
            "　└ 내 코인과 보유 목록은 맨 아래 **🪙 내 코인·보유** 버튼으로 봐요"
        ),
        inline=False,
    )
    embed.set_footer(text="이 패널은 항상 여기 있어요 · 명령어로도 열려요: /악귀상점")
    return embed


class RerollSelect(discord.ui.Select):
    """오늘 못 깬 미션만 골라서 보여줘요."""

    def __init__(self, pending: list[str]):
        # 🏅 **보상을 라벨에 적어요.** 미션마다 보상이 달라진 뒤로(2026-11-02), 뭘
        #    버리는지 모르면 고를 수가 없어요. 🚨 숫자는 `reward_of`에서 꺼내요.
        options = [
            discord.SelectOption(
                label=f"{MISSIONS[key]['title']} ({mission_store.reward_of(key)}코인)",
                value=key,
                description=MISSIONS[key]["desc"][:100],
                emoji="🔫" if MISSIONS[key]["kind"] == "valorant" else "💬",
            )
            for key in pending[:25]
        ]
        super().__init__(placeholder="바꿀 미션을 골라주세요", options=options, min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        await self.view.do_reroll(interaction, self.values[0])  # type: ignore[attr-defined]


class RerollView(discord.ui.View):
    def __init__(self, user_id: int, pending: list[str]):
        super().__init__(timeout=180)
        self.user_id = user_id
        self.add_item(RerollSelect(pending))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    async def do_reroll(self, interaction: discord.Interaction, key: str):
        # 🚨 **코인보다 `ack`가 먼저예요.** 전에는 코인을 뺀 뒤 DB를 네 번 다녀와서야
        #    첫 응답을 했어요. 3초를 넘기면 `10062`로 터지는데, 그 순서에선
        #    **코인은 빠지고 미션은 바뀐 채 유저는 아무 화면도 못 봐요.**
        #    받지 못했으면 코인을 건드리기 전에 빠져나와요. -> utils/interaction_ack.py
        if not await ack(interaction):
            return

        # ⚠️ 코인부터 빼요. 미션을 먼저 바꾸면 코인이 모자랄 때 공짜 리롤이 돼요.
        if not await coin_wallet.spend(interaction.user.id, REROLL_PRICE, reason="미션리롤"):
            balance = await coin_wallet.get_balance(interaction.user.id)
            await interaction.edit_original_response(
                content=f"악귀코인이 부족해요. 리롤권은 **{REROLL_PRICE}개**가 필요한데 "
                        f"지금 **{balance}개** 갖고 있어요.",
                embed=None, view=None,
            )
            return

        # ⚠️ `adult`를 넘겨야 해요. 안 넘기면 성인 인증자도 🔞 미션으로는 안 바뀌고,
        #    거꾸로 True로 고정하면 인증 없는 사람이 **못 깨는 미션**을 REROLL_PRICE만큼 내고 사게 돼요.
        new_key, reason = await mission_store.reroll(
            interaction.user.id, key, adult_check.is_adult(interaction.user)
        )
        if new_key is None:
            # 바꾸지 못했으면 반드시 돌려줘요(실패 사유와 무관하게).
            await coin_wallet.add(interaction.user.id, REROLL_PRICE, reason="미션리롤 실패 환불")
            await interaction.edit_original_response(
                content=f"⚠️ {REROLL_ERRORS.get(reason, '바꾸지 못했어요.')} (코인은 돌려드렸어요)",
                embed=None, view=None,
            )
            return

        # 📥 오늘 이미 한 행동이면 리롤과 동시에 완료돼요(`mission_store._reroll_sync`).
        #    완료 표시는 리롤 update 한 번에서만 생기니 여기서 주는 코인도 한 번뿐이에요.
        done_line = ""
        try:
            if await mission_store.is_done(interaction.user.id, new_key):
                from cogs import mission   # 순환 import를 피하려고 여기서 불러요
                reward = mission_store.reward_of(new_key)
                await coin_wallet.add(interaction.user.id, reward, reason=f"미션:{new_key}")
                done_line = (f"\n✅ 오늘 이미 한 거라 **바로 완료!** 악귀코인 **+{reward}개**"
                             f"{await mission.pay_full_clear(interaction.user.id)}")
                log.info("🎲 리롤 즉시 완료: %s / %s (+%d코인)", interaction.user.id, new_key, reward)
        except Exception:  # noqa: BLE001 — 지급 실패로 리롤 안내까지 막히면 안 돼요
            log.warning("리롤 즉시 완료 처리 실패 (user=%s key=%s)",
                        interaction.user.id, new_key, exc_info=True)

        balance = await coin_wallet.get_balance(interaction.user.id)
        left = await mission_store.rerolls_left(interaction.user.id)
        await interaction.edit_original_response(
            content=(
                f"🎲 **{MISSIONS[key]['title']}**({mission_store.reward_of(key)}코인) → "
                f"**{MISSIONS[new_key]['title']}**"
                f"({mission_store.rarity_of(new_key)['emoji']} "
                f"{mission_store.reward_of(new_key)}코인) 으로 바꿨어요!\n"
                f"　└ {MISSIONS[new_key]['desc']}"
                f"{done_line}\n"
                f"사용한 코인 **{REROLL_PRICE}개** (남은 코인 {balance}개) · 오늘 남은 리롤 {left}회"
            ),
            embed=None, view=None,
        )
        log.info("🎲 미션 리롤: %s / %s → %s", interaction.user.id, key, new_key)


# 드롭다운 하나에 들어가는 선택지 한도(디스코드 제약). 🚨 넘기면 **뷰 생성이 터져요** —
# 캐릭터 테마는 방장이 계속 추가하니 언젠가 반드시 닿아요.
SELECT_LIMIT = 25


class ThemeSelect(discord.ui.Select):
    """테마 한 묶음을 고르는 드롭다운.

    🚨 **색 테마와 캐릭터 테마를 한 드롭다운에 섞지 않아요.**
    ⒜ 값이 달라서(15 vs 25코인) 한 줄 설명으로는 헷갈려요.
    ⒝ 캐릭터는 계속 늘어나는데 드롭다운은 **25개가 한도**라, 섞어두면 색 테마가
       밀려나서 사라져요. 묶음을 나누면 각각 25개까지 쓸 수 있어요.
    """

    def __init__(self, catalog: dict[str, dict], owned: list[str], selected: str,
                 *, placeholder: str, price: int):
        options = []
        for key, info in list(catalog.items())[:SELECT_LIMIT]:
            has = key in owned
            options.append(discord.SelectOption(
                label=key,
                value=key,
                emoji=info["emoji"],
                default=(key == selected),
                description=(
                    f"{info['desc']} · " + ("보유 중" if has else f"{price}코인")
                )[:100],
            ))
        super().__init__(placeholder=placeholder, options=options,
                         min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        await self.view.pick_theme(interaction, self.values[0])  # type: ignore[attr-defined]


class ThemeRequestModal(discord.ui.Modal, title="🎴 캐릭터 테마 요청"):
    """📮 원하는 캐릭터를 적어 보내요. 방장이 그림을 넣으면 상점에 떠요.

    ⭐ **왜 창구를 만들었나**: 카탈로그를 방장이 손으로 채우는 구조라, 뭘 원하는지
       모르면 채울 수가 없어요. 💡건의로도 받을 수 있지만 사용자가 전용 버튼을
       택했어요(2026-11-03). 🚨 실사용 0건이면 건의로 합칠 것.
    """

    character = discord.ui.TextInput(
        label="캐릭터 이름",
        placeholder="예) 우사기",
        max_length=60,
    )
    source = discord.ui.TextInput(
        label="어디 나오는 캐릭터인가요? (작품 이름 등)",
        placeholder="예) 치이카와 / 잘 모르면 비워두셔도 돼요",
        required=False,
        max_length=100,
    )
    note = discord.ui.TextInput(
        label="참고할 그림이나 분위기 (선택)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=300,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await submit_theme_request(
            interaction,
            str(self.character), str(self.source), str(self.note),
        )


# ── 📮 평문·그림 줍기 (2026-11-04) ──────────────────────────────────────
#
# ⭐ **왜 생겼나**: 📮 모달을 11-03에 달았는데 `theme_requests` 컬렉션이 **아예 생기지도
#    않았어요**(요청 0건). 그런데 `#🎴｜프로필` 로그를 읽으니 **요청은 이미 와 있었어요**:
#
#        05:19 shrimphuntervip  📎IMG_5014.png  "민영아 나 이거"
#        05:31 swoori86         "ㅇㅋ"
#
#    방장이 `"원하는 테마 알려주면 추가 예정"`이라고 적었으니, 사람들은 **채팅으로
#    말하면 되는 것**으로 읽은 거예요. 반면 📮 버튼은 `/악귀상점` → 🎨 카드 테마 →
#    ephemeral **3단 깊이**에 있었어요. → [[feedback_pickup_plaintext_not_slash_command]]
#
# 🚨 **키워드 게이트로는 이 글을 절대 못 잡아요.** `"민영아 나 이거"`는 8자에
#    요청 낱말이 **하나도** 없어요. 💡건의함의 `_SUGGEST_WORDS` 방식을 그대로
#    가져오면 0건이 그대로예요.
#
# ⭐ **그래서 실측으로 기준을 바꿨어요** — 그 채널 **사람 글 48개(채널 전체 기록)**를
#    긁어보니 **그림을 올린 글이 정확히 1건**이고 그게 바로 그 요청이었어요.
#    → **첨부가 있으면 줍는다**(재현율 1/1 · 오탐 0/48). 평문은 보조 경로로
#      테마성 낱말 **과** 요청성 낱말이 같이 있을 때만 줍어요.
#    🚨 이 숫자는 `scripts/test_theme_pickup.py`에 박아뒀어요 — 낱말을 넓히려면
#      **그 채널 로그로 오탐을 다시 세고** 나서 넓히세요(넓히는 쪽이 훨씬 위험해요).
#
# 📌 **며칠 뒤 볼 것**: 이 채널에 **자기 카드 자랑 스크린샷**이 올라오면 거기에도 📮 가
#    붙어요. 지금 기록(48개)엔 그런 글이 **0건**이라 재볼 수가 없었어요. 눌리지 않으면
#    무해하지만, `theme_requests`에 엉뚱한 줄이 쌓이기 시작하면 그때는 ⒜ 봇이 올린
#    카드 이미지(첨부가 아니라 임베드)와 ⒝ 사람이 올린 그림을 가르는 것만으로는 부족하니
#    **"요청으로 읽히는 말이 같이 있을 때만"**으로 조이세요(= 💡건의함과 같은 모양).
PICKUP_EMOJI = "📮"
PICKED_EMOJI = "✅"

# 📮 를 달 채널. 🚨 **`profile`을 물려받아요** — 프로덕션 `settings.json`에
#    `pokemonChannel:profile = #🎴｜프로필`이 이미 꽂혀 있어서, 새 그룹을 만들어도
#    `/채널설정`을 안 하면 조용히 죽어요(💡건의함이 죽은 추천방을 가리킨 그 사고).
THEME_PICKUP_GROUP = "theme_request"
THEME_PICKUP_FALLBACK = "profile"

# 평문 보조 경로의 낱말 두 벌. **둘 다 있어야** 주워요.
# 🚨 한쪽만 요구하면 이 채널의 잡담이 걸려요 — `"아 장식이 프로필 보고"`(테마성만) ·
#    `"나중에 ... 해달라 해야지"`(요청성만, 게다가 **지금 하는 요청이 아니에요**).
_THEME_WORDS = ("테마", "배경", "캐릭터", "꾸미", "프로필카드", "카드테마", "일러", "도트")
_WANT_WORDS = ("해달", "해주", "해줘", "넣어", "추가", "만들어", "만들면", "원해",
               "원하", "하고싶", "되나", "될까", "가능", "추천", "있으면", "했으면")

# 첨부가 없을 때 주울 최소 길이. 🚨 `ㅋㅋㅋㅋㅋㅋㅋㅋ`가 정확히 8자라, 길이로는
#    잡담을 못 걸러요 — 완성형 한 글자도 없으면 넘기는 자를 따로 대요(아래 `_FILLER_ONLY`).
MIN_PICKUP_LEN = 5
MAX_PICKUP_LEN = 500

# 낱자(ㅋ·ㅎ·ㅠ)와 기호만 있는 글. 💡건의함과 같은 자예요.
_FILLER_ONLY = re.compile(r"^[^가-힣a-zA-Z0-9]*$")

_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif")


def looks_like_theme_request(message: discord.Message) -> bool:
    """이 글에 📮 를 달아줄까? (내용을 읽을 수 있을 때만 불러요)

    🚨 `@everyone`이 붙은 글은 **빼요.** 그건 방장 공지라 요청이 아니에요
    (11-04의 `"@everyone 프로필 배경 바꿀수 있는 기능 구현했으니까"`가 실제로 그랬어요).
    """
    if message.author.bot or message.guild is None:
        return False
    if message.mention_everyone:
        return False

    # ⭐ **그림이 붙어 있으면 그걸로 끝.** 이 채널에서 그림을 올리는 행동이 곧 요청이에요.
    #    (글이 비어 있어도 주워요 — 그림만 던지는 게 가장 흔한 모양이에요.)
    for att in message.attachments:
        name = (att.filename or "").lower()
        if name.endswith(_IMAGE_EXT) or (att.content_type or "").startswith("image/"):
            return True

    # 🚨 **평문 경로에서는 방장(서버 소유자) 글을 빼요.** 이 채널의 평문 공지는 전부
    #    방장 글이라, 실측 오탐이 정확히 그 한 건이었어요 —
    #    `"원하는 테마 알려주면 추가 예정"`(테마 ✓ + 추가 ✓ 로 걸려요).
    #    주워봐야 그게 캐릭터 이름으로 `/테마요청목록`에 들어가서 표만 더럽혀요.
    #    ⚠️ 그림 경로는 위에서 이미 통과시켜요 — 그쪽은 올리는 행동 자체가 요청이에요.
    owner_id = getattr(message.guild, "owner_id", None)
    if owner_id is not None and message.author.id == owner_id:
        return False

    text = (message.content or "").strip()
    if len(text) < MIN_PICKUP_LEN or len(text) > MAX_PICKUP_LEN:
        return False
    if _FILLER_ONLY.match(text):
        return False
    squashed = "".join(text.split())
    return (any(w in squashed for w in _THEME_WORDS)
            and any(w in squashed for w in _WANT_WORDS))


class ThemeRequestButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="원하는 캐릭터 요청하기", emoji=akg_icon("mail", "📮"),
                         style=discord.ButtonStyle.secondary, row=2)

    async def callback(self, interaction: discord.Interaction):
        # 🚨 모달은 **defer하면 안 돼요.** `send_modal`이 첫 응답이어야 해요
        #    (즉석 통화방에서 engine이 스스로 defer해서 패널이 defer하면 안 되던 것과
        #     같은 부류의 함정이에요).
        await interaction.response.send_modal(ThemeRequestModal())


class CustomThemeButton(discord.ui.Button):
    """🖼️ 내 그림 테마 (2026-11-15). 승인된 그림이 있으면 그걸로 바꾸고, 없으면
    `/커스텀테마` 신청 안내를 띄워요. 실제 처리는 `cogs/custom_theme.py`."""

    def __init__(self):
        super().__init__(label=f"내 그림 ({CUSTOM_THEME_PRICE}코인)", emoji="🖼️",
                         style=discord.ButtonStyle.primary, row=2)

    async def callback(self, interaction: discord.Interaction):
        # 순환 import를 피하려고 여기서 불러와요(custom_theme도 profile_card를 봐요).
        from cogs.custom_theme import use_custom
        await use_custom(interaction)


class ThemeView(discord.ui.View):
    def __init__(self, user_id: int, owned: list[str], selected: str):
        super().__init__(timeout=180)
        self.user_id = user_id
        self.add_item(ThemeSelect(THEMES, owned, selected,
                                  placeholder="🎨 색 테마를 골라주세요",
                                  price=COLOR_THEME_PRICE))
        # 🚨 캐릭터 테마가 **하나도 없으면 드롭다운을 아예 안 붙여요.** 선택지가 0개인
        #    Select는 디스코드가 거부해요(뷰 전체가 안 떠요).
        if CHARACTER_THEMES:
            self.add_item(ThemeSelect(CHARACTER_THEMES, owned, selected,
                                      placeholder="🎴 그림 테마를 골라주세요",
                                      price=CHARACTER_THEME_PRICE))
        self.add_item(CustomThemeButton())
        self.add_item(ThemeRequestButton())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    async def pick_theme(self, interaction: discord.Interaction, key: str):
        # 🚨 **코인보다 `ack`가 먼저예요.** 여기는 상점에서 제일 비싸요(10코인).
        #    전에는 DB를 다섯 번 다녀와서야 첫 응답을 했어요 - 3초를 넘기면 10코인이
        #    빠진 채 화면이 안 떠요. -> utils/interaction_ack.py
        if not await ack(interaction):
            return

        # 🚨 **모르는 테마는 여기서 막아요.** 방장이 `themes.json`에서 캐릭터를 뺐는데
        #    누군가의 드롭다운(최대 3분 유효)에 남아 있을 수 있어요. 그대로 두면
        #    없는 테마를 사고 카드는 기본으로 그려져요.
        if key not in ALL_THEMES:
            await interaction.edit_original_response(
                content=f"⚠️ **{key}** 테마는 지금 없어요. 테마 화면을 다시 열어주세요.",
                embed=None, view=None,
            )
            return

        owned = await cosmetic_store.owned_themes(interaction.user.id)
        # 🚨🚨 **가격은 테마마다 달라요**(색 15 · 캐릭터 25). 상수를 쓰면 적힌 값과
        #    빠지는 값이 어긋나요 — 2026-11-02 미션 보상에서 똑같은 모양의 버그를
        #    네 군데서 걷어냈어요. 차감·안내·환불이 **같은 변수**를 써야 해요.
        price = price_of(key)

        if key not in owned:
            if not await coin_wallet.spend(interaction.user.id, price, reason=f"카드테마:{key}"):
                balance = await coin_wallet.get_balance(interaction.user.id)
                await interaction.edit_original_response(
                    content=f"악귀코인이 부족해요. **{key}** 테마는 **{price}개**가 필요한데 "
                            f"지금 **{balance}개** 갖고 있어요.",
                    embed=None, view=None,
                )
                return
            # ⚠️ `grant_theme`이 False면 그 찰나에 이미 받은 거예요(중복 결제) → 돌려줘요.
            if not await cosmetic_store.grant_theme(interaction.user.id, key):
                await coin_wallet.add(interaction.user.id, price, reason="카드테마 중복 환불")
            else:
                log.info("🎨 카드 테마 구매: %s → %s (%d코인)", interaction.user.id, key, price)

        await cosmetic_store.select_theme(interaction.user.id, key)
        info = ALL_THEMES[key]
        kind = "🎴 그림" if is_character(key) else "🎨 색"
        balance = await coin_wallet.get_balance(interaction.user.id)
        await interaction.edit_original_response(
            content=(
                f"{info['emoji']} {kind} 테마를 **{key}**(으)로 바꿨어요. ({info['desc']})\n"
                f"`/프로필` 을 다시 쳐보면 적용돼 있어요 · 남은 코인 {balance}개"
            ),
            embed=None, view=None,
        )


# 📮 캐릭터 테마 요청이 올라갈 곳. 🚨 없으면 **저장만 하고 알림은 건너뛰어요** —
#    설정이 빠졌다고 요청 자체가 실패하면 유저는 영문을 모르고 다시 눌러요.
MANAGER_CHANNEL_ID = int(os.getenv("MANAGER_CHANNEL_ID") or 0) or None


async def notify_theme_request(guild, requester, character: str, votes: int,
                               source: str = "", note: str = "") -> None:
    """📮 요청 한 건을 운영진 채널에 알려요. (실패해도 요청은 이미 저장돼 있어요)

    🚨 **모달 경로와 줍기 경로가 같은 함수를 써요.** 두 벌로 들고 있으면 한쪽만
    고치는 사고가 나요(같은 경고가 `act_title`·`price_of`에도 붙어 있어요).
    """
    if not MANAGER_CHANNEL_ID or guild is None:
        return
    channel = guild.get_channel(MANAGER_CHANNEL_ID)
    if channel is None:
        return

    lines = [f"📮 **캐릭터 테마 요청** — {requester.mention}",
             f"　└ 캐릭터: **{character}** (누적 **{votes}명**)"]
    if source:
        lines.append(f"　└ 출처: {source}")
    if note:
        lines.append(f"　└ 메모: {note[:200]}")
    lines.append("　└ 넣는 법: `assets/card_themes/`에 그림 + `themes.json` 한 줄 "
                 "→ `python scripts/check_card_themes.py`")
    try:
        await channel.send("\n".join(lines),
                           allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("📮 테마 요청 알림 전송 실패 (user=%s)", requester.id, exc_info=True)


async def submit_theme_request(interaction: discord.Interaction,
                               character: str, source: str, note: str) -> None:
    """📮 캐릭터 테마 요청을 받아요. 저장 → 운영진 채널 알림 → 본인에게 응답.

    🚨 **저장이 먼저예요.** 알림(디스코드 API)이 실패해도 요청은 남아야 해요
    (`/테마요청목록`으로 볼 수 있어요). 반대로 두면 알림 한 번 실패에 요청이 증발해요.
    """
    # 🚨 모달 제출도 3초 토큰이에요. **무엇보다 먼저** 받아둬요.
    #    ⚠️ 빈 이름 검사를 여기보다 앞에 두고 `response.send_message`로 답했더니
    #       `test_akgui_shop.py`가 잡았어요 — 한 함수에서 `ack`와 `response.*`를
    #       섞으면 "이미 응답함" 오류가 나기 쉬워요. 받아낸 뒤에 검사해요.
    if not await ack(interaction):
        return

    character = (character or "").strip()
    if not character:
        await interaction.edit_original_response(
            content="캐릭터 이름을 적어주세요.", embed=None, view=None)
        return

    try:
        result, votes = await theme_request_store.add(
            interaction.user.id, character, source.strip(), note.strip())
    except Exception:                                    # noqa: BLE001
        log.warning("📮 테마 요청 저장 실패 (user=%s)", interaction.user.id, exc_info=True)
        await interaction.edit_original_response(
            content="⚠️ 요청을 저장하지 못했어요. 잠시 뒤 다시 눌러주세요.",
            embed=None, view=None)
        return

    if result == "limit":
        await interaction.edit_original_response(
            content=f"오늘은 요청을 **{theme_request_store.DAILY_LIMIT}개**까지 보낼 수 있어요. "
                    "내일 다시 와주세요.",
            embed=None, view=None)
        return
    if result == "dup_self":
        await interaction.edit_original_response(
            content=f"**{character}** 는 이미 요청하셨어요 (지금 **{votes}명**이 원해요).",
            embed=None, view=None)
        return

    await notify_theme_request(interaction.guild, interaction.user,
                               character, votes, source, note)

    await interaction.edit_original_response(
        content=(f"📮 **{character}** 테마를 요청했어요! (지금 **{votes}명**이 원해요)\n"
                 "-# 방장이 그림을 넣으면 `/악귀상점` 테마에 떠요. 바로는 안 생겨요."),
        embed=None, view=None)
    log.info("📮 캐릭터 테마 요청: %s → %s (%d표)", interaction.user.id, character, votes)


# ─── 품목별 동작 ─────────────────────────────────────────────────────────
# 🚨 **View 메서드가 아니라 모듈 함수예요.** `/악귀상점`(본인만 보이는 `ShopView`)과
#    🪙 상설 패널(`ShopPanelView`)이 **같은 코드**를 써야 해요. 한쪽에 복사해두면
#    가격·환불 순서를 한쪽만 고치는 사고가 나요 — 낚시대 구매 로직을
#    `cogs/fishing.purchase_rod` 하나로 모아둔 것과 똑같은 이유예요.
# 🚨 전부 `interaction.user.id`만 보고 **ephemeral로만** 답해요. 공개 패널에서
#    여러 사람이 같은 버튼을 동시에 눌러도 지갑이 섞이지 않는 근거가 이거예요.
# 🚨 `ack`는 **자원을 건드리기 전에** 불러요. 받지 못했으면(토큰 3초 초과) 코인을
#    손대지 않고 빠져나와요. -> utils/interaction_ack.py


async def act_buy_rod(interaction: discord.Interaction, *, small: bool = False) -> None:
    """🎣 낚시대 - 이 상점의 **첫 소모품**이에요.

    리롤권·보호권·테마는 22일째 0건인데, 그건 전부 '있으면 좋은' 물건이라서예요.
    낚시대는 **없으면 낚시를 아예 못 해요** - 매일 사야 하는 필수품이라 이 상점이
    실제로 쓰이는 첫 계기가 됐어요(실측 497건 / 14명).

    🪝 `small=True`는 입문용이에요 (2026-10-18). 낚시가 **발행의 80%**인데 48명 중
    **33명(69%)이 10코인이 없어서** 최대 발행원에 못 들어갔어요. 횟수당 값이 큰 것과
    같아서 **발행 구조는 안 바뀌고** 진입만 31% → 71%로 넓어져요.
    → 근거는 `utils/fish_data.SMALL_ROD_PRICE` 주석.

    ⚠️ 구매 로직은 `cogs/fishing.py`의 `purchase_rod` 하나뿐이에요. 여기서 복사해
    두면 한쪽만 고치는 사고가 나요(지급→차감→실패 시 환불 순서가 핵심이에요)."""
    if not await ack(interaction, ephemeral=True, thinking=True):
        return
    from cogs.fishing import purchase_rod, rod_sets_prompt

    # 🎣 큰 낚시대는 **몇 세트 살지 먼저 물어요**(2026-12-07 사용자 요청 — 하루 70번
    #    던지는 사람이 버튼을 7번 누르고 있었어요). 실제 구매는 `RodSetsView`가
    #    `purchase_rod(sets=)`로 해요. 소형은 코인 적은 사람용이라 그대로 1개 즉시.
    if not small:
        content, view = await rod_sets_prompt(interaction.user.id)
        await interaction.followup.send(content, view=view, ephemeral=True)
        return
    _, msg = await purchase_rod(interaction.user.id, small=small)
    await interaction.followup.send(msg, ephemeral=True)


async def act_reroll(interaction: discord.Interaction) -> None:
    # 🚨 DB를 세 번 다녀오니 먼저 받아둬요(`thinking=True` = 새 비공개 메시지).
    #    -> utils/interaction_ack.py
    if not await ack(interaction, ephemeral=True, thinking=True):
        return

    left = await mission_store.rerolls_left(interaction.user.id)
    if left <= 0:
        await interaction.followup.send(REROLL_ERRORS["limit"], ephemeral=True)
        return

    # ⚠️ `linked`를 반드시 실제로 확인해요. False로 넘기면, 오늘 미션 문서가 아직
    #    없는 연동자에게 **서버 미션만** 배정돼서 발로 미션을 통째로 잃어요.
    linked = riot_account_store.get_account(interaction.user.id) is not None
    doc = await mission_store.ensure_today(
        interaction.user.id, linked=linked, adult=adult_check.is_adult(interaction.user)
    )
    done = set(doc.get("done") or [])
    pending = [k for k in (doc.get("picks") or []) if k not in done]
    if not pending:
        await interaction.followup.send(
            "오늘 미션을 전부 깼어요! 바꿀 게 없네요 👏", ephemeral=True
        )
        return

    await interaction.followup.send(
        f"바꿀 미션을 골라주세요. **{REROLL_PRICE}코인**이 들어요.\n"
        "-# 바뀐 미션은 **서버 미션**(통화·명령어) 중에서 무작위로 나와요.",
        view=RerollView(interaction.user.id, pending),
        ephemeral=True,
    )


async def act_protect(interaction: discord.Interaction) -> None:
    # 🚨 **코인보다 `ack`가 먼저예요.** 전에는 DB를 네 번 다녀와서야 첫 응답을
    #    했어요 - 3초를 넘기면 코인은 빠지고 보호권은 들어간 채 화면이 안 떠요.
    #    -> utils/interaction_ack.py
    if not await ack(interaction, ephemeral=True, thinking=True):
        return

    have = await inventory_store.protect_count(interaction.user.id)
    if have >= PROTECT_MAX:
        await interaction.followup.send(
            f"보호권은 최대 **{PROTECT_MAX}장**까지만 가질 수 있어요. 지금 {have}장 갖고 있어요.\n"
            "-# 쌓아둘 수 있으면 사실상 연속 출석이 무의미해져서 상한을 뒀어요.",
            ephemeral=True,
        )
        return

    # ⚠️ 코인부터 빼요. 지급을 먼저 하면 코인이 모자랄 때 공짜로 받아가요.
    if not await coin_wallet.spend(interaction.user.id, PROTECT_PRICE, reason="출석보호권"):
        balance = await coin_wallet.get_balance(interaction.user.id)
        await interaction.followup.send(
            f"악귀코인이 부족해요. 보호권은 **{PROTECT_PRICE}개**가 필요한데 "
            f"지금 **{balance}개** 갖고 있어요.",
            ephemeral=True,
        )
        return

    if not await inventory_store.grant_protect(interaction.user.id):
        # 그 찰나에 상한이 찼어요(동시에 두 번 눌렀을 때). 코인은 돌려줘요.
        await coin_wallet.add(interaction.user.id, PROTECT_PRICE, reason="출석보호권 환불")
        await interaction.followup.send(
            f"보호권이 이미 {PROTECT_MAX}장이에요. 코인은 돌려드렸어요.", ephemeral=True
        )
        return

    # 🧊 오늘 출석으로 연속이 **막 끊긴** 사람이면 산 보호권을 바로 써서 되살려요.
    #    (2026-11-05 서아: 끊긴 걸 보고 1분 뒤에 샀는데 안 쓰여서 손으로 복구했어요)
    #    ⚠️ 소급 실패가 구매를 깨면 안 돼요 — 보호권은 이미 들어갔으니 그대로 남겨요.
    restored = None
    try:
        restored = await attend_service.retro_protect(interaction.user.id)
    except Exception:  # noqa: BLE001
        log.warning("🧊 보호권 소급 실패: %s", interaction.user.id, exc_info=True)

    have = await inventory_store.protect_count(interaction.user.id)
    balance = await coin_wallet.get_balance(interaction.user.id)
    if restored:
        bonus = f" · 못 받은 연속 보너스 **+{restored['owed']}코인**" if restored["owed"] else ""
        text = (
            f"🧊 출석 보호권을 사서 **바로 썼어요!** 끊겼던 연속 **{restored['prev']}일**이 "
            f"되살아나서 지금 **{restored['streak']}일째**예요.{bonus}\n"
            f"-# 남은 보호권 {have}장 · 남은 코인 {balance}개"
        )
    else:
        text = (
            f"🧊 출석 보호권을 샀어요. 지금 **{have}장** · 남은 코인 {balance}개\n"
            "-# 하루 빠진 뒤 `/출석`을 하면 **자동으로** 쓰여서 연속이 이어져요. "
            "출석 후에 끊긴 걸 봤다면 그날 안에 사도 바로 되살아나요."
        )
    await interaction.followup.send(text, ephemeral=True)
    log.info("🧊 출석 보호권 구매: %s (보유 %d장%s)", interaction.user.id, have,
             ", 소급 적용" if restored else "")


async def act_theme(interaction: discord.Interaction) -> None:
    if not await ack(interaction, ephemeral=True, thinking=True):
        return

    state = await cosmetic_store.get(interaction.user.id)
    await interaction.followup.send(
        # 🚨 값이 두 가지라 **둘 다 적어야** 해요. 한쪽만 적으면 다른 쪽을 고른
        #    사람에게 거짓말이 돼요.
        f"테마를 고르면 바로 적용돼요. 안 가진 테마는 고르는 순간 코인이 빠져요 — "
        f"🎨 색 **{COLOR_THEME_PRICE}코인** · 🎴 그림 **{CHARACTER_THEME_PRICE}코인** · "
        f"🖼️ 내 그림 **{CUSTOM_THEME_PRICE}코인**\n"
        "-# 한 번 산 테마는 영구히 남아서 언제든 다시 고를 수 있어요.",
        view=ThemeView(interaction.user.id, state["themes"], state["theme"]),
        ephemeral=True,
    )


async def act_title(interaction: discord.Interaction) -> None:
    """🏷️ 칭호는 이름·색을 받는 모달이 필요해서 `/칭호구매`로 보내요.
    ⚠️ 같은 모달을 두 벌 들고 있으면 한쪽만 고치는 사고가 나요."""
    await interaction.response.send_message(
        f"칭호는 `/칭호구매` 에서 사요 (이름·색을 직접 적어야 해서요).\n"
        f"　└ **{TITLE_PLANS[10]}코인 = 10일** · **{TITLE_PLANS[TITLE_DAYS]}코인 = {TITLE_DAYS}일**\n"
        f"-# `기간` 선택지에서 고를 수 있어요. 하루 단가는 {TITLE_DAYS}일권이 더 싸요.\n"
        f"🎖️ 칭호를 단 뒤 `/칭호아이콘` 으로 옆에 아이콘도 달 수 있어요 "
        f"(이모지 {TITLE_ICON_EMOJI_PRICE}코인 · 그림 {TITLE_ICON_IMAGE_PRICE}코인).",
        ephemeral=True,
    )


async def act_open_shop(interaction: discord.Interaction) -> None:
    """🪙 내 코인·보유 — 본인만 보이는 상점 화면을 띄워요.

    `/악귀상점`과 상설 패널의 🪙 버튼이 **같이** 써요.
    ⚠️ `thinking=True`는 둘 다에 안전해요 — 슬래시 명령은 어차피 "생각 중"이 되고,
       버튼은 새 비공개 메시지가 떠요. 어느 쪽이든 그 뒤는 `followup.send`예요."""
    if not await ack(interaction, ephemeral=True, thinking=True):
        return
    balance = await coin_wallet.get_balance(interaction.user.id)
    left = await mission_store.rerolls_left(interaction.user.id)
    state = await cosmetic_store.get(interaction.user.id)
    protects = await inventory_store.protect_count(interaction.user.id)

    view = ShopView(None, interaction.user.id)
    view.message = await interaction.followup.send(
        embed=_shop_embed(balance, left, state["themes"], state["theme"], protects),
        view=view, ephemeral=True, wait=True,
    )


class ShopView(discord.ui.View):
    """`/악귀상점` 응답에 붙는 뷰 — **한 사람 전용**이에요(5분 뒤 꺼져요).

    공개 패널은 `ShopPanelView`예요. 동작은 둘 다 위의 `act_*`를 써요."""

    def __init__(self, cog: "AkguiShop | None", user_id: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.user_id = user_id
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "본인 상점만 쓸 수 있어요. `/악귀상점`을 직접 써주세요.", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self):
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        if self.message is None:
            return
        try:
            await self.message.edit(view=self)
        except Exception:  # noqa: BLE001
            pass

    @discord.ui.button(label="낚시대 사기", emoji=akg_icon("rod", "🎣"), style=discord.ButtonStyle.success)
    async def buy_rod(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_buy_rod(interaction)

    @discord.ui.button(label="소형 낚시대", emoji=akg_icon("hook", "🪝"), style=discord.ButtonStyle.secondary)
    async def buy_small_rod(self, interaction: discord.Interaction,
                            button: discord.ui.Button):
        await act_buy_rod(interaction, small=True)

    @discord.ui.button(label="미션 리롤", emoji=akg_icon("dice", "🎲"), style=discord.ButtonStyle.primary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_reroll(interaction)

    @discord.ui.button(label="출석 보호권", emoji=akg_icon("shield", "🧊"), style=discord.ButtonStyle.primary)
    async def protect(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_protect(interaction)

    @discord.ui.button(label="카드 테마", emoji=akg_icon("palette", "🎨"), style=discord.ButtonStyle.secondary)
    async def theme(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_theme(interaction)

    @discord.ui.button(label="칭호 사러 가기", emoji=akg_icon("tag", "🏷️"), style=discord.ButtonStyle.secondary)
    async def title(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_title(interaction)


class ShopPanelView(discord.ui.View):
    """🪙 상점 채널에 **항상 떠 있는** 공개 패널이에요 (2026-10-27).

    ## 왜 이게 필요한가
    `/악귀상점`은 **"있는 줄 알고 쳐야" 열려요.** 리롤권·보호권·테마가 22일째 0건인 건
    구매력이 아니라 거기서 왔어요 — 같은 진단을 💡건의·📅일정·❓매니저에서 이미 세 번
    찍었어요(슬래시 명령어가 문턱). → [[feedback_pickup_plaintext_not_slash_command]]
    그래서 가격표를 방에 꺼내 놓고, **누르면 그 자리에서 사지게** 했어요.

    ## 🚨 영속 뷰 규칙 (셋 중 하나만 빠져도 재시작 뒤 버튼이 죽어요)
    1. `timeout=None`
    2. 버튼마다 **고정 `custom_id`** (`akgui:shop:*`)
    3. `cog_load`에서 `bot.add_view(ShopPanelView())`
    → `scripts/test_akgui_shop.py`가 관문에서 셋 다 검사해요.

    ## 🚨 상태를 `self`에 담지 마세요
    이 객체는 **봇 전체에 하나뿐**이라 모든 사람이 공유해요. 누른 사람은
    `interaction.user`로만 알아내고, 답은 전부 ephemeral이에요.
    → `cogs/suggestion.py`·`cogs/team.py`에 같은 경고가 있어요.
    """

    def __init__(self):
        super().__init__(timeout=None)
        # 🚨 **가격을 라벨에 손으로 적지 않아요.** 데코레이터엔 f-string을 못 쓰니
        #    여기서 상수로 덮어써요 — 상수만 바꾸면 버튼까지 따라와요.
        #    (`discord.ui.View.__init__`이 각 버튼을 같은 이름의 속성으로 꽂아줘요.)
        self.rod.label = f"낚시대 {ROD_PRICE}코인"
        self.small_rod.label = f"소형 낚시대 {SMALL_ROD_PRICE}코인"
        self.reroll.label = f"미션 리롤 {REROLL_PRICE}코인"
        self.protect.label = f"출석 보호권 {PROTECT_PRICE}코인"
        self.theme.label = (f"카드 테마 {COLOR_THEME_PRICE}코인부터"
                            if CHARACTER_THEMES else f"카드 테마 {COLOR_THEME_PRICE}코인")
        self.title.label = f"칭호 {TITLE_PLANS[10]}코인부터"

    @discord.ui.button(label="낚시대", emoji=akg_icon("rod", "🎣"), style=discord.ButtonStyle.success,
                       custom_id="akgui:shop:rod", row=0)
    async def rod(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_buy_rod(interaction)

    @discord.ui.button(label="소형 낚시대", emoji=akg_icon("hook", "🪝"), style=discord.ButtonStyle.secondary,
                       custom_id="akgui:shop:rod_small", row=0)
    async def small_rod(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_buy_rod(interaction, small=True)

    @discord.ui.button(label="미션 리롤", emoji=akg_icon("dice", "🎲"), style=discord.ButtonStyle.primary,
                       custom_id="akgui:shop:reroll", row=1)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_reroll(interaction)

    @discord.ui.button(label="출석 보호권", emoji=akg_icon("shield", "🧊"), style=discord.ButtonStyle.primary,
                       custom_id="akgui:shop:protect", row=1)
    async def protect(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_protect(interaction)

    @discord.ui.button(label="카드 테마", emoji=akg_icon("palette", "🎨"), style=discord.ButtonStyle.secondary,
                       custom_id="akgui:shop:theme", row=2)
    async def theme(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_theme(interaction)

    @discord.ui.button(label="칭호", emoji=akg_icon("tag", "🏷️"), style=discord.ButtonStyle.secondary,
                       custom_id="akgui:shop:title", row=2)
    async def title(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_title(interaction)

    @discord.ui.button(label="내 코인·보유", emoji=akg_icon("coin", "🪙"), style=discord.ButtonStyle.primary,
                       custom_id="akgui:shop:mine", row=3)
    async def mine(self, interaction: discord.Interaction, button: discord.ui.Button):
        await act_open_shop(interaction)


class AkguiShop(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        # 🚨 이게 없으면 재시작 뒤 패널 버튼을 눌러도 봇이 custom_id를 알아보지
        #    못해서 **아무 반응이 없어요**(에러도 안 나요).
        self.bot.add_view(ShopPanelView())

    # ── 📮 평문·그림 줍기 ───────────────────────────────────────────────
    def _pickup_channel_id(self) -> int | None:
        return get_allowed_channel_id(
            THEME_PICKUP_GROUP, fallback_group=THEME_PICKUP_FALLBACK)

    async def _register_pickup(self, message: discord.Message) -> tuple[bool, str]:
        """주운 글을 테마 요청으로 넣어요. (성공했나, 로그에 남길 말)

        🚨 **찜을 먼저 해요** — 두 사람이 동시에 📮 를 누르면 표가 두 번 올라가요.
        넣지 못했으면 **반드시 풀어줘요**(안 풀면 그 글은 영영 못 주워요).
        """
        images = [a for a in message.attachments
                  if (a.filename or "").lower().endswith(_IMAGE_EXT)
                  or (a.content_type or "").startswith("image/")]

        # 캐릭터 이름. 🚨 글에 이름이 없는 게 **정상**이에요("민영아 나 이거" + 그림).
        #    그래서 본문을 그대로 쓰고, 본문이 없으면 그림 요청으로 남겨요.
        #    표(`_id`)가 지저분해지는 건 알고 있어요 — 방장이 `/테마요청목록`에서 보고
        #    합치면 돼요(`theme_request_store.normalize` 주석에 같은 얘기가 있어요).
        name = " ".join((message.content or "").split())[:60]
        if not name:
            name = f"📎 그림 요청 ({images[0].filename[:40]})" if images else ""
        if not name:
            return False, "본문도 그림도 없어요"

        if not await theme_request_store.claim_source(message.id):
            return False, "이미 주운 글이에요"

        # 🚨 **링크를 `source`에 넣어요.** `/테마요청목록`이 그 칸을 보여주니까,
        #    방장이 눌러서 **올린 그림을 바로** 볼 수 있어요(이게 요청의 본체예요).
        source = message.jump_url
        note = " ".join(a.url for a in images)[:300]

        try:
            result, votes = await theme_request_store.add(
                message.author.id, name, source, note)
        except Exception:                                # noqa: BLE001
            await theme_request_store.release_source(message.id)
            log.warning("📮 줍기 저장 실패 (source=%s)", message.id, exc_info=True)
            return False, "저장 실패"

        if result != "ok":
            # 한도·중복이면 찜을 풀어둬요. 내일이면 같은 글을 다시 주울 수 있어요.
            await theme_request_store.release_source(message.id)
            return False, result

        await notify_theme_request(message.guild, message.author, name, votes,
                                   source, note)
        # ⭐ **답글을 달지 않아요.** 리액션으로만 알려요 — 이 서버는 한 마디를 여러 줄로
        #    쪼개 적어서, 답글을 달면 채널이 봇 답글로 덮여요.
        #    → [[feedback_pickup_plaintext_not_slash_command]]
        try:
            await message.add_reaction(PICKED_EMOJI)
        except discord.HTTPException:
            pass
        log.info("📮 테마 요청 줍기: %s → %s (%d표)", message.author.id, name, votes)
        return True, "ok"

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """프로필 채널의 그림·요청글에 📮 를 달아둬요. (누르는 건 아래 리스너가 받아요)

        🚨 내용을 읽을 수 없으면(MESSAGE CONTENT INTENT 꺼짐) 조용히 아무것도 안 해요.
           판단은 `bot.intents.message_content` **하나로** 해요 — 환경변수를 또 읽으면
           두 군데가 어긋나서 켜져 있는데도 아무 일이 안 일어나요(💡건의함의 그 함정).
        """
        if not self.bot.intents.message_content:
            return
        channel_id = self._pickup_channel_id()
        # 🚨 **채널이 안 잡히면 아무 데도 안 달아요.** 여기서 "제한 없음"으로 풀면
        #    36개 채널 전부에 📮 가 붙어요(`restrict_to_channel`과 기본값이 반대예요).
        if channel_id is None or message.channel.id != channel_id:
            return
        if not looks_like_theme_request(message):
            return
        try:
            await message.add_reaction(PICKUP_EMOJI)
        except discord.HTTPException:
            pass  # 권한이 없거나 리액션이 꽉 찬 경우. 📮 모달 경로는 그대로 돼요.

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        """📮 를 누르면 그 글을 테마 요청으로 넣어요.

        ⭐ **누가 눌러도 돼요.** 요청자는 원글 작성자로 남으니까요. 작성자만 허용하면
        정작 본인이 📮 를 못 보고 지나간 글을 방장도 못 건집니다.
        `raw` 이벤트를 쓰는 건 **며칠 전 글에도 달 수 있어야** 해서예요
        (캐시에 없는 메시지는 `on_reaction_add`가 아예 안 불려요).
        """
        if payload.guild_id is None or str(payload.emoji) != PICKUP_EMOJI:
            return
        if self.bot.user and payload.user_id == self.bot.user.id:
            return  # 봇이 달아둔 그 📮
        channel_id = self._pickup_channel_id()
        if channel_id is None or payload.channel_id != channel_id:
            return

        channel = self.bot.get_channel(payload.channel_id)
        if channel is None:
            return
        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.HTTPException:
            return

        ok, note = await self._register_pickup(message)
        if not ok:
            # 리액션엔 답할 자리가 없어요. 채널에 거절 메시지를 뿌리면 더 시끄러워요.
            log.info("📮 줍기 넘김 (source=%s): %s", payload.message_id, note)

    @app_commands.command(name="악귀상점", description="악귀코인으로 미션 리롤권·출석 보호권·칭호·카드 테마를 사요.")
    async def shop(self, interaction: discord.Interaction):
        # 채널 제한을 안 걸었어요. 소비처가 없어서 코인이 쌓이는 게 문제였는데, 여기에
        # "그건 저쪽 채널에서" 를 또 붙이면 안 쓰는 이유를 하나 더 만드는 거예요.
        await act_open_shop(interaction)

    # 🧭 슬래시 명령어가 아니에요 — `/패널 종류:상점`(cogs/panels.py)이 이 함수를 불러요.
    #    (전역 명령어 100개 한도 때문에 패널 명령어 7개를 하나로 합쳤어요, 2026-11-26)
    async def panel(self, interaction: discord.Interaction):
        """🪙 상설 패널을 **지금 이 채널에** 올려요.

        ⚠️ `/채널설정`을 쓰지 않아요 — 이건 "명령어를 어디서 쓸 수 있나"가 아니라
           **메시지를 한 번 박는** 일이에요. 채널을 옮기고 싶으면 옛 메시지를 지우고
           새 채널에서 다시 치면 돼요.
        📌 올린 뒤 **고정(핀)** 해두면 새로 온 사람도 바로 찾아요."""
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message(
                "이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True
            )
            return

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "텍스트 채널에서 써주세요.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            f"🪙 {channel.mention} 에 상점 패널을 올렸어요.\n"
            "-# 메시지를 **고정(핀)** 해두면 새로 온 사람도 바로 찾아요. "
            "옮기려면 그 메시지를 지우고 다른 채널에서 다시 치면 돼요.",
            ephemeral=True,
        )
        await channel.send(embed=_panel_embed(), view=ShopPanelView())
        log.info("🪙 악귀상점 패널 게시: 채널 %s", channel.id)

    @app_commands.command(
        name="테마요청목록",
        description="[서버 소유자 전용] 📮 요청된 캐릭터 테마를 표 많은 순으로 봐요.",
    )
    async def theme_requests(self, interaction: discord.Interaction):
        """📮 뭘 먼저 그릴지 정하는 자리예요.

        ⭐ **표를 세는 게 핵심**이에요. 요청이 들어올 때마다 운영진 채널에 한 줄씩
           올라가지만, 그걸로는 "열 명이 같은 캐릭터를 원한다"가 안 보여요.
           여기서는 같은 캐릭터가 한 줄로 모여요.
        """
        # ⚠️ **`ack`가 먼저예요.** 한 함수에서 `response.send_message`와 `ack`를 섞으면
        #    "이미 응답함" 오류가 나기 쉬워서 `test_akgui_shop.py`가 막아요(여기서 걸렸어요).
        #    소유자가 아니어도 일단 받아두고 안내만 바꿔요.
        if not await ack(interaction, ephemeral=True, thinking=True):
            return
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.followup.send(
                "이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return

        rows = await theme_request_store.top(20)
        channel_id = self._pickup_channel_id()
        where = f"<#{channel_id}>" if channel_id else "프로필 채널"
        if not rows:
            await interaction.followup.send(
                "📮 아직 요청이 없어요.\n"
                f"-# 받는 길이 둘이에요 — {where}에 **그림을 올리면** 봇이 📮 를 달아줘요"
                "(누르면 요청) · `/악귀상점` → 🎨 카드 테마 → 📮 버튼",
                ephemeral=True)
            return

        have = set(CHARACTER_THEMES)
        lines = []
        for row in rows:
            done = "✅" if row["name"] in have else "⬜"
            line = f"{done} **{row['name']}** — {row['votes']}표"
            src = next((s for s in row["sources"] if s), "")
            if src:
                # 📮 줍기로 들어온 건 출처가 **원글 링크**예요(눌러서 그림을 봐요).
                line += f" · [🔗 원글]({src})" if src.startswith("http") else f" · {src}"
            lines.append(line)
        embed = discord.Embed(
            title="📮 캐릭터 테마 요청",
            description="\n".join(lines)[:4000],
            color=0xFFC850,
        )
        embed.set_footer(text="✅는 이미 넣은 캐릭터예요 · 넣는 법은 "
                              "assets/card_themes/ 에 그림 + themes.json 한 줄")
        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(AkguiShop(bot))
