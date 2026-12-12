# -*- coding: utf-8 -*-
"""⏱️ /전적 계측(henrik_api probe)·느림 안내·리포트 집계 테스트. 실제 HenrikDev는 안 불러요.

    python scripts/test_rank_timing.py
"""
import asyncio
import os
import sys

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
sys.path.insert(0, os.path.join(BOT_DIR, "scripts"))
os.chdir(BOT_DIR)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

from utils import henrik_api  # noqa: E402
import cogs.rank as rank  # noqa: E402
import report_rank_timing as report  # noqa: E402

ok = 0


def check(cond, msg):
    global ok
    if not cond:
        raise AssertionError(msg)
    ok += 1
    print("  ✅", msg)


async def test_probe():
    henrik_api._cache.clear()
    calls = {"n": 0}

    async def fake_send(session, path, headers, params):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        if path == "/rl" and calls["n"] == 1:
            return 429, {}, 0.1, 0  # 첫 번째만 429, 0.1초 뒤 풀림
        return 200, {"data": path}, 60.0, 20

    real = henrik_api._send
    henrik_api._send = fake_send
    try:
        probe = henrik_api.start_probe()
        await asyncio.gather(
            henrik_api.request(None, "/a", headers={}),
            henrik_api.request(None, "/b", headers={}),
            henrik_api.request(None, "/c", headers={}),
        )
        check(probe["calls"] == 3, f"gather로 띄운 3개가 같은 계측기에 적혀요 ({probe['calls']})")
        check(probe["api_max_s"] >= 0.04, "가장 느린 왕복이 적혀요")
        await henrik_api.request(None, "/a", headers={})
        check(probe["cached"] == 1 and probe["calls"] == 3, "캐시 적중은 따로 세고 호출 수엔 안 넣어요")
        henrik_api.stop_probe(probe)
        await henrik_api.request(None, "/d", headers={})
        check(probe["calls"] == 3, "계측기를 뗀 뒤 요청은 안 적혀요")

        calls["n"] = 0
        henrik_api._limiter._remaining = None
        henrik_api._limiter._blocked_until = 0
        probe = henrik_api.start_probe()
        status, _ = await henrik_api.request(None, "/rl", headers={})
        henrik_api.stop_probe(probe)
        check(status == 200 and probe["r429"] == 1 and probe["calls"] == 2, "429 한 번 → 재시도 성공을 셉니다")
        check(probe["wait429_s"] > 0, "429 대기 시간이 적혀요")

        # 서버가 "잔여 0"이라고 했으면 창이 풀릴 때까지 줄 서요 → queue_s
        henrik_api._limiter.note_server_state(0, 0.15)
        probe = henrik_api.start_probe()
        await henrik_api.request(None, "/q", headers={})
        henrik_api.stop_probe(probe)
        check(probe["queue_max_s"] >= 0.1, f"한도 때문에 줄 선 시간이 적혀요 ({probe['queue_max_s']:.2f}초)")
        check(probe["queue_why"] == "server" and probe["queue_at"] is not None, "막힌 이유(server)와 그때 상태가 적혀요")

        # 🧍 사람 먼저: 서버 잔여 10회 → 사람은 바로, 백그라운드는 창이 풀릴 때까지 기다려요
        henrik_api._limiter.note_server_state(10, 0.3)
        t0 = asyncio.get_running_loop().time()
        probe = henrik_api.start_probe()
        await henrik_api.request(None, "/human", headers={})
        henrik_api.stop_probe(probe)
        check(probe["queue_why"] is None and probe["queue_max_s"] < 0.05, "잔여 10회면 사람 조회는 안 기다려요")
        henrik_api._limiter.note_server_state(10, 0.3)
        probe = henrik_api.start_probe()
        with henrik_api.background_priority():
            await henrik_api.request(None, "/bg", headers={})
        henrik_api.stop_probe(probe)
        check(probe["queue_why"] == "server" and probe["queue_max_s"] >= 0.25, "잔여 10회면 백그라운드는 양보해요")

        # 우리 집계 기준: 백그라운드는 19칸(28-9)까지만, 사람은 28칸까지
        lim = henrik_api._RateLimiter(28, 0.3)
        for _ in range(19):
            await lim.acquire()
        r = await asyncio.wait_for(lim.acquire(), 0.05)
        check(r is None, "19칸 찬 상태에서 사람은 바로 나가요")
        t0 = asyncio.get_running_loop().time()
        r = await lim.acquire(background=True)
        waited = asyncio.get_running_loop().time() - t0
        check(r == "local" and waited >= 0.2, f"20칸 찬 상태에서 백그라운드는 기다려요 ({waited:.2f}초)")
        check(not henrik_api._background.get(), "with 블록을 나오면 백그라운드 표시가 풀려요")

        async def timeout_send(*a):
            raise asyncio.TimeoutError

        henrik_api._send = timeout_send
        probe = henrik_api.start_probe()
        try:
            await henrik_api.request(None, "/t", headers={})
        except asyncio.TimeoutError:
            pass
        henrik_api.stop_probe(probe)
        check(probe["timeouts"] == 1 and probe["calls"] == 1, "시간 초과를 셉니다")
    finally:
        henrik_api._send = real
        henrik_api._cache.clear()


class FakeMsg:
    def __init__(self):
        self.deleted = 0

    async def delete(self):
        self.deleted += 1


async def test_slow_notice():
    rank.SLOW_NOTICE_SECONDS = 0.1
    sent = []

    async def reply(*a, **k):
        m = FakeMsg()
        sent.append((a, k, m))
        return m

    # 빨리 끝나면 안내가 안 떠요
    done = asyncio.Event()
    task = asyncio.create_task(rank.Rank._slow_notice(reply, done))
    await asyncio.sleep(0.02)
    shown = await rank.Rank._end_slow_notice(done, task)
    check(not shown and not sent, "5초(테스트 0.1초) 안에 끝나면 안내가 안 떠요")

    # 늦으면 안내가 뜨고, 끝나면 한 번만 지워요
    done = asyncio.Event()
    task = asyncio.create_task(rank.Rank._slow_notice(reply, done))
    await asyncio.sleep(0.2)
    check(len(sent) == 1 and sent[0][1].get("wait") is True, "늦으면 안내를 띄워요")
    shown = await rank.Rank._end_slow_notice(done, task)
    shown2 = await rank.Rank._end_slow_notice(done, task)
    check(shown and shown2 and sent[0][2].deleted == 1, "끝나면 안내를 지우고, 두 번 불러도 한 번만 지워요")


def test_report():
    rows = [
        {"user": 1, "total_s": 1.2, "outcome": "ok", "api_max_s": 1.1, "queue_s": 0, "wait429_s": 0, "timeouts": 0},
        {"user": 2, "total_s": 12.0, "outcome": "ok", "api_max_s": 1.0, "queue_s": 10.5, "wait429_s": 0, "timeouts": 0},
        {"user": 2, "total_s": 14.0, "outcome": "ok", "api_max_s": 1.0, "queue_s": 0, "wait429_s": 12.2, "timeouts": 0},
        {"user": 3, "total_s": 15.1, "outcome": "timeout", "api_max_s": 15, "queue_s": 0, "wait429_s": 0, "timeouts": 1},
        {"user": 3, "total_s": 11.0, "outcome": "ok", "api_max_s": 10.8, "queue_s": 0, "wait429_s": 0, "timeouts": 0},
    ]
    check(report.cause(rows[1]) == "줄서기(분당 한도)", "원인: 줄서기")
    check(report.cause({**rows[1], "queue_why": "server"}).endswith("HenrikDev가 잔여 부족"), "원인: 줄서기 + 이유")
    check(report.cause(rows[2]) == "429 대기", "원인: 429")
    check(report.cause(rows[3]) == "시간 초과(15초)", "원인: 시간 초과")
    check(report.cause(rows[4]) == "HenrikDev 느림", "원인: HenrikDev 느림")
    text = "\n".join(report.summarize(rows))
    check("조회 5회 · 쓴 사람 3명" in text and "10초 넘음 80% (4회)" in text, "요약 숫자")
    check(report.summarize([])[0].startswith("기록이 아직"), "기록 없을 때 안내")


async def main():
    print("henrik_api 계측기")
    await test_probe()
    print("느림 안내")
    await test_slow_notice()
    print("리포트")
    test_report()
    print(f"\n모두 통과 ({ok}개)")


if __name__ == "__main__":
    asyncio.run(main())
