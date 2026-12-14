# -*- coding: utf-8 -*-
"""⏱️ `/전적` 속도 리포트 — 정말 느린지, 느리면 **어디서** 느린지 숫자로 봐요.

    python scripts/report_rank_timing.py            # 최근 7일
    python scripts/report_rank_timing.py --days 3

## 왜 있나

2026-12-13 "전적검색이 늘어진 것 같다"는 말에 조사했더니 원인이 봇이 아니라
HenrikDev(가끔 느려지거나 멈춤 + 분당 30회 한도)였어요. 하지만 Fly 로그가 몇 분치만 남아서
"요즘 얼마나 자주 느린지"는 알 수 없었어요. 그래서 `/전적` 한 번마다 `rank_timing`에 남기기
시작했고, 이 스크립트가 그걸 모아 봐요.

## 읽는 법

- **10초 넘은 비율**이 낮으면(예: 5% 미만) 지금 그대로 둬도 돼요.
- 느린 건 중에서 원인 비율을 봐요:
  · `HenrikDev 느림` 이 대부분 → 봇이 할 수 있는 건 '최근 결과 저장(C안)' 정도예요.
  · `줄서기`·`429` 가 대부분 → 호출 수를 줄이거나(일반전 목록을 필요할 때만) 한도 배분을 바꿔요.
🚨 읽기만 해요. 운영 DB(`.env`의 `MONGODB_URI`)를 그대로 봐요.
"""
import argparse
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BOT_DIR, ".env"))

KST = timezone(timedelta(hours=9))
SLOW = 10.0


def cause(d: dict) -> str:
    """느린 조회 하나의 '주된 원인'을 하나로 골라요."""
    if d.get("timeouts"):
        return "시간 초과(15초)"
    # queue_s는 동시 요청 3개의 합이라 부풀어 있어요. 체감값인 queue_max_s를 먼저 봐요(12/13 추가).
    queue = d.get("queue_max_s", d.get("queue_s", 0.0))
    parts = {
        "429 대기": d.get("wait429_s", 0.0),
        "줄서기(분당 한도)": queue,
        "HenrikDev 느림": d.get("api_max_s", 0.0),
    }
    top = max(parts, key=parts.get)
    if top == "줄서기(분당 한도)" and d.get("queue_why"):
        top += {"server": " ← HenrikDev가 잔여 부족", "local": " ← 우리 집계 꽉 참",
                "blocked429": " ← 429 뒤 막힘"}.get(d["queue_why"], "")
    return top


def pct(n: int, total: int) -> str:
    return f"{n / total * 100:.0f}%" if total else "-"


def quantile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def summarize(rows: list[dict]) -> list[str]:
    out = []
    n = len(rows)
    if not n:
        return ["기록이 아직 없어요. (/전적을 쓴 사람이 없거나, 배포 전이에요)"]
    times = [r["total_s"] for r in rows]
    slow = [r for r in rows if r["total_s"] >= SLOW]
    out.append(f"조회 {n}회 · 쓴 사람 {len({r['user'] for r in rows})}명")
    out.append(
        f"걸린 시간: 중간값 {quantile(times, .5):.1f}초 · 90% {quantile(times, .9):.1f}초 · "
        f"최대 {max(times):.1f}초 · 평균 {sum(times) / n:.1f}초"
    )
    out.append(
        f"5초 넘음 {pct(sum(t >= 5 for t in times), n)} · "
        f"10초 넘음 {pct(len(slow), n)} ({len(slow)}회) · "
        f"느림 안내 뜸 {pct(sum(bool(r.get('slow_notice')) for r in rows), n)}"
    )
    out.append("결과: " + ", ".join(f"{k} {v}" for k, v in Counter(r["outcome"] for r in rows).most_common()))
    # 📦 2026-12-14부터: 사람이 **첫 리포트를 본** 시간과, 저장된 기록으로 버틴 횟수
    firsts = [r["first_s"] for r in rows if r.get("first_s") is not None]
    if firsts:
        served = Counter(r.get("served") or "fresh" for r in rows if "served" in r)
        out.append(
            f"📦 첫 리포트까지: 중간값 {quantile(firsts, .5):.1f}초 · 90% {quantile(firsts, .9):.1f}초 · "
            f"최대 {max(firsts):.1f}초 (기록 {len(firsts)}회)"
        )
        out.append("📦 받은 것: " + ", ".join(f"{k} {v}" for k, v in served.most_common())
                   + "  (stored+fresh = 저장 기록 → 새 기록으로 바뀜 · stored_only = 새 기록 실패, 저장 기록으로 버팀)")
    if slow:
        out.append("10초 넘은 조회의 주된 원인: " + ", ".join(
            f"{k} {v}" for k, v in Counter(cause(r) for r in slow).most_common()
        ))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()

    from utils import rank_timing_store

    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    rows = rank_timing_store.fetch_since_sync(since)
    print(f"⏱️ /전적 속도 — 최근 {args.days}일")
    print()
    for line in summarize(rows):
        print("  " + line)

    if rows:
        print()
        print("날짜별 (KST)")
        by_day: dict[str, list[dict]] = {}
        for r in rows:
            at = r["at"]
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            by_day.setdefault(at.astimezone(KST).strftime("%m/%d"), []).append(r)
        for day in sorted(by_day):
            rs = by_day[day]
            ts = [r["total_s"] for r in rs]
            print(
                f"  {day}  {len(rs):>3}회  중간값 {quantile(ts, .5):>4.1f}초  "
                f"최대 {max(ts):>4.1f}초  10초↑ {sum(t >= SLOW for t in ts)}회"
            )


if __name__ == "__main__":
    main()
