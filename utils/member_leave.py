"""🚪 서버를 나간 사람을 운영진 채널에 알려요 — 글 만들기와 멤버 명단 저장.

## 왜 (2026-12-26, 방장 요청)

디스코드는 누가 서버를 나갔는지 알려주지 않아요. 인원 수가 줄어도 "누가 나갔는지 확인이
안 된다"고 해서, 나갈 때마다 🛡️｜방장-매니저에 한 줄 남기기로 했어요(`cogs/member_leave.py`).

## 봇이 못 본 사이에 나간 사람

배포·재시작·연결 끊김 사이에 나가면 이벤트가 안 와요. 그래서 멤버 명단(`member_roster`)을
DB에 두고, 봇이 다시 붙을 때마다 "명단에는 있는데 서버에 없는 사람"을 찾아 뒤늦게 알려요.
별명·역할·들어온 날도 명단에 같이 둬요 — 나간 뒤에는 디스코드에서 못 읽어요.

## 🚨 명단에서 지우는 건 알림이 **올라간 뒤**예요

전송이 실패하면 명단에 남겨서 다음에 다시 알려요(`utils/attend_soon.py`와 같은 이유).
그래서 `sync_roster`는 사라진 사람을 돌려주기만 하고 지우지 않아요. 지우는 건 `forget`.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from pymongo import UpdateOne

from utils.pokemon_store import _db

KST = timezone(timedelta(hours=9))

_roster = _db["member_roster"]   # 지금 서버에 있는 사람 (_id = 디스코드 ID 문자열)
_leaves = _db["member_leaves"]   # 나간 기록 (알림이 올라간 것만)

TITLES = {
    "leave": "🚪 서버를 나갔어요",
    "kick": "👢 서버에서 추방됐어요",
    "ban": "🔨 서버에서 차단됐어요",
}
COLORS = {"leave": 0x95A5A6, "kick": 0xE67E22, "ban": 0xE74C3C}
ROLE_LIMIT = 12


def _aware(dt: datetime | None) -> datetime | None:
    """Mongo에서 읽은 시각은 시간대가 떨어져 나와요(UTC). 다시 붙여요."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _esc(text: str) -> str:
    """별명에 든 `*`·`_` 같은 글자가 굵게·기울임으로 먹히지 않게 해요."""
    out = str(text)
    for ch in ("\\", "*", "_", "~", "`", "|", ">"):
        out = out.replace(ch, "\\" + ch)
    return out


def snapshot(member) -> dict:
    """멤버 한 사람을 명단에 넣을 모양으로. 역할은 높은 것부터, @everyone은 빼요."""
    roles = [r.name for r in reversed(list(getattr(member, "roles", None) or []))
             if not r.is_default()]
    return {
        "_id": str(member.id),
        "name": member.display_name,
        "account": member.name,
        "bot": bool(getattr(member, "bot", False)),
        "joined_at": getattr(member, "joined_at", None),
        "roles": roles,
    }


def stay_text(joined_at: datetime | None, now: datetime) -> str:
    joined_at = _aware(joined_at)
    if joined_at is None:
        return "들어온 날을 몰라요"
    joined = joined_at.astimezone(KST).date()
    days = (_aware(now).astimezone(KST).date() - joined).days
    if days <= 0:
        return f"{joined.isoformat()} (들어온 날 바로 나갔어요)"
    return f"{joined.isoformat()}에 들어와 **{days}일** 있었어요"


def roles_text(roles: list[str]) -> str:
    if not roles:
        return "없음"
    shown = ", ".join(_esc(r) for r in roles[:ROLE_LIMIT])
    if len(roles) > ROLE_LIMIT:
        shown += f" 외 {len(roles) - ROLE_LIMIT}개"
    return shown[:1000]


def pick_reason(entries: list[dict], uid: int | str, since: datetime) -> tuple[str, str | None, str | None]:
    """감사 로그에서 이 사람의 추방·차단 기록을 찾아요. 없으면 스스로 나간 것.

    entries: {kind: "kick"|"ban", target_id, at, by, reason}. `since` 뒤의 것만 봐요 —
    예전에 추방됐다가 다시 들어온 사람이 이번엔 스스로 나간 걸 추방으로 적으면 안 돼요.
    """
    since = _aware(since)
    hits = [e for e in entries
            if str(e.get("target_id")) == str(uid) and e.get("at") and _aware(e["at"]) >= since]
    if not hits:
        return "leave", None, None
    newest = max(hits, key=lambda e: _aware(e["at"]))
    return newest["kind"], newest.get("by"), newest.get("reason")


def card(entry: dict, member_count: int | None = None) -> dict:
    """알림 글의 내용. 디스코드 임베드로 바꾸는 건 cog가 해요(여기는 디스코드 없이 테스트)."""
    kind = entry.get("kind") or "leave"
    name = entry.get("name") or entry.get("account") or str(entry["uid"])
    who = f"**{_esc(name)}**"
    if entry.get("account") and entry["account"] != name:
        who += f" (`{entry['account']}`)"
    if entry.get("bot"):
        who += " · 🤖 봇"

    fields = [
        ("있던 기간", stay_text(entry.get("joined_at"), entry["at"])),
        ("역할", roles_text(entry.get("roles") or [])),
    ]
    if kind != "leave":
        fields.append(("처리한 사람", _esc(entry.get("by") or "알 수 없음")))
        fields.append(("사유", _esc((entry.get("reason") or "적지 않음")[:300])))
    if member_count is not None:
        fields.append(("서버 인원", f"{member_count}명"))

    footer = f"ID {entry['uid']}"
    if entry.get("offline"):
        footer += " · 봇 연결이 끊긴 사이에 나가서 뒤늦게 알려요"
    return {"title": TITLES[kind], "description": who, "fields": fields,
            "footer": footer, "color": COLORS[kind]}


# ── 저장 (전부 스레드로 — 동기 pymongo는 이벤트 루프를 멈춰요) ─────────────────
def _sync_roster_sync(current: list[dict], now: datetime) -> list[dict]:
    old = list(_roster.find({}))
    ids = {m["_id"] for m in current}
    gone = [d for d in old if d["_id"] not in ids]
    if current:
        _roster.bulk_write([
            UpdateOne({"_id": m["_id"]},
                      {"$set": {**{k: v for k, v in m.items() if k != "_id"}, "seen_at": now}},
                      upsert=True)
            for m in current
        ], ordered=False)
    return gone


async def sync_roster(current: list[dict]) -> list[dict]:
    """명단을 지금 멤버로 맞추고, 명단에만 남은 사람(=못 본 사이 나간 후보)을 돌려줘요.
    처음 돌 때는 명단이 비어 있어서 아무도 안 나와요."""
    return await asyncio.to_thread(_sync_roster_sync, current, datetime.now(timezone.utc))


async def remember(snap: dict) -> None:
    def _run():
        _roster.update_one(
            {"_id": snap["_id"]},
            {"$set": {**{k: v for k, v in snap.items() if k != "_id"},
                      "seen_at": datetime.now(timezone.utc)}},
            upsert=True)
    await asyncio.to_thread(_run)


async def lookup(uid: int | str) -> dict | None:
    return await asyncio.to_thread(_roster.find_one, {"_id": str(uid)})


async def forget(uid: int | str) -> None:
    await asyncio.to_thread(_roster.delete_one, {"_id": str(uid)})


async def record(entry: dict) -> None:
    await asyncio.to_thread(_leaves.insert_one, dict(entry))
