# -*- coding: utf-8 -*-
"""📦 전적 저장소 점검 — 잘 쌓이고 있는지, 용량은 괜찮은지 봐요 (2026-12-14).

    python scripts/report_match_store.py            # 최근 7일
    python scripts/report_match_store.py --days 14

## 읽는 법

- **날짜별 새 경기**가 매일 생겨야 해요. 0이 이어지면 저장 고리(`henrik_api.add_response_sink`)가
  안 달렸거나(=`Rank` cog가 안 뜸) 저장이 실패하는 거예요 → `flyctl logs`에서 `📦` 검색.
- **등록자 중 저장된 경기가 있는 사람**이 대부분이어야 해요. 미션 자동확인이 30분마다 등록자
  전원의 최근 10경기를 받아 와서, 배포하고 한 시간쯤 지나면 거의 다 채워져요.
- **용량**: Atlas 무료 등급(M0)은 512MB예요. 상세는 `DETAIL_KEEP_DAYS`일 뒤 지워지니, 요약 쪽
  증가 속도만 보면 돼요.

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


def mb(n: int) -> str:
    return f"{n / 1048576:.2f}MB"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()

    from utils import match_store, riot_account_store

    s = match_store.stats_sync()
    print("📦 전적 저장소")
    print(f"  경기 요약 {s['matches']['count']:5d}개 · 데이터 {mb(s['matches']['size'])} · 디스크 {mb(s['matches']['storage'])}")
    print(f"  경기 상세 {s['detail']['count']:5d}개 · 데이터 {mb(s['detail']['size'])} · 디스크 {mb(s['detail']['storage'])}"
          f"  ({match_store.DETAIL_KEEP_DAYS}일 뒤 자동 삭제)")
    print(f"  랭크 정보 {s['mmr']['count']:5d}명")
    if s["matches"]["count"]:
        per = (s["matches"]["size"] + s["detail"]["size"]) / s["matches"]["count"]
        print(f"  경기 하나에 평균 {per / 1024:.1f}KB")

    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    docs = list(match_store._matches.find({"stored_at": {"$gte": since}}, {"at": 1, "mode": 1, "stored_at": 1}))
    print()
    print(f"최근 {args.days}일에 새로 저장한 경기: {len(docs)}개")
    by_day = Counter(d["stored_at"].replace(tzinfo=timezone.utc).astimezone(KST).strftime("%m/%d") for d in docs)
    for day in sorted(by_day):
        print(f"  {day}  {by_day[day]:4d}개")
    print("  모드: " + ", ".join(f"{k} {v}" for k, v in Counter(d.get("mode") or "?" for d in docs).most_common()))

    # 등록자 중 저장된 경기가 있는 사람
    ids = riot_account_store.all_discord_ids()
    if not ids:
        # 🚨 등록 정보(`data/riot_accounts.json`)는 Fly 볼륨에만 있어요. 이 PC에서 돌리면 비어 있는 게 정상이에요.
        print()
        print("라이엇 계정 등록 정보가 이 PC에 없어요(서버 `data/`에만 있어요) — 등록자별 확인은 건너뛰어요.")
        print(f"  대신: 저장된 경기에 나온 계정 수 {len(match_store._matches.distinct('riots'))}개")
        return
    have, missing = 0, []
    for uid in ids:
        acc = riot_account_store.get_account(uid)
        if not acc:
            continue
        key = match_store.riot_key(*acc)
        if match_store._matches.find_one({"riots": key}, {"_id": 1}):
            have += 1
        else:
            missing.append(f"{acc[0]}#{acc[1]}")
    print()
    print(f"라이엇 계정 등록자 {len(ids)}명 중 저장된 경기가 있는 사람: {have}명")
    if missing:
        print("  아직 없는 사람(최근에 안 했거나, 이름을 바꿨거나): " + ", ".join(missing[:15])
              + (" …" if len(missing) > 15 else ""))


if __name__ == "__main__":
    main()
