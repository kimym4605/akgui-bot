"""🧧 2027 새해 복주머니 — 운세 문구·세뱃돈 뽑기·저장 (화면은 `cogs/newyear.py`, 그림은 `utils/newyear_art.py`).

## 규칙
- 한 사람에 **한 번**. 세뱃돈 3~10코인(평균 5.3) + 새해 운세. 한 번 나온 운세는 다시 눌러도 그대로예요.
- 기간은 `START` ~ `END`(끝나는 시각은 포함 안 함). 끝난 뒤에도 이미 연 사람은 다시 보고 목표를 고칠 수 있어요.
- 새해 목표를 적으면 **2027-12-31 저녁에 DM으로** 돌려줘요. 🚨 그래서 이벤트가 끝나도 이 파일과
  `cogs/newyear.py`를 **2028-01-07까지 지우면 안 돼요**(지우면 약속한 DM이 안 가요).

## 코인이 두 번 나가지 않게
문서를 `paid: False`로 먼저 넣고(사람마다 `_id` 하나라 연타해도 하나) → `paid`를 False→True로 바꾼
**한 요청만** 코인을 줘요. 지급이 실패하면 되돌려서, 다시 누르면 그때 받아요.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from utils import coin_wallet
from utils.balodle_data import AGENTS
from utils.pokemon_store import _db
from utils.valorant_maps import MAPS

KST = timezone(timedelta(hours=9))
START = datetime(2027, 1, 1, tzinfo=KST)
END = datetime(2027, 1, 4, tzinfo=KST)              # 1/3(일) 밤 12시까지
REMIND_FROM = datetime(2027, 12, 31, tzinfo=KST)
REMIND_UNTIL = datetime(2028, 1, 8, tzinfo=KST)     # DM이 실패하면 이때까지 날마다 다시
NOTICE_FROM = datetime(2027, 1, 1, 10, tzinfo=KST)  # 📢 공지사항 글 예약 (사용자: "10시 이후에 올려줘")
NOTICE_UNTIL = datetime(2027, 1, 1, 21, tzinfo=KST)
NOTICE_ID = "notice:2027-01-01"
COIN_NOTE = "새해복주머니:2027"
GOAL_MAX = 100

_col = _db["newyear_2027"]

# 세뱃돈: 코인 → 나올 비율(합 100)
COINS = {3: 20, 4: 20, 5: 20, 6: 15, 7: 10, 8: 8, 9: 4, 10: 3}

# 총운: (이름, 비율, 별 최소, 별 최대, 풀이)
GRADES = [
    ("대대길", 5, 4, 5, "올해 서버의 주인공은 당신"),
    ("대길", 25, 3, 5, "뭘 해도 술술 풀리는 해"),
    ("길", 40, 2, 5, "꾸준히 하면 꼭 돌아오는 해"),
    ("소길", 20, 2, 4, "작은 행운이 자주 오는 해"),
    ("반전", 10, 1, 5, "초반엔 져도 후반에 뒤집는 해"),
]
LUCKS = ["에임운", "랭크운", "카드운", "인맥운"]

WEAPONS = ["밴달", "팬텀", "오퍼레이터", "셰리프", "스펙터", "가디언", "불독", "마샬", "아웃로",
           "고스트", "저지", "오딘", "클래식", "전술 나이프"]

# 조심할 것 — 카드 칸이 좁아서 14자 안쪽
CAUTIONS = [
    "새벽 3시 랭크", "딱 한 판만 더", "마이크 켜진 줄 모름", "스파이크 두고 가기", "첫 라운드 풀매수",
    "연패 중 복수 큐", "내 섬광에 내가 눈멂", "에코에 오퍼 구매", "숙면방 코골이", "낚시하다 지각",
    "클러치 때 재장전", "팀원 등 뒤 난사", "출석 깜빡하기", "야식 먹고 바로 눕기", "칼 들고 돌격",
]

# 올해의 한마디
SAYINGS = [
    "올해는 헤드라인이 알아서 맞춰집니다",
    "같이 할 사람이 끊이지 않는 한 해가 됩니다",
    "미뤄 둔 승급전, 올해는 됩니다",
    "질 것 같은 판에서 이기는 일이 잦아집니다",
    "새로 만난 듀오가 인생 듀오가 됩니다",
    "올해의 클립은 당신 화면에서 나옵니다",
    "웃다가 진 판이 제일 오래 기억에 남습니다",
    "연습한 라인업이 드디어 쓰입니다",
    "먼저 건넨 인사가 좋은 인연으로 돌아옵니다",
    "1대5도 해 볼 만한 해입니다",
    "꾸준한 출석이 뜻밖의 선물이 됩니다",
    "어항에 전설 하나쯤은 들어옵니다",
    "잠을 잘 자면 에임도 따라옵니다",
    "올해는 팀원 복이 터집니다",
    "쉬어 가는 날이 있어 더 오래 즐겁습니다",
]


def is_open(now: datetime) -> bool:
    return START <= now < END


def roll(rng: random.Random | None = None) -> dict:
    """세뱃돈과 운세를 뽑아요. 문구를 그대로 저장해서, 나중에 목록을 고쳐도 남의 운세가 안 바뀌어요."""
    rng = rng or random.SystemRandom()
    grade, _w, lo, hi, meaning = rng.choices(GRADES, weights=[g[1] for g in GRADES])[0]
    return {
        "coins": rng.choices(list(COINS), weights=list(COINS.values()))[0],
        "grade": grade,
        "meaning": meaning,
        "stars": {name: rng.randint(lo, hi) for name in LUCKS},
        "agent": rng.choice(list(AGENTS)),
        "weapon": rng.choice(WEAPONS),
        "map": rng.choice(MAPS),
        "caution": rng.choice(CAUTIONS),
        "saying": rng.choice(SAYINGS),
    }


# ── 저장 ─────────────────────────────────────────────────────────────
def _get_sync(uid) -> dict | None:
    return _col.find_one({"_id": str(uid)})


async def get(uid) -> dict | None:
    return await asyncio.to_thread(_get_sync, uid)


def _create_sync(uid) -> tuple[dict, bool]:
    doc = {"_id": str(uid), **roll(), "paid": False, "at": datetime.now(timezone.utc)}
    try:
        _col.insert_one(doc)
        return doc, True
    except DuplicateKeyError:
        return _col.find_one({"_id": str(uid)}), False


def _claim_pay_sync(uid) -> bool:
    return _col.update_one({"_id": str(uid), "paid": False}, {"$set": {"paid": True}}).modified_count == 1


def _undo_pay_sync(uid) -> None:
    _col.update_one({"_id": str(uid)}, {"$set": {"paid": False}})


async def pay(doc: dict) -> int | None:
    """세뱃돈을 줘요. 이번에 준 거면 바뀐 잔액, 이미 받은 사람이면 None."""
    if doc.get("paid") or not await asyncio.to_thread(_claim_pay_sync, doc["_id"]):
        return None
    try:
        return await coin_wallet.add(doc["_id"], doc["coins"], reason=COIN_NOTE)
    except Exception:
        await asyncio.to_thread(_undo_pay_sync, doc["_id"])
        raise


async def open_bag(uid) -> tuple[dict, bool, int | None]:
    """복주머니를 열어요 → (문서, 이번에 처음 열었나, 이번에 코인을 줬으면 잔액)."""
    doc, first = await asyncio.to_thread(_create_sync, uid)
    return doc, first, await pay(doc)


def _set_goal_sync(uid, goal: str) -> bool:
    return _col.find_one_and_update(
        {"_id": str(uid)}, {"$set": {"goal": goal, "goal_at": datetime.now(timezone.utc)}},
        return_document=ReturnDocument.AFTER) is not None


async def set_goal(uid, goal: str) -> bool:
    """목표를 적거나 고쳐요. 복주머니를 안 연 사람이면 False."""
    return await asyncio.to_thread(_set_goal_sync, uid, goal)


# ── 1/1 오전 10시 공지 (딱 한 번) ─────────────────────────────────────
def notice_due(now: datetime) -> bool:
    """10시~21시. 10시에 봇이 재시작 중이었어도 그날 안에는 올라가고, 밤늦게는 안 올라가요."""
    return NOTICE_FROM <= now < NOTICE_UNTIL


def _claim_notice_sync() -> bool:
    try:
        _col.insert_one({"_id": NOTICE_ID, "at": datetime.now(timezone.utc)})
        return True
    except DuplicateKeyError:
        return False


async def claim_notice() -> bool:
    """이번에 올릴 차례면 True. 이미 올렸으면(재시작 포함) False."""
    return await asyncio.to_thread(_claim_notice_sync)


def _release_notice_sync() -> None:
    _col.delete_one({"_id": NOTICE_ID})


async def release_notice() -> None:
    await asyncio.to_thread(_release_notice_sync)


# ── 12/31 목표 돌려주기 ──────────────────────────────────────────────
def _due_goals_sync() -> list[dict]:
    return list(_col.find({"goal": {"$exists": True}, "reminded": {"$ne": True}}, {"goal": 1}))


async def due_goals(now: datetime) -> list[dict]:
    if not REMIND_FROM <= now < REMIND_UNTIL:
        return []
    return await asyncio.to_thread(_due_goals_sync)


def _mark_reminded_sync(uid) -> None:
    _col.update_one({"_id": str(uid)}, {"$set": {"reminded": True}})


async def mark_reminded(uid) -> None:
    await asyncio.to_thread(_mark_reminded_sync, uid)


def goal_message(goal: str) -> str:
    quoted = "\n".join("> " + line for line in goal.splitlines() if line.strip())
    return ("🧧 **1월에 적어 둔 새해 목표를 가져왔어요.**\n" + quoted
            + "\n\n이뤘으면 정말 축하해요! 아직이어도 괜찮아요, 내년에 이어서 하면 돼요.\n올해도 고생 많았어요 🎆")
