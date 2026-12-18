"""🚨 운영 알림 테스트 (2026-12-18) — 디스코드에 붙지 않아요(가짜 봇·가짜 서버 주인)."""
import asyncio
import os
import sys
import tempfile
import time
import types
from pathlib import Path

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

import discord  # noqa: E402

from utils import ops_alert  # noqa: E402

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


class FakeOwner:
    def __init__(self, forbid=False):
        self.dms = []
        self.forbid = forbid

    async def send(self, text):
        if self.forbid:
            raise discord.Forbidden(types.SimpleNamespace(status=403, reason="x"), "DM 막힘")
        self.dms.append(text)


def fake_bot(owner):
    guild = types.SimpleNamespace(id=1, owner=owner, owner_id=9)
    return types.SimpleNamespace(guilds=[guild], get_guild=lambda gid: guild if gid == 1 else None)


def reset():
    ops_alert._last_sent.clear()
    ops_alert._suppressed.clear()


async def run():
    print("[1] 1시간에 한 번 · 묵힌 횟수")
    reset()
    owner = FakeOwner()
    bot = fake_bot(owner)
    check("첫 알림은 보냄", await ops_alert.send(bot, "k", "첫"))
    check("1시간 안 같은 종류는 묵힘", not await ops_alert.send(bot, "k", "둘"))
    check("한 번 더 묵힘", not await ops_alert.send(bot, "k", "셋"))
    check("다른 종류는 따로", await ops_alert.send(bot, "other", "딴"))
    ops_alert._last_sent["k"] -= 3601
    check("1시간 지나면 다시 보냄", await ops_alert.send(bot, "k", "넷"))
    check("묵힌 2번을 붙여요", "2번 더" in owner.dms[-1], owner.dms[-1])
    check("머리말·시각", owner.dms[0].startswith("🚨 **악귀봇 운영 알림** · "))
    check("DM은 3통", len(owner.dms) == 3, len(owner.dms))

    print("[2] DM이 막혀도 예외 없이 False")
    reset()
    check("Forbidden → False", not await ops_alert.send(fake_bot(FakeOwner(forbid=True)), "k", "x"))
    reset()
    broken = types.SimpleNamespace()   # guilds도 없는 봇
    check("이상한 봇이어도 예외 없음", not await ops_alert.send(broken, "k", "x"))

    print("[3] notify는 기다리지 않고 예약")
    reset()
    owner = FakeOwner()
    ops_alert.notify(fake_bot(owner), "n", "예약")
    check("부른 직후엔 아직 안 보냄", owner.dms == [])
    await asyncio.sleep(0.05)
    check("잠시 뒤 보내짐", len(owner.dms) == 1)

    print("[4] 재시작 판별")
    now = 1000.0
    kind, rec = ops_alert.classify_boot(None, "img:a", now)
    check("기록 없으면 first", kind == "first" and rec["image"] == "img:a")
    kind, rec = ops_alert.classify_boot({"image": "img:a", "boot_at": 1, "restarts": 3}, "img:b", now)
    check("이미지 바뀌면 deploy(알림 없음) · 횟수 초기화", kind == "deploy" and rec["restarts"] == 0)
    kind, rec = ops_alert.classify_boot({"image": "img:a", "boot_at": 1, "restarts": 1,
                                         "restart_alert_at": 50.0}, "img:a", now)
    check("같은 이미지면 restart · 횟수 +1 · 알림 시각 유지",
          kind == "restart" and rec["restarts"] == 2 and rec["restart_alert_at"] == 50.0)

    print("[5] boot_check — 파일 기록 + DM")
    reset()
    tmp = Path(tempfile.mkdtemp()) / "boot.json"
    ops_alert.BOOT_FILE = tmp
    owner = FakeOwner()
    bot = fake_bot(owner)
    os.environ.pop("FLY_IMAGE_REF", None)
    await ops_alert.boot_check(bot)
    check("로컬(이미지 없음)은 아무것도 안 함", not tmp.exists() and owner.dms == [])

    os.environ["FLY_IMAGE_REF"] = "registry.fly.io/akgui-bot:deployment-A"
    await ops_alert.boot_check(bot)
    check("첫 기동: 기록만", tmp.exists() and owner.dms == [])
    os.environ["FLY_IMAGE_REF"] = "registry.fly.io/akgui-bot:deployment-B"
    await ops_alert.boot_check(bot)
    check("배포: 알림 없음", owner.dms == [])
    await ops_alert.boot_check(bot)
    check("같은 이미지 재시작: DM", len(owner.dms) == 1 and "다시 켜졌어요" in owner.dms[0], owner.dms)
    await ops_alert.boot_check(bot)
    await ops_alert.boot_check(bot)
    check("1시간 안 재시작은 묵힘(파일로 셈)", len(owner.dms) == 1)
    import json
    data = json.loads(tmp.read_text(encoding="utf-8"))
    check("묵힌 재시작 2번 기록", data["restarts"] == 2, data)
    data["restart_alert_at"] = time.time() - 4000
    tmp.write_text(json.dumps(data), encoding="utf-8")
    await ops_alert.boot_check(bot)
    check("1시간 뒤 재시작: 횟수 포함 DM", len(owner.dms) == 2 and "3번" in owner.dms[-1], owner.dms[-1])
    os.environ.pop("FLY_IMAGE_REF", None)

    print("[6] 노래방 차단 → 알림 연결")
    if "yt_dlp" not in sys.modules:
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=None)
    from cogs import music
    sent = []

    def fake_notify(b, kind, text, **kw):
        sent.append((kind, text))
    music.ops_alert.notify = fake_notify
    bot = types.SimpleNamespace(loop=asyncio.get_running_loop(), get_guild=lambda gid: None)
    cog = music.Music(bot)
    guild = types.SimpleNamespace(id=3, voice_client=None)
    state = cog._get_state(3)
    t = music.Track("곡", "w", 100, "r")
    await cog._pause_for_yt_block(guild, state, t)
    check("첫 차단 → karaoke_block", [k for k, _ in sent] == ["karaoke_block"] and "곡" in sent[0][1], sent)
    await cog._pause_for_yt_block(guild, state, state.queue.popleft())
    await cog._pause_for_yt_block(guild, state, state.queue.popleft())
    check("재시도 중엔 추가 알림 없음", len(sent) == 1, sent)
    await cog._pause_for_yt_block(guild, state, state.queue.popleft())
    check("3번 다 막힘 → karaoke_giveup", sent[-1][0] == "karaoke_giveup", sent)

    sent.clear()

    async def say(msg):
        pass
    await cog._report_fail(say, "불러오기에 실패했어요", Exception("Sign in to confirm you're not a bot"))
    check("곡 넣다 차단 → karaoke_block", [k for k, _ in sent] == ["karaoke_block"], sent)
    sent.clear()
    await cog._report_fail(say, "불러오기에 실패했어요", Exception("Private video"))
    check("다른 오류는 알림 없음", sent == [])
    if state.retry_task is not None:
        state.retry_task.cancel()
    for task in (s.idle_task for s in cog.states.values()):
        if task is not None:
            task.cancel()


asyncio.run(run())

print()
if failed:
    print(f"❌ 실패 {len(failed)}개: {failed}")
    sys.exit(1)
print("✅ 운영 알림 테스트 전부 통과")
