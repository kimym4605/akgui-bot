"""🎴 악귀카드 수집 - 뽑기 확률·천장·도감 보유를 전부 여기서 다뤄요.

## 이건 수급처가 아니라 **소비처**예요

코인을 내고 뽑는 구조라 코인이 사라져요. 2026-10-15 실측에서 `/악귀상점` 3종(리롤권·보호권·
테마)이 **열흘째 0건**이었는데, 구매력은 충분했어요(12코인 이상 21명). 돈이 없어서가 아니라
**상점에 진열만 해뒀기 때문**이에요. 반대로 🎰 도박은 224판이 돌았고, 차이는 "막히는 그 자리에서
파는가"였어요 -> [[project_akgui_shop_coin_sinks]]

그래서 이 기능은 처음부터 **`/출석` 응답에 🎴 버튼을 달아요**(코인이 손에 들어오는 그 순간이
쓸 자리예요). 상점 진열에 의존하지 않는 게 설계의 전제예요.

## 중복 규칙이 등급마다 다른 이유 (사용자 지정)

- **일반·레어**: 중복으로 나와요. 장수를 세요(`counts`). 같은 카드가 여러 장 쌓여요.
- **에픽·레전드**: **이미 가진 카드를 풀에서 제외**해요. 모을수록 남은 종류가 줄어서
  "다 모으는" 체감이 분명해져요.

## 그 등급을 다 모았는데 또 그 등급이 나오면? -> 다시 뽑아요

사용자 결정(2026-10-17): "똑같은거 나오면 다시 뽑기 할 수 있게 해주자".
에픽·레전드는 가진 걸 제외하니, 그 등급을 **전부** 모은 사람에게는 뽑을 카드가 없어요.
그때는 그 등급을 가중치에서 빼고 **다시 굴려요**(`_roll_grade`).

⚠️ 재굴림이 무한루프가 안 되는 건 **일반·레어가 중복을 허용**하기 때문이에요. 최악의 경우
(에픽·레전드 전부 보유) 가중치에 일반·레어만 남고, 그 둘은 언제나 뽑힐 수 있어요.
그래서 종료가 보장돼요 - 그래도 혹시 모를 상황에 `_MAX_REROLL` 상한을 둬요.

## 천장(240장 = 80뽑기)

레전드는 0.5%예요. 천장이 없으면 **평균 200장**을 뽑아야 하나 나오는데, 운이 나쁘면
끝없이 안 나올 수 있어요. 그래서 `since_legend`로 레전드 없이 지나간 장수를 세고,
**240장**이 되면 그 장은 레전드를 확정으로 줘요.

### 천장 값이 레전드 체감을 거의 혼자 정해요 (2026-10-17 실측)

| 천장 | 레전드 1장당 | 코인 | 천장에서 나온 비율 |
|---|---|---|---|
| 30장 | 27.9장 | 93 | **86%** |
| 90장 | 72.3장 | 241 | 64% |
| **240장 (지금)** | **138.9장** | **463** | **31%** |

🚨 천장이 낮을수록 **자연확률을 깎아도 체감이 안 변해요.** 천장 30장 시절엔 레전드의
86%가 천장에서 나와서, 확률을 1.5% -> 0.5%로 내려도 81 -> 93코인밖에 안 움직였어요.
**레전드를 귀하게 만들려면 확률이 아니라 여기를 올려야 해요.**

지금은 천장 의존도가 31%까지 내려가서 **운이 주도**하고 천장은 보험 역할만 해요.

🚨 **"N연속이면 레전드 확정" 같은 문구를 쓰면 안 돼요.** 한 번에 지를 수 있는 최대가
10연(30장)인데 천장은 240장이라 **한 번의 연속뽑기로는 절대 천장에 못 닿아요.**

⚠️ 세는 단위가 "뽑기 횟수"가 아니라 **카드 장수**예요. 1뽑기에 3장이 나오니 30장 = 10뽑기 =
100코인이에요. 사용자가 천장을 고를 때 본 기준이 "90코인쯤에 레전드"였어서(그때는 1장 3코인
안이었어요), 가격이 10코인/3장으로 바뀐 뒤에도 **그 감각을 유지**하려고 장수로 세요.

⚠️ 레전드를 **13종 전부 모은 사람**에게는 천장이 발동하지 않아요(줄 카드가 없어요).
그 경우 카운터만 계속 쌓이는데, 어차피 쓸 일이 없으니 그대로 둬요.

## 동시성

버튼을 빠르게 두 번 누르면 뽑기가 겹쳐요. 그러면 "읽은 보유 목록"이 낡아서 같은 에픽이
두 번 나올 수 있어요. 그래서 **읽은 `draws` 값을 필터에 걸어** 한 번의 update로 쓰고,
어긋나면 다시 읽어서 재시도해요(`mission_store._reroll_sync`가 `picks`로 하는 것과 같아요).

⚠️ `draws` 카운터는 **필드가 없을 수 있어요**. `{"draws": 0}`으로 필터하면 필드가 없는
새 문서를 못 잡아요 - `$exists: False`를 같이 허용해요(inventory_store가 같은 함정을 겪었어요).
"""
import asyncio
import logging
import random

from pymongo.errors import DuplicateKeyError

from utils.card_data import BY_KEY, CARDS, TOTAL
from utils.card_unique import UNIQUE_CARDS, UNIQUE_GRADE
from utils.pokemon_store import _db

log = logging.getLogger(__name__)

_cards = _db["cards"]

# ------------------------------------------------------------------
# 설계 수치 (2026-10-17 사용자 확정)
# ------------------------------------------------------------------
PULL_PRICE = 10        # 1뽑기 가격 (악귀코인)
CARDS_PER_PULL = 3     # 1뽑기에 나오는 장수
# 이 장수만큼 레전드가 없으면 그 장은 레전드 확정.
#
# ⚠️ 단위가 **카드 장수**예요(뽑기 횟수가 아니라). 1뽑기 = 3장이라 240장 = **80뽑기**예요.
#    사용자가 "천장 80회"라고 한 게 뽑기 80번이라 240으로 적어요.
#
# 2026-10-17: 30 -> 240 (사용자 지시). 레전드를 귀하게 만들려면 확률이 아니라 여기를
# 올려야 해요 - 자연확률 0.5%에선 천장이 레전드 공급을 지배하거든요. 실측:
#
#   천장  30장 → 레전드 1장당 평균  27.9장( 93코인) · 86%가 천장에서 나옴
#   천장  90장 → 평균  72.3장(241코인) · 64%가 천장
#   천장 240장 → 평균 138.9장(463코인) · 31%가 천장   ← 지금
#
# 천장 의존도가 31%로 내려가서 이제는 **운이 주도**해요(천장은 보험 역할).
PITY_DRAWS = 240

# 연속뽑기 상한 (2026-10-17). 한 번에 최대 10뽑기 = 30장 = 100코인.
#
# 🚨 **"10연 = 레전드 확정"은 더 이상 사실이 아니에요.** 천장이 30장이던 시절엔
#    10연(30장)이 정확히 천장이라 그 약속이 성립했는데, 2026-10-17에 천장을 240장
#    (80뽑기)으로 올리면서 깨졌어요. 안내문·`/카드확률`에서 그 문구를 전부 지웠어요 -
#    **지키지 못할 약속을 띄우면 안 돼요.** 상한 10은 그냥 '한 번에 지를 수 있는 최대'예요.
# ⚠️ 할인은 없어요(사용자 결정). 뽑기는 지금 유일하게 잘 도는 소비처라 소각을 깎을 이유가
# 없어요 - 2026-10-17 실측으로 서버 총 코인이 870 -> 678로 줄었고 그 대부분이 뽑기예요.
# ⚠️ 2026-10-17 기준 **100코인을 가진 사람은 0명**이에요(최대 96, 중앙값 4). 10연은 당분간
# 아무도 못 써요 - 그래도 상한은 열어둬요(못 사면 잔액 부족으로 거절될 뿐이에요).
MAX_PULLS = 10

# 등급 가중치.
#
# ⚠️ `random.choices`가 알아서 정규화하니 **합이 100이 아니어도 돌아가요.** 그래서 더 위험해요
#    - 에픽만 8.5 -> 5로 고치고 나머지를 안 건드리면 합이 96.5가 되고, 에픽의 실제 확률은
#    5%가 아니라 5.18%가 돼요(`/카드확률`이 보여주는 값과도 어긋나요).
#    **한 등급을 고치면 반드시 나머지를 조정해 합을 100으로 맞출 것.** 아래 테스트가 잡아줘요.
#
# 2026-10-17 조정 이력 (전부 사용자 지시):
#   1차 → 2차: 에픽 8.5 -> 5, 레전드 1.5 -> 0.5, 뺀 만큼 일반으로(60 -> 64.5)
#   2차 → 3차: 레어 30 -> 20, 에픽 5 -> 3. 뺀 12%p를 전부 일반으로(64.5 -> 76.5)
#              이 조정과 함께 **그때까지의 카드·코인을 전부 되돌렸어요**(테스트 기간으로 정리)
#              → scripts/reset_cards_refund.py
GRADE_WEIGHTS: dict[str, float] = {
    "일반": 76.5,
    "레어": 20.0,
    "에픽": 3.0,
    "레전드": 0.5,
}
assert abs(sum(GRADE_WEIGHTS.values()) - 100) < 1e-9, (
    f"가중치 합이 100이 아니에요: {sum(GRADE_WEIGHTS.values())} "
    "- 한 등급만 고치고 나머지를 안 맞춘 것 같아요"
)

# 중복이 나와도 되는 등급 = 장수로 세는 등급. 나머지는 가진 걸 풀에서 제외해요.
DUPE_OK = frozenset({"일반", "레어"})

GRADE_ORDER = ["레전드", "에픽", "레어", "일반"]   # 보여줄 때 높은 등급부터

GRADE_EMOJI = {"일반": "⚪", "레어": "🔵", "에픽": "🟣", "레전드": "🟡", UNIQUE_GRADE: "💠"}

# 등급 색 (2026-10-17 사용자 지정): 일반 하양 · 레어 파랑 · 에픽 보라 · 레전드 황금.
#
# 뽑기 결과 이미지의 **테두리와 이름**, 그리고 디스코드 임베드 색에 같이 쓰여요
# (`utils/card_render.py`, `cogs/card_gacha.py`). 한 군데서만 바꾸면 임베드와 그림의
# 색이 어긋나니 **반드시 여기만 고칠 것.**
#
# ⚠️ 어두운 배경(BG_TOP/BG_BOTTOM) 위에 올라가는 색이라 전부 밝은 쪽이어야 해요.
#    어두운 색을 넣으면 테두리도 이름도 안 보여요(테마에서 이미 한 번 겪었어요).
GRADE_COLOR = {
    UNIQUE_GRADE: 0x2DD4BF,   # 청록 (💠 직접 지급만 하는 카드 - utils/card_unique.py)
    "일반":   0xFFFFFF,   # 하양
    "레어":   0x3B82F6,   # 파랑
    "에픽":   0xA855F7,   # 보라
    "레전드": 0xFFD700,   # 황금 (전에는 0xFBBF24 호박색이었어요)
}

# 재굴림 상한. 일반·레어가 중복을 허용하므로 이론상 1~2회로 끝나지만, 가중치를
# 잘못 고쳐서(예: 일반·레어를 0으로) 무한루프가 되는 사고를 막는 안전장치예요.
_MAX_REROLL = 20

# 낙관적 동시성 재시도 횟수.
_MAX_RETRY = 5

_ALL_KEYS_BY_GRADE = {grade: [c["key"] for c in cards] for grade, cards in CARDS.items()}


def _uid(user_id) -> str:
    return str(user_id)


# ------------------------------------------------------------------
# 뽑기 알고리즘 (순수 함수 - DB를 안 건드려서 테스트가 쉬워요)
# ------------------------------------------------------------------
def _exhausted(grade: str, counts: dict[str, int]) -> bool:
    """이 등급을 더 뽑을 게 없는지. 중복 허용 등급은 영원히 고갈되지 않아요."""
    if grade in DUPE_OK:
        return False
    return all(counts.get(k) for k in _ALL_KEYS_BY_GRADE.get(grade, []))


def _roll_grade(counts: dict[str, int], rng: random.Random) -> str | None:
    """등급을 하나 굴려요. 고갈된 등급이 나오면 그 등급을 빼고 다시 굴려요.

    돌려줄 등급이 하나도 없으면 None(= 도감을 전부 모았고 중복 허용 등급도 없는 상태인데,
    일반·레어가 중복을 허용하는 한 실제로는 일어나지 않아요)."""
    weights = dict(GRADE_WEIGHTS)
    for _ in range(_MAX_REROLL):
        pool = {g: w for g, w in weights.items() if w > 0}
        if not pool:
            return None
        grade = rng.choices(list(pool), weights=list(pool.values()), k=1)[0]
        if not _exhausted(grade, counts):
            return grade
        # 고갈된 등급 -> 가중치에서 제거하고 다시 굴려요 ("똑같은거 나오면 다시 뽑기")
        weights[grade] = 0.0
    log.warning("등급 재굴림 상한 도달 - 가중치 설정을 확인해주세요")
    return None


def _pick_card(grade: str, counts: dict[str, int], rng: random.Random) -> str:
    """등급 안에서 카드 하나를 골라요. 중복 제외 등급은 **안 가진 것만**에서 골라요."""
    keys = _ALL_KEYS_BY_GRADE[grade]
    if grade not in DUPE_OK:
        unowned = [k for k in keys if not counts.get(k)]
        if unowned:
            keys = unowned
    return rng.choice(keys)


def draw_cards(
    counts: dict[str, int],
    since_legend: int,
    n: int = CARDS_PER_PULL,
    rng: random.Random | None = None,
) -> tuple[list[dict], int]:
    """카드 n장을 뽑아요. (뽑힌 목록, 바뀐 since_legend)

    ⚠️ 한 장 뽑을 때마다 `counts`를 갱신해요. 안 그러면 **같은 뽑기 안에서 같은 에픽이
    두 번** 나와요(중복 제외가 무의미해져요).

    `counts`는 복사해서 쓰니 호출자의 dict는 안 바뀌어요.
    돌려주는 각 항목: {key, grade, name, is_new, pity}
    """
    rng = rng or random
    counts = dict(counts)
    results: list[dict] = []

    for _ in range(n):
        pity = False

        # 천장: 이 장이 레전드 없이 뽑는 PITY_DRAWS번째 장이면 레전드 확정.
        # 단 13종을 다 모았으면 줄 카드가 없어서 평소대로 굴려요.
        #
        # ⚠️ `>= PITY_DRAWS`가 아니라 **`>= PITY_DRAWS - 1`**이에요. since_legend는 "지금까지
        #    레전드 없이 뽑은 장수"라, 30번째 장을 뽑기 직전의 값은 29예요. `>= 30`으로 쓰면
        #    확정이 31번째 장으로 밀려서 최악이 11뽑기(110코인)가 돼요 - 사용자가 천장을
        #    고를 때 본 기준이 "90~100코인"이었으니 30장 = 정확히 10뽑기 = 100코인에 맞춰요.
        if since_legend >= PITY_DRAWS - 1 and not _exhausted("레전드", counts):
            grade = "레전드"
            pity = True
        else:
            grade = _roll_grade(counts, rng)

        if grade is None:
            # 도감 완성 + 중복 허용 등급도 없음 = 줄 게 없어요. 남은 장수는 건너뛰어요.
            break

        key = _pick_card(grade, counts, rng)
        is_new = not counts.get(key)
        counts[key] = counts.get(key, 0) + 1

        if grade == "레전드":
            since_legend = 0
        else:
            since_legend += 1

        results.append({
            "key": key,
            "grade": grade,
            "name": BY_KEY[key][1],
            "is_new": is_new,
            "pity": pity,
        })

    return results, since_legend


# ------------------------------------------------------------------
# DB (동기) - 공개 API는 전부 async예요
# ------------------------------------------------------------------
def _get_sync(user_id) -> dict:
    doc = _cards.find_one({"_id": _uid(user_id)}) or {}
    return {
        "counts": dict(doc.get("counts") or {}),
        "draws": int(doc.get("draws", 0) or 0),
        "since_legend": int(doc.get("since_legend", 0) or 0),
    }


def _pull_sync(user_id, n: int = CARDS_PER_PULL) -> list[dict] | None:
    """뽑고 저장해요. 동시 실행에 밀리면 None(호출자가 코인을 되돌려야 해요).

    ⚠️ **코인 차감은 이 함수가 하지 않아요.** 호출자가 먼저 차감하고, 여기서 None이
    돌아오면 환불해요. 차감과 저장을 한 트랜잭션으로 묶을 수 없어서(단일 노드 Mongo에
    트랜잭션을 걸지 않았어요) 역할을 명확히 갈라둬요 -> [[project_akgui_casino]]에서
    "게임이 시작 못 하면 코인+한도 둘 다 환불"을 놓쳐 사고가 났어요."""
    uid = _uid(user_id)

    for _ in range(_MAX_RETRY):
        state = _get_sync(uid)
        drawn, new_since = draw_cards(state["counts"], state["since_legend"], n)
        if not drawn:
            return []   # 도감 완성 - 호출자가 환불 + 안내

        # 바뀐 카드만 $inc 해요. counts 전체를 $set으로 덮으면 동시에 들어온 다른
        # 뽑기의 결과를 지워요. 한 뽑기에서 같은 일반/레어가 두 번 나올 수 있으니
        # 키별로 더해서 세요.
        inc: dict[str, int] = {}
        for d in drawn:
            field = f"counts.{d['key']}"
            inc[field] = inc.get(field, 0) + 1
        inc["draws"] = len(drawn)

        # 읽은 시점의 draws와 같을 때만 써요(낙관적 동시성).
        # 처음 뽑는 사람은 draws 필드가 아예 없어서 $exists도 같이 허용해요.
        flt: dict = {"_id": uid}
        if state["draws"] == 0:
            flt["$or"] = [{"draws": 0}, {"draws": {"$exists": False}}]
        else:
            flt["draws"] = state["draws"]

        try:
            res = _cards.update_one(
                flt, {"$inc": inc, "$set": {"since_legend": new_since}}, upsert=True
            )
        except DuplicateKeyError:
            # 같은 순간 둘 다 "문서 없음"으로 보고 upsert를 시도하면 한쪽이 여기로 와요.
            # 이제 문서가 있으니 다시 읽어서 재시도하면 돼요.
            log.info("카드 문서 동시 생성 - 재시도 (user=%s)", uid)
            continue

        if res.modified_count or res.upserted_id is not None:
            return drawn
        # 밀렸으면 최신 상태로 다시 계산해요.
        log.info("카드 뽑기 동시 실행 감지 - 재시도 (user=%s)", uid)

    log.warning("카드 뽑기 저장이 %d회 모두 밀렸어요 (user=%s)", _MAX_RETRY, uid)
    return None


# ------------------------------------------------------------------
# 공개 API (async) - 동기 pymongo를 그대로 부르면 이벤트 루프가 멈춰요
#                    (2026-09-04 먹통 사고 -> utils/coin_wallet.py 주석)
# ------------------------------------------------------------------
async def get_collection(user_id) -> dict:
    return await asyncio.to_thread(_get_sync, user_id)


async def pull(user_id, n: int = CARDS_PER_PULL) -> list[dict] | None:
    """카드를 뽑아 저장해요.

    - 성공: 뽑힌 카드 목록
    - `[]`: 도감을 전부 모아서 줄 카드가 없음 -> 환불하고 안내해주세요
    - `None`: 동시 실행에 밀려 저장 실패 -> **환불해주세요**
    """
    return await asyncio.to_thread(_pull_sync, user_id, n)


# ------------------------------------------------------------------
# 카드 한 장 주고받기 - 🎪 카드 거래(2026-12-14 삭제)가 쓰던 것.
# 출석 100일 전설 카드를 직접 넣어 줄 때 쓸 수 있어 남겨 둬요.
# ------------------------------------------------------------------
def _take_sync(user_id, key: str) -> bool:
    """카드 1장을 빼요. 안 갖고 있으면 아무것도 안 하고 False.

    ⚠️ **조건부 차감**이에요(`$gte: 1`). 읽고 나서 빼면 같은 카드를 동시에 두 번 내놨을 때
    장수가 음수가 돼요 - 코인 지갑과 같은 이유예요(`utils/coin_wallet._spend_sync`)."""
    res = _cards.update_one(
        {"_id": _uid(user_id), f"counts.{key}": {"$gte": 1}},
        {"$inc": {f"counts.{key}": -1}},
    )
    return res.modified_count == 1


def _give_sync(user_id, key: str) -> None:
    """카드 1장을 줘요. 문서가 없으면 만들어요.

    ⚠️ 에픽·레전드도 **2장 이상 쌓일 수 있어요**(이미 가진 카드를 장터에서 또 사는 경우).
    뽑기 로직은 장수가 아니라 '있냐 없냐'만 보기 때문에(`_exhausted`·`_pick_card`가
    truthy 검사) 2장이어도 동작은 같아요. `/도감`은 그대로 ×2로 보여줘요."""
    _cards.update_one(
        {"_id": _uid(user_id)}, {"$inc": {f"counts.{key}": 1}}, upsert=True
    )


async def take_card(user_id, key: str) -> bool:
    """카드 1장 회수. 안 갖고 있으면 False."""
    return await asyncio.to_thread(_take_sync, user_id, key)


async def give_card(user_id, key: str) -> None:
    """카드 1장 지급."""
    await asyncio.to_thread(_give_sync, user_id, key)


async def owned_keys(user_id) -> dict[str, int]:
    """지금 가진 카드 {key: 장수}. 장터 등록 자동완성이 써요."""
    return (await get_collection(user_id))["counts"]


def summarize(counts: dict[str, int]) -> dict:
    """도감 진행도. `/도감`이 써요."""
    per_grade = {}
    for grade in GRADE_ORDER:
        keys = _ALL_KEYS_BY_GRADE.get(grade, [])
        owned = [k for k in keys if counts.get(k)]
        per_grade[grade] = {"owned": len(owned), "total": len(keys)}
    # 💠 유일은 뽑을 수 없는 카드라 아래 owned/total(뽑기 도감 진행도)에는 안 섞어요.
    per_grade[UNIQUE_GRADE] = {
        "owned": sum(1 for c in UNIQUE_CARDS if counts.get(c["key"])),
        "total": len(UNIQUE_CARDS),
    }
    return {
        "per_grade": per_grade,
        "owned": sum(1 for k in BY_KEY if counts.get(k)),
        "total": TOTAL,
        "cards": sum(counts.values()),   # 중복 포함 총 장수
    }


# ==================================================================
# ⚒️ 합성 — 중복 3장을 **뽑기와 똑같은 확률**로 1장 다시 굴려요 (2026-10-31)
#
# ## 왜 만들었나
# 유저가 직접 요청했어요. `#🎴｜뽑기방` 2026-10-30 00:38 먹구름:
# "중복이 스발 몇개여" → **"일반카드 합성 기능 만들어주면 안돼냐?"** → "언제 다모으냐...."
# 실측도 같은 말을 해요 — 보유 807장 중 **445장(55%)이 중복**이고, 🔸일반 24종을 완성한
# 4명은 쓸모없는 일반 중복을 **90·80·76·75장**씩 쥔 채 에픽이 2~5/30이에요.
# 해소 수단으로 만든 🎪거래장터는 **22일간 단 1건**이라 사실상 없어요.
#
# ## 확률은 뽑기와 **똑같아요** (사용자 결정, 2026-10-31)
# 내가 "재료보다 위 등급에서만 나오게" 제안했는데 사용자가 **뽑기 확률 그대로**를 골랐어요.
# ⭐ 그래서 `draw_cards()`를 **그대로 빌려 써요.** 확률표·중복 제외(에픽·레전드는 미보유
#    에서만)·등급 고갈 처리가 전부 공짜로 따라와요. 껍데기를 복사하면 `/카드확률`이
#    말하는 값과 합성이 갈려요.
#
# 🚨 그래서 **일반이 또 나올 수 있어요**(76.5%). 허탕처럼 보이지만 그게 설계예요 —
#    돌아온 일반도 중복이면 **다음 합성의 재료**라서 반복하면 중복이 계속 깎여요.
#    400회 시뮬레이션: 중복 110장 → **53회 합성 → 남은 중복 1.5장**(= 거의 다 녹아요).
#    그 과정에서 🆕신규 2.6종 · 🔵레어 10.4 · 🟣에픽 1.43 · 🟡레전드 0.21장을 받아요.
#
# 🚨 **천장(`since_legend`)은 건드리지 않아요.** 올리지도 깎지도 않아요.
#    천장은 "뽑기 240장"이라는 **지출**에 대한 보험이고, 합성은 지출이 아니에요.
#    합성으로 천장을 돌릴 수 있으면 중복만 쌓아서 레전드를 짜낼 수 있게 돼요.
#    → 아래에서 `draw_cards(counts, 0, ...)`로 **0을 넘겨** 천장이 끼어들지 못하게 하고,
#      돌려받은 `new_since`는 **버려요**.
#
# 🚨 재료는 **`DUPE_OK`(일반·레어) 중복만**이에요. 에픽·레전드도 장터에서 또 사면 2장이
#    될 수 있는데(`_give_sync` 주석), 그건 귀한 자산이라 실수로 태우면 안 돼요.
# 🚨 **각 카드의 마지막 1장은 보호해요.** 도감에서 칸이 비는 일은 없어요.
# ==================================================================

FUSE_N = 3          # 합성 1회에 먹는 중복 장수 (사용자 결정: "합성을 3장으로")

# "전부" 합성의 안전 상한. 중복이 아무리 많아도 한 번에 이 횟수를 넘지 않아요.
# 지금 최다 보유자가 110장(=53회)이라 넉넉하지만, 무한루프 방어가 목적이에요.
MAX_FUSES = 200


def fuse_materials(counts: dict[str, int], n: int = FUSE_N) -> dict[str, int] | None:
    """중복에서 재료 `n`장을 고르면 `{key: 장수}`, 모자라면 None.

    **많이 쌓인 것부터** 먹어요 — 한 종류가 7장씩 쌓여 있는 게 불만의 모양이라
    (실측 최다 `n19` 12장), 골고루 깎으면 그 체감이 안 줄어요.
    🚨 `v - 1`이에요. 마지막 1장은 도감용으로 남겨요."""
    dups = sorted(
        ((v - 1, k) for k, v in counts.items()
         if v > 1 and BY_KEY.get(k) and BY_KEY[k][0] in DUPE_OK),
        reverse=True,
    )
    if sum(d for d, _ in dups) < n:
        return None

    take: dict[str, int] = {}
    need = n
    for have, key in dups:
        use = min(have, need)
        take[key] = use
        need -= use
        if need == 0:
            break
    return take


def fuse_cards(
    counts: dict[str, int],
    times: int = 1,
    rng: random.Random | None = None,
) -> tuple[list[dict], dict[str, int]]:
    """합성 `times`회. (받은 카드 목록, 먹은 재료 `{key: 장수}`)

    `times=0`이면 **중복이 바닥날 때까지**(= "전부") 돌려요.

    ⚠️ 한 회마다 `counts`를 갱신해요. 그래야 방금 받은 일반이 다음 회 재료가 되고,
       에픽이 두 번 나오는 일도 없어요(`draw_cards`와 같은 이유).
    `counts`는 복사해서 쓰니 호출자의 dict는 안 바뀌어요.

    돌려주는 각 항목은 `draw_cards`와 같은 모양이에요(key/grade/name/is_new/pity).
    `pity`는 항상 False예요 — 위 주석 참고(합성은 천장을 안 써요)."""
    rng = rng or random
    counts = dict(counts)
    results: list[dict] = []
    used: dict[str, int] = {}
    limit = MAX_FUSES if times <= 0 else min(times, MAX_FUSES)

    for _ in range(limit):
        take = fuse_materials(counts, FUSE_N)
        if take is None:
            break

        # 먼저 재료를 깎아요. 이 순서여야 "재료로 쓴 카드가 결과로 또 나오는" 경우에도
        # 장수가 맞아요.
        for key, cnt in take.items():
            counts[key] -= cnt
            used[key] = used.get(key, 0) + cnt

        # 🚨 since_legend=0 — 천장이 끼어들지 못하게 해요. 반환값은 버려요.
        drawn, _ = draw_cards(counts, 0, n=1, rng=rng)
        if not drawn:
            # 줄 카드가 하나도 없는 상태(도감 완성 + 중복 허용 등급도 고갈).
            # 먹은 재료를 되돌리고 멈춰요 — **빈손으로 태우면 안 돼요.**
            for key, cnt in take.items():
                counts[key] += cnt
                used[key] -= cnt
                if used[key] == 0:
                    del used[key]
            break

        got = drawn[0]
        counts[got["key"]] = counts.get(got["key"], 0) + 1
        results.append(got)

    return results, used


def _fuse_guard(uid: str, before: dict, used: dict[str, int], results: list[dict]) -> dict:
    """합성 결과를 저장할 때 거는 조건 — **손댄 카드가 읽은 그때 그대로일 때만** 써요.

    손댄 카드 = 먹은 재료 + 받은 카드. 그 카드들의 장수가 `before`(읽은 값)와 같으면
    `fuse_cards`가 계산한 결과를 그대로 적용해도 돼요: 음수도 안 되고, 마지막 1장도 남고,
    에픽·레전드가 두 장이 되지도 않아요. 하나라도 달라졌으면 누가 끼어든 거라 다시 계산해요.

    🚨 2026-11-18까지는 `counts.<재료> >= used[재료]`였어요. 그런데 몰아 합성은 **도중에
       받은 카드를 다시 재료로** 먹어요(`fuse_cards` 주석). 그러면 `used`가 DB에 있는 원래
       장수를 넘어서, **아무도 안 끼어들었는데도** 조건이 영영 안 맞았어요. 5번 다시 굴려도
       마찬가지라 "다른 합성이 먼저 처리됐어요"만 나왔어요 — 실측: 중복 126장 이상 4명은
       '전부 합성'이 **100% 실패**(뽑기 40번어치만 쌓여도 100%). 중복이 제일 많은 사람이
       제일 못 쓰는 버그였어요.
    🚨 `>=`는 반대쪽으로도 틀렸어요. 읽은 뒤 다른 합성이 재료를 먼저 먹어도 남은 장수가
       `used` 이상이기만 하면 통과해서 **마지막 1장까지 태울 수 있었어요**.
    """
    flt: dict = {"_id": uid}
    for key in {*used, *(d["key"] for d in results)}:
        # 없던 카드는 "지금도 없어야" 해요. 0과 비교하면 안 돼요 — 한 번도 안 가져본
        # 카드는 필드가 아예 없어서(대부분이 이 경우) 0과도 안 맞아요.
        flt[f"counts.{key}"] = before[key] if key in before else {"$exists": False}
    return flt


def _fuse_sync(user_id, times: int = 1) -> tuple[list[dict], dict[str, int]] | None:
    """합성하고 저장해요. 동시 실행에 밀리면 None.

    ⚠️ 코인을 안 써요(재료가 중복 카드예요). 그래서 `_pull_sync`와 달리 **환불 개념이
       없어요** — 실패하면 아무것도 안 바뀌어요.
    돌려주는 재료가 비어 있고 결과도 비면 "재료 부족"이에요(호출자가 안내해요)."""
    uid = _uid(user_id)

    for _ in range(_MAX_RETRY):
        state = _get_sync(uid)
        results, used = fuse_cards(state["counts"], times)
        if not results:
            return [], {}        # 재료 부족 (또는 줄 카드 없음) - 호출자가 안내

        inc: dict[str, int] = {}
        for key, cnt in used.items():
            inc[f"counts.{key}"] = inc.get(f"counts.{key}", 0) - cnt
        for d in results:
            field = f"counts.{d['key']}"
            inc[field] = inc.get(field, 0) + 1
        # 🚨 `draws`는 **안 올려요.** 뽑기 횟수 통계이고 `/카드확률`·천장 안내가 쓰는
        #    값이라, 합성으로 부풀리면 "몇 장 뽑았나"가 거짓이 돼요.
        inc = {k: v for k, v in inc.items() if v != 0}
        if not inc:
            return [], {}

        # 낙관적 동시성: 손댄 카드가 **읽은 그때 장수 그대로일 때만** 써요 (`_fuse_guard`).
        # 🚨 `draws`로 거는 `_pull_sync` 방식은 여기선 못 써요 — 합성은 draws를 안 올려서
        #    같은 값이 유지되고, 그러면 두 합성이 동시에 통과해 **장수가 음수**가 돼요.
        flt = _fuse_guard(uid, state["counts"], used, results)

        res = _cards.update_one(flt, {"$inc": inc})
        if res.modified_count:
            return results, used
        log.info("카드 합성 동시 실행 감지 - 재시도 (user=%s)", uid)

    log.warning("카드 합성 저장이 %d회 모두 밀렸어요 (user=%s)", _MAX_RETRY, uid)
    return None


async def fuse(user_id, times: int = 1) -> tuple[list[dict], dict[str, int]] | None:
    """중복 카드를 합성해요. `times=0`이면 바닥날 때까지.

    - 성공: `(받은 카드 목록, 먹은 재료 {key: 장수})`
    - `([], {})`: 재료가 모자라요 -> 안내해주세요
    - `None`: 동시 실행에 밀렸어요 -> 다시 눌러달라고 안내해주세요
    """
    return await asyncio.to_thread(_fuse_sync, user_id, times)


def dup_count(counts: dict[str, int]) -> int:
    """합성에 쓸 수 있는 중복 장수. `DUPE_OK` 등급만, 마지막 1장은 빼고 세요."""
    return sum(
        v - 1 for k, v in counts.items()
        if v > 1 and BY_KEY.get(k) and BY_KEY[k][0] in DUPE_OK
    )
