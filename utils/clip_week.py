"""🎬 이주의 클립 — 클립방 글에 🔥로 투표하고, 일요일 밤 10시에 1~3등을 뽑아요 (2026-12-13).

## 왜
`🎬｜클립방`(포럼)에 주 10개 남짓 클립이 올라오는데, 36개 중 반응이 달린 글이 3개뿐이었어요
(최다 🫶2·👍2). 좋아요가 없으니 "좋아요 많은 클립"을 뽑을 수가 없어요. 그래서
**투표한 사람에게도 코인**을 줘서 누르게 만들어요(사용자 결정: (가) 투표한 사람이 받는 방식).

## 정한 값 (사용자 결정 2026-12-13)
- 1등 기준: **🔥 누른 사람 수만** (댓글은 안 셈). 본인·봇은 빼요.
- 발표: `🏆｜주간결산`, **일요일 22:00** 마감·발표. 한 주 = 지난 일요일 22:00 ~ 이번 일요일 22:00.
- 1·2·3등 = 30·15·10코인 + 1등은 `🎬 이주의 클립` 역할(다음 1등까지) + 업적 「이주의 클립」.
- 투표한 사람 = **클립 하나당 1코인, 하루(KST) 3코인까지**, 그 주에 올라온 클립에만.

## 🚨 코인은 바로 안 주고 결산 때 줘요
누를 때 바로 주면 눌렀다 뗐다로 계속 받아요. 그래서 누를 때는 **기록만** 하고(`clip_votes`),
결산 때 **그 순간에도 🔥가 남아 있는 것만** 1코인씩 줘요. 하루 3개 상한은 누를 때 정해요
(`eligible`) — 결산 때는 언제 눌렀는지 알 수 없거든요. 떼면 기록을 지워서 그 칸이 다시 비어요.
봇이 꺼져 있던 사이 누른 건 기록이 없어서 코인은 없지만, 1등 점수에는 들어가요
(점수는 결산 때 실제 반응을 다시 세요).

## 🚨 두 번 주지 않기
- 투표 코인: `clip_votes` 문서의 `paid`를 **먼저 바꾸는 데 성공한 경우만** 지급.
- 등수 코인: `clip_weeks.paid`에 `$ne` 조건 + `$addToSet`.
넣고 나서 지급이 실패하면 그 사람은 못 받아요(두 번 주는 쪽보다 낫다고 봤어요) — 로그에 남겨요.

    clip_votes {_id: "<thread>:<user>", thread, user, period: "2026-12-20", day: "2026-12-14",
                eligible: bool, paid: bool, at}
    clip_weeks {_id: "2026-12-20", ranking: [{thread, author, score, title}], winner: uid,
                paid: [uid], voters: int, vote_coins: int, closed: bool, msg: id}
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from utils.pokemon_store import _db

KST = timezone(timedelta(hours=9))

_votes = _db["clip_votes"]
_weeks = _db["clip_weeks"]

VOTE_EMOJI = "🔥"
DAILY_VOTE_CAP = 3                 # 투표 코인 하루 최대
PRIZES = (30, 15, 10)              # 1·2·3등
CLOSE_WEEKDAY = 6                  # 일요일
CLOSE_HOUR = 22                    # 밤 10시
# 첫 결산. 기본 🔥 버튼을 단 뒤 한 주를 꽉 채워 받으려고 다음 주 일요일부터 해요.
FIRST_CLOSE = datetime(2026, 12, 20, CLOSE_HOUR, tzinfo=KST)
# 첫 주의 시작 = 출시일 0시. 첫 주만 8일 가까이 돼요(12/13 00:00 ~ 12/20 22:00).
FIRST_START = datetime(2026, 12, 13, tzinfo=KST)

REASON_VOTE = "이주의클립투표"      # coin_log note: 이주의클립투표:2026-12-20
REASON_PRIZE = "이주의클립"         # coin_log note: 이주의클립:2026-12-20:1등
ROLE_NAME = "🎬 이주의 클립"


# ------------------------------------------------------------------
# 기간 계산 (순수 함수)
# ------------------------------------------------------------------
def period_end(when: datetime) -> datetime:
    """`when`이 속한 주의 마감 시각 = `when`보다 **뒤에 오는** 가장 가까운 일요일 22:00(KST).
    딱 22:00에 올라온 클립은 다음 주로 가요."""
    k = when.astimezone(KST)
    days = (CLOSE_WEEKDAY - k.weekday()) % 7
    end = (k + timedelta(days=days)).replace(hour=CLOSE_HOUR, minute=0, second=0, microsecond=0)
    if end <= k:
        end += timedelta(days=7)
    # 🚨 출시(12/13 일요일 새벽)부터 첫 마감까지는 한 주로 묶어요. 안 그러면 12/13 22:00 전에
    #    누른 🔥가 "결산 안 하는 주"로 기록돼 코인이 안 나가요(v260 배포 직후 발견).
    return max(end, FIRST_CLOSE)


def period_start(end: datetime) -> datetime:
    if end == FIRST_CLOSE:
        return FIRST_START
    return end - timedelta(days=7)


def period_key(end: datetime) -> str:
    return end.astimezone(KST).strftime("%Y-%m-%d")


def last_closed(now: datetime) -> datetime:
    """지금 기준으로 이미 지난 가장 최근 마감 시각."""
    return period_end(now) - timedelta(days=7)


def day_key(when: datetime) -> str:
    return when.astimezone(KST).strftime("%Y-%m-%d")


def period_label(end: datetime) -> str:
    s = period_start(end).astimezone(KST)
    e = end.astimezone(KST)
    return f"{s.month}/{s.day} ~ {e.month}/{e.day}"


# ------------------------------------------------------------------
# 순위 (순수 함수)
# ------------------------------------------------------------------
@dataclass
class Clip:
    thread: int
    author: int
    title: str
    created: datetime
    voters: set[int]

    @property
    def score(self) -> int:
        return len(self.voters)


def rank(clips: list[Clip], is_member=lambda uid: True) -> list[Clip]:
    """1~3등. 🔥 많은 순, 같으면 **먼저 올린 클립**이 위.
    한 사람은 가장 높은 클립 하나만 들어가요(혼자 1·2·3등을 다 가져가지 않게).
    0표·서버에 없는 사람은 빼요."""
    out: list[Clip] = []
    seen: set[int] = set()
    for c in sorted(clips, key=lambda c: (-c.score, c.created)):
        if c.score <= 0 or c.author in seen or not is_member(c.author):
            continue
        seen.add(c.author)
        out.append(c)
        if len(out) == len(PRIZES):
            break
    return out


def clean_voters(user_ids, author: int, bot_ids: set[int]) -> set[int]:
    """본인·봇을 뺀 투표자."""
    return {u for u in user_ids if u != author and u not in bot_ids}


# ------------------------------------------------------------------
# 투표 기록
# ------------------------------------------------------------------
def _record_vote_sync(thread: int, user: int, period: str, day: str) -> bool | None:
    """기록하고 코인 대상(`eligible`)인지 돌려줘요. 이미 기록돼 있으면 None."""
    vid = f"{thread}:{user}"
    if _votes.find_one({"_id": vid}, {"_id": 1}):
        return None
    used = _votes.count_documents({"user": user, "day": day, "eligible": True})
    eligible = used < DAILY_VOTE_CAP
    try:
        _votes.insert_one({"_id": vid, "thread": thread, "user": user, "period": period,
                           "day": day, "eligible": eligible, "paid": False,
                           "at": datetime.now(timezone.utc)})
    except DuplicateKeyError:
        return None
    return eligible


def _remove_vote_sync(thread: int, user: int) -> bool:
    # 이미 받은 표(paid)는 지우지 않아요 — 결산 뒤에 떼도 기록은 남겨요.
    return _votes.delete_one({"_id": f"{thread}:{user}", "paid": {"$ne": True}}).deleted_count > 0


def _eligible_votes_sync(period: str) -> list[dict]:
    return list(_votes.find({"period": period, "eligible": True, "paid": {"$ne": True}}))


def _claim_vote_sync(vid: str) -> bool:
    return _votes.update_one({"_id": vid, "paid": {"$ne": True}},
                             {"$set": {"paid": True}}).modified_count > 0


async def record_vote(thread: int, user: int, period: str, day: str) -> bool | None:
    return await asyncio.to_thread(_record_vote_sync, thread, user, period, day)


async def remove_vote(thread: int, user: int) -> bool:
    return await asyncio.to_thread(_remove_vote_sync, thread, user)


async def eligible_votes(period: str) -> list[dict]:
    return await asyncio.to_thread(_eligible_votes_sync, period)


async def claim_vote(vid: str) -> bool:
    return await asyncio.to_thread(_claim_vote_sync, vid)


# ------------------------------------------------------------------
# 주간 결산 문서
# ------------------------------------------------------------------
def _get_week_sync(period: str) -> dict | None:
    return _weeks.find_one({"_id": period})


def _ensure_week_sync(period: str) -> dict:
    try:
        _weeks.insert_one({"_id": period, "paid": [], "closed": False})
    except DuplicateKeyError:
        pass
    return _weeks.find_one({"_id": period})


def _claim_prize_sync(period: str, uid: int) -> bool:
    return _weeks.update_one({"_id": period, "paid": {"$ne": uid}},
                             {"$addToSet": {"paid": uid}}).modified_count > 0


def _close_week_sync(period: str, fields: dict) -> None:
    _weeks.update_one({"_id": period}, {"$set": {**fields, "closed": True}})


def _wins_sync(uid: int) -> int:
    return _weeks.count_documents({"winner": uid})


async def get_week(period: str) -> dict | None:
    return await asyncio.to_thread(_get_week_sync, period)


async def ensure_week(period: str) -> dict:
    return await asyncio.to_thread(_ensure_week_sync, period)


async def claim_prize(period: str, uid: int) -> bool:
    return await asyncio.to_thread(_claim_prize_sync, period, uid)


async def close_week(period: str, fields: dict) -> None:
    await asyncio.to_thread(_close_week_sync, period, fields)


def wins_sync(uid) -> int:
    """업적(`achievement_store`)용 — 이주의 클립 1등 횟수."""
    try:
        return _wins_sync(int(uid))
    except (TypeError, ValueError):
        return 0
