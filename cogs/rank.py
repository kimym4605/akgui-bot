import logging
import asyncio
import io
import os
import time
from datetime import timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
import aiohttp

from utils import (
    agwi_weekly_store, duo_stats, henrik_api, match_highlights, match_store, rank_timing_store, riot_account_store, stat_art, valorant_coach,
    death_heatmap, map_stats, stat_extras, valorant_maps, weapon_titles, rank_goal, tier_roles,
)
from utils.channel_check import restrict_to_channel
from utils.rank_stats_store import get_kd_percentile, get_sample_size, record_stats
from utils.riot_account_store import get_account, is_matching_account
from utils.tier_roles import parse_korean_tier, sync_tier_role
from utils.position_roles import sync_position_role

log = logging.getLogger(__name__)

# HenrikDev API (https://docs.henrikdev.xyz) : 라이엇 공식 파트너는 아니지만
# 활발히 유지보수되고 있는 서드파티(비공식) 발로란트 전적 API예요.
# 주소와 호출량 제한은 utils/henrik_api.py에서 한꺼번에 관리해요.
REGION_CHOICES = ["kr", "ap", "na", "eu", "latam", "br"]
SLOW_NOTICE_SECONDS = 5.0  # /전적 조회가 이보다 오래 걸리면 "느려서 조회 중" 안내를 먼저 띄워요(2026-12-13).
# 📦 HenrikDev를 이만큼 기다려도 안 오면 **저장된 기록을 먼저** 보여줘요(2026-12-14, `utils/match_store.py`).
#    낮 시간 정상 응답이 3~6초라(12/14 실측) 5초면 대부분은 새 기록이 바로 나가요.
#    저장된 기록이 없는 사람은 이때 "느려서 조회 중" 안내가 떠요(SLOW_NOTICE_SECONDS와 같은 시점).
FRESH_BUDGET_SECONDS = 5.0
_KST = timezone(timedelta(hours=9))
DEFAULT_MATCH_COUNT = 10  # /전적 명령어에서 기본으로 채우려는 총 경기 수예요. (경쟁전 우선, 부족하면 일반전으로 채워요)
LOW_ACTIVITY_TARGET = 5   # 경쟁전 자체가 이 숫자 미만인 "저활동 계정"은 목표치를 이만큼으로 낮춰요. (일반전 추가 조회량을 줄여서 느려지는 걸 완화해요)

# `/전적`의 `모드` 선택지예요 (2026-11-18 `#💡｜기능-추천방` 건의: "전적검색 일반전 전용도").
#   auto    — 경쟁전 우선, 부족하면 일반전으로 채워요. **기본값이고 예전 동작 그대로예요.**
#   unrated — 일반전만 모아서 봐요.
#
# 🚨 **일반전만 본 기록은 "보여주기만" 해요.** 아래 셋에는 넣지 않아요(`send_rank_report`):
#    ⒜ 상위 % 표본(`record_stats`) — 닉네임당 한 줄이라 일반전 K/D가 그 사람 기록을 덮어써요.
#    ⒝ 주간 악귀력(`agwi_weekly_store`) — 같은 주에 **가장 높은 점수만** 남아서, 일반전으로
#       점수를 끌어올려 주간 랭킹에 올리는 길이 생겨요.
#    ⒞ 포지션 역할 — 모드를 바꿔 조회할 때마다 역할이 왔다 갔다 해요.
#    티어 역할은 그대로 맞춰요(티어는 경기 목록이 아니라 MMR에서 나와서 모드와 무관해요).
MODE_AUTO = "auto"
MODE_UNRATED = "unrated"
MODE_CHOICES = [
    app_commands.Choice(name="경쟁전 우선 (기본)", value=MODE_AUTO),
    app_commands.Choice(name="일반전만", value=MODE_UNRATED),
]

# API가 영문으로 주는 요원 이름을 한글로 보여주기 위한 매핑이에요.
# 목록에 없는(최신 패치로 새로 추가된) 요원은 영문 이름 그대로 표시돼요.
AGENT_KOREAN_NAMES = {
    "Brimstone": "브림스톤", "Viper": "바이퍼", "Omen": "오멘", "Killjoy": "킬조이",
    "Cypher": "사이퍼", "Sova": "소바", "Sage": "세이지", "Phoenix": "피닉스",
    "Jett": "제트", "Reyna": "레이나", "Raze": "레이즈", "Breach": "브리치",
    "Skye": "스카이", "Yoru": "요루", "Astra": "아스트라", "KAY/O": "케이/오",
    "Chamber": "체임버", "Neon": "네온", "Fade": "페이드", "Harbor": "하버",
    "Gekko": "게코", "Deadlock": "데드락", "Iso": "아이소", "Clove": "클로브",
    "Vyse": "바이스", "Waylay": "웨이레이",
}

# 요원 -> 포지션(4역할) 매핑이에요. AGENT_KOREAN_NAMES에 있는 요원 전부를 포함해요.
# 목록에 없는(최신 패치로 새로 추가된) 요원은 포지션 집계에서 자동으로 제외돼요.
AGENT_ROLE_MAP = {
    # 타격대 (듀얼리스트)
    "Jett": "타격대", "Phoenix": "타격대", "Raze": "타격대", "Reyna": "타격대",
    "Yoru": "타격대", "Neon": "타격대", "Iso": "타격대", "Waylay": "타격대",
    # 척후대 (이니시에이터)
    "Sova": "척후대", "Breach": "척후대", "Skye": "척후대",
    "KAY/O": "척후대", "Fade": "척후대", "Gekko": "척후대",
    # 전략가 (컨트롤러)
    "Brimstone": "전략가", "Viper": "전략가", "Omen": "전략가",
    "Astra": "전략가", "Harbor": "전략가", "Clove": "전략가",
    # 감시자 (센티널)
    "Killjoy": "감시자", "Cypher": "감시자", "Sage": "감시자",
    "Chamber": "감시자", "Deadlock": "감시자", "Vyse": "감시자",
}


# ============================================================
# 악귀 점수(자체 종합 성능 지표) - 2000점 만점
# ------------------------------------------------------------
# tracker.gg의 "Tracker Score"는 공개되지 않은 자체 알고리즘이라 그대로 가져올 수 없어요.
# 같은 개념(경기 지표를 하나의 점수로 종합)을 우리만의 방식으로 새로 설계했어요.
#
# 1) KD/ADR/HS%/승률 각각 기준값(1.0 / 130 / 20% / 50%)에서 얼마나 벗어났는지로 "성과 점수"를 구해요.
# 2) 그 성과 점수에 "티어 배수"를 곱해요. 같은 활약이어도 높은 티어일수록 점수가 훨씬 크게 뛰고,
#    낮은 티어면 깎이는 구조예요. 배수는 실버3(0RR)을 1.00배 기준점으로 잡은 지수식이에요:
#      배수 = 1.08 ^ (N - 9 + RR/100)
#      N: 티어 단계 인덱스 (아이언1=1, 아이언2=2, ... 레디언트=25)
#    레디언트는 RR이 100을 넘어갈 수 있어서(리더보드 RR), 그 경우도 그대로 지수에 반영돼요.
# 실제 서버 데이터 보면서 아래 가중치를 얼마든지 조절해도 돼요.
# ============================================================
AGWI_BASELINE = 500.0
AGWI_KD_WEIGHT = 200.0        # KD 1.0 기준, ±1당 ±200점
AGWI_ADR_WEIGHT = 2.0         # ADR 130 기준, ±1당 ±2점
AGWI_HS_WEIGHT = 8.0          # HS% 20% 기준, ±1%p당 ±8점
AGWI_WINRATE_WEIGHT = 3.0     # 승률 50% 기준, ±1%p당 ±3점

TIER_MULT_BASE = 1.08     # 티어 배수 지수식의 밑
TIER_MULT_N_BASELINE = 9  # 실버 3 = 기준점(1.00배). N: 아이언1=1 ~ 레디언트=25

AGWI_MAX_SCORE = 2000.0  # 티어 배수가 커지면 1000점을 훌쩍 넘길 수 있어서 상한을 넉넉하게 잡았어요.

# (최소 점수, 등급, 임베드 색상) - 점수 높은 순으로 정렬돼 있어야 해요.
# 1000점 이하 구간은 기존 그대로 두고, 그 위로 SS/SSS 등급을 추가했어요.
AGWI_GRADE_THRESHOLDS = [
    (1500, "SSS", 0xFF1493), (1200, "SS", 0xFF8C00),
    (950, "S+", 0xFFD700), (900, "S", 0xFFC300),
    (800, "A+", 0x8B5CF6), (700, "A", 0x9B7BF0),
    (600, "B+", 0x00B0F4), (500, "B", 0x4FC3F7),
    (400, "C+", 0x2ECC71), (300, "C", 0x82E0AA),
    (150, "D", 0x95A5A6), (0, "F", 0x7F8C8D),
]


def tier_index_from_tier_id(tier_id: int) -> int:
    """HenrikDev의 tier.id(아이언1=3~레디언트=27)를 N(아이언1=1~레디언트=25)으로 바꿔요."""
    return tier_id - 2


def calculate_tier_multiplier(tier_id: Optional[int], rr: Optional[int]) -> Optional[float]:
    """실버3(0RR)=1.00배를 기준점으로, 배수 = 1.08^(N-9+RR/100)를 계산해요."""
    if tier_id is None:
        return None
    n = tier_index_from_tier_id(tier_id)
    rr_value = rr if rr is not None else 0
    exponent = (n - TIER_MULT_N_BASELINE) + (rr_value / 100.0)
    return TIER_MULT_BASE ** exponent


def calculate_agwi_score(
    kd: float, adr: float, hs_percent: float, win_rate: float, tier_multiplier: Optional[float] = None
) -> float:
    performance_delta = (
        (kd - 1.0) * AGWI_KD_WEIGHT
        + (adr - 130.0) * AGWI_ADR_WEIGHT
        + (hs_percent - 20.0) * AGWI_HS_WEIGHT
        + (win_rate - 50.0) * AGWI_WINRATE_WEIGHT
    )
    multiplier = tier_multiplier if tier_multiplier is not None else 1.0
    score = AGWI_BASELINE + performance_delta * multiplier
    return round(max(0.0, min(AGWI_MAX_SCORE, score)), 1)


def get_agwi_grade(score: float) -> tuple[str, int]:
    for threshold, grade, color in AGWI_GRADE_THRESHOLDS:
        if score >= threshold:
            return grade, color
    return "F", 0x7F8C8D


# ============================================================
# HenrikDev API 호출 헬퍼
# ------------------------------------------------------------
# 실제 호출은 utils/henrik_api.py 게이트웨이를 거쳐요. 거기서 분당 호출량을 묶고(한도 초과 방지),
# 같은 요청은 캐시로 돌려주고, 429를 맞으면 알아서 한 번 재시도해요. (자세한 이유는 그 파일 주석 참고)
# ============================================================
async def fetch_current_mmr(session: aiohttp.ClientSession, headers: dict, region: str, name: str, tag: str):
    return await henrik_api.request(
        session, f"/valorant/v3/mmr/{region}/pc/{name}/{tag}", headers=headers
    )


async def fetch_matches_by_mode(
    session: aiohttp.ClientSession, headers: dict, region: str, name: str, tag: str, size: int, mode: str
):
    return await henrik_api.request(
        session,
        f"/valorant/v3/matches/{region}/{name}/{tag}",
        headers=headers,
        params={"mode": mode, "size": size},
    )


# ============================================================
# 티어 아이콘 이미지 (valorant-api.com - 인증 불필요한 공식 정적 데이터)
# ------------------------------------------------------------
# HenrikDev가 주는 tier.id(숫자)를 그대로 이 목록의 인덱스로 쓰면 해당 티어의 아이콘 URL이 나와요.
# 시즌이 바뀌어도 tier.id 체계 자체는 거의 안 바뀌어서, 봇 켜질 때 한 번만 받아서 캐싱해두고 계속 재사용해요.
# ============================================================
TIER_ICON_ENDPOINT = "https://valorant-api.com/v1/competitivetiers"


async def fetch_tier_icons(session: aiohttp.ClientSession) -> dict[int, str]:
    """{tier_id: 큰 아이콘 URL} 형태로 반환해요. 실패하면 빈 dict를 반환해요."""
    try:
        async with session.get(TIER_ICON_ENDPOINT) as resp:
            if resp.status != 200:
                return {}
            payload = await resp.json()
    except Exception as error:  # noqa: BLE001
        log.warning(f"⚠️ 티어 아이콘 목록을 불러오지 못했어요: {error}")
        return {}

    seasons = payload.get("data", [])
    if not seasons:
        return {}

    latest_season = seasons[-1]  # 목록 맨 마지막이 가장 최신 시즌이에요.
    return {
        tier["tier"]: tier["largeIcon"]
        for tier in (latest_season.get("tiers") or [])
        if tier.get("largeIcon")
    }


def _extract_player_match_stats(match: dict, name: str, tag: str) -> Optional[dict]:
    """한 경기 데이터에서 이 유저 본인의 스탯만 뽑아내요. 못 찾으면 None을 반환해요."""
    # ⚠️ .get("players", {}) 는 키가 아예 없을 때만 {}를 줘요. HenrikDev는 값 자체를 null로
    # 내려주는 경우가 있어서(2026-09-02 실제 /전적 크래시 발생) `or {}` 로 받아야 안전해요.
    all_players = (match.get("players") or {}).get("all_players") or []
    me = next(
        (
            p for p in all_players
            if p.get("name", "").lower() == name.lower() and p.get("tag", "").lower() == tag.lower()
        ),
        None,
    )
    if me is None:
        return None

    stats = me.get("stats") or {}
    my_team = (me.get("team") or "").lower()  # "red" / "blue"
    my_team_info = (match.get("teams") or {}).get(my_team) or {}

    # 스탯이나 팀(라운드) 정보가 통째로 비어있는 경기는 집계에서 빼요.
    # 넣으면 "0킬 0데스로 패배한 경기"로 잡혀서 K/D와 승률이 실제보다 낮게 나와요.
    # (예전엔 이런 데이터에서 아예 크래시가 났어서, 조용히 틀린 값이 나가지 않게 막아둬요.)
    if not stats or not my_team_info:
        log.warning(f"⚠️ [{name}#{tag}] 경기 데이터가 불완전해서 집계에서 제외했어요 "
                    f"(stats={'있음' if stats else '없음'}, team={'있음' if my_team_info else '없음'}).")
        return None

    rounds_won = my_team_info.get("rounds_won", 0) or 0
    rounds_lost = my_team_info.get("rounds_lost", 0) or 0

    return {
        "kills": stats.get("kills", 0) or 0,
        "deaths": stats.get("deaths", 0) or 0,
        "assists": stats.get("assists", 0) or 0,
        "headshots": stats.get("headshots", 0) or 0,
        "bodyshots": stats.get("bodyshots", 0) or 0,
        "legshots": stats.get("legshots", 0) or 0,
        "damage_made": me.get("damage_made", 0) or 0,
        "score": stats.get("score", 0) or 0,  # 라이엇 공식 전투 점수(라운드 누적) - ACS 계산용
        "total_rounds": rounds_won + rounds_lost,
        "won": bool(my_team_info.get("has_won", False)),
        "agent": me.get("character") or "알 수 없음",
        "tier": me.get("currenttier"),        # 📊 경기 알림 카드에 그 판 티어 엠블럼 (없으면 None)
    }


def aggregate_match_stats(
    matches: list, name: str, tag: str, tier_id: Optional[int] = None, rr: Optional[int] = None
) -> Optional[dict]:
    """여러 경기의 개인 스탯을 합산해서 KDA/승률/HS%/ADR/악귀 점수/선호 요원을 계산해요."""
    totals = {
        "kills": 0, "deaths": 0, "assists": 0,
        "headshots": 0, "bodyshots": 0, "legshots": 0,
        "damage_made": 0, "score": 0, "total_rounds": 0,
        "wins": 0, "matches_counted": 0,
    }
    agent_counts: dict[str, int] = {}
    position_counts: dict[str, int] = {}
    recent: list[tuple[float, bool, str]] = []

    for match in matches:
        if not match:
            continue  # HenrikDev가 가끔 경기 데이터를 null로 내려줄 때가 있어요. 그런 항목은 건너뛰어요.

        stat = _extract_player_match_stats(match, name, tag)
        if stat is None:
            continue  # 이 유저 데이터를 못 찾은 경기는 건너뛰어요 (닉네임 변경 등)

        totals["kills"] += stat["kills"]
        totals["deaths"] += stat["deaths"]
        totals["assists"] += stat["assists"]
        totals["headshots"] += stat["headshots"]
        totals["bodyshots"] += stat["bodyshots"]
        totals["legshots"] += stat["legshots"]
        totals["damage_made"] += stat["damage_made"]
        totals["score"] += stat["score"]
        totals["total_rounds"] += stat["total_rounds"]
        totals["wins"] += 1 if stat["won"] else 0
        totals["matches_counted"] += 1

        agent_counts[stat["agent"]] = agent_counts.get(stat["agent"], 0) + 1
        # 📊 전적 카드의 "최근 경기" 줄(승/패 + 요원). 경쟁전에 일반전을 이어 붙이면 순서가 섞여서
        #    시작 시각으로 다시 정렬해요(아래 return 직전).
        recent.append((float((match.get("metadata") or {}).get("game_start") or 0), stat["won"], stat["agent"]))

        position = AGENT_ROLE_MAP.get(stat["agent"])
        if position is not None:
            position_counts[position] = position_counts.get(position, 0) + 1

    if totals["matches_counted"] == 0:
        return None

    kd = totals["kills"] / max(totals["deaths"], 1)
    win_rate = (totals["wins"] / totals["matches_counted"]) * 100
    total_shots = totals["headshots"] + totals["bodyshots"] + totals["legshots"]
    hs_percent = (totals["headshots"] / total_shots * 100) if total_shots > 0 else 0.0
    adr = (totals["damage_made"] / totals["total_rounds"]) if totals["total_rounds"] > 0 else 0.0
    acs = (totals["score"] / totals["total_rounds"]) if totals["total_rounds"] > 0 else 0.0

    tier_multiplier = calculate_tier_multiplier(tier_id, rr)
    agwi_score = calculate_agwi_score(kd, adr, hs_percent, win_rate, tier_multiplier=tier_multiplier)
    grade, grade_color = get_agwi_grade(agwi_score)

    top_agents = sorted(agent_counts.items(), key=lambda item: item[1], reverse=True)[:2]
    top_position = max(position_counts, key=position_counts.get) if position_counts else None

    return {
        **totals,
        "kd": kd,
        "win_rate": win_rate,
        "hs_percent": hs_percent,
        "adr": adr,
        "acs": acs,
        "agwi_score": agwi_score,
        "agwi_grade": grade,
        "agwi_color": grade_color,
        "tier_id": tier_id,
        "tier_multiplier": tier_multiplier,
        "top_agents": top_agents,
        "position_counts": position_counts,
        "top_position": top_position,
        # 📊 전적 카드용(2026-11-23): 많이 한 요원 3명, 최신순 (승리?, 요원)
        "agents_ranked": sorted(agent_counts.items(), key=lambda item: item[1], reverse=True)[:3],
        "recent": [(won, agent) for _, won, agent in sorted(recent, key=lambda r: -r[0])],
    }


def build_summary_embed(
    닉네임: str, 태그: str, tier_name: str, rr: Optional[int], stats: dict,
    comp_count: int, used_fallback: bool, target: int, mode: str = MODE_AUTO,
    compact: bool = False,
) -> discord.Embed:
    """`compact=True`면 숫자 덩어리를 빼고 **안내 문구만** 남겨요 — 숫자는 📊 전적 카드 그림에 다 있어요
    (그림을 못 그렸을 땐 `compact=False`로 예전 글 리포트를 그대로 보내요)."""
    n = stats["matches_counted"]
    unrated_only = mode == MODE_UNRATED

    kd_line = f"K/D 비율   : **{stats['kd']:.2f}**"
    # "상위 %"는 경쟁전 우선으로 조회한 기록끼리 비교하는 숫자예요. 일반전만 모은 K/D를
    # 거기에 대면 서로 다른 걸 재는 셈이라, 일반전만 볼 땐 아예 안 붙여요.
    percentile = None if unrated_only else get_kd_percentile(stats["kd"])
    if percentile is not None:
        kd_line += f" (봇 조회 유저 중 상위 {percentile:.0f}%)"

    agent_lines = " / ".join(
        f"{AGENT_KOREAN_NAMES.get(agent, agent)} ({count}경기)" for agent, count in stats["top_agents"]
    )
    position_line = ""
    if stats.get("top_position"):
        pos_count = stats["position_counts"][stats["top_position"]]
        position_line = f"\n주 포지션: **{stats['top_position']}** ({pos_count}/{n}경기)"

    if unrated_only:
        match_summary_title = f"📊 최근 일반전 {n}경기 요약 통계"
    elif used_fallback:
        normal_count = n - comp_count
        match_summary_title = f"📊 최근 {n}경기 요약 통계 (경쟁전 {comp_count} + 일반전 {normal_count})"
    else:
        match_summary_title = f"📊 최근 경쟁전 {n}경기 요약 통계"

    divider = "━" * 32
    description = (
        f"{divider}\n"
        f"🏆 현재 티어: **{tier_name}**" + (f" ({rr} RR)" if rr is not None else "") + "\n"
        f"⚔️ 악귀 스코어: **{stats['agwi_score']:.0f}점 / {AGWI_MAX_SCORE:.0f}점** (**{stats['agwi_grade']}** 등급)"
        + (" · 일반전 기준" if unrated_only else "") + "\n"
        f"{divider}\n"
        f"{match_summary_title}\n"
        f"• {kd_line}\n"
        f"• 승률       : **{stats['win_rate']:.1f}%** ({stats['wins']}승 {n - stats['wins']}패)\n"
        f"• 헤드샷율   : **{stats['hs_percent']:.1f}%**\n"
        f"• 평균 딜량  : **{stats['adr']:.0f} ADR**\n"
        f"• 전투 점수  : **{stats['acs']:.0f} ACS**\n"
        f"{divider}\n"
        f"선호 요원: {agent_lines or '정보 없음'}"
        f"{position_line}"
    )

    if compact:
        description = ""
    if unrated_only:
        description += (
            "\n\n🎮 **일반전만** 모아 본 기록이에요. "
            "주간 악귀력 · 상위 % · 포지션 역할에는 반영되지 않아요."
        )
    elif used_fallback:
        description += "\n\n⚠️ 경쟁전 표본이 적어(" + str(comp_count) + "경기) 일반전 기록도 함께 반영했어요."
    if n < target:
        scarce = "일반전 기록" if unrated_only else "전체 플레이 기록"
        description += f"\n⚠️ 목표 {target}경기 중 {n}경기만 찾았어요. ({scarce} 자체가 적을 수 있어요)"

    embed = discord.Embed(
        title=f"🎮 [{닉네임}#{태그}] 님의 발로란트 {'일반전 ' if unrated_only else ''}전적 리포트",
        description=description.strip() or None,
        color=stats["agwi_color"],
    )
    embed.set_footer(text="출처: HenrikDev API (비공식) · 악귀 스코어는 자체 산출 지표예요")
    return embed


REPORT_CARD_FILE = "valorant_report.png"


def report_card_data(닉네임: str, 태그: str, tier_name: str, rr: Optional[int], tier_id: Optional[int],
                     stats: dict, comp_count: int, used_fallback: bool, mode: str = MODE_AUTO) -> dict:
    """📊 `/전적` 카드(`utils/stat_art.report_card`)에 넘길 값. 새로 계산하는 건 없어요 — 글 리포트와 같은 숫자예요."""
    n = stats["matches_counted"]
    if mode == MODE_UNRATED:
        sample = f"최근 일반전 {n}경기"
    elif used_fallback:
        sample = f"최근 {n}경기 (경쟁전 {comp_count} + 일반전 {n - comp_count})"
    else:
        sample = f"최근 경쟁전 {n}경기"
    return {
        "riot": f"{닉네임}#{태그}", "tier_name": tier_name, "rr": rr, "tier_id": tier_id,
        "score": stats["agwi_score"], "max_score": AGWI_MAX_SCORE, "grade": stats["agwi_grade"],
        "grade_color": stats["agwi_color"], "kd": stats["kd"], "win_rate": stats["win_rate"],
        "wins": stats["wins"], "losses": n - stats["wins"], "hs": stats["hs_percent"],
        "adr": stats["adr"], "acs": stats["acs"], "sample": sample,
        "agents": [(a, AGENT_KOREAN_NAMES.get(a, a), c) for a, c in stats.get("agents_ranked") or []],
        "position": stats.get("top_position"),
        "recent": stats.get("recent") or [],
    }


def build_detail_embed(
    닉네임: str, 태그: str, stats: dict, comp_count: int, used_fallback: bool,
    mode: str = MODE_AUTO,
) -> discord.Embed:
    """'자세히 보기' 버튼을 눌렀을 때 계산에 쓰인 원본 수치를 보여줘요."""
    n = stats["matches_counted"]
    unrated_only = mode == MODE_UNRATED
    embed = discord.Embed(
        title=f"📎 {닉네임}#{태그} 상세 수치 (최근 {'일반전 ' if unrated_only else ''}{n}경기 합산)",
        color=stats["agwi_color"],
    )
    if unrated_only:
        embed.add_field(name="표본 구성", value=f"일반전 {n}경기 (일반전만 조회)", inline=False)
    elif used_fallback:
        embed.add_field(
            name="표본 구성",
            value=f"경쟁전 {comp_count}경기 + 일반전 {n - comp_count}경기 (경쟁전 표본 부족으로 일반전 보충)",
            inline=False,
        )
    embed.add_field(
        name="킬 / 데스 / 어시스트",
        value=f"{stats['kills']} / {stats['deaths']} / {stats['assists']}",
        inline=False,
    )
    embed.add_field(
        name="헤드샷 / 바디샷 / 레그샷",
        value=f"{stats['headshots']} / {stats['bodyshots']} / {stats['legshots']}",
        inline=False,
    )
    embed.add_field(name="총 가한 피해량", value=f"{stats['damage_made']:,}", inline=True)
    embed.add_field(name="총 전투 점수(Score)", value=f"{stats['score']:,}", inline=True)
    embed.add_field(name="총 플레이한 라운드 수", value=str(stats["total_rounds"]), inline=True)
    embed.add_field(name="승 / 패", value=f"{stats['wins']}승 {n - stats['wins']}패", inline=True)
    if stats.get("position_counts"):
        position_breakdown = " / ".join(
            f"{pos} {count}경기"
            for pos, count in sorted(stats["position_counts"].items(), key=lambda item: item[1], reverse=True)
        )
        embed.add_field(name="포지션별 플레이 횟수", value=position_breakdown, inline=False)
    embed.add_field(
        name="계산식",
        value=(
            "KD = 총 킬 ÷ 총 데스\n"
            "승률 = 승 ÷ 총 경기 수 × 100\n"
            "HS% = 헤드샷 ÷ (헤드샷+바디샷+레그샷) × 100\n"
            "ADR = 총 가한 피해량 ÷ 총 라운드 수\n"
            "ACS = 총 전투 점수 ÷ 총 라운드 수 (라이엇 공식 스탯)"
        ),
        inline=False,
    )

    kd_contrib = (stats["kd"] - 1.0) * AGWI_KD_WEIGHT
    adr_contrib = (stats["adr"] - 130.0) * AGWI_ADR_WEIGHT
    hs_contrib = (stats["hs_percent"] - 20.0) * AGWI_HS_WEIGHT
    wr_contrib = (stats["win_rate"] - 50.0) * AGWI_WINRATE_WEIGHT
    performance_delta = kd_contrib + adr_contrib + hs_contrib + wr_contrib
    tier_multiplier = stats.get("tier_multiplier")

    lines = [
        f"KD {stats['kd']:.2f} → ({stats['kd']:.2f} − 1.0) × {AGWI_KD_WEIGHT:.0f} = {kd_contrib:+.0f}점",
        f"ADR {stats['adr']:.0f} → ({stats['adr']:.0f} − 130) × {AGWI_ADR_WEIGHT:.0f} = {adr_contrib:+.0f}점",
        f"HS% {stats['hs_percent']:.1f}% → ({stats['hs_percent']:.1f} − 20) × {AGWI_HS_WEIGHT:.0f} = {hs_contrib:+.0f}점",
        f"승률 {stats['win_rate']:.1f}% → ({stats['win_rate']:.1f} − 50) × {AGWI_WINRATE_WEIGHT:.0f} = {wr_contrib:+.0f}점",
        "─────────────",
        f"성과 합계 = {performance_delta:+.0f}점",
    ]
    if tier_multiplier is not None:
        applied = performance_delta * tier_multiplier
        lines.append(f"티어 배수 = **×{tier_multiplier:.2f}** (실버3·0RR 기준 1.00배)")
        lines.append(f"반영값 = {performance_delta:+.0f} × {tier_multiplier:.2f} = {applied:+.0f}점")
    else:
        lines.append("티어 배수 = 정보 없음 (×1.00배로 계산됨)")
    lines.append(f"─────────────\n합계 = 기준점 {AGWI_BASELINE:.0f} + 반영값 = **{stats['agwi_score']:.0f}점** (0~{AGWI_MAX_SCORE:.0f} 범위로 제한)")

    embed.add_field(
        name="😈 악귀 스코어 상세 계산",
        value="\n".join(lines),
        inline=False,
    )
    embed.add_field(
        name="티어 배수 안내",
        value=(
            "배수 = 1.08 ^ (N − 9 + RR/100) · 실버3(0RR) = 1.00배 기준점\n"
            "N: 아이언1=1 ~ 레디언트=25 (단계별 인덱스) · 레디언트는 RR 100 초과도 그대로 반영돼요."
        ),
        inline=False,
    )
    if unrated_only:
        # 요약 화면에서 상위 %를 안 보여줬으니, 그 표본 이야기를 여기서 꺼내면 헷갈려요.
        embed.set_footer(text="일반전만 조회한 기록은 상위 % 표본과 주간 악귀력에 넣지 않아요")
    else:
        sample_size = get_sample_size()
        embed.set_footer(text=f"상위 % 비교 표본: 이 봇에서 /전적을 조회한 {sample_size}명 기준")
    return embed


class RankDetailView(discord.ui.View):
    """'자세히 보기'·'AI 피드백' 버튼. 둘 다 누른 사람에게만(ephemeral) 보여줘요."""

    def __init__(
        self, 닉네임: str, 태그: str, stats: dict, comp_count: int, used_fallback: bool,
        mode: str = MODE_AUTO, tier_name: str = "정보 없음",
    ):
        super().__init__(timeout=300)
        self.닉네임 = 닉네임
        self.태그 = 태그
        self.stats = stats
        self.comp_count = comp_count
        self.used_fallback = used_fallback
        self.mode = mode
        self.tier_name = tier_name

    # 🎯 AI 피드백(2026-12-14 사용자 요청 "누르면 그때 나오게"). 전엔 `/전적`마다 한 줄 평을 만들어
    #    붙였어요 — 안 읽는 사람 몫까지 매번 AI를 불렀어요. 이제 누른 사람에게만 만들어 보여줘요.
    #    같은 전적이면 `valorant_coach`의 캐시가 받아서 여러 번 눌러도 한 번만 과금돼요.
    @discord.ui.button(label="🎯 AI 피드백", style=discord.ButtonStyle.primary)
    async def show_coach(self, interaction: discord.Interaction, button: discord.ui.Button):
        if (self.stats.get("matches_counted") or 0) < 3:
            await interaction.response.send_message(
                "경기가 3판보다 적으면 피드백을 만들지 않아요. (운을 실력으로 읽게 돼요)", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        note = await valorant_coach.coach(self.stats, self.tier_name)
        if not note:
            await interaction.followup.send("지금은 피드백을 만들 수 없어요. 잠시 뒤에 다시 눌러 주세요.", ephemeral=True)
            return
        embed = discord.Embed(title=f"🎯 {self.닉네임}#{self.태그} AI 피드백", description=note, color=0xFF4655)
        embed.set_footer(text=f"최근 {self.stats.get('matches_counted')}경기 숫자로 만든 조언이에요 · AI라 틀릴 수 있어요")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @discord.ui.button(label="📊 자세히 보기", style=discord.ButtonStyle.secondary)
    async def show_detail(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = build_detail_embed(
            self.닉네임, self.태그, self.stats, self.comp_count, self.used_fallback, mode=self.mode
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # 🎯 랭크 목표(2026-12-15): 계정 주인은 목표를 정하고, 다른 사람은 그 계정 주인이 정한 목표를 보기만 해요.
    @discord.ui.button(label="🎯 랭크 목표", style=discord.ButtonStyle.secondary)
    async def show_goal(self, interaction: discord.Interaction, button: discord.ui.Button):
        riot = match_store.riot_key(self.닉네임, self.태그)
        acc = riot_account_store.get_account(interaction.user.id)
        owner = bool(acc) and match_store.riot_key(*acc) == riot
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if owner:
                uid = interaction.user.id
            else:
                doc = await asyncio.to_thread(rank_goal._goals.find_one, {"riot": riot}, {"_id": 1})
                if not doc:
                    await interaction.followup.send(
                        f"**{self.닉네임}#{self.태그}** 님은 아직 랭크 목표를 정하지 않았어요.\n"
                        "-# 목표는 라이엇 계정을 등록한 본인만 `/전적` → 🎯 랭크 목표에서 정할 수 있어요.",
                        ephemeral=True)
                    return
                uid = int(doc["_id"])
            embed, view = await goal_screen(uid, riot, self.tier_name, editable=owner)
        except Exception:  # noqa: BLE001
            log.warning("🎯 랭크 목표 화면 실패 (%s)", riot, exc_info=True)
            await interaction.followup.send("지금은 불러올 수 없어요. 잠시 뒤에 다시 눌러 주세요.", ephemeral=True)
            return
        await interaction.followup.send(embed=embed, view=view or discord.utils.MISSING, ephemeral=True)

    # 📊 더 보기(2026-12-14 "나머지 기능들도 전부"): 저장된 30일 경기로 만드는 추가 통계(`utils/stat_extras.py`,
    #    `utils/death_heatmap.py`). 전부 누른 사람에게만 보이고 HenrikDev 호출 0회. 🙊 매너는 **계정 주인만**.
    @discord.ui.select(placeholder="📊 더 보기 — 시간대 · 천적 · 스킬 · 히트맵 · 매너", options=[
        discord.SelectOption(label="시간대별 승률", value="hours", emoji="⏰", description="새벽·오전·오후·저녁 중 언제 잘하나"),
        discord.SelectOption(label="천적·먹잇감", value="rivals", emoji="⚔️", description="여러 판 만난 상대 중 가장 많이 잡고 잡힌 사람"),
        discord.SelectOption(label="스킬 사용", value="skills", emoji="✨", description="라운드당 스킬·궁을 같은 요원 평균과 비교"),
        discord.SelectOption(label="데스 히트맵", value="heatmap", emoji="🗺️", description="맵에서 자주 죽는 위치"),
        discord.SelectOption(label="매너 기록 (본인만)", value="manner", emoji="🙊", description="팀킬·아군 피해·AFK — 계정 주인만 볼 수 있어요"),
    ], row=1)
    async def more(self, interaction: discord.Interaction, select: discord.ui.Select):
        choice = select.values[0]
        unrated = self.mode == MODE_UNRATED
        mode_label = "일반전" if unrated else "경쟁전"
        if choice == "manner":
            acc = riot_account_store.get_account(interaction.user.id)
            if not acc or match_store.riot_key(*acc) != match_store.riot_key(self.닉네임, self.태그):
                await interaction.response.send_message(
                    "🙊 매너 기록은 **이 라이엇 계정을 등록한 본인만** 볼 수 있어요.", ephemeral=True)
                return
        await interaction.response.defer(ephemeral=True, thinking=True)
        rid = f"{self.닉네임}#{self.태그}"
        try:
            if choice == "heatmap":
                await self._send_heatmap(interaction, unrated)
                return
            matches = await stat_extras.load(self.닉네임, self.태그, unrated_only=unrated,
                                             details=choice in ("rivals", "manner"))
            if choice == "hours":
                title, body = "⏰ 시간대별 승률", stat_extras.hour_text(stat_extras.hour_rows(matches, self.닉네임, self.태그))
            elif choice == "rivals":
                title, body = "⚔️ 천적·먹잇감", stat_extras.rivals_text(stat_extras.rivals(matches, self.닉네임, self.태그))
            elif choice == "skills":
                title, body = "✨ 스킬 사용", stat_extras.skill_text(
                    stat_extras.skill_rows(matches, self.닉네임, self.태그), await stat_extras.agent_baseline())
            else:
                title, body = "🙊 매너 기록 (나만 보여요)", stat_extras.manner_text(
                    stat_extras.manner(matches, self.닉네임, self.태그))
        except Exception:  # noqa: BLE001
            log.warning("📊 더 보기 실패 (%s, %s)", rid, choice, exc_info=True)
            await interaction.followup.send("지금은 불러올 수 없어요. 잠시 뒤에 다시 해 주세요.", ephemeral=True)
            return
        if not body:
            await interaction.followup.send(
                f"아직 보여줄 만큼 저장된 {mode_label}이 없어요. 경기를 더 하면 채워져요! (최근 30일 기준)", ephemeral=True)
            return
        embed = discord.Embed(title=f"{title} · {rid}", description=body, color=0x5865F2)
        embed.set_footer(text=f"최근 30일 {mode_label} {len(matches)}판 (봇에 저장된 경기)")
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _send_heatmap(self, interaction: discord.Interaction, unrated: bool, map_key: str | None = None):
        matches = await stat_extras.load(self.닉네임, self.태그, unrated_only=unrated, details=True)
        by_map = {k: v for k, v in death_heatmap.deaths_by_map(matches, self.닉네임, self.태그).items()
                  if len(v) >= death_heatmap.MIN_DEATHS}
        if not by_map:
            await interaction.followup.send(
                f"한 맵에서 {death_heatmap.MIN_DEATHS}번 넘게 죽은 기록이 아직 없어요. 경기를 더 하면 채워져요!",
                ephemeral=True)
            return
        order = sorted(by_map, key=lambda k: len(by_map[k]), reverse=True)
        key = map_key if map_key in by_map else order[0]
        rid = f"{self.닉네임}#{self.태그}"
        async with aiohttp.ClientSession() as session:
            made = await death_heatmap.make(session, key, by_map[key], rid)
        if made is None:
            await interaction.followup.send("이 맵은 아직 미니맵 그림이 없어요.", ephemeral=True)
            return
        png, spots = made
        embed = discord.Embed(title=f"🗺️ 데스 히트맵 · {rid}", color=0xFF4655)
        if spots:
            embed.description = "가장 많이 죽은 곳: " + " · ".join(f"**{n}** {c}번" for n, c in spots)
        embed.set_image(url="attachment://heatmap.png")
        embed.set_footer(text="빨갈수록 자주 죽은 곳 · 최근 30일 저장된 경기")
        view = None
        if len(order) > 1:
            view = HeatmapMapView(self, unrated, [(k, len(by_map[k])) for k in order[:25]])
        await interaction.followup.send(embed=embed, file=discord.File(io.BytesIO(png), filename="heatmap.png"),
                                        view=view or discord.utils.MISSING, ephemeral=True)


async def goal_screen(uid: int, riot: str, tier_hint: str = "", editable: bool = False):
    """🎯 랭크 목표 화면 (임베드, 고르기 View|None)."""
    doc, cur, trend = await rank_goal.view_data(uid)
    if cur is None:
        cur = await rank_goal.current(riot)
    if cur is None:
        idx = tier_roles.tier_index_of(parse_korean_tier(tier_hint) or "")
        if idx:
            cur = {"index": idx, "rr": 0, "at": None}
    embed = discord.Embed(title=f"🎯 랭크 목표 · {riot.split('#')[0]}", color=0xFF4655)
    if doc and doc.get("riot") == riot:
        p = rank_goal.progress(doc, cur, trend)
        embed.description = rank_goal.text(p, trend)
        embed.set_footer(text="봇에 저장된 경쟁전 RR 기록으로 계산해요 · 불멸 1까지 정할 수 있어요")
    else:
        embed.description = ("아직 목표가 없어요. 아래에서 **목표 티어**를 고르면 몇 RR·몇 판 남았는지 계산해 드려요."
                             if editable else "아직 목표가 없어요.")
        if cur:
            embed.description += f"\n📍 지금: **{rank_goal.tier_name(cur['index'])}** · {cur['rr']} RR"
    if not editable:
        return embed, None
    if cur and cur["index"] >= rank_goal.MAX_GOAL:
        embed.add_field(name="ℹ️", value="불멸부터는 RR이 순위로 갈려서 목표 트래커가 계산할 수 없어요.", inline=False)
        return embed, None
    options = rank_goal.goal_options(cur["index"] if cur else None)
    return embed, (GoalSetView(uid, riot, tier_hint, options, has_goal=bool(doc)) if options else None)


class GoalSetView(discord.ui.View):
    """🎯 목표 티어 고르기 · 목표 지우기 (계정 주인에게만 보이는 메시지)."""

    def __init__(self, uid: int, riot: str, tier_hint: str, options: list[int], has_goal: bool):
        super().__init__(timeout=300)
        self.uid, self.riot, self.tier_hint = uid, riot, tier_hint
        select = discord.ui.Select(
            placeholder="🎯 목표 티어 고르기" if not has_goal else "🎯 목표 바꾸기",
            options=[discord.SelectOption(label=rank_goal.tier_name(i), value=str(i)) for i in options])
        select.callback = self._pick
        self.add_item(select)
        if has_goal:
            clear = discord.ui.Button(label="목표 지우기", style=discord.ButtonStyle.danger, emoji="🗑️")
            clear.callback = self._clear
            self.add_item(clear)

    async def _pick(self, interaction: discord.Interaction):
        goal = int(interaction.data["values"][0])
        await interaction.response.defer()
        await rank_goal.set_goal(self.uid, self.riot, goal)
        embed, view = await goal_screen(self.uid, self.riot, self.tier_hint, editable=True)
        await interaction.edit_original_response(content=f"✅ 목표를 **{rank_goal.tier_name(goal)}**(으)로 정했어요!",
                                                 embed=embed, view=view)

    async def _clear(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await rank_goal.clear(self.uid)
        embed, view = await goal_screen(self.uid, self.riot, self.tier_hint, editable=True)
        await interaction.edit_original_response(content="🗑️ 목표를 지웠어요.", embed=embed, view=view)


class HeatmapMapView(discord.ui.View):
    """🗺️ 다른 맵 히트맵 고르기 (누른 사람에게만 보이는 메시지에 붙어요)."""

    def __init__(self, parent: "RankDetailView", unrated: bool, maps: list[tuple[str, int]]):
        super().__init__(timeout=300)
        self.parent, self.unrated = parent, unrated
        select = discord.ui.Select(placeholder="다른 맵 보기", options=[
            discord.SelectOption(label=f"{valorant_maps.to_korean(k.title()) or k} ({n}번 죽음)", value=k)
            for k, n in maps])
        select.callback = self._pick
        self.add_item(select)

    async def _pick(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await self.parent._send_heatmap(interaction, self.unrated, interaction.data["values"][0])
        except Exception:  # noqa: BLE001
            log.warning("🗺️ 히트맵 실패", exc_info=True)
            await interaction.followup.send("지금은 그릴 수 없어요. 잠시 뒤에 다시 해 주세요.", ephemeral=True)


class Rank(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.session: Optional[aiohttp.ClientSession] = None
        self.tier_icons: dict[int, str] = {}
        # 띄워두고 안 기다리는 태스크(전적 시간 기록)가 GC로 사라지지 않게 잡아둬요.
        self._bg_tasks: set[asyncio.Task] = set()

    @staticmethod
    async def _slow_notice(reply, done: asyncio.Event, delay: Optional[float] = None):
        """조회가 `delay`초(기본 SLOW_NOTICE_SECONDS) 안에 끝나면 아무것도 안 하고, 넘으면 안내를 띄워 그 메시지를 돌려줘요."""
        delay = SLOW_NOTICE_SECONDS if delay is None else delay
        try:
            await asyncio.wait_for(done.wait(), timeout=max(0.0, delay))
            return None
        except asyncio.TimeoutError:
            pass
        try:
            return await reply(
                "⏳ 지금 발로란트 전적 서버(HenrikDev)가 느려서 조회 중이에요. 조금만 기다려 주세요!\n"
                "-# 길면 15초쯤 걸릴 수 있어요. 다시 누르지 않아도 결과가 올라와요.",
                wait=True,
            )
        except discord.HTTPException as e:
            log.debug("느림 안내를 못 띄웠어요: %s", e)
            return None

    @staticmethod
    async def _end_slow_notice(done: asyncio.Event, task: asyncio.Task) -> bool:
        """조회가 끝났다고 알리고, 안내가 떠 있었으면 지워요. 안내가 떴었는지를 돌려줘요.
        여러 번 불러도 돼요(예외 경로에서 먼저 한 번, finally에서 또 한 번)."""
        done.set()
        # ⚠️ cancel하지 않고 기다려요 — 안내를 보내는 도중에 끊으면 메시지는 올라갔는데
        #    손잡이를 잃어서 못 지워요. 보내는 중이었다면 그 1초 남짓만 기다리면 돼요.
        notice = await task
        if getattr(task, "_akgui_ended", False):
            return notice is not None
        task._akgui_ended = True
        if notice is not None:
            try:
                await notice.delete()
            except discord.HTTPException:
                pass
        return notice is not None

    async def cog_load(self):
        # 요청마다 새로 세션을 만들면 매번 TCP/TLS 핸드셰이크 시간이 붙어요.
        # 코그가 로드될 때 세션을 하나만 만들어서 계속 재사용해요.
        timeout = aiohttp.ClientTimeout(total=15)  # 15초 넘게 응답이 없으면 그냥 실패 처리
        self.session = aiohttp.ClientSession(timeout=timeout)

        # 📦 HenrikDev에서 받아 오는 경기·랭크를 저장소에 쌓아요(2026-12-14, `utils/match_store.py`).
        #    미션 자동확인·내전·작전판이 받아 오는 것까지 **추가 호출 없이** 전부 모여요.
        henrik_api.add_response_sink(match_store.on_response)

        # 티어 아이콘 목록은 자주 안 바뀌니까 봇 켜질 때 한 번만 받아서 캐싱해둬요.
        self.tier_icons = await fetch_tier_icons(self.session)
        log.info(f"🖼️ 티어 아이콘 {len(self.tier_icons)}개를 불러왔어요.")

    async def cog_unload(self):
        henrik_api.remove_response_sink(match_store.on_response)
        if self.session is not None:
            await self.session.close()

    @app_commands.command(name="전적", description="발로란트 전적을 조회합니다. 닉네임/태그를 비우면 등록된 내 계정으로 조회돼요.")
    @app_commands.describe(
        닉네임="라이엇 아이디 (# 앞부분). 비우면 등록된 내 계정을 사용해요.",
        태그="태그 (# 뒷부분). 비우면 등록된 내 계정을 사용해요.",
        지역="계정 지역 (기본값: kr)",
        경기수=f"통계에 반영할 총 경기 수 (기본값: {DEFAULT_MATCH_COUNT}, 경쟁전 우선하고 부족하면 일반전으로 채워요, 최대 20)",
        모드="어떤 경기로 볼지 (기본: 경쟁전 우선). '일반전만'을 고르면 일반전 기록만 모아서 보여줘요.",
    )
    @app_commands.choices(
        지역=[app_commands.Choice(name=r, value=r) for r in REGION_CHOICES],
        모드=MODE_CHOICES,
    )
    @restrict_to_channel("tier_lookup")
    async def rank(
        self,
        interaction: discord.Interaction,
        닉네임: Optional[str] = None,
        태그: Optional[str] = None,
        지역: Optional[app_commands.Choice[str]] = None,
        경기수: Optional[app_commands.Range[int, 1, 20]] = None,
        모드: Optional[app_commands.Choice[str]] = None,
    ):
        await interaction.response.defer()
        shown = await self.send_rank_report(
            interaction, 닉네임, 태그, 지역, 경기수,
            mode=모드.value if 모드 else MODE_AUTO,
        )
        # 🎯 '전적 확인' 미션은 **리포트가 실제로 나간 뒤**에만 올려요(2026-11-22).
        #    전엔 명령어만 끝나면 깨져서, 계정 미등록·조회 실패 안내만 봐도 코인이 들어왔어요.
        # ⚠️ `/프로필`의 🎯 버튼은 안 올려요 — 미션 문구가 "`/전적`으로"라서요.
        # ⚠️ 함수 안에서 import해요 — `cogs.mission`이 이 모듈을 import해서 순환이 생겨요.
        if shown:
            from cogs import mission
            await mission.on_action(interaction.user.id, "use_rank", interaction, interaction.user)

    # ------------------------------------------------------------------
    # 📦 저장된 기록 (2026-12-14)
    # ------------------------------------------------------------------
    @staticmethod
    async def _load_stored(닉네임: str, 태그: str, match_count: int, unrated_only: bool) -> Optional[dict]:
        """저장소에서 이 계정의 기록을 꺼내 **리포트 재료 모양**으로 돌려줘요. 보여줄 게 없으면 None.

        `{"mmr_data": {...}, "comp": [...], "normal": [...], "last_at": datetime}`
        🚨 경기가 하나도 없으면 None이에요 — 티어만 있는 상태로 "기록을 찾지 못했어요"를 띄우면
        경기를 안 한 사람처럼 보여요."""
        stored = await match_store.load_for_report(닉네임, 태그, match_count)
        if not stored:
            return None
        comp = [] if unrated_only else (stored.get("competitive") or [])
        normal = stored.get("unrated") or []
        if not comp and not normal:
            return None
        mmr_doc = stored.get("mmr") or {}
        if isinstance(mmr_doc.get("current"), dict):
            mmr_data = {"current": mmr_doc["current"], "peak": mmr_doc.get("peak")}
        else:
            # 랭크 정보를 한 번도 못 받아 둔 계정이면, 가장 최근 경쟁전에서 그 판 티어라도 꺼내요(RR은 몰라요).
            mmr_data = _tier_from_matches(stored.get("competitive") or [], 닉네임, 태그)
        return {"mmr_data": mmr_data, "comp": comp, "normal": normal, "last_at": stored.get("last_at")}

    async def _build_report(
        self,
        interaction: discord.Interaction,
        닉네임: str,
        태그: str,
        *,
        mode: str,
        match_count: int,
        mmr_data: dict,
        comp_matches: list,
        normal_matches: list,
        fresh: bool,
        is_self_query: bool,
        note: Optional[str] = None,
    ) -> dict:
        """재료(랭크·경쟁전·일반전 목록)로 리포트를 만들어 `reply`/`edit`에 넘길 kwargs를 돌려줘요.

        🚨 **`fresh=False`(저장된 기록)면 아무것도 저장하지 않아요** — 티어·포지션 역할, 상위 % 표본,
        주간 악귀력, AI 한 줄 평 전부 건너뛰어요. 옛 기록으로 역할이 되돌아가거나, 같은 판이
        악귀력에 두 번 들어가면 안 되니까요. 보여주기만 해요.
        `note`는 리포트 맨 위에 붙는 안내예요(저장된 기록이라는 것 등)."""
        unrated_only = mode == MODE_UNRATED
        current = mmr_data.get("current") or {}
        tier = current.get("tier") or {}
        tier_name = tier.get("name") or "정보 없음"
        tier_id = tier.get("id")
        rr = current.get("rr")
        footer = None if fresh else STORED_FOOTER

        # ---- 티어 역할 자동 동기화 ----
        # 등록된 본인 계정을 조회한 경우에만: 역할이 없으면 새로 부여, 있는데 다르면 교체, 이미 맞으면 그대로 둬요.
        role_sync_note = None
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        korean_tier = parse_korean_tier(tier_name)

        if fresh and is_self_query and member is not None and korean_tier is not None:
            # 새로 역할을 만들 때 이미지 아이콘으로 쓰려고, 티어 아이콘을 미리 다운로드해둬요.
            # (이미 있는 역할을 재사용하는 경우엔 안 쓰이지만, 매번 새로 판별하기보단 그냥 가볍게 받아둬요)
            icon_bytes = None
            icon_url = self.tier_icons.get(tier_id) if tier_id is not None else None
            if icon_url:
                try:
                    async with self.session.get(icon_url) as icon_resp:
                        if icon_resp.status == 200:
                            icon_bytes = await icon_resp.read()
                except Exception as error:  # noqa: BLE001
                    log.warning(f"⚠️ 티어 아이콘 이미지를 다운로드하지 못했어요: {error}")

            try:
                sync_result = await sync_tier_role(member, korean_tier, icon_bytes=icon_bytes)
                if sync_result["status"] == "new":
                    role_sync_note = f"🏷️ 티어 역할을 **{sync_result['role'].name}**(으)로 새로 부여했어요."
                elif sync_result["status"] == "updated":
                    role_sync_note = (
                        f"🔄 티어 역할을 **{sync_result['previous']} → {sync_result['role'].name}**(으)로 갱신했어요."
                    )
                elif sync_result["status"] == "cleaned":
                    removed = " · ".join(sync_result.get("removed") or [])
                    role_sync_note = (
                        f"🧹 티어 역할은 **{sync_result['role'].name}** 그대로예요. "
                        f"같이 달려 있던 옛 역할({removed})은 치웠어요."
                    )
                # status가 "unchanged"면 이미 맞는 상태라 별도 안내 없이 넘어가요.
            except discord.Forbidden:
                role_sync_note = "⚠️ 봇에게 역할 관리 권한이 없어서 티어 역할을 갱신하지 못했어요."

        if unrated_only:
            # 🎮 일반전만: 경쟁전을 한 판도 안 섞어요. 저활동 보정(`LOW_ACTIVITY_TARGET`)도
            #    안 해요 — 그건 "경쟁전이 적을 때 일반전을 얼마나 섞을지"를 정하는 장치예요.
            stats = aggregate_match_stats(
                normal_matches[:match_count], 닉네임, 태그, tier_id=tier_id, rr=rr
            )
            comp_count, used_fallback, effective_target = 0, False, match_count
            used_matches = normal_matches[:match_count]
        else:
            comp_stats = aggregate_match_stats(comp_matches, 닉네임, 태그, tier_id=tier_id, rr=rr)
            comp_count = comp_stats["matches_counted"] if comp_stats else 0

            stats = comp_stats
            used_fallback = False
            used_matches = comp_matches

            # 경쟁전 자체가 적은 "저활동 계정"이면, 목표치를 낮춰서(최소 LOW_ACTIVITY_TARGET) 일반전 반영량을 줄여요.
            effective_target = match_count
            if comp_count < LOW_ACTIVITY_TARGET:
                effective_target = min(match_count, LOW_ACTIVITY_TARGET)

            # 경쟁전만으로 목표 경기 수를 못 채우면, 이미 받아둔 일반전 중 부족한 만큼만 합쳐요.
            if comp_count < effective_target:
                remaining = effective_target - comp_count
                combined_matches = comp_matches + normal_matches[:remaining]
                combined_stats = aggregate_match_stats(combined_matches, 닉네임, 태그, tier_id=tier_id, rr=rr)
                if combined_stats is not None and combined_stats["matches_counted"] > comp_count:
                    stats = combined_stats
                    used_fallback = True
                    used_matches = combined_matches

        if stats is None:
            embed = discord.Embed(
                title=f"🎮 [{닉네임}#{태그}] 님의 발로란트 {'일반전 ' if unrated_only else ''}전적 리포트",
                description=_with_note(
                    note,
                    f"🏆 현재 티어: **{tier_name}**" + (f" ({rr} RR)" if rr is not None else "") + "\n\n"
                    + (
                        "최근 **일반전** 기록을 찾지 못했어요. (일반전을 안 했거나 기록이 비공개일 수 있어요)"
                        if unrated_only else
                        "최근 경기 기록을 찾지 못했어요. (경기 기록이 없거나 비공개일 수 있어요)"
                    ),
                ),
                color=0xFF4655,
            )
            if tier_id is not None and tier_id in self.tier_icons:
                embed.set_thumbnail(url=self.tier_icons[tier_id])
            if role_sync_note:
                embed.add_field(name="티어 역할", value=role_sync_note, inline=False)
            embed.set_footer(text=footer or "출처: HenrikDev API (비공식)")
            return {"embed": embed}

        # "상위 %" 계산용으로 이번 조회 결과를 저장해둬요.
        # 🎮 일반전만 본 기록은 안 넣어요 — 표본은 닉네임당 한 줄이라, 넣으면 그 사람의
        #    기록이 일반전 숫자로 덮어써지고 남들의 상위 %까지 틀어져요.
        if fresh and not unrated_only:
            record_stats(f"{닉네임}#{태그}", stats["kd"], stats["agwi_score"])

        # 주간 악귀력(프로필 카드 · 주간 랭킹용) 스냅샷이에요.
        #
        # **본인 계정을 조회했을 때만** 적어요. 남의 계정을 대신 조회한 걸 그 사람 기록으로
        # 넣으면 안 되고, 조회한 사람 기록으로 넣으면 더더욱 안 되니까요.
        # 같은 주에 여러 번 돌리면 가장 높은 점수만 남아요(agwi_weekly_store 설명 참고).
        # 🎮 그래서 일반전만 본 기록은 안 넣어요. "가장 높은 점수만 남는다"와 겹치면
        #    일반전으로 점수를 끌어올려 주간 랭킹에 올리는 길이 생겨요.
        if fresh and is_self_query and not unrated_only:
            await agwi_weekly_store.record(
                interaction.user.id,
                stats["agwi_score"],
                stats["agwi_grade"],
                f"{닉네임}#{태그}",
                # 프로필 카드에 그대로 찍을 간략 전적이에요. 카드는 HenrikDev를 한 번도
                # 부르지 않으니(분당 30회를 서버 전체가 나눠 씀), 여기서 손에 들어온 값을
                # 같이 적어두는 게 유일한 통로예요.
                stats={
                    "kd": round(stats["kd"], 2),
                    "winRate": round(stats["win_rate"], 1),
                    "hs": round(stats["hs_percent"], 1),
                    "matches": stats["matches_counted"],
                    # 🎴 2026-11-24 프로필 카드 '발로란트 전적' 칸용 — 이미 계산된 값만 더 적어요.
                    "wins": stats.get("wins", 0),
                    "losses": max(0, stats["matches_counted"] - stats.get("wins", 0)),
                    "adr": round(stats.get("adr") or 0, 1),
                    "acs": round(stats.get("acs") or 0),
                    "tierId": stats.get("tier_id"),
                    "agents": [name for name, _ in (stats.get("agents_ranked") or [])][:3],
                    "recent": [bool(won) for won, _ in (stats.get("recent") or [])][:10],
                },
            )

        # ---- 포지션 역할 자동 동기화 ----
        # 티어 역할과 동일하게, 등록된 본인 계정을 조회한 경우에만 적용돼요.
        # 🎮 일반전만 볼 땐 건드리지 않아요. 경쟁전과 일반전에서 고르는 요원이 다른 사람은
        #    모드를 바꿔 조회할 때마다 역할이 왔다 갔다 하게 돼요.
        position_sync_note = None
        top_position = stats.get("top_position")

        if fresh and is_self_query and member is not None and top_position is not None and not unrated_only:
            try:
                pos_result = await sync_position_role(member, top_position)
                if pos_result["status"] == "new":
                    position_sync_note = f"🎯 포지션 역할을 **{pos_result['role'].name}**(으)로 새로 부여했어요."
                elif pos_result["status"] == "updated":
                    position_sync_note = (
                        f"🔀 포지션 역할을 **{pos_result['previous']} → {pos_result['role'].name}**(으)로 갱신했어요."
                    )
            except discord.Forbidden:
                position_sync_note = "⚠️ 봇에게 역할 관리 권한이 없어서 포지션 역할을 갱신하지 못했어요."

        # 📊 전적 카드 그림(2026-11-23). 그리면 글은 안내만 남기고, 못 그리면 예전 글 리포트 그대로.
        card = await stat_art.report_card(
            report_card_data(닉네임, 태그, tier_name, rr, tier_id, stats, comp_count, used_fallback, mode))
        embed = build_summary_embed(
            닉네임, 태그, tier_name, rr, stats, comp_count, used_fallback, effective_target, mode=mode,
            compact=card is not None,
        )
        if note:
            embed.description = _with_note(note, embed.description or "")
        if footer:
            embed.set_footer(text=footer)
        out: dict = {}
        if card is not None:
            out["file"] = discord.File(io.BytesIO(card), filename=REPORT_CARD_FILE)
            embed.set_image(url=f"attachment://{REPORT_CARD_FILE}")
        elif tier_id is not None and tier_id in self.tier_icons:
            embed.set_thumbnail(url=self.tier_icons[tier_id])

        # 🎯 AI 한 줄 평 (2026-10-18). 숫자를 "뭘 고치면 되는지"로 바꿔줘요.
        #
        # 🚨 **실패해도 전적은 그대로 나가야 해요.** `coach()`는 키가 없든 크레딧이
        #    떨어졌든 **None을 줄 뿐 예외를 안 올려요**(`utils/ai.py` 참고). 그래서
        #    여기선 if 하나면 충분하고, try로 감쌀 필요가 없어요.
        # 💰 전적이 그대로면 캐시가 받아서 호출이 안 일어나요(연타해도 한 번만 과금).
        # 📦 저장된 기록엔 안 붙여요 — 곧 새 기록으로 바뀌는 화면이라, 붙이면 한 번 조회에 두 번 과금돼요.
        # → 2026-12-14부터 🎯 'AI 피드백' 버튼으로 옮겼어요(`RankDetailView.show_coach`). 누를 때만 만들어요.

        # 🎬 플레이 스타일(2026-12-14): 위 집계에 쓴 **같은 경기들**의 킬·라운드 기록으로 첫 교전 승률·
        #    클러치·멀티킬·주력 무기를 보여줘요. HenrikDev에서 방금 받은 경기엔 킬 기록이 들어 있고,
        #    저장된 기록(요약만)은 `with_details`가 압축해 둔 상세를 붙여요. 호출 0회.
        #    무엇이 실패하든 이 칸만 빠지고 리포트는 그대로 나가요.
        try:
            detailed = used_matches if fresh else await match_store.with_details(used_matches)
            style = match_highlights.style_text(match_highlights.style_summary(detailed, 닉네임, 태그))
        except Exception:  # noqa: BLE001
            log.warning("🎬 플레이 스타일 계산 실패 (%s#%s)", 닉네임, 태그, exc_info=True)
            style = None
        # 🔫 무기 칭호(2026-12-14): 매일 06:00 계산해 둔 것(`utils/weapon_titles.py`)을 맨 위에. 호출 0회.
        try:
            title = weapon_titles.title_line(await weapon_titles.title_for_riot(닉네임, 태그))
        except Exception:  # noqa: BLE001
            title = None
        if title:
            style = f"{title}\n{style}" if style else title
        if style:
            embed.add_field(name="🎬 플레이 스타일", value=style, inline=False)

        # 📈 랭크 흐름(2026-12-14): 시즌 최고 티어(랭크 응답에 원래 있던 값) + 최근 경쟁전 RR 변화
        #    (경기 알림이 받아 둔 `val_rr`). 둘 다 호출 0회. 일반전만 볼 땐 안 붙여요.
        if not unrated_only:
            try:
                rr_hist = await match_store.recent_rr(닉네임, 태그, RR_TREND_GAMES)
            except Exception:  # noqa: BLE001
                rr_hist = []
            trend = rank_trend_text(mmr_data.get("peak"), rr_hist)
            if trend:
                embed.add_field(name="📈 랭크 흐름", value=trend, inline=False)

        # 🎭 요원별 성적(2026-12-14): 저장된 30일 같은 모드 경기로 요원마다 판·승률·K/D(`utils/stat_extras.py`).
        try:
            agents_txt = stat_extras.agent_text(stat_extras.agent_rows(
                await stat_extras.load(닉네임, 태그, unrated_only=unrated_only), 닉네임, 태그))
        except Exception:  # noqa: BLE001
            log.warning("🎭 요원별 칸 실패 (%s#%s)", 닉네임, 태그, exc_info=True)
            agents_txt = None
        if agents_txt:
            embed.add_field(name="🎭 요원별 (최근 30일)", value=agents_txt, inline=False)

        # 🗺️ 맵·공수(2026-12-14): 저장된 최근 30일 같은 모드 경기로 강한/약한 맵·공격/수비 라운드 승률
        #    (`utils/map_stats.py`). 호출 0회. 실패하면 이 칸만 빠져요.
        try:
            map_side = await map_stats.field_text(닉네임, 태그, unrated_only=unrated_only)
        except Exception:  # noqa: BLE001
            log.warning("🗺️ 맵·공수 칸 실패 (%s#%s)", 닉네임, 태그, exc_info=True)
            map_side = None
        if map_side:
            embed.add_field(name="🗺️ 맵·공수", value=map_side, inline=False)

        # 🤝 함께한 사람(2026-12-14): 같은 파티로 큐를 돌린 **서버 등록자** 상위 3명(`utils/duo_stats.py`).
        #    저장된 경기만 읽어요(호출 0회). 실패하면 이 칸만 빠져요.
        try:
            guild = getattr(interaction, "guild", None)
            members = {m.id for m in guild.members} if guild is not None else None
            mates = await duo_stats.partners(닉네임, 태그, duo_stats.registered_accounts(members))
            duo = duo_stats.partners_text(mates)
        except Exception:  # noqa: BLE001
            log.warning("🤝 함께한 사람 칸 실패 (%s#%s)", 닉네임, 태그, exc_info=True)
            duo = None
        if duo:
            embed.add_field(name="🤝 함께한 사람", value=duo, inline=False)
        if role_sync_note:
            embed.add_field(name="티어 역할", value=role_sync_note, inline=False)
        if position_sync_note:
            embed.add_field(name="포지션 역할", value=position_sync_note, inline=False)
        out["embed"] = embed
        out["view"] = RankDetailView(닉네임, 태그, stats, comp_count, used_fallback, mode=mode, tier_name=tier_name)
        return out

    async def send_rank_report(
        self,
        interaction: discord.Interaction,
        닉네임: Optional[str] = None,
        태그: Optional[str] = None,
        지역: Optional[app_commands.Choice[str]] = None,
        경기수: Optional[app_commands.Range[int, 1, 20]] = None,
        *,
        ephemeral: bool = False,
        mode: str = MODE_AUTO,
        subject: discord.abc.User | None = None,
    ) -> bool:
        """전적 리포트를 만들어 보내요. **리포트(임베드)가 나갔으면 True**, 안내·오류로 끝나면 None이에요
        (`/전적`이 미션을 올릴지 이걸로 정해요). `/전적` 명령과 **`/프로필` 카드의 🎯 버튼**이 같이 써요.

        원래 이 내용은 `/전적` 명령 본문에 통째로 들어 있었는데, 프로필에서도 같은 리포트를
        보여주게 되면서 갈라냈어요. 조회는 여기, 집계·역할 동기화·그림은 `_build_report`에 있어요.

        ⚠️ 부르기 전에 `interaction.response.defer()`가 끝나 있어야 해요(HenrikDev 왕복이
        3초를 자주 넘겨서, 이 함수는 전부 followup으로만 응답해요).

        ephemeral=True면 누른 사람에게만 보여요. 프로필 버튼이 이걸 써요 — `/전적`은 원래
        #전적검색에만 묶여 있는데, 카드는 아무 채널에서나 열리거든요. 본인에게만 보이면
        그 채널이 전적 리포트로 도배되지 않아요.

        mode=MODE_UNRATED면 일반전만 모아서 보여줘요. 🚨 그 기록은 **보여주기만** 하고
        상위 % 표본·주간 악귀력·포지션 역할에는 안 넣어요(이유는 `MODE_AUTO` 위 주석).

        📦 **저장된 기록으로 먼저 보여주기** (2026-12-14, `utils/match_store.py`):
          · HenrikDev가 `FRESH_BUDGET_SECONDS` 안에 오면 → 예전과 똑같이 새 기록으로 보여줘요.
          · 안 오면 → 저장된 기록이 있으면 **그걸 먼저** 보여주고, 새 기록이 오면 **같은 메시지를
            새 기록으로 바꿔요.** 끝내 실패하면 저장된 기록을 그대로 두고 "응답이 없다"고 적어요.
          · 금방 실패해도(429·5xx·시간 초과) 저장된 기록이 있으면 오류 대신 그걸 보여줘요.
          · 저장된 기록도 없으면 → 예전처럼 "느려서 조회 중" 안내를 띄우고 기다려요.
          · 🚨 404(계정 없음·랭크 정보 없음)는 저장된 기록으로 덮지 않아요 — 다시 해도 똑같은
            실패라, 옛 기록을 보여주면 문제가 가려져요."""
        unrated_only = mode == MODE_UNRATED
        # 🖱️ `subject` = **누구의 등록 계정을 볼지**(2026-12-09 우클릭 메뉴 '전적 보기').
        #    비우면 누른 사람 본인. 남을 볼 땐 `is_self_query`를 꺼서 역할·지역·주간 악귀력을
        #    **하나도 저장하지 않아요**(남이 눌렀는데 그 사람 역할이 바뀌면 안 되니까요).
        #    공개를 끈 사람인지는 부르는 쪽(context_menus)이 먼저 봐요.
        owner = subject or interaction.user
        viewing_other = owner.id != interaction.user.id
        # 이 함수 안의 followup.send는 전부 이 헬퍼를 거쳐요(ephemeral을 빠뜨리지 않으려고요).
        async def reply(*args, **kwargs):
            kwargs.setdefault("ephemeral", ephemeral)
            return await interaction.followup.send(*args, **kwargs)

        api_key = os.getenv("HENRIKDEV_API_KEY")
        if not api_key:
            await reply("HENRIKDEV_API_KEY가 설정되지 않았어요. .env 파일을 확인해주세요.")
            return

        # 계정을 등록 안 했으면 닉네임/태그를 입력했어도 일단 등록부터 유도해요.
        account = get_account(owner.id)
        if account is None and viewing_other:
            await reply(f"{owner.display_name}님은 아직 라이엇 계정을 등록하지 않았어요.", ephemeral=True)
            return
        if account is None:
            await reply(
                "아직 라이엇 계정이 등록되어 있지 않아요.\n"
                "먼저 `/티어 계정등록`으로 본인 계정을 등록해주세요! (등록 후엔 `/전적`만 입력해도 바로 조회돼요)",
                ephemeral=True,
            )
            return

        # 닉네임/태그를 안 적으면 등록해둔 본인 계정을 써요.
        if not 닉네임 or not 태그:
            닉네임, 태그 = account

        # 티어 역할 자동 갱신은 "본인이 등록해둔 계정"을 조회할 때만 적용돼요.
        # (안 그러면 남의 닉네임을 검색해서 그 사람 티어 역할을 그대로 받아가는 악용이 가능해져요)
        is_self_query = not viewing_other and is_matching_account(interaction.user.id, 닉네임, 태그)

        # 🌏 지역은 **고른 값 > 등록해둔 값 > 마지막 기본값(kr)** 순이에요.
        #
        # 🚨 예전엔 그냥 `"kr"`이었어요. 그래서 아시아(ap) 계정은 404
        #    (`No MMR data available for this user`)로 조용히 실패했고, `/프로필`의 🎯
        #    버튼처럼 **지역을 고를 수 없는 경로**에서는 아예 방법이 없었어요.
        region = 지역.value if 지역 else (
            riot_account_store.get_region(owner.id)
            or riot_account_store.DEFAULT_REGION
        )
        match_count = 경기수 or DEFAULT_MATCH_COUNT
        headers = {"Authorization": api_key}

        async def no_matches():
            return 200, {"data": []}

        async def fetch_all(region: str):
            return await asyncio.gather(
                fetch_current_mmr(self.session, headers, region, 닉네임, 태그),
                # 🎮 일반전만 볼 땐 경쟁전 목록을 **아예 안 불러요.** HenrikDev 분당 30회를 봇
                #    전체가 나눠 쓰는데, 안 쓸 걸 받아오면 한도만 깎여요(3회 → 2회).
                no_matches() if unrated_only else fetch_matches_by_mode(
                    self.session, headers, region, 닉네임, 태그, match_count, mode="competitive"
                ),
                fetch_matches_by_mode(self.session, headers, region, 닉네임, 태그, match_count, mode="unrated"),
            )

        async def fetch_fresh() -> dict:
            """HenrikDev에서 새로 받아 와요. 지역이 틀렸으면 한 번 고쳐서 다시 받아요."""
            nonlocal region
            _t0 = time.monotonic()
            # 티어 + 경쟁전 + 일반전 최근 경기를 전부 동시에 보내요.
            # 일반전은 경쟁전 표본이 부족할 때만 쓰지만, 그때 가서 순차로 한 번 더 요청하면
            # (HenrikDev 응답이 원래 느려서) 왕복이 하나 더 붙어 체감 속도가 크게 느려지길래
            # 필요 여부와 상관없이 항상 병렬로 미리 받아둬요.
            mmr, comp, normal = await fetch_all(region)
            _what = "티어+일반전" if unrated_only else "티어+경쟁전+일반전"
            log.info(
                f"⏱️ [{닉네임}#{태그}] {_what} 동시조회({region}): {time.monotonic() - _t0:.2f}초"
                f" (줄서기 {probe['queue_max_s']:.1f}s"
                + (f"[{probe['queue_why']} {probe['queue_at']}]" if probe["queue_why"] else "")
                + f"·429 {probe['r429']}회·최장왕복 {probe['api_max_s']:.1f}s)"
            )

            # 🌏 404면 **지역이 틀린 것**일 수 있어요(계정이 없는 게 아니라).
            # 그때만 지역을 한 번 알아보고, 다르면 다시 조회해요. 정상 경로에서는
            # 추가 호출이 0회예요 — 분당 30회를 봇 전체가 나눠 쓰거든요.
            if mmr[0] == 404:
                real_region, detect_status = await henrik_api.detect_region(
                    self.session, headers, 닉네임, 태그
                )
                if real_region and real_region != region:
                    log.info(f"🌏 [{닉네임}#{태그}] 지역이 {region}가 아니라 {real_region}이었어요. 다시 조회해요.")
                    region = real_region
                    mmr, comp, normal = await fetch_all(region)
                    # 본인 계정일 때만 저장해요 — 남의 닉네임을 검색해서 내 지역이
                    # 덮어써지면 안 되니까요(티어 역할 자동갱신과 같은 이유예요).
                    if is_self_query:
                        riot_account_store.set_region(interaction.user.id, region)
                elif detect_status == 404:
                    # 계정 자체가 없어요. 지역 문제가 아니라 오타·개명이에요.
                    return {"no_account": True}
            return {"mmr": mmr, "comp": comp, "normal": normal}

        # ⏱️ 2026-12-13 "/전적이 늘어졌다" — 원인은 봇이 아니라 HenrikDev(가끔 느림·분당 30회 한도)였어요.
        #   A) 한 번마다 걸린 시간과 **어디서 시간이 갔는지**(줄 서기·429·시간 초과·API 왕복)를
        #      `rank_timing`에 남겨요. 1주일 모아서 `scripts/report_rank_timing.py`로 판단해요.
        #   B) 오래 걸리면 저장된 기록을 먼저 보여주거나(📦), 없으면 "느려서 조회 중"을 띄웠다가 지워요.
        #      defer의 "생각 중…"만 10초 넘게 떠 있으면 봇이 죽은 줄 알거든요.
        # 🚨 계측기는 태스크를 띄우기 **전에** 걸어요 — 태스크가 그 순간의 컨텍스트를 복사해 가요.
        probe = henrik_api.start_probe()
        _t0 = time.monotonic()
        fresh_task = asyncio.create_task(fetch_fresh())
        timing = {"outcome": "error", "served": "none", "first_s": None, "fresh_s": None, "notice": False}

        def shown(how: str):
            timing["served"] = how
            if timing["first_s"] is None:
                timing["first_s"] = time.monotonic() - _t0

        try:
            stored = None           # 저장된 기록(리포트 재료) — 필요할 때만 읽어요
            stored_loaded = False
            stored_msg = None       # 저장된 기록으로 먼저 보낸 메시지 (새 기록이 오면 고쳐요)
            stored_sent = False
            fetch_done = asyncio.Event()
            slow_task = None

            async def stored_report(note: str) -> dict:
                return await self._build_report(
                    interaction, 닉네임, 태그, mode=mode, match_count=match_count,
                    mmr_data=stored["mmr_data"], comp_matches=stored["comp"], normal_matches=stored["normal"],
                    fresh=False, is_self_query=is_self_query, note=note,
                )

            done, _ = await asyncio.wait({fresh_task}, timeout=FRESH_BUDGET_SECONDS)
            if not done:
                # 📦 HenrikDev가 늦어요. 저장된 기록이 있으면 그걸 먼저 보여줘요.
                stored = await self._load_stored(닉네임, 태그, match_count, unrated_only)
                stored_loaded = True
                if stored is not None:
                    stored_msg = await reply(**await stored_report(_stored_note(stored["last_at"], waiting=True)),
                                             wait=True)
                    stored_sent = True
                    shown("stored")
                else:
                    # 저장된 것도 없으면 예전처럼 "느려서 조회 중" 안내를 띄우고 기다려요.
                    slow_task = asyncio.create_task(self._slow_notice(reply, fetch_done, delay=0))

            fresh = None
            try:
                fresh = await fresh_task
            except asyncio.TimeoutError:
                timing["outcome"] = "timeout"
            except Exception as error:  # noqa: BLE001
                log.exception("전적 조회 중 예외: %s", error)
                timing["outcome"] = "error"
            finally:
                timing["fresh_s"] = time.monotonic() - _t0
                henrik_api.stop_probe(probe)
                if slow_task is not None:
                    timing["notice"] = await self._end_slow_notice(fetch_done, slow_task)

            mmr_status = mmr_payload = comp_status = comp_payload = normal_status = normal_payload = None
            if fresh is not None and fresh.get("no_account"):
                timing["outcome"] = "no_account"
            elif fresh is not None:
                (mmr_status, mmr_payload) = fresh["mmr"]
                (comp_status, comp_payload) = fresh["comp"]
                (normal_status, normal_payload) = fresh["normal"]
                timing["outcome"] = {200: "ok", 404: "404", 429: "429"}.get(mmr_status, f"http_{mmr_status}")

            usable = (
                timing["outcome"] == "ok"
                and "data" in (mmr_payload or {})
                # 🎮 일반전만 볼 땐 일반전 목록이 **유일한 재료**예요. 못 받아왔는데 그냥 넘어가면
                #    "기록을 찾지 못했어요"가 떠서, 조회 실패가 "일반전을 안 한 사람"으로 보여요.
                #    (기본 모드는 한쪽을 못 받아도 다른 쪽으로 리포트가 나가서 이 검사가 없어요.)
                and (not unrated_only or normal_status == 200)
            )

            if usable:
                comp_matches = (comp_payload.get("data") or []) if comp_status == 200 else []
                normal_matches = (normal_payload.get("data") or []) if normal_status == 200 else []
                # 🪪 아이디를 바꾼 사람(2026-12-17): 경기 안엔 그 판 때 이름이 남아 있어서 이름으로는 '나'를
                #    못 찾아요("최근 경기 기록을 찾지 못했어요"). 랭크 응답의 puuid로 그 칸 이름을 맞춰요.
                my_puuid = ((mmr_payload["data"] or {}).get("account") or {}).get("puuid")
                comp_matches = await match_store.align_fetched(comp_matches, 닉네임, 태그, my_puuid)
                normal_matches = await match_store.align_fetched(normal_matches, 닉네임, 태그, my_puuid)
                report = await self._build_report(
                    interaction, 닉네임, 태그, mode=mode, match_count=match_count,
                    mmr_data=mmr_payload["data"] or {}, comp_matches=comp_matches, normal_matches=normal_matches,
                    fresh=True, is_self_query=is_self_query,
                )
                if stored_sent and await _edit_report(stored_msg, report):
                    shown("stored+fresh")
                else:
                    await reply(**report)
                    shown("fresh")
                return True

            # ---- 새 기록을 못 받았어요 ----
            # 🚨 404·계정 없음은 저장된 기록으로 덮지 않아요(다시 해도 똑같은 실패예요).
            transient = timing["outcome"] in ("timeout", "error", "429") or timing["outcome"].startswith("http_5") \
                or (timing["outcome"] == "ok" and unrated_only)   # 일반전 목록만 실패한 경우
            if stored_sent:
                # 저장된 기록은 이미 나갔어요. 안내만 "응답이 없다"로 바꿔요.
                await _edit_report(stored_msg, await stored_report(_stored_note(stored["last_at"], waiting=False)))
                shown("stored_only")
                return True
            if transient:
                if not stored_loaded:
                    stored = await self._load_stored(닉네임, 태그, match_count, unrated_only)
                if stored is not None:
                    await reply(**await stored_report(_stored_note(stored["last_at"], waiting=False)))
                    shown("stored_only")
                    return True

            # ---- 저장된 기록도 없어요: 예전 안내 그대로 ----
            if timing["outcome"] == "no_account":
                await reply(
                    f"❌ **{닉네임}#{태그}** 라는 라이엇 계정을 찾을 수 없어요.\n"
                    f"닉네임과 태그를 다시 확인해주세요. (태그는 `#` **뒷부분만** 적어요)"
                )
                return
            if timing["outcome"] == "timeout":
                await reply("HenrikDev API 응답이 너무 느려서 시간 초과됐어요. 잠시 후 다시 시도해주세요.")
                return
            if fresh is None:
                await reply("조회 중 오류가 발생했어요. 잠시 후 다시 시도해주세요.")
                return
            if mmr_status == 429:
                # 게이트웨이가 한 번 재시도하고도 막힌 경우예요. HenrikDev가 주는 영어 원문
                # ("Rate limit exceeded, please try again later...")을 그대로 보여주면
                # 뭘 어쩌라는 건지 알 수 없어서, 몇 초 뒤에 다시 하면 되는지로 안내해요.
                wait = henrik_api.retry_after_of(mmr_payload)
                await reply(
                    f"⏳ 지금 전적 조회 요청이 몰려서 잠시 막혔어요. **{wait}초쯤 뒤에** 다시 시도해주세요!\n"
                    f"(발로란트 전적 API가 분당 조회 횟수를 제한하고 있어요)"
                )
                return
            if mmr_status != 200 or "data" not in mmr_payload:
                errors = mmr_payload.get("errors") or [{}]
                message = errors[0].get("message", "조회에 실패했어요. 닉네임/태그/지역을 확인해주세요.")
                await reply(f"오류: {message}")
                return
            # 여기까지 왔으면 일반전만 보는데 일반전 목록을 못 받은 경우예요.
            if normal_status == 429:
                wait = henrik_api.retry_after_of(normal_payload)
                await reply(
                    f"⏳ 지금 전적 조회 요청이 몰려서 잠시 막혔어요. **{wait}초쯤 뒤에** 다시 시도해주세요!\n"
                    f"(발로란트 전적 API가 분당 조회 횟수를 제한하고 있어요)"
                )
            else:
                await reply("일반전 기록을 불러오지 못했어요. 잠시 후 다시 시도해주세요.")
            return
        finally:
            if not fresh_task.done():
                # 여기까지 와서 안 끝났다면 위에서 예외가 난 거예요. 받아 오던 건 그대로 두되(저장소에
                # 쌓이도록), 결과를 아무도 안 받으면 "Task exception was never retrieved"가 찍혀요.
                fresh_task.add_done_callback(lambda t: t.cancelled() or t.exception())
            # 기록은 기다리지 않아요 — DB가 느려도 리포트가 늦어지면 안 되니까요.
            _task = asyncio.create_task(rank_timing_store.record(
                user=owner.id,
                total_s=timing["fresh_s"] if timing["fresh_s"] is not None else time.monotonic() - _t0,
                probe=probe,
                outcome=timing["outcome"],
                region=region,
                source="menu" if viewing_other else ("profile" if ephemeral else "command"),
                slow_notice=timing["notice"],
                served=timing["served"],
                first_s=timing["first_s"],
            ))
            self._bg_tasks.add(_task)
            _task.add_done_callback(self._bg_tasks.discard)


STORED_FOOTER = "출처: 악귀봇 전적 저장소 (HenrikDev에서 받아 둔 기록) · 악귀 스코어는 자체 산출 지표예요"


RR_TREND_GAMES = 10     # 📈 최근 RR 변화를 몇 판까지
RR_TREND_MIN = 3        # 이보다 적게 쌓였으면 RR 줄은 빼요(최고 티어만)


def rank_trend_text(peak, rr_hist: list) -> Optional[str]:
    """📈 `/전적` '랭크 흐름' 칸. 보여줄 게 없으면 None.

    `peak`는 v3 mmr의 `peak`(`{"tier": {"id","name"}, "rr", "season": {"short"}}`),
    `rr_hist`는 `match_store.recent_rr` 결과(최신순, `change`)예요."""
    lines = []
    tier = (peak or {}).get("tier") if isinstance(peak, dict) else None
    if isinstance(tier, dict) and tier.get("name") and (tier.get("id") or 0) > 2:   # 0~2 = 배치 전
        name = parse_korean_tier(tier["name"]) or tier["name"]
        season = ((peak.get("season") or {}).get("short") or "").upper()
        lines.append(f"🏔️ 최고 티어 **{name}**" + (f" · {season}" if season else ""))
    changes = [int(h["change"]) for h in (rr_hist or []) if isinstance(h, dict) and h.get("change") is not None]
    if len(changes) >= RR_TREND_MIN:
        def fmt(c: int) -> str:
            return f"+{c}" if c > 0 else f"−{-c}" if c < 0 else "0"
        total = sum(changes)
        lines.append(f"{'📈' if total > 0 else '📉' if total < 0 else '➖'} 최근 {len(changes)}판 RR **{fmt(total)}**")
        lines.append("-# " + " · ".join(fmt(c) for c in changes) + "  (최신 → 예전)")
    return "\n".join(lines) or None


def _with_note(note: Optional[str], text: str) -> str:
    """안내를 리포트 **맨 위**에 붙여요(그림 카드일 땐 글이 거의 없어서 위에 둬야 보여요)."""
    text = (text or "").strip()
    if not note:
        return text
    return f"{note}\n\n{text}" if text else note


def _stored_note(last_at, *, waiting: bool) -> str:
    """📦 저장된 기록이라는 안내. `waiting`이면 새 기록을 기다리는 중, 아니면 못 받은 거예요."""
    when = ""
    if last_at is not None:
        when = f" (마지막 경기 {last_at.astimezone(_KST).strftime('%m/%d %H:%M')})"
    if waiting:
        return (f"📦 **저장된 기록**이에요{when}.\n"
                "-# 최신 경기를 불러오는 중이에요. 오면 이 메시지가 바뀌어요.")
    return (f"📦 **저장된 기록**이에요{when}.\n"
            "-# 지금 전적 서버(HenrikDev)가 응답하지 않아서, 그 뒤에 한 경기는 빠졌을 수 있어요.")


def _tier_from_matches(matches: list, name: str, tag: str) -> dict:
    """랭크 정보를 저장해 둔 적이 없을 때, 가장 최근 경쟁전에서 **그 판 티어**를 꺼내요(RR은 몰라요)."""
    for match in matches:
        for p in ((match.get("players") or {}).get("all_players") or []):
            if (p.get("name", "").lower() == name.lower() and p.get("tag", "").lower() == tag.lower()
                    and p.get("currenttier")):
                return {"current": {"tier": {"id": p.get("currenttier"),
                                             "name": p.get("currenttier_patched")}, "rr": None}}
    return {}


async def _edit_report(message, report: dict) -> bool:
    """먼저 보낸 메시지를 새 리포트로 바꿔요. 못 바꾸면 False(부르는 쪽이 새로 보내요)."""
    if message is None:
        return False
    file = report.get("file")
    try:
        await message.edit(
            embed=report["embed"],
            view=report.get("view"),
            # 🚨 그림을 **갈아 끼워요**. 안 넘기면 저장된 기록 그림이 그대로 남아요.
            attachments=[file] if file is not None else [],
        )
        return True
    except discord.HTTPException:
        log.warning("📦 저장된 기록 메시지를 새 기록으로 못 바꿨어요", exc_info=True)
        return False


async def setup(bot: commands.Bot):
    await bot.add_cog(Rank(bot))