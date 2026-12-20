"""일일 미션 - 매일 3개씩 배정되고, 하나 깰 때마다 **난이도에 따라** 악귀코인을 줘요.

보상은 🟢쉬움 3 · 🔵보통 5 · 🟣어려움 8코인 + 🏁 3개 완주 보너스 5코인이에요
(2026-11-26부터. 11-15~25엔 완료율 기준 2/5/8, 11-02~14엔 1/3/5, 그 전엔 전부 1코인 고정).
🔄 난이도는 **노력·실력** 기준이에요(2026-11-26, 그 전엔 완료율 기준) - 근거는 아래 `RARITY` 주석에.
🚨 지급액을 상수로 들고 있지 말고 **반드시 `reward_of(key)`를 쓰세요.**

## 왜 시간이 아니라 미션인가

원래는 "통화방에 오래 있으면 코인"을 생각했는데, 그러면 숙면방에 접속만 걸어두고 자도
코인이 쌓여요. 미션은 실제로 뭔가를 해야 깨지니까 서버가 실제로 활발해져요.

## 배정 방식

- **라이엇 계정을 연동한 사람**: 발로란트 미션 2개 + 서버 미션 1개
- **연동 안 한 사람**: 서버 미션 3개 (발로란트 미션은 판정할 방법이 없어요)

같은 사람의 같은 날 미션은 **항상 같아요**. `(유저ID, 날짜)`를 시드로 쓰는 결정적 랜덤이라,
문서를 다시 만들어도 미션이 바뀌지 않아요. (미션이 마음에 안 들 때 문서를 지웠다 다시 받는
식의 리롤을 막아요.)

## 판정 방식이 두 가지예요

- **서버 미션**은 이벤트가 올 때 그때그때 진행도를 올려요(명령어 사용, 통화방 체류).
- **발로란트 미션**은 `/미션`을 칠 때 전적을 조회해서 판정해요. 매번 API를 두드리면
  호출량이 감당이 안 되고, 어차피 본인이 확인할 때만 알면 되니까요.
"""
import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone

from utils.pokemon_store import _db

log = logging.getLogger(__name__)

_missions = _db["missions"]

KST = timezone(timedelta(hours=9))

DAILY_MISSION_COUNT = 3  # 하루에 배정되는 미션 수

# ------------------------------------------------------------------
# 🏅 희귀도별 보상 (2026-11-02)
#
# ⭐ **왜 차등인가**: 전엔 전부 1코인 고정이라 하루 천장이 **3코인**이었어요. 그런데
#    🎣 낚시 20회는 **32~37코인**이라 10배가 넘게 벌어졌고, `#🎯｜미션-내용`에 그
#    불만이 그대로 남아 있었어요(2026-10-22 "ㅈㄴ 어렵네", "미션이 이상해요 / 나
#    언랭인데,,"). 방장이 2026-10-23 09:38에 **"희귀도에 따라 악귀코인 양이 달라질
#    예정"**이라고 공개로 약속했는데 미구현이었어요.
#
# ⭐⭐ **희귀도는 느낌이 아니라 실측으로 정했어요** (14일 완료율, 2026-11-02).
#    풀 안에서는 배정 확률이 균등하니 완료 건수를 그대로 비교할 수 있어요.
#      같이 통화하기 83% · 발로 5종 65~87% · 오상 42% · 출석 42% · 전적 34% ·
#      도박 한 판 ~34%(🔞라 분모 절반 보정) · 세 마리 낚기 28% · 맵 추천 28% ·
#      방 만들기 25%
#    🚨 **예상과 반대였어요.** 발로 미션 풀 74% vs 서버 미션 풀 37% — 발로가 **2배
#       쉬워요.** 자동판정이 그날 **모든 경기**를 보니 여러 판 하면 "15킬"·"K/D 1.0"
#       같은 성과 조건이 저절로 충족돼요. 그래서 발로 5종은 전부 **흔함**이에요.
#       느낌대로 "학살자는 어려우니 많이"로 두면 숫자와 반대가 돼요.
#    ⭐ 이건 2026-10-23 주석의 진단과 같은 결론이에요 — 갈라지는 기준은 난이도가
#       아니라 **"미션을 몰라도 깨지는지"**예요. 일부러 하러 가야 하는 쪽이 비싸요.
#
# 🚨 **아무도 전보다 적게 받지 않아요.** 최저 티어가 기존 보상(1코인)이에요.
#
# 💰 **2026-11-15 단가 인상: 🟢1/🔵3/🟣5 → 🟢2/🔵5/🟣8 + 3개 완주 보너스 +5.**
#    11/02~11/13 실측으로 미션은 깬 날 1인 평균 **4코인**, 🎣 낚시는 낚시꾼 1인 하루
#    **~39코인**(전체 발행의 66%)이었어요. 미션 참여자는 35명으로 낚시(12명)의 3배라
#    서버원 대부분이 "제일 적게 버는 쪽"에 있었어요 → 방장 결정으로 단가를 올렸어요.
#    같은 날 재측정으로 티어도 다시 맞췄어요(아래 각 미션 주석의 11/14 수치).
#    ⚠️ 분모가 "그날 미션을 1개 이상 깬 사람"이라 절대값은 부풀어 있어요 — 비교용이에요.
#
# 🔄🔄 **2026-11-26: 기준을 완료율 → 노력·실력으로 바꿨어요 (방장 결정).**
#    방장: "어려운 건 코인을 별로 안 주는데 쉬운 건 또 잘 주네?"
#    11/15~25 실측(사람-날 214건, 배정은 `pick_missions`로 복원)에서 완료율 기준이 체감과
#    거꾸로였어요: 도박 한 판 66%인데 🟣8 · 출석 65%인데 🔵5 · **승리하기 52%인데 🟢2** ·
#    본전 K/D 62%인데 🟢2. 완료율이 낮은 건 "어려워서"가 아니라 **"귀찮아서 안 해서"**인
#    클릭 미션(맵 추천 30% · 오상 39% · 전적 40%)이었어요.
#    → 이제 칸은 **그 미션에 드는 수고**로 정해요:
#       🟢 쉬움 3  = 명령어·버튼 한 번 (출석 · 오상 · 전적 · 맵 추천 · 도박 한 판)
#       🔵 보통 5  = 시간이 드는 것 (같이 통화 30분 · 세 마리 낚기 · 방 만들기 · 발로 한 판 · 경쟁전)
#       🟣 어려움 8 = 실력·운이 드는 것 (승리 · 본전 K/D · 학살자 · 연승)
#    🟢을 2 → 3으로 올린 이유: 서버 미션만 받는 미연동자는 클릭 미션이 많이 걸려요. 2로 두면
#    하루 기대 지급이 6.9~8.1 → 5.1~5.2로 3코인 가까이 줄어요. 3이면 6.0(연동자 6.4~7.1 → 7.7).
#    ⚠️ 키(common/uncommon/rare)는 그대로 둬요 — 이름만 바뀌었어요. 화면엔 `label`이 나가요.
# ------------------------------------------------------------------
RARITY: dict[str, dict] = {
    "common":   {"label": "쉬움", "emoji": "🟢", "reward": 3},
    "uncommon": {"label": "보통", "emoji": "🔵", "reward": 5},
    "rare":     {"label": "어려움", "emoji": "🟣", "reward": 8},
}

# 🏁 그날 배정된 미션을 **전부** 깨면 한 번 더 줘요(2026-11-15). 하나만 깨고 멈추는 날이
#    많아서 "마지막 하나"를 하러 가게 만드는 장치예요. 지급은 `claim_full_clear()`로 하루 1회.
FULL_CLEAR_BONUS = 5

# ⚠️ 하루 최대치(`MAX_DAILY_REWARD`)는 미션 표가 있어야 셀 수 있어서 아래(`reward_of` 뒤)에서 계산해요.

# 🎲 미션 리롤권 (`/악귀상점`). 하루 1회만 — 안 그러면 쉬운 미션이 나올 때까지 돌릴 수 있어요.
#
# 🚨🚨 **희귀도 차등이 들어오면서 2코인 → 4코인으로 올렸어요.** 전엔 보상이 전부
#    1코인이라 "가격 2 > 보상 1"만으로 **리롤이 코인 벌이가 될 수 없다**가 증명됐어요.
#    이제 보상이 1~5라서 그 논리가 깨져요 — 1코인 미션을 2코인에 리롤하면 평균
#    3.5코인짜리로 바뀌니 **기대 이득이 +1.5**인 발행원이 돼요.
#    → 불변식을 **"가격 ≥ 어떤 배정에서든 리롤의 기대 이득"**으로 일반화했어요.
#      최악의 배정(1코인 미션 + 보통 2개가 뽑혀서 후보 평균이 4.2)에서도 기대 이득이
#      3.2라 **4코인이면 절대 이득이 안 돼요.** `test_akgui_shop.py`가 모든 배정
#      조합을 돌려서 이걸 검사해요(상수를 손으로 맞추면 또 어긋나요).
# ⚠️ 리롤은 2026-11-02까지 **사용 0건 · 채널 언급 0건**이에요. 가격을 올려도 잃을
#    실사용이 없어서 이렇게 골랐어요. 수요가 생기면 값을 다시 볼 것.
# 🚨 2026-11-15 단가 인상(🟢2/🔵5/🟣8)으로 최대 이득이 8-2=6이 돼서 4 → **6**으로 올렸어요.
#    `test_akgui_shop.py`가 같은 불변식을 검사해요.
REROLL_PRICE = 6
REROLL_LIMIT_PER_DAY = 1

# 통화방 미션에서 "함께 있었다"로 인정할 최소 인원(본인 포함). 혼자 접속해두는 걸 막아요.
VOICE_MIN_MEMBERS = 2

# 😴 숙면방에 있는 시간은 **아예 안 세요** (2026-11-26 방장 결정).
#    통화 시간 하나로 🎙️ 통화레벨·주간 음성랭킹·'같이 통화하기' 미션이 같이 오르는데,
#    숙면방에 둘이 걸어두고 자면 셋 다 공짜로 쌓였어요. 모듈 맨 위 "왜 시간이 아니라
#    미션인가"에서 걱정했던 바로 그 모양이에요.
# ⚠️ 채널 ID 대신 **이름**으로 봐요. 방을 지웠다 다시 만들어도(ID가 바뀌어도) 그대로 걸려요.
#    지금 채널은 `😴 숙면방`(1529474767667724618)이에요.
SLEEP_ROOM_KEYWORD = "숙면방"


def is_sleep_room(channel_name: str | None) -> bool:
    """통화 시간을 세지 않는 숙면방인지. 이모지·띄어쓰기가 붙어 있어도 걸려요."""
    return bool(channel_name) and SLEEP_ROOM_KEYWORD in channel_name.replace(" ", "")

# 🎯 '학살자'(`val_kills15`)가 요구하는 **한 경기 킬 수**. 판정(`cogs/mission.py`)과 안내문이
#    같이 써요 — 숫자를 두 군데에 따로 적으면 한쪽만 바뀌어요.
#
# 🔄 2026-11-18: 15 → **20**. 11/15에 이 미션이 🔵(5코인)이 된 뒤 `#💡｜기능-추천방`에
#    "15킬에 5코인은 많다 / 킬을 좀 늘리자"는 건의가 올라왔고(11/16) 방장이 받았어요.
#    실측도 같은 말을 해요 — 🔔 전적 카드 1,687건(10/18~11/18 · 25명)을 (사람, 날)로 묶어
#    "그날 최다 킬"을 보면:
#        15+ 82% · 16+ 77% · 17+ 71% · 18+ 65% · 19+ 60% · **20+ 53%** · 22+ 42% · 25+ 26%
#    완료율로 옮기면 68%(15킬) → **약 44%**(= 68 × 53/82)예요. 🔵 구간(오상 43% · 전적 46%)과
#    같은 자리고, 15킬은 🟢(72~74%)과 붙어 있었어요.
# ⚠️ 이 숫자엔 팀 데스매치(89건 · 20킬 이상 56%)가 섞여 있어요. 판정이 모드를 안 가리니
#    잰 것도 안 가리고 쟀어요. 모드를 가리게 되면 다시 잴 것.
KILLS_TARGET = 20

# 연동자가 받는 발로란트 미션 수. 나머지 자리는 서버 미션이에요(`pick_missions`).
LINKED_VALORANT_COUNT = 1

# ------------------------------------------------------------------
# 미션 정의
#
# kind="server"   : 봇이 이벤트로 바로 감지해요 (명령어 사용, 통화방 체류)
# kind="valorant" : /미션 칠 때 전적을 조회해서 판정해요 (라이엇 연동 필요)
# target          : 이 수치에 도달하면 완료
# ------------------------------------------------------------------
MISSIONS: dict[str, dict] = {
    # --- 서버 활동 (전원 가능) ---
    "voice_together": {
        # 🔄 11/26 🟢 → 🔵: 30분을 써야 해요(시간). 완료율 80%로 높지만 기준이 노력이에요.
        "rarity": "uncommon",   # 실측 완료율 83% (11/14 재측정 76%, 11/25 재측정 80%)
        "kind": "server", "target": 30,
        "title": "같이 통화하기",
        "desc": f"다른 사람과 함께 통화방에 30분 있기 (혼자 있으면 인정 안 돼요)",
        "unit": "분",
    },
    "create_room": {
        # 🔄 11/26 🟣 → 🔵: 방을 열고 사람을 모아야 해요(시간). 실력은 안 들어요.
        "rarity": "uncommon",   # 실측 완료율 25% (11/14 재측정 35%, 11/25 재측정 40%)
        "kind": "server", "target": 1,
        "title": "방 만들기",
        "desc": "`/방만들기`로 통화방 만들기",
        "unit": "회",
    },
    "use_myshop": {
        # 🔄 11/18: 명령어만 쳐도 깨지던 걸 **상점이 실제로 떴을 때**로 바꿨어요(아래
        #    `COMMAND_MISSIONS` 주석). 문구도 거기에 맞췄어요.
        # 🔄 11/26 🔵 → 🟢: 명령어 한 번이에요(클릭).
        "rarity": "common",   # 실측 완료율 42% (11/14 재측정 43%, 11/25 재측정 39%)
        "kind": "server", "target": 1,
        "title": "오늘의 상점 확인",
        "desc": "`/오상`으로 내 상점 띄우기 (상점이 떠야 인정돼요)",
        "unit": "회",
    },
    "use_rank": {
        # 🔄 11/26 🔵 → 🟢: 명령어 한 번이에요(클릭).
        "rarity": "common",   # 실측 완료율 34% (11/14 재측정 46%, 11/25 재측정 40%)
        "kind": "server", "target": 1,
        "title": "전적 확인",
        # 🔄 11/22: 명령어만 쳐도 깨지던 걸 **리포트가 실제로 떴을 때**로 바꿨어요.
        "desc": "`/전적`으로 전적 조회하기 (리포트가 떠야 인정돼요)",
        "unit": "회",
    },
    "use_map": {
        # 🔄 11/18 드묾 → 보통: 재측정 42%가 오상(43%)·전적(46%)과 같은 구간이에요. 🟣인
        #    방 만들기(35%)·도박(30%)과는 떨어져 있고요. 명령어 한 번에 8코인이라
        #    `#💡｜기능-추천방`에 "너무 퍼준다"는 건의가 올라왔고(11/18) 방장이 받았어요.
        # 🔄 11/26 🔵 → 🟢: 버튼 한 번이에요(클릭). 완료율이 제일 낮은 건 귀찮아서예요.
        "rarity": "common",   # 실측 완료율 28% (11/14 재측정 42%, 11/25 재측정 30%)
        "kind": "server", "target": 1,
        "title": "맵 추천 받기",
        # 🔄 11/22: 명령어만 쳐도 깨지던 걸 **🎲 뽑기를 눌렀을 때**로 바꿨어요.
        "desc": "`/맵추천`에서 🎲 뽑기까지 누르기",
        "unit": "회",
    },
    # --- 이미 하는 활동에 얹는 쪽 (2026-10-23) ---
    #
    # ⭐ **왜 이 셋인가**: 서버 미션 5종이 균등 배정인데 누적 완료가 통화 251건 vs
    #    맵추천 **2건**으로 125배 갈렸어요(2026-10-23 실측). 갈라지는 기준은 난이도가
    #    아니라 **"미션을 몰라도 깨지는지"**였어요 - 통화는 그냥 있으면 깨지고, 맵추천은
    #    일부러 하러 가야 해요. 그래서 **사람들이 이미 하는 활동**을 미션으로 얹어요.
    #    (실측 이용자: 낚시 16명 · 출석 23명 · 도박 12명)
    #
    # 🚨 **새 발행원이 아니에요.** 낚시는 하루 20캐스트 상한 안에서 도니 낚시 발행도
    #    안 늘어요. 늘어나는 건 "배정됐는데 못 깨서 안 나가던 코인"뿐이에요.
    #    ⚠️ 2026-10-23에 적었던 "보상 1코인 · 하루 상한 3코인 그대로"는 **이제 옛말**이에요
    #       — 2026-11-02에 희귀도 차등이 들어왔어요(위 `RARITY` 주석).
    "attend_check": {
        # 🔄 11/26 🔵 → 🟢: 명령어 한 번이에요(클릭).
        "rarity": "common",   # 실측 완료율 42% (11/14 재측정 53%, 11/25 재측정 65%)
        "kind": "server", "target": 1,
        "title": "출석하기",
        "desc": "`/출석`으로 오늘의 출석체크 하기",
        "unit": "회",
    },
    "catch_fish": {
        # 🔄 11/15 드묾 → 보통: 재측정 49%로 전적(46%)·상점(43%)보다 쉬워져서 그대로 두면
        #    "쉬운 미션이 더 많이 주는" 역전이에요. 보통이 5코인이 돼서 **받는 코인은 그대로**예요.
        # ✅ 11/26 노력 기준에서도 🔵 그대로: 낚시 판을 여러 번 해야 해요(시간).
        "rarity": "uncommon",   # 실측 완료율 28% (11/14 재측정 49%, 11/25 재측정 55%)
        "kind": "server", "target": 3,
        "title": "세 마리 낚기",
        "desc": "`/낚시`로 물고기 3마리 낚기 (놓친 판은 안 세요)",
        "unit": "마리",
    },
    # --- 2026-11-26 추가: 하루 3개는 그대로, **종류만** 늘려요 (방장 결정) ---
    # ⭐ 하루 개수를 4개로 늘리면 완주 확률이 14% → 7%로 반토막 나서 🏁 완주 보너스가 힘을
    #    잃어요. 그래서 개수 대신 "매일 비슷한 미션"을 덜 뻔하게 만드는 쪽을 골랐어요.
    #    고른 기준은 10-23 주석과 같아요 — **사람들이 이미 쓰는 기능**에 얹어요.
    #    (11/24~26 실측: 발로들 하루 10~13명 · 카드 뽑기 하루 2명 · 노래방은 기록이 없어요)
    "balodle_play": {
        # 🟢 클릭: 맞히든 못 맞히든 한 문제를 끝까지 하면 돼요. 🔁 연습 문제는 안 세요.
        "rarity": "common",   # 2026-11-26 추가 — 실측 없음. 2주 뒤 coin_log로 잴 것
        "kind": "server", "target": 1,
        "title": "발로들 풀기",
        "desc": "`#🧩｜발로들`에서 오늘 문제 하나 끝까지 풀기 (못 맞혀도 인정돼요)",
        "unit": "문제",
    },
    "card_pull": {
        # 🟢 클릭. 🚨 뽑기는 10코인이라 미션 3코인을 받아도 **7코인이 빠져요** — 발행원이
        #    아니라 코인을 쓰게 하는 미션이에요. 10코인이 없는 날엔 못 깨요(지갑 중앙값 36).
        "rarity": "common",   # 2026-11-26 추가 — 실측 없음
        "kind": "server", "target": 1,
        "title": "카드 뽑기",
        "desc": "`/카드뽑기`로 한 번 뽑기 (뽑기가 성공해야 인정돼요)",
        "unit": "회",
    },
    "karaoke_together": {
        # 🔵 시간: 통화방에 다른 사람이 있어야 해요 — '방 만들기'와 같은 칸이에요.
        #    🪦 2026-12-20 은퇴(RETIRED_KEYS) — 판정하던 노래 기능(cogs/music.py)을 없앴어요.
        "rarity": "uncommon",   # 2026-11-26 추가 — 실측 없음
        "kind": "server", "target": 1,
        "title": "같이 노래 듣기",
        "desc": f"다른 사람과 같은 통화방에서 `/재생`으로 노래 신청하기 ({VOICE_MIN_MEMBERS}명 이상)",
        "unit": "곡",
    },
    # 🔞 성인 전용이에요. 아래 ADULT_ONLY_KEYS를 꼭 같이 보세요.
    "play_gamble": {
        # 🔄 11/15 보통 → 드묾: 재측정 30%로 서버 미션 중 **가장 안 깨져요**(표본 9건).
        # 🔄 11/26 🟣 → 🟢: 한 판 거는 건 버튼 한 번이에요(클릭). 11/25 재측정 66%로
        #    8코인 미션 중 가장 잘 깨졌어요 — 방장이 말한 "쉬운 게 잘 준다"의 대표예요.
        "rarity": "common",   # 실측 완료율 ~34% (11/14 재측정 30%, 11/25 재측정 66%)
        "kind": "server", "target": 1,
        "title": "한 판 걸어보기",
        "desc": "🔞 `/도박`에서 한 판 걸기 (성인 인증 필요)",
        "unit": "판",
    },
    # --- 발로란트 (라이엇 계정 연동자만) ---
    "val_play": {
        # 🔄 11/26 🟢 → 🔵: 한 판에 30~40분이 들어요(시간).
        "rarity": "uncommon",   # 실측 완료율 71% (11/14 재측정 72%, 11/25 재측정 74%)
        "kind": "valorant", "target": 1,
        "title": "한 판 하고 오기",
        "desc": "오늘 발로란트 1판 이상 플레이",
        "unit": "판",
    },
    "val_win": {
        # ⚠️ (옛 기준) 체감상 어려워 보여도 재측정 73%로 "한 판 하고 오기"(72%)와 같아서 흔함이었어요.
        # 🔄 11/26 🟢 → 🟣: 이겨야 해요(실력·운). 11/25 재측정 52%로 이미 한 판(74%)보다 어려웠어요.
        "rarity": "rare",   # 실측 완료율 79% (11/14 재측정 73%, 11/25 재측정 52%)
        "kind": "valorant", "target": 1,
        "title": "승리하기",
        "desc": "오늘 1승 이상",
        "unit": "승",
    },
    "val_kills15": {
        # 🔄 11/15 흔함 → 보통: 재측정 68%로 발로 중 두 번째로 안 깨지고, 노력도 제일 들어요.
        # 🔄 11/18 15킬 → 20킬: 보상(🔵)은 그대로 두고 조건을 올렸어요(`KILLS_TARGET` 주석).
        # 🚨 **키 이름은 그대로 둬요.** `val_kills15`는 오늘 배정 문서(`picks`·`done`)와 코인
        #    장부(`미션:val_kills15`)에 박혀 있어요. 바꾸면 그날 배정이 깨지고 리포트가 둘로
        #    갈려요. 킬 수는 이름이 아니라 `KILLS_TARGET`이 정해요.
        # 🔄 11/26 🔵 → 🟣: 한 경기 20킬은 실력이에요. 11/25 재측정 44%(추정과 같음).
        "rarity": "rare",   # 실측 완료율 68%(15킬일 때) → 20킬 추정 44% (11/25 재측정 44%)
        "kind": "valorant", "target": 1,
        "title": "학살자",
        "desc": f"한 경기에서 {KILLS_TARGET}킬 이상",
        "unit": "회",
    },
    "val_streak2": {
        # ⚔️ 2026-11-24 추가 — `#💡｜기능-추천방` 건의(8/08 "최초 승리랑 연승 보너스")를 반영했어요.
        #    "최초 승리"는 이미 있는 `val_win`(승리하기)이 맡고, 이건 **연승** 쪽이에요.
        # 📏 추정 완료율 47%: 🔔 전적 카드 1,999건(10/18~11/24 · 25명 · 386 사람-날)에서
        #    "그날 1승 이상" 87% · "그날 2연승 이상" 56% → val_win 73 × 56/87 ≈ 47.
        #    학살자(44%)와 같은 구간이라 🔵예요. 2주쯤 지나면 `coin_log`로 다시 잴 것.
        # ⚠️ 판정은 **오늘 경기를 시작 시각 순으로 놓고 연속 승리**를 세요(`cogs/mission.py`
        #    `best_win_streak`). 데스매치처럼 팀 정보가 없는 판은 끊지도 잇지도 않아요.
        # 🔄 11/26 🔵 → 🟣: 연달아 이겨야 해요(실력·운). 11/25까지 배정 3건뿐이라 표본 없음.
        "rarity": "rare",   # 추정 완료율 47% (2026-11-24)
        "kind": "valorant", "target": 1,
        "title": "연승하기",
        "desc": "오늘 2연승 이상 (연달아 두 판 승리)",
        "unit": "회",
    },
    "val_kd1": {
        # 🔄 11/26 🟢 → 🟣: K/D 1.0은 실력이에요. 11/25 재측정 62%.
        "rarity": "rare",   # 실측 완료율 87% (11/14 재측정 74%, 11/25 재측정 62%)
        "kind": "valorant", "target": 1,
        "title": "본전은 하기",
        "desc": "한 경기에서 K/D 1.0 이상",
        "unit": "회",
    },
    "val_comp": {
        # 🔄 11/15 흔함 → 보통: 재측정 65%로 발로 중 **가장 안 깨져요**(언랭·일반만 하는 사람).
        # ✅ 11/26 노력 기준에서도 🔵 그대로: 경쟁전 한 판(시간). 이기지 않아도 돼요.
        "rarity": "uncommon",   # 실측 완료율 65% (11/14 재측정 65%, 11/25 재측정 62%)
        "kind": "valorant", "target": 1,
        "title": "경쟁전 돌기",
        "desc": "오늘 경쟁전 1판 이상",
        "unit": "판",
    },
}

# 🪦 은퇴한 미션 — 더는 배정·리롤·안내 글에 안 나와요. **MISSIONS에서 지우지는 마세요.**
#    그날 이미 배정된 문서(picks)가 `MISSIONS[key]`로 이름·보상을 찾아서, 지우면 `/미션`이 KeyError로 깨져요.
#    - karaoke_together: 2026-12-20 악귀봇 노래 기능(cogs/music.py)을 없앴어요(유튜브가 Fly IP를 막아서
#      곡 절반이 안 나옴 → 방장이 외부 노래봇을 데려오기로). 깰 방법이 없어져서 은퇴.
RETIRED_KEYS = frozenset({"karaoke_together"})

SERVER_KEYS = [k for k, v in MISSIONS.items() if v["kind"] == "server" and k not in RETIRED_KEYS]
VALORANT_KEYS = [k for k, v in MISSIONS.items() if v["kind"] == "valorant"]

# 🔞 성인 역할이 없으면 **배정 자체를 안 해요.**
#
# 🚨 이게 없으면 `play_gamble`은 인증 없는 사람에게 **영구히 못 깨는 슬롯**이 돼요.
#    2026-10-23 실측으로 길드 54명 중 인증자는 27명(50%)이고, 그날 미션을 받은 27명
#    중 **10명이 인증이 없었어요.** 맵추천(2건)은 하려면 할 수 있지만 이쪽은 자격
#    자체가 없어서 더 나빠요. 발로 미션이 `linked`로 가르는 것과 같은 방식이에요.
ADULT_ONLY_KEYS = frozenset({"play_gamble"})


def server_keys_for(adult: bool) -> list[str]:
    """그 사람에게 배정할 수 있는 서버 미션. 🚨 성인이 아니면 🔞 미션을 빼요."""
    if adult:
        return list(SERVER_KEYS)
    return [k for k in SERVER_KEYS if k not in ADULT_ONLY_KEYS]


# 🚨 **희귀도를 빠뜨린 미션이 있으면 import 시점에 터져요.** 안 그러면 `reward_of`가
#    KeyError를 내는데, 그게 미션 완료 경로 한가운데라 `on_action`이 **예외를 삼켜서**
#    "아무도 안 깨서 0건"처럼 보여요(2026-10-31에 똑같은 모양으로 한 번 속았어요).
_bad = {k: v.get("rarity") for k, v in MISSIONS.items() if v.get("rarity") not in RARITY}
if _bad:
    raise RuntimeError(f"희귀도가 없거나 잘못된 미션: {_bad} (RARITY 키: {list(RARITY)})")
del _bad


def reward_of(key: str) -> int:
    """그 미션을 깼을 때 줄 악귀코인. 🚨 **지급하는 곳은 전부 이 함수를 써야 해요** —
    상수를 따로 들고 있으면 알림 문구와 실제 지급액이 어긋나요."""
    return RARITY[MISSIONS[key]["rarity"]]["reward"]


def rarity_of(key: str) -> dict:
    """그 미션의 희귀도 정보(`label`·`emoji`·`reward`). 화면에 띄울 때 써요."""
    return RARITY[MISSIONS[key]["rarity"]]


def total_reward(keys) -> int:
    """여러 미션을 한꺼번에 깼을 때의 합계. 발로 자동판정 DM과 `/미션` 요약이 써요."""
    return sum(reward_of(k) for k in keys)


def _max_daily_reward() -> int:
    """하루에 받을 수 있는 최대치 — **실제로 배정될 수 있는 조합** 중 가장 큰 합 + 완주 보너스.

    🚨 전엔 `하루 개수 × 최고 희귀도 보상`이었어요. 그건 "3개가 전부 🟣인 날"이 있을 때만
       맞아요. 2026-11-18에 맵 추천이 🔵로 내려가면서 🟣이 2종(방 만들기 · 🔞 도박)만 남아
       **그런 날이 없어졌고**, 그대로 두면 안내문이 못 받는 숫자(29)를 말하게 돼요.
    ⚠️ 🔞 미션까지 넣어서 세요(= 성인 인증자의 최대). 인증이 없으면 이보다 낮아요.
    ⚠️ 배정 모양(연동자: 발로 `LINKED_VALORANT_COUNT`개 + 나머지 서버 / 비연동자: 전부 서버)은
       `pick_missions`와 같아야 해요. `test_mission_actions.py`가 실제 배정을 돌려서 대조해요."""
    server = sorted((reward_of(k) for k in SERVER_KEYS), reverse=True)
    valorant = sorted((reward_of(k) for k in VALORANT_KEYS), reverse=True)
    unlinked = sum(server[:DAILY_MISSION_COUNT])
    linked = (sum(valorant[:LINKED_VALORANT_COUNT])
              + sum(server[:DAILY_MISSION_COUNT - LINKED_VALORANT_COUNT]))
    return max(unlinked, linked) + FULL_CLEAR_BONUS


# 안내문(FAQ · `#🎯｜미션-내용` · `#🤖｜봇-사용법`)이 "하루 최대 N코인"으로 써요.
MAX_DAILY_REWARD = _max_daily_reward()

# 명령어 이름 -> 미션 키. on_app_command_completion에서 이 표를 보고 진행도를 올려요.
# 이렇게 해두면 각 cog를 건드리지 않아도 돼요.
# 🚨 **"방만들기"를 여기 다시 넣지 마세요** (2026-10-31에 뺐어요).
#    ⒜ 🔊 방 패널 **버튼**으로 만들면 슬래시 명령어가 아니라서 이 표가 안 먹어요
#       (패널을 만든 날 `create_room`이 8명 배정·0건 완료로 끊겼어요).
#    ⒝ 명령어 완료 훅은 **방을 못 만들어도**(이미 열린 방이 있음 등) 발동했어요.
#    → 이제 `utils/dynamic_room.create_room`이 **실제로 만든 뒤** 직접 올려요.
#      여기 다시 넣으면 명령어 경로에서 **두 번** 올라가요.
#    🎣 낚시도 같은 이유로 이 표를 안 써요(`cogs/fishing.py` 주석).
# 🚨 **"오상"도 여기 다시 넣지 마세요** (2026-11-18에 뺐어요).
#    쿠키를 등록 안 한 사람이 `/오상`을 치면 **로그인 안내만** 뜨고 명령어는 정상 종료돼요.
#    그래서 로그인도 URL 붙여넣기도 안 했는데 5코인이 들어왔어요(`#💡｜기능-추천방` 11/16
#    신고: "링크 붙여넣기 전에 보상 들어와요").
#    → 이제 `cogs/myshop.py`가 **상점을 실제로 띄운 뒤** 직접 올려요(`_credit_shop_mission`).
#      여기 다시 넣으면 로그인 안내만 봐도 깨지는 옛 버그가 돌아와요.
# 🚨 **"전적"·"맵추천"도 뺐어요** (2026-11-22). 같은 구멍이에요.
#    `/전적`은 계정 미등록·조회 실패 안내만 떠도, `/맵추천`은 🎲 뽑기를 안 눌러도 깨졌어요.
#    → `cogs/rank.py`는 **리포트가 실제로 나간 뒤**, `cogs/map.py`는 **맵을 뽑은 뒤** 올려요.
#    표는 지금 비어 있어요. 리스너(`Mission.on_app_command_completion`)는 남겨뒀지만
#    새 미션도 이 표 대신 `mission.on_action`을 성립 지점에서 부르세요.
COMMAND_MISSIONS: dict[str, str] = {}

# 1회성 미션 (하루 상한과 별개로, 평생 한 번만)
ONE_TIME_MISSIONS = {
    "link_riot": {
        "title": "라이엇 계정 연동",
        "desc": "`/전적`에서 본인 계정을 등록하면 발로란트 미션을 받을 수 있어요",
        "reward": 3,
    },
}


def today_iso() -> str:
    return datetime.now(KST).date().isoformat()


def pick_missions(user_id, date_iso: str, linked: bool, adult: bool = False) -> list[str]:
    """그 사람의 그 날 미션을 고르는데, 같은 입력이면 항상 같은 결과가 나와요.

    🚨 `adult`의 기본값은 **False**(= 🔞 미션 제외)예요. 역할을 모르는 호출부가 있어도
    "못 깨는 미션이 배정되는" 쪽으로는 안 틀리게요. 반대로 두면 설정이 빠진 순간
    모두에게 도박 미션이 깔려요.

    ⚠️ 이 결과는 그날 문서를 **처음 만들 때 한 번만** 쓰여요(`_ensure_today_sync`가
    문서가 있으면 그대로 돌려줘요). 그래서 같은 날 두 경로가 서로 다른 `adult`로
    들어와도 먼저 만든 쪽으로 고정돼요 - 하루 중에 미션이 바뀌지는 않아요.
    """
    rng = random.Random(f"{user_id}:{date_iso}")
    server_pool = server_keys_for(adult)
    if linked:
        # 🔄 **발로 1 + 서버 2** (2026-10-23에 발로 2 + 서버 1에서 바꿨어요).
        #
        # ⭐ **왜 바꿨나**: 발로를 안 하는 날엔 서버 슬롯 수가 그날의 천장이었어요.
        #    전엔 1개 = 하루 1코인이 최대였고, `#🎯｜미션-내용`에 그 불만이 그대로
        #    남아 있었어요 - 2026-10-22에 두 사람이 "ㅈㄴ 어렵네 / 미션으로 받는
        #    코인양을 늘려야겠다", "미션이 이상해요 / 나 언랭인데,," 라고 했고, 그때
        #    배정이 둘 다 **발로 2 + 서버 1**이었어요(학살자 15킬 · 본전 K/D 1.0).
        # 🚨 발행 상한은 안 변해요. 하루 3개 · 개당 1코인 그대로예요. 바뀌는 건
        #    "못 깨서 안 나가던 코인"이 나가기 시작하는 것뿐이에요.
        # ⚠️ 개수를 상수로 뺐을 뿐 값은 그대로(1 + 2)예요 — 난수 소비가 같아서 배정도 안 변해요.
        picks = (rng.sample(VALORANT_KEYS, LINKED_VALORANT_COUNT)
                 + rng.sample(server_pool, DAILY_MISSION_COUNT - LINKED_VALORANT_COUNT))
    else:
        picks = rng.sample(server_pool, DAILY_MISSION_COUNT)
    rng.shuffle(picks)
    return picks


def _blank_doc(user_id, date_iso: str, linked: bool, adult: bool = False) -> dict:
    return {
        "_id": str(user_id),
        "date": date_iso,
        "picks": pick_missions(user_id, date_iso, linked, adult),
        "progress": {},
        "done": [],
        "oneTimeDone": [],
    }


def _ensure_today_sync(user_id, linked: bool, adult: bool = False) -> dict:
    """오늘 미션 문서를 돌려줘요. 날짜가 바뀌었으면 새로 배정해요."""
    uid, date_iso = str(user_id), today_iso()
    doc = _missions.find_one({"_id": uid})

    if doc is None:
        doc = _blank_doc(uid, date_iso, linked, adult)
        _missions.insert_one(doc)
        return doc

    if doc.get("date") != date_iso:
        fresh = _blank_doc(uid, date_iso, linked, adult)
        # 1회성 미션 기록은 날짜가 바뀌어도 유지돼야 해요.
        fresh["oneTimeDone"] = doc.get("oneTimeDone", [])
        # 업적용 누적 카운터도 마찬가지예요. 여기서 안 옮기면 매일 0으로 리셋돼요.
        fresh["totalDone"] = doc.get("totalDone", 0)
        _missions.replace_one({"_id": uid}, fresh)
        return fresh

    return doc


def _progress_sync(user_id, key: str, amount: int = 1) -> bool:
    """진행도를 올리고, **이번 호출로 새로 완료됐으면** True를 돌려줘요.
    (이미 완료된 미션이면 False - 코인을 두 번 주지 않으려고요.)"""
    uid = str(user_id)
    doc = _missions.find_one({"_id": uid})
    if doc is None or doc.get("date") != today_iso():
        return False                      # 오늘 미션을 아직 안 받은 사람
    if key not in doc.get("picks", []):
        # 오늘 배정되지 않은 미션. 코인은 안 주지만 **한 일은 `seen`에 적어 둬요** —
        # 🎲 리롤로 이 미션이 나오면 이어받아요(`_reroll_sync`). 안 그러면 출석을 먼저 하고
        # 리롤로 '출석하기'를 받은 사람이 하루 한 번뿐인 행동을 다시 할 수 없어 못 깨요
        # (2026-12-01 #봇에게-질문 제보). 리롤 후보인 서버 미션만 적어요.
        if key in SERVER_KEYS:
            _missions.update_one({"_id": uid, "date": doc.get("date")},
                                 {"$inc": {f"seen.{key}": amount}})
        return False
    if key in doc.get("done", []):
        return False                      # 이미 깬 미션

    target = MISSIONS[key]["target"]
    new_value = doc.get("progress", {}).get(key, 0) + amount

    if new_value < target:
        _missions.update_one({"_id": uid}, {"$set": {f"progress.{key}": new_value}})
        return False

    # 완료 처리. `done`에 $addToSet이라 동시에 두 번 들어와도 한 번만 들어가요.
    #
    # `totalDone`은 업적("미션 50개 완료")용 누적 카운터예요. `done`은 날짜가 바뀌면
    # 통째로 비워지니까 여기서 따로 세지 않으면 누적을 알 방법이 없어요. 필터에 `$ne`가
    # 있어서 이 update가 성공한 순간에만 +1 되고, 동시에 두 번 들어와도 한 번만 올라가요.
    res = _missions.update_one(
        {"_id": uid, "done": {"$ne": key}},
        {
            "$set": {f"progress.{key}": new_value},
            "$addToSet": {"done": key},
            "$inc": {"totalDone": 1},
        },
    )
    # modified_count가 0이면 그 찰나에 다른 호출이 먼저 완료시킨 거예요 → 코인은 그쪽이 줘요.
    return res.modified_count == 1


def _claim_full_clear_sync(user_id) -> bool:
    """오늘 배정된 미션을 **전부** 깼고 완주 보너스를 아직 안 받았으면 True(이번에 받음).

    `fullClear`는 날짜가 바뀌면 새 문서(`_blank_doc`)에 없으니 자연히 리셋돼요.
    필터의 `$ne: True`로 동시에 두 번 들어와도 한 번만 성공해요."""
    uid, today = str(user_id), today_iso()
    doc = _missions.find_one({"_id": uid}, {"date": 1, "picks": 1, "done": 1, "fullClear": 1})
    if doc is None or doc.get("date") != today or doc.get("fullClear"):
        return False
    picks = set(doc.get("picks") or [])
    if not picks or not picks <= set(doc.get("done") or []):
        return False
    res = _missions.update_one(
        {"_id": uid, "date": today, "fullClear": {"$ne": True}},
        {"$set": {"fullClear": True}},
    )
    return res.modified_count == 1


def _reroll_sync(user_id, key: str, adult: bool = False) -> tuple[str | None, str]:
    """미션 하나를 **서버 미션**으로 바꿔요. (새 미션 키, 실패 사유) - 성공하면 사유는 "".

    ## 왜 꼭 서버 미션으로 바꾸는가

    연동자는 `pick_missions()`에서 **발로 1 + 서버 2**를 받아요(2026-10-23 전엔 발로 2 +
    서버 1이었고, 그때는 발로란트를 안 하는 날 3개 중 **1개만** 깰 수 있었어요 - 미션
    완료율이 14%에 머문 구조적 이유였고 유저 불만도 거기서 나왔어요). 리롤 수요는 정확히
    "오늘 발로 안 하는데 발로 미션이 뽑혔다"라서, 같은 종류로 바꿔주면 아무 의미가 없어요.
    그래서 교체는 늘 서버 미션 풀에서 골라요 - 이제 그 한 개까지 바꾸면 3개를 다 깰 수 있어요.
    비연동자는 어차피 서버 미션만 갖고 있어서 자연스럽게 같은 규칙으로 돌아가요
    (⚠️ 반대로 발로 미션을 주면 라이엇 연동이 없는 사람은 깰 방법이 없어요).

    실패 사유: no_doc(오늘 미션 없음) / not_assigned / already_done / limit(하루 한도) /
    exhausted(바꿀 서버 미션이 남지 않음) / race(그 찰나에 다른 리롤이 먼저 들어감)
    """
    uid, today = str(user_id), today_iso()
    doc = _missions.find_one({"_id": uid})
    if doc is None or doc.get("date") != today:
        return None, "no_doc"

    picks = list(doc.get("picks") or [])
    if key not in picks:
        return None, "not_assigned"
    if key in (doc.get("done") or []):
        return None, "already_done"
    if int(doc.get("rerolls") or 0) >= REROLL_LIMIT_PER_DAY:
        return None, "limit"

    # 🚨 **성인이 아니면 🔞 미션을 후보에서 빼요.** 안 그러면 2코인을 내고 리롤했는데
    #    `/도박`이 역할로 막혀 **못 깨는 미션**을 받아요 - 리롤의 목적과 정반대예요.
    candidates = [k for k in server_keys_for(adult) if k not in picks]
    if not candidates:
        return None, "exhausted"

    new_key = random.choice(candidates)
    new_picks = [new_key if p == key else p for p in picks]
    # 바뀐 미션의 진행도는 지워요. 안 그러면 "방 만들기 1/1"이 엉뚱한 미션에 남아있어요.
    progress = {k: v for k, v in (doc.get("progress") or {}).items() if k != key}

    # 📥 오늘 이미 한 만큼은 이어받아요(`seen`, `_progress_sync` 주석). 목표를 이미 채웠으면
    #    **여기서 바로 완료**로 적어요 — 코인은 호출부가 `is_done`으로 확인하고 줘요.
    seen = int((doc.get("seen") or {}).get(new_key) or 0)
    update = {"$set": {"picks": new_picks, "progress": progress}, "$inc": {"rerolls": 1}}
    if seen > 0:
        progress[new_key] = seen
        if seen >= MISSIONS[new_key]["target"]:
            # $addToSet이라 그 찰나에 다른 미션이 완료돼도 그 기록을 덮지 않아요.
            update["$addToSet"] = {"done": new_key}
            update["$inc"]["totalDone"] = 1

    # ⚠️ 필터에 **읽어온 picks를 그대로** 넣어요(낙관적 동시성). 그 사이 다른 리롤이
    #    먼저 들어갔으면 picks가 달라서 이 update가 안 맞고, 코인만 두 번 빠지는 걸 막아요.
    #    `rerolls`는 필드가 없을 수도 있어서 필터 조건으로 쓰면 안 돼요(`{"rerolls": 0}`은
    #    필드가 없는 문서를 못 잡아요).
    res = _missions.update_one({"_id": uid, "date": today, "picks": picks}, update)
    if res.modified_count != 1:
        return None, "race"
    return new_key, ""


def _rerolls_left_sync(user_id) -> int:
    doc = _missions.find_one({"_id": str(user_id)}, {"rerolls": 1, "date": 1})
    if doc is None or doc.get("date") != today_iso():
        return REROLL_LIMIT_PER_DAY      # 오늘 문서가 아직 없으면 아직 안 쓴 거예요
    return max(0, REROLL_LIMIT_PER_DAY - int(doc.get("rerolls") or 0))


def _claim_one_time_sync(user_id, key: str) -> bool:
    """1회성 미션을 처음 깼으면 True. 이미 받았으면 False.

    ⚠️ upsert를 쓰면 안 돼요. 이미 받은 사람은 필터(`$ne`)에 안 걸리는데, upsert가 켜져 있으면
    그때 같은 _id로 새 문서를 만들려다 중복 키 에러가 나요. 문서는 ensure_today()가 먼저
    만들어두니, 여기서는 없으면 그냥 False면 돼요."""
    res = _missions.update_one(
        {"_id": str(user_id), "oneTimeDone": {"$ne": key}},
        {"$addToSet": {"oneTimeDone": key}, "$inc": {"totalDone": 1}},
    )
    return res.modified_count == 1


# ------------------------------------------------------------------
# 공개 API - 전부 async예요. 반드시 await 하세요.
# (동기 pymongo를 그대로 부르면 이벤트 루프가 멈춰요 - 2026-09-04 먹통 사고)
# ------------------------------------------------------------------
async def ensure_today(user_id, linked: bool, adult: bool = False) -> dict:
    """🚨 `adult`를 안 넘기면 🔞 미션은 **배정에서 빠져요**(안전한 쪽 기본값).
    역할을 알 수 있는 자리에서는 `utils.adult_check.is_adult(member)`를 넘겨주세요."""
    return await asyncio.to_thread(_ensure_today_sync, user_id, linked, adult)


async def progress(user_id, key: str, amount: int = 1) -> bool:
    """진행도를 올리고 이번에 새로 완료됐으면 True. 코인 지급은 호출한 쪽에서 해요."""
    return await asyncio.to_thread(_progress_sync, user_id, key, amount)


async def claim_full_clear(user_id) -> bool:
    """🏁 완주 보너스를 이번에 받을 차례면 True. 코인 지급은 부르는 쪽에서 해요."""
    return await asyncio.to_thread(_claim_full_clear_sync, user_id)


async def claim_one_time(user_id, key: str) -> bool:
    return await asyncio.to_thread(_claim_one_time_sync, user_id, key)


async def reroll(user_id, key: str, adult: bool = False) -> tuple[str | None, str]:
    """미션 하나를 서버 미션으로 교체해요. 코인 차감은 **부르는 쪽**에서 해요
    (실패 사유를 보고 환불할 수 있게 하려고 일부러 분리했어요).

    🚨 `adult`를 안 넘기면 🔞 미션은 교체 후보에서 빠져요 - 못 깨는 미션으로
    바꿔주는 게 제일 나쁜 결과니까요."""
    return await asyncio.to_thread(_reroll_sync, user_id, key, adult)


async def rerolls_left(user_id) -> int:
    return await asyncio.to_thread(_rerolls_left_sync, user_id)


def _is_done_sync(user_id, key: str) -> bool:
    doc = _missions.find_one({"_id": str(user_id)}, {"done": 1, "date": 1})
    return bool(doc) and doc.get("date") == today_iso() and key in (doc.get("done") or [])


async def is_done(user_id, key: str) -> bool:
    """오늘 그 미션을 이미 깼는지. 🎲 리롤 직후 '이어받아서 바로 완료'를 확인할 때 써요."""
    return await asyncio.to_thread(_is_done_sync, user_id, key)
