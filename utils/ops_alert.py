"""🚨 운영 알림 — 큰 문제가 생기면 서버 주인에게 DM을 보내요.

## 왜 (2026-12-18)

노래방이 유튜브 봇 차단으로 10분 동안 오류 10번을 냈는데, 운영자는 채팅을 직접 보고서야 알았어요.
Claude 세션이 로그를 지켜볼 수는 있지만 세션을 닫으면 같이 꺼져요. 봇은 24시간 켜져 있으니
**봇이 직접** 알리는 게 가장 빠르고 비용도 없어요.

알리는 것:
- (~2026-12-20) 🎤 노래방 유튜브 차단 — 노래 기능을 없애서 지금은 안 보내요
- 🔁 배포가 아닌 재시작 = 죽었다 살아남 (bot.py on_ready → boot_check)
- 💯 출석 100일 임박 (cogs/attend_remind.py, 하루 한 번 — 문제가 아니라서 제목이 달라요)
- 📰 게임 패치노트 확인이 3시간 넘게 안 됨 (cogs/patch_notes.py `watch`)
- 🩺 메모리 여유 부족 · 스왑 고갈 (bot.py 워치독 스레드 → 이벤트 루프)

## 도배 방지

같은 종류(kind)는 **1시간에 한 번만** 보내요. 그사이 생긴 건 세어 뒀다가 다음 알림에
"N번 더 있었어요"로 붙여요. 재시작은 프로세스가 새로 뜨니 기록을 파일(data/, Fly 볼륨)에 둬요.

## 🚨 알림이 실패해도 원래 기능은 멀쩡해야 해요

DM이 막혀 있거나 디스코드가 느려도 노래방·봇이 멈추면 안 돼요. 그래서 `notify()`는
**예약만 하고 바로 돌아와요**(기다리지 않아요). 모든 예외는 로그 한 줄로 끝내요.
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os
import time
from pathlib import Path

import discord

log = logging.getLogger(__name__)

KST = datetime.timezone(datetime.timedelta(hours=9))
COOLDOWN_SECONDS = 3600
BOOT_FILE = Path(__file__).resolve().parent.parent / "data" / "ops_alert_boot.json"

_last_sent: dict[str, float] = {}
_suppressed: dict[str, int] = {}
_tasks: set[asyncio.Task] = set()   # 예약한 작업이 중간에 GC되지 않게 잡아둬요


def now_kst() -> str:
    return datetime.datetime.now(KST).strftime("%m/%d %H:%M")


def _take_slot(kind: str, now: float, cooldown: float) -> int | None:
    """보내도 되면 그새 묵힌 횟수를, 아직 쉬는 중이면 None(+묵힌 횟수 1 증가)."""
    if now - _last_sent.get(kind, -1e18) < cooldown:
        _suppressed[kind] = _suppressed.get(kind, 0) + 1
        return None
    _last_sent[kind] = now
    return _suppressed.pop(kind, 0)


def home_guild(bot) -> "discord.Guild | None":
    """우리 서버. `GUILD_ID`가 있으면 그 서버, 없으면 봇이 들어가 있는 첫 서버예요.
    (🤖 방장 자동 출석 `cogs/auto_attend.py`도 같은 기준으로 서버 주인을 찾아요.)"""
    guild = None
    gid = os.getenv("GUILD_ID")
    if gid and gid.isdigit():
        guild = bot.get_guild(int(gid))
    if guild is None and bot.guilds:
        guild = bot.guilds[0]
    return guild


async def _find_owner(bot) -> "discord.abc.User | None":
    guild = home_guild(bot)
    if guild is None:
        return None
    if guild.owner is not None:
        return guild.owner
    try:
        return await bot.fetch_user(guild.owner_id)
    except Exception:  # noqa: BLE001
        return None


async def send(bot, kind: str, text: str, *, cooldown: float = COOLDOWN_SECONDS,
               title: str = "🚨 **악귀봇 운영 알림**") -> bool:
    """서버 주인에게 DM. 같은 kind는 cooldown 안에 한 번만. 보냈으면 True."""
    extra = _take_slot(kind, time.time(), cooldown)
    if extra is None:
        log.info("🚨 운영 알림 묵힘(%s, 1시간 안에 이미 보냄)", kind)
        return False
    if extra:
        text += f"\n-# 지난 알림 뒤로 같은 일이 {extra}번 더 있었어요."
    try:
        owner = await _find_owner(bot)
        if owner is None:
            log.warning("🚨 운영 알림: 서버 주인을 못 찾았어요 (%s)", kind)
            return False
        await owner.send(f"{title} · {now_kst()}\n{text}")
        log.info("🚨 운영 알림 보냄(%s)", kind)
        return True
    except discord.Forbidden:
        log.info("🚨 운영 알림 DM이 막혀 있어요 (%s)", kind)
    except Exception as e:  # noqa: BLE001
        log.warning("🚨 운영 알림 실패(%s): %s: %s", kind, type(e).__name__, e)
    return False


def notify(bot, kind: str, text: str, *, cooldown: float = COOLDOWN_SECONDS) -> None:
    """기다리지 않고 알림을 예약해요. 이벤트 루프 안에서 불러요."""
    try:
        task = asyncio.get_running_loop().create_task(send(bot, kind, text, cooldown=cooldown))
    except RuntimeError:
        log.warning("🚨 운영 알림 예약 실패(이벤트 루프 밖, %s)", kind)
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ------------------------------------------------------------------
# 🔁 재시작 판별
# ------------------------------------------------------------------
def classify_boot(prev: dict | None, image: str, now: float) -> tuple[str, dict]:
    """(종류, 새로 저장할 기록). 종류: first(기록 없음) · deploy(이미지 바뀜) · restart(같은 이미지)."""
    record = {"image": image, "boot_at": now,
              "restarts": 0, "restart_alert_at": 0.0}
    if not prev:
        return "first", record
    if prev.get("image") != image:
        return "deploy", record
    record["restarts"] = int(prev.get("restarts", 0)) + 1
    record["restart_alert_at"] = float(prev.get("restart_alert_at", 0.0))
    return "restart", record


def _read_boot() -> dict | None:
    try:
        return json.loads(BOOT_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 없거나 깨졌으면 처음 켜진 걸로
        return None


def _write_boot(record: dict) -> None:
    try:
        BOOT_FILE.parent.mkdir(parents=True, exist_ok=True)
        BOOT_FILE.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.warning("🚨 재시작 기록 저장 실패: %s", e)


async def boot_check(bot) -> None:
    """on_ready에서 프로세스당 한 번. 배포가 아닌 재시작이면 알려요."""
    image = os.getenv("FLY_IMAGE_REF") or ""
    if not image:
        return   # 로컬 실행 — Fly가 아니면 판별할 수 없어요
    now = time.time()
    prev = _read_boot()
    kind, record = classify_boot(prev, image, now)
    log.info("🔁 기동 판별: %s (이미지 %s)", kind, image.rsplit(":", 1)[-1][:40])
    if kind == "restart" and now - record["restart_alert_at"] >= COOLDOWN_SECONDS:
        up = now - float(prev.get("boot_at", now))
        n = record["restarts"]
        record["restart_alert_at"] = now
        record["restarts"] = 0
        _write_boot(record)
        await send(bot, "restart", (
            "🔁 **봇이 다시 켜졌어요** — 배포가 아니에요(같은 버전으로 재시작).\n"
            f"직전 실행은 {_fmt_span(up)} 동안 켜져 있었어요."
            + (f" 마지막 알림 뒤로 재시작 **{n}번**." if n > 1 else "")
            + "\n멈춤(워치독)·메모리 고갈·Fly 점검일 수 있어요. `flyctl logs`로 직전 로그를 봐 주세요."
        ), cooldown=0)
        return
    _write_boot(record)


def _fmt_span(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return f"{seconds // 60}분"
    if seconds < 86400:
        return f"{seconds // 3600}시간 {seconds % 3600 // 60}분"
    return f"{seconds // 86400}일 {seconds % 86400 // 3600}시간"
