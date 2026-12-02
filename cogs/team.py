"""
`/팀짜기` — 음성채널 인원(또는 `인원`에 직접 적은 사람들)을 두 팀으로 나눠요.

누구를 나눌지는 두 갈래예요:
  - `인원`을 비우면 **명령어를 쓴 사람이 들어가 있는 음성채널** 인원을 긁어와요(원래 방식).
  - `인원`에 `@`로 나열하면 **그 사람들로만** 짜요. 음성채널에 없어도 되고, 방에 관전자가
    섞여 있을 때 일부만 골라낼 수도 있어요. 서버 멤버만 받아요(parse_members).

예전엔 그냥 `random.shuffle`이었는데, 내전에서 실력이 한쪽으로 쏠리면 재미가 없어져서
**티어와 악귀 스코어를 근거로 균형을 맞추는 방식**을 기본으로 바꿨어요. 완전 랜덤도
버튼/옵션으로 그대로 쓸 수 있어요.

편성이 마음에 안 들면 **🔀 직접 조정** 버튼으로 손을 볼 수 있어요. 양쪽에서 한 명씩 고르면
맞교환하고, 한쪽만 고르면 그 사람만 반대편으로 옮겨요(ManualAdjustView). 바꾼 명단은
`_current`에 반영돼서 승리 보고도 **바꾼 뒤 명단**으로 기록돼요.

**👑 팀장** 버튼으로 양 팀의 팀장을 정할 수 있어요. 드롭다운으로 직접 고르거나 🎲 무작위로
뽑을 수 있고, 정하면 명단에서 그 사람 앞에 👑이 붙어요(CaptainPickView). 편성이 통째로
바뀌는 🔄/🎲는 팀장을 지우고, 🔀 직접 조정은 **팀장이 그 팀에 남아 있으면** 그대로 둬요.

**`/팀보기`** 는 그 서버에서 마지막으로 짠 편성을 다시 보여줘요. `/팀짜기` 메시지가 채팅에
묻혀버려도 볼 수 있어요. 명령어를 쓴 사람만이 아니라 **누구나** 볼 수 있어요.

## ⚠️ 버튼은 영속이에요 (2026-10-03)

예전에는 10분 타임아웃이 있는 보통 View였어요. 그래서 팀을 짜고 **게임에 들어가면 10분 만에
버튼이 전부 꺼졌고**(발로란트 한 판은 30~45분), 봇을 재시작하면 눌러도 '상호작용 실패'가 났어요.
경기가 끝나고 돌아오면 승리 보고를 누를 수가 없어서, **9/22 배포 이후 내전 경기가 한 건도
기록되지 못했어요**(운영 DB에 `scrim_matches` 컬렉션이 아예 없었어요).

지금은 `timeout=None` + 고정 custom_id + `bot.add_view`로 영속이에요. 대신 View가 상태를 들고
있을 수 없어서(봇이 재시작되면 사라져요), **누른 메시지의 id로 utils/team_store.py에서 상태를
읽고 써요**(`Session`). 🚨 그래서 `TeamSplitView`의 `self`에 편성·팀장·맵을 담아두면 안 돼요 —
봇 전체에 그 View 하나만 등록돼서 **모든 팀짜기 메시지가 같은 객체를 공유해요.**

점수의 출처(둘 다 이미 봇에 쌓여 있는 데이터예요. 새로 API를 부르지 않아요):
  - **티어 역할**: `/전적`을 본인 계정으로 돌리면 자동으로 붙어요(utils/tier_roles.py).
  - **악귀 스코어**: `/전적`이 계산해서 `data/rank_stats.json`에 남겨둔 값(utils/rank_stats_store.py).
    같은 티어 안에서 세부 보정으로만 써요(250점 = 1단계, 최대 ±3단계).
자세한 계산은 utils/team_balance.py에 있어요.
"""
import asyncio
import logging
import random
import re
from datetime import datetime

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils import (
    achievement_store,
    bet_store,
    rank_stats_store,
    riot_account_store,
    scrim_record_store,
    scrim_stats_fetch,
    team_balance,
    team_history,
    team_store,
    tier_roles,
    valorant_maps,
)
from utils.interaction_ack import ack
from utils.staff_check import restrict_to_staff
from utils.custom_emoji import akg_icon

log = logging.getLogger(__name__)

# 승리 보고 뒤에 뜨는 맵 드롭다운이 살아있는 시간이에요.
# (`/팀짜기` 본 메시지의 버튼은 **영속**이라 타임아웃이 없어요 — TeamSplitView 주석 참고)
MAP_FOLLOWUP_TIMEOUT = 900
# 미리 뽑아둘 후보 편성 수. '다시 섞기'를 누르면 이 안에서 다음 것을 보여줘요.
CANDIDATE_COUNT = 10
# '🔀 직접 조정'과 '👑 팀장' 창이 열려 있는 시간이에요. 고르고 누르는 데만 쓰니 짧아도 돼요.
MANUAL_TIMEOUT = 180
# 드롭다운 하나에 담을 수 있는 최대 항목 수(디스코드 제한).
SELECT_LIMIT = 25
# 이 차이 미만이면 "균형이 잘 맞는다"고 표시해요. (티어 단계 기준)
# ⚠️ 정의는 `team_balance`에 있어요 — 거기서 **같은 팀 반복 피하기의 허용 폭**을 재는 데
#    쓰이거든요. 두 곳에 숫자를 따로 두면 한쪽만 바꿔서 조용히 어긋나요.
GOOD_BALANCE = team_balance.GOOD_BALANCE
# 경기 기록(KDA)을 못 찾았을 때 다시 시도하기까지 기다리는 시간이에요.
# 경기가 라이엇 전적에 올라오는 데 시간이 걸려요. 상호작용 토큰이 15분이라 그보다 짧게 둬요.
STATS_RETRY_SECONDS = 150
# `인원`에 적은 멘션을 떼어낼 때 써요. `<@123>`과 `<@!123>` 둘 다 들어와요.
_MENTION_RE = re.compile(r"<@!?(\d+)>")


class MemberParseError(Exception):
    """`인원`에 적은 걸 서버 멤버로 못 바꿨을 때 띄울 안내문을 담아요."""


def parse_members(guild: discord.Guild, raw: str) -> list[discord.Member]:
    """`@가 @나 다람쥐` 같은 입력을 서버 멤버 목록으로 바꿔요.

    디스코드가 `@`를 자동완성해주면 `<@123>` 형태로 들어와서 id로 바로 찾을 수 있어요.
    자동완성을 안 쓰고 이름만 적는 사람도 있어서, 멘션이 아닌 토막은 표시이름/계정이름으로
    찾아봐요(대소문자 무시). **서버에 없는 사람은 받지 않아요** - 티어도 악귀 스코어도 없고
    내전 전적에도 남길 수 없어서, 조용히 평균으로 끼워넣는 대신 무엇을 못 찾았는지 알려줘요.

    순서는 적은 순서를 지키고, 같은 사람을 두 번 적으면 한 번만 넣어요.
    """
    found: list[discord.Member] = []
    seen: set[int] = set()
    unknown: list[str] = []

    # 멘션(`<@123>`, `<@!123>`)은 공백이 없지만, 이름은 공백을 품을 수 있어요(`최 강`).
    # 그래서 멘션을 먼저 떼어내고, 남은 덩어리를 쉼표로 끊어 이름으로 봐요.
    rest = _MENTION_RE.sub(lambda m: _consume(m, guild, found, seen, unknown), raw)
    for chunk in re.split(r"[,\n]+", rest):
        name = chunk.strip().lstrip("@").strip()
        if not name:
            continue
        member = _find_by_name(guild, name)
        if member is None:
            unknown.append(name)
        elif member.id not in seen:
            seen.add(member.id)
            found.append(member)

    if unknown:
        shown = ", ".join(f"`{u}`" for u in unknown[:5])
        if len(unknown) > 5:
            shown += f" 외 {len(unknown) - 5}개"
        raise MemberParseError(
            f"{shown} 은(는) 이 서버에서 못 찾았어요.\n"
            "`@`를 눌러 자동완성으로 고르면 확실해요. 이름이 여러 단어면 쉼표로 끊어주세요. "
            "(예: `@가 @나` 또는 `최 강, 생명체`)"
        )
    return [m for m in found if not m.bot]


def _consume(
    match: "re.Match[str]",
    guild: discord.Guild,
    found: list[discord.Member],
    seen: set[int],
    unknown: list[str],
) -> str:
    """멘션 하나를 멤버로 바꿔 담고, 원문에서는 지워요(남은 글자를 이름으로 보려고요)."""
    member = guild.get_member(int(match.group(1)))
    if member is None:
        unknown.append(match.group(0))
    elif member.id not in seen:
        seen.add(member.id)
        found.append(member)
    return " "


def _find_by_name(guild: discord.Guild, name: str) -> discord.Member | None:
    lowered = name.lower()
    for member in guild.members:
        if member.display_name.lower() == lowered or member.name.lower() == lowered:
            return member
    return None


def _pair_weights(guild_id, *, exclude_message_id=None) -> dict[str, float]:
    """🔁 최근에 같은 팀이던 쌍의 무게. 이력을 못 읽으면 **빈 dict**를 돌려줘요.

    ⚠️ 빈 dict면 `rotated_splits`가 옛 동작(최적 편성 1등)으로 돌아가요 — 이력이 깨졌을 때
    `/팀짜기`가 아예 안 되는 것보다 훨씬 낫습니다."""
    if guild_id is None:
        return {}
    try:
        return team_history.pair_weights(guild_id, exclude_message_id=exclude_message_id)
    except Exception:
        log.warning("팀 쌍 이력을 읽지 못했어요 (guild=%s)", guild_id, exc_info=True)
        return {}


def _is_rotated(diff: float | None, best_diff: float | None) -> bool:
    """고른 편성이 **최적 편성을 양보한 것**인지. 화면 문구가 이 값으로 갈려요.

    🚨 `>=`가 아니라 `>`에 오차를 둬요. 부동소수 비교라 같은 값인데도 True가 되면
    이력이 없는 서버에서도 "반복을 피해 섞었어요"가 떠요(= 거짓말)."""
    if diff is None or best_diff is None:
        return False
    return diff > best_diff + 1e-9


def _collect_players(members: list[discord.Member]) -> list[team_balance.Rated]:
    """음성채널 멤버들을 점수가 매겨진 참가자 목록으로 바꿔요."""
    players = []
    for member in members:
        tier_index = tier_roles.member_tier_index(member)
        agwi_score = None
        account = riot_account_store.get_account(member.id)
        if account:
            stats = rank_stats_store.get_stats(f"{account[0]}#{account[1]}")
            if stats:
                agwi_score = stats.get("agwi_score")
        players.append(
            team_balance.Rated(
                key=member.id,
                label=member.display_name,
                rating=team_balance.rate_one(tier_index, agwi_score),
                tier_index=tier_index,
                agwi_score=agwi_score,
            )
        )
    return team_balance.fill_missing(players)


def _when_text(saved_at: str | None) -> str:
    """저장해둔 시각을 '오늘 21:40' / '어제 23:05' / '10월 1일 21:00'으로 바꿔요.

    `/팀보기`에서 제일 중요한 정보예요 - 어제 짠 편성을 오늘 것으로 착각하면 안 되니까요.
    파일을 손으로 고쳐서 시각이 깨져 있어도 명령어가 죽지는 않게 해요."""
    if not saved_at:
        return "언제인지 모르는 시점"
    try:
        moment = datetime.fromisoformat(saved_at)
    except (TypeError, ValueError):
        return "언제인지 모르는 시점"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=team_store.KST)
    moment = moment.astimezone(team_store.KST)
    days = (datetime.now(team_store.KST).date() - moment.date()).days
    clock = moment.strftime("%H:%M")
    if days == 0:
        return f"오늘 {clock}"
    if days == 1:
        return f"어제 {clock}"
    return f"{moment.month}월 {moment.day}일 {clock}"


def _player_line(player: team_balance.Rated, *, captain: bool = False) -> str:
    """'🥇 골드 3 · 악귀 (1120점)' 같은 한 줄이에요. 팀장이면 앞에 👑을 붙여요.

    ⚠️ `display_name_for`(역할 이름)가 아니라 `text_label_for`를 써요 — 역할 아이콘은
    글자 출력에 안 따라오니, 여기선 이모지가 유일한 티어 색 단서예요."""
    if player.tier_index is None:
        tier_text = "❔ 티어 미확인"
    else:
        tier_text = tier_roles.text_label_for(
            tier_roles.tier_name_from_index(player.tier_index)
        )
    score_text = f" ({player.agwi_score:.0f}점)" if player.agwi_score is not None else ""
    mark = "👑 " if captain else ""
    return f"{mark}{tier_text} · **{player.label}**{score_text}"


def _team_lines(team: list[team_balance.Rated], captain_id: int | None) -> str:
    """팀장을 맨 위로 올려서 명단 한 덩어리를 만들어요(누가 팀장인지 바로 보이게)."""
    captain = next((p for p in team if p.key == captain_id), None)
    ordered = ([captain] if captain else []) + [p for p in team if p is not captain]
    lines = [_player_line(p, captain=p is captain) for p in ordered]
    return "\n".join(lines) or "-"


def _team_field_name(title: str, team: list[team_balance.Rated], balanced: bool) -> str:
    if not balanced or not team:
        return f"{title} ({len(team)}명)"
    average = sum(p.rating for p in team) / len(team)
    average_tier = tier_roles.text_label_for(tier_roles.tier_name_from_index(average))
    return f"{title} ({len(team)}명) · 평균 {average_tier}"


def _build_embed(
    team_a: list[team_balance.Rated],
    team_b: list[team_balance.Rated],
    diff: float | None,
    *,
    mode: str,
    source_label: str,
    captains: tuple[int | None, int | None] = (None, None),
    map_name: str | None = None,
    series_target: int = 1,
    wins: list[int] | tuple[int, int] = (0, 0),
    rotated: bool = False,
) -> discord.Embed:
    # mode는 이 편성을 어떻게 만들었는지예요(team_store의 MODE_* 값).
    # MANUAL은 '🔀 직접 조정'으로 손을 본 편성이에요. 이때도 점수와 실력 차이는 보여줘요 -
    # 바꾼 뒤에 균형이 얼마나 틀어졌는지 봐야 하니까요.
    manual = mode == team_store.MODE_MANUAL
    if manual:
        title, color = "✏️ 팀 나누기 (직접 조정)", 0xF2A900
    elif mode == team_store.MODE_RANDOM:
        title, color = "🎲 팀 나누기 (완전 랜덤)", 0x9B7BF0
    else:
        title, color = "🎯 팀 나누기 (실력 균형)", 0x00B0F4
    if map_name:
        # 맵을 정해뒀으면 제목에 붙여요. 승리 보고 때 이 맵으로 기록돼요.
        title += f" · 🗺️ {map_name}"
    # 🏁 다전제면 제목에 **점수와 몇 선승인지**를 붙여요. 한 판 끝낼 때마다
    #    이 제목이 갱신돼서, 메시지만 봐도 지금 몇 대 몇인지 알 수 있어요.
    series_target = int(series_target or 1)
    if series_target > 1:
        label = Session.SERIES_LABELS.get(series_target, f"{series_target}선승")
        title += f" · 🏁 {label} ({wins[0]}:{wins[1]})"
    embed = discord.Embed(title=title, color=color)
    balanced = mode != team_store.MODE_RANDOM
    embed.add_field(
        name=_team_field_name("🅰️ 팀 A", team_a, balanced),
        value=_team_lines(team_a, captains[0]),
        inline=True,
    )
    embed.add_field(
        name=_team_field_name("🅱️ 팀 B", team_b, balanced),
        value=_team_lines(team_b, captains[1]),
        inline=True,
    )

    if balanced and diff is not None:
        # 🚨 `rotated`를 **맨 먼저** 봐요. 같은 팀 반복을 피하려고 최적 편성을 양보한
        #    경우엔 "가장 균형 잡힌 편성"이라고 쓰면 거짓말이 돼요(2026-11-01).
        if rotated and not manual:
            verdict = "최근에 같은 팀이던 조합을 피해 섞었어요"
        elif diff < GOOD_BALANCE:
            verdict = "균형이 잘 맞아요"
        elif manual:
            verdict = "직접 맞춘 편성이에요"
        else:
            verdict = "이 인원에선 이게 가장 균형 잡힌 편성이에요"
        value = f"약 **{diff:.2f}단계** — {verdict}"
        if rotated and not manual:
            value += (
                f"\n-# 균형은 가장 좋은 편성보다 최대 "
                f"{team_balance.PAIR_TOLERANCE:.2f}단계까지만 양보해요."
            )
        if manual:
            # 손으로 바꿔놓고 다시 섞기를 누르면 날아가서, 미리 알려줘요.
            value += "\n-# 🔄 다시 섞기를 누르면 직접 조정한 편성은 사라져요."
        embed.add_field(name="⚖️ 실력 차이", value=value, inline=False)

    estimated = [p.label for p in team_a + team_b if p.estimated]
    if balanced and estimated:
        # 인원이 많으면 이름을 다 적지 않아요(임베드 칸에 1024자 제한이 있어요).
        shown = ", ".join(estimated[:5])
        if len(estimated) > 5:
            shown += f" 외 {len(estimated) - 5}명"
        embed.add_field(
            name="❔ 기록이 없어 평균으로 계산한 인원",
            value=(
                f"{shown}\n"
                "`/전적`을 본인 계정으로 한 번 돌리면 티어 역할이 붙어서 다음부터 정확해져요."
            ),
            inline=False,
        )

    # 임베드 꼬리말은 줄바꿈이 제대로 안 살아서 한 줄로만 적어요.
    # source_label에는 '🎧 랭크방' / '✍️ 직접 지정 (6명)'처럼 아이콘까지 들어있어요.
    # (`/팀보기`가 읽는 옛 기록엔 source_label이 비어 있을 수 있어서 빈 칸은 걸러요)
    parts = [source_label] if source_label else []
    if balanced:
        parts.append("점수 근거: 티어 역할 + 악귀 스코어(250점 = 1단계, 최대 ±3단계)")
    embed.set_footer(text=" · ".join(parts))
    return embed


def _stat_line(player: dict, rounds_played: int) -> str:
    """'🔫 **OwO** 24/17/7 · ADR 162 · HS 18%' 같은 한 줄이에요."""
    kda = f"{player['kills']}/{player['deaths']}/{player['assists']}"
    bits = [f"**{player.get('name') or '?'}** `{kda}`"]
    adr = scrim_stats_fetch.per_round(player.get("damage") or 0, rounds_played)
    if adr:
        bits.append(f"ADR {adr:.0f}")
    hs = scrim_stats_fetch.headshot_rate(player.get("headshots") or 0, player.get("shots") or 0)
    if hs is not None:
        bits.append(f"HS {hs:.0f}%")
    if player.get("agent"):
        bits.append(player["agent"])
    return " · ".join(bits)


def build_stats_embed(stats: dict, winner_index: int) -> discord.Embed:
    """경기에서 가져온 실제 기록(KDA)을 보여주는 화면이에요.

    팀 이름은 게임 쪽 Red/Blue 그대로 써요. 우리 🅰️/🅱️와 짝지으려면 명단을 맞춰봐야 하는데,
    인원이 바뀌거나(관전자 합류) 다른 경기를 물어왔을 때 **엉뚱하게 짝지으면 더 헷갈려요.**
    그래서 게임이 준 대로 보여주고, 라운드 스코어로 누가 이겼는지 알 수 있게 해둬요."""
    rounds = stats.get("rounds") or {}
    rounds_played = stats.get("roundsPlayed") or 0
    embed = discord.Embed(
        title="🗡️ 경기 기록을 가져왔어요",
        description=(
            f"🗺️ **{stats.get('map') or '맵 미확인'}** · "
            f"{rounds.get('red') if rounds.get('red') is not None else '?'}"
            f" : {rounds.get('blue') if rounds.get('blue') is not None else '?'}"
            f" ({rounds_played}라운드)"
        ),
        color=0x4E5D94,
    )

    players = stats.get("players") or []
    for team, label in (("red", "🔴 Red"), ("blue", "🔵 Blue")):
        members = [p for p in players if p.get("team") == team]
        if not members:
            continue
        # 킬 많은 순으로 보여줘요(점수 순이 더 정확하지만 킬이 눈에 먼저 들어와요).
        members.sort(key=lambda p: (p.get("kills") or 0, p.get("score") or 0), reverse=True)
        won = " · 승" if stats.get("wonTeam") == team else ""
        embed.add_field(
            name=f"{label}{won}",
            value="\n".join(_stat_line(p, rounds_played) for p in members)[:1024],
            inline=False,
        )

    unlinked = [p.get("name") for p in players if not p.get("userId")]
    notes = []
    if unlinked:
        shown = ", ".join(n for n in unlinked[:4] if n)
        if len(unlinked) > 4:
            shown += f" 외 {len(unlinked) - 4}명"
        notes.append(
            f"계정 미등록: {shown} — `/티어 계정등록`을 하면 이 기록이 전적에 쌓여요."
        )
    notes.append("경기 기록은 라이엇 전적 서버에서 가져왔어요(사용자 설정 경기).")
    embed.set_footer(text=" · ".join(notes)[:2048])
    return embed


class Session:
    """`/팀짜기` 메시지 하나의 상태예요.

    버튼이 영속(`timeout=None`)이라 파이썬 객체로 상태를 들고 있을 수 없어요 - 봇이
    재시작되면 사라지니까요. 그래서 **버튼을 누를 때마다 저장소에서 읽어오고, 바꾼 뒤 다시
    써요.** 읽어온 뒤에 바로 바꾸고 저장하니까, 두 사람이 동시에 눌러도 마지막 것이 남아요
    (한 메시지는 `/팀짜기`를 쓴 사람만 조작할 수 있어서 동시 조작이 사실상 없어요)."""

    def __init__(self, message_id: int, record: dict):
        self.message_id = message_id
        self.players = team_store.load_players(record)
        self.team_a, self.team_b = team_store.load_teams(record)
        self.captains = team_store.load_captains(record)
        self.mode = record.get("mode") or team_store.MODE_BALANCED
        self.diff = record.get("diff")
        self.map_name = record.get("map")
        self.source_label = record.get("source_label") or ""
        self.owner_id = int(record.get("owner_id") or 0)
        self.guild_id = int(record["guild_id"]) if record.get("guild_id") else None
        self.reported = bool(record.get("reported"))
        self.winner = record.get("winner")
        self.match_id = record.get("match_id")
        self.message_url = record.get("message_url")
        # 🏁 다전제 (2026-11-01). 🚨 **기본값이 단판이어야 해요** — 옛 세션 기록엔
        #    이 필드가 없어서, 기본값을 안 주면 그 메시지의 버튼이 죽어요.
        self.series_target = int(record.get("series_target") or 1)
        # 🚨 길이를 **항상 2로** 맞춰요. 저장 파일이 손으로 고쳐졌거나 중간에 깨졌을 때
        #    `raw[1]`에서 IndexError가 나면 그 메시지 버튼이 통째로 죽어요.
        raw_wins = list(record.get("wins") or [])
        raw_wins = (raw_wins + [0, 0])[:2]
        self.wins = [int(raw_wins[0] or 0), int(raw_wins[1] or 0)]
        self.match_ids = list(record.get("match_ids") or [])
        # 🔁 같은 팀 반복을 피해 최적 편성을 양보했는지 (2026-11-01).
        #    옛 기록엔 없는 필드라 **기본값 False**여야 해요.
        self.rotated = bool(record.get("rotated"))

    @classmethod
    def load(cls, message_id: int) -> "Session | None":
        record = team_store.get_session(message_id)
        return cls(message_id, record) if record else None

    def save(self) -> None:
        team_store.save_session(
            self.message_id,
            guild_id=self.guild_id,
            owner_id=self.owner_id,
            players=self.players,
            team_a=self.team_a,
            team_b=self.team_b,
            mode=self.mode,
            diff=self.diff,
            source_label=self.source_label,
            captains=self.captains,
            map_name=self.map_name,
            message_url=self.message_url,
            winner=self.winner,
            reported=self.reported,
            match_id=self.match_id,
            series_target=self.series_target,
            wins=(self.wins[0], self.wins[1]),
            match_ids=self.match_ids,
            rotated=self.rotated,
        )

    # ------------------------------------------------------------------
    # 🏁 다전제 (2026-11-01, 사용자 요청)
    #
    # 사용자 말: *"한판 끝날때마다 다시 만들고 해야하는 수고가 있더라고 보통 3판 2선승
    # 5판 3선승처럼 이렇게 하는데"* — 전엔 승리 보고 한 번에 세션이 닫히고 버튼이
    # 떼어졌어요(`_report`가 `reported=True`로 잠가요).
    #
    # 🚨 **`series_target == 1`이면 지금까지와 한 치도 다르지 않게** 동작해야 해요.
    #    기존 사용자에게 보이는 변화가 없어야 하고, 옛 세션 기록도 그대로 돌아가야 해요.
    # ------------------------------------------------------------------
    SERIES_LABELS = {1: "단판", 2: "3판 2선승", 3: "5판 3선승"}

    @property
    def is_series(self) -> bool:
        return self.series_target > 1

    @property
    def series_label(self) -> str:
        return self.SERIES_LABELS.get(self.series_target, f"{self.series_target}선승")

    @property
    def total_games(self) -> int:
        """최대 몇 판까지 가나 (2선승 → 3판)."""
        return self.series_target * 2 - 1

    @property
    def series_winner(self) -> int | None:
        """선승을 채운 팀(0=A, 1=B). 아직이면 None."""
        for idx in (0, 1):
            if self.wins[idx] >= self.series_target:
                return idx
        return None

    @property
    def score_text(self) -> str:
        return f"🅰️ {self.wins[0]} : {self.wins[1]} 🅱️"

    def embed(self) -> discord.Embed:
        return _build_embed(
            self.team_a, self.team_b, self.diff,
            mode=self.mode, source_label=self.source_label,
            captains=self.captains, map_name=self.map_name,
            series_target=self.series_target, wins=self.wins,
            rotated=self.rotated,
        )

    @property
    def roster(self) -> list[int]:
        return [p.key for p in self.team_a + self.team_b]


async def _edit_main(message: discord.Message, session: Session) -> None:
    """팀짜기 본 메시지의 화면만 새로 그려요.

    버튼은 **다시 보내지 않아요.** custom_id가 고정이라 이미 붙어 있는 버튼이 그대로
    동작해요(예전엔 `view=self`를 같이 보내야 했어요)."""
    try:
        await message.edit(embed=session.embed())
    except discord.HTTPException:
        log.warning("팀짜기 화면을 못 고쳤어요 (message=%s)", message.id, exc_info=True)


class _TeamMemberSelect(discord.ui.Select):
    """한 팀에서 한 명을 고르는 드롭다운이에요. 안 고르는 것도 허용해요(min_values=0)."""

    def __init__(self, placeholder: str, team: list[team_balance.Rated]):
        super().__init__(
            placeholder=placeholder,
            min_values=0,
            max_values=1,
            # 드롭다운은 25개까지만 담을 수 있어요. 한 팀이 25명을 넘는 경우는
            # manual_adjust에서 미리 막아요.
            options=[
                discord.SelectOption(label=p.label[:100], value=str(p.key))
                for p in team[:25]
            ],
        )

    async def callback(self, interaction: discord.Interaction):
        # 고른 값은 self.values에 남아 있어요. 실제 교환은 '✅ 적용'에서 한꺼번에 해요.
        # 여기서 응답을 안 하면 디스코드가 '상호작용 실패'를 띄워서 defer만 해둬요.
        await interaction.response.defer()


class ManualAdjustView(discord.ui.View):
    """🅰️/🅱️에서 한 명씩 골라 맞교환하는 화면이에요. 명령어를 쓴 사람에게만 보여요.

    한쪽만 고르면 그 사람만 반대편으로 옮겨요(인원이 한 명씩 어긋나는 건 일부러 허용해요 -
    관전자가 생겨서 4대6으로 돌리고 싶을 때가 있어요)."""

    def __init__(self, message: discord.Message, session: Session):
        super().__init__(timeout=MANUAL_TIMEOUT)
        self._message = message
        self._a_select = _TeamMemberSelect("🅰️ A팀에서 뺄 사람 (안 골라도 돼요)", session.team_a)
        self._b_select = _TeamMemberSelect("🅱️ B팀에서 뺄 사람 (안 골라도 돼요)", session.team_b)
        self.add_item(self._a_select)
        self.add_item(self._b_select)

    @discord.ui.button(label="적용", emoji=akg_icon("check", "✅"), style=discord.ButtonStyle.success, row=2)
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        # 🚨 본 메시지를 고치는 `_edit_main`이 먼저 있어서, 그게 밀리면(채널 편집 한도·
        # 네트워크) 3초 토큰이 먼저 죽어요. **편성은 바뀌었는데 화면만 안 뜨는** 꼴이라
        # 받아두는 걸 맨 앞에 둬요. 버튼이라 인자 없는 ack면 깜빡이지 않아요.
        if not await ack(interaction):
            return

        # ⚠️ 저장소에서 **다시 읽어요.** 이 창을 열어둔 사이에 다시 섞기를 눌렀을 수도 있어서,
        # 창을 열 때의 명단으로 덮어쓰면 화면과 기록이 어긋나요.
        session = Session.load(self._message.id)
        if session is None:
            await interaction.edit_original_response(
                content="이 팀짜기 기록이 없어요. `/팀짜기`를 새로 써주세요.", view=None
            )
            return
        if session.reported:
            await interaction.edit_original_response(
                content="이 경기는 이미 결과가 기록돼서 편성을 바꿀 수 없어요.", view=None
            )
            return

        team_a, team_b = session.team_a, session.team_b
        a_out = _pick(team_a, self._a_select.values)
        b_out = _pick(team_b, self._b_select.values)

        if a_out is None and b_out is None:
            await interaction.followup.send(
                "바꿀 사람을 한 명 이상 골라주세요.", ephemeral=True
            )
            return

        new_a, new_b = swap_players(team_a, team_b, a_out, b_out)
        if not new_a or not new_b:
            await interaction.followup.send(
                "한쪽 팀이 비어버려요. 맞교환으로 바꾸거나, `/팀짜기`를 새로 써주세요.",
                ephemeral=True,
            )
            return

        diff = team_balance.imbalance(new_a, new_b)
        session.team_a, session.team_b = new_a, new_b
        session.mode = team_store.MODE_MANUAL
        session.diff = diff
        # 손으로 바꾼 편성은 "반복을 피해 섞은 것"이 아니에요 — 기록도 지워요.
        session.rotated = False
        # 팀장이 반대편으로 넘어갔으면 그 자리는 비워요.
        session.captains = keep_valid_captains(new_a, new_b, session.captains)
        session.save()
        await _edit_main(self._message, session)

        if a_out and b_out:
            summary = f"🔀 **{a_out.label}** ↔ **{b_out.label}** 맞교환했어요."
        elif a_out:
            summary = f"🔀 **{a_out.label}** 를 🅱️ B팀으로 옮겼어요."
        else:
            summary = f"🔀 **{b_out.label}** 를 🅰️ A팀으로 옮겼어요."
        await interaction.edit_original_response(
            content=f"{summary} (실력 차이 약 {diff:.2f}단계)\n"
                    "-# 더 바꾸려면 위 메시지에서 🔀 직접 조정을 다시 눌러주세요.",
            view=None,
        )


def _pick(
    team: list[team_balance.Rated], values: list[str]
) -> team_balance.Rated | None:
    """드롭다운이 돌려준 유저 id로 그 팀 안의 참가자를 찾아요."""
    if not values:
        return None
    return next((p for p in team if str(p.key) == values[0]), None)


def swap_players(
    team_a: list[team_balance.Rated],
    team_b: list[team_balance.Rated],
    a_out: team_balance.Rated | None,
    b_out: team_balance.Rated | None,
) -> tuple[list[team_balance.Rated], list[team_balance.Rated]]:
    """A에서 뺀 사람과 B에서 뺀 사람을 서로 보내요. 한쪽이 None이면 한 명만 이동해요.

    원본 리스트는 건드리지 않고 새 리스트를 돌려줘요 - 원본을 제자리에서 고치면
    `_candidates`에 들어있는 후보 편성까지 같이 망가져요(같은 리스트를 공유해요)."""
    new_a = [p for p in team_a if p is not a_out]
    new_b = [p for p in team_b if p is not b_out]
    if b_out is not None:
        new_a.append(b_out)
    if a_out is not None:
        new_b.append(a_out)
    return new_a, new_b


def keep_valid_captains(
    team_a: list[team_balance.Rated],
    team_b: list[team_balance.Rated],
    captains: tuple[int | None, int | None],
) -> tuple[int | None, int | None]:
    """편성이 바뀐 뒤에도 그 팀에 남아 있는 팀장만 지켜요.

    🔀 직접 조정으로 팀장이 반대편으로 넘어가면 그 자리는 비워요. '옮겨간 팀의 팀장'으로
    자동 승격시키면 반대편 팀장과 겹치거나, 아무도 원하지 않은 팀장이 생겨버려요."""
    a_ids = {p.key for p in team_a}
    b_ids = {p.key for p in team_b}
    return (
        captains[0] if captains[0] in a_ids else None,
        captains[1] if captains[1] in b_ids else None,
    )


def random_captains(
    team_a: list[team_balance.Rated], team_b: list[team_balance.Rated]
) -> tuple[int | None, int | None]:
    """양 팀에서 한 명씩 무작위로 뽑아요. 빈 팀은 None."""
    return (
        random.choice(team_a).key if team_a else None,
        random.choice(team_b).key if team_b else None,
    )


class CaptainPickView(discord.ui.View):
    """양 팀의 팀장을 정하는 화면이에요. 명령어를 쓴 사람에게만 보여요.

    드롭다운으로 직접 고르거나 🎲 무작위로 뽑을 수 있어요. 한쪽만 골라도 되고(안 고른 쪽은
    지금 팀장을 그대로 둬요), 아무도 안 고르고 **👑 팀장 해제**로 둘 다 비울 수도 있어요."""

    def __init__(self, message: discord.Message, session: Session):
        super().__init__(timeout=MANUAL_TIMEOUT)
        self._message = message
        self._a_select = _TeamMemberSelect("🅰️ A팀 팀장 (안 골라도 돼요)", session.team_a)
        self._b_select = _TeamMemberSelect("🅱️ B팀 팀장 (안 골라도 돼요)", session.team_b)
        self.add_item(self._a_select)
        self.add_item(self._b_select)

    async def _fresh(self, interaction: discord.Interaction) -> Session | None:
        """저장소에서 다시 읽어요(창을 열어둔 사이에 편성이 바뀌었을 수 있어요).

        ⚠️ 부르는 쪽이 **이미 `ack`로 받아둔 뒤**라서 `edit_original_response`를 써요."""
        session = Session.load(self._message.id)
        if session is None:
            await interaction.edit_original_response(
                content="이 팀짜기 기록이 없어요. `/팀짜기`를 새로 써주세요.", view=None
            )
        return session

    async def _apply(self, session: Session, captains: tuple[int | None, int | None]) -> None:
        session.captains = keep_valid_captains(session.team_a, session.team_b, captains)
        session.save()
        await _edit_main(self._message, session)

    @discord.ui.button(label="적용", emoji=akg_icon("check", "✅"), style=discord.ButtonStyle.success, row=2)
    async def apply(self, interaction: discord.Interaction, button: discord.ui.Button):
        # 🚨 `_apply`가 본 메시지를 먼저 고쳐요(`_edit_main`). 그 왕복이 3초를 넘기면
        # **팀장은 정해졌는데 화면만 안 뜨는** 꼴이 돼요. 그래서 맨 앞에서 받아둬요.
        if not await ack(interaction):
            return
        session = await self._fresh(interaction)
        if session is None:
            return
        a_pick = _pick(session.team_a, self._a_select.values)
        b_pick = _pick(session.team_b, self._b_select.values)
        if a_pick is None and b_pick is None:
            await interaction.followup.send(
                "팀장으로 세울 사람을 한 명 이상 골라주세요. "
                "(다 비우려면 **👑 팀장 해제**를 눌러주세요)",
                ephemeral=True,
            )
            return

        # 안 고른 쪽은 지금 팀장을 그대로 둬요(한 팀만 바꾸고 싶을 때가 있어요).
        current = session.captains
        await self._apply(session, (
            a_pick.key if a_pick else current[0],
            b_pick.key if b_pick else current[1],
        ))

        named = []
        if a_pick:
            named.append(f"🅰️ A팀 **{a_pick.label}**")
        if b_pick:
            named.append(f"🅱️ B팀 **{b_pick.label}**")
        await interaction.edit_original_response(
            content="👑 팀장을 정했어요 — " + " · ".join(named), view=None
        )

    @discord.ui.button(label="무작위로 뽑기", emoji=akg_icon("dice", "🎲"), style=discord.ButtonStyle.primary, row=2)
    async def roll(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await ack(interaction):
            return
        session = await self._fresh(interaction)
        if session is None:
            return
        captains = random_captains(session.team_a, session.team_b)
        await self._apply(session, captains)

        def name_of(team, captain_id):
            found = next((p for p in team if p.key == captain_id), None)
            return f"**{found.label}**" if found else "(없음)"

        await interaction.edit_original_response(
            content=(
                f"🎲 팀장을 뽑았어요 — 🅰️ A팀 {name_of(session.team_a, captains[0])} · "
                f"🅱️ B팀 {name_of(session.team_b, captains[1])}"
            ),
            view=None,
        )

    @discord.ui.button(label="팀장 해제", emoji=akg_icon("crown", "👑"), style=discord.ButtonStyle.secondary, row=3)
    async def clear(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await ack(interaction):
            return
        session = await self._fresh(interaction)
        if session is None:
            return
        await self._apply(session, (None, None))
        await interaction.edit_original_response(content="👑 팀장을 없앴어요.", view=None)


class _MapSelect(discord.ui.Select):
    """맵 하나를 고르는 드롭다운이에요. 지금 맵이 있으면 그걸 기본 선택으로 보여줘요."""

    def __init__(self, current: str | None = None):
        options = [
            discord.SelectOption(label=name, value=name, default=(name == current))
            for name in valorant_maps.MAPS[: valorant_maps.MAX_SELECT_OPTIONS]
        ]
        super().__init__(placeholder="어느 맵이었나요?", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        # 실제 처리는 이 드롭다운을 담은 View가 해요(맵을 어디에 쓸지가 서로 달라서요).
        await self.view.on_map_chosen(interaction, self.values[0])  # type: ignore[attr-defined]


class MapPickView(discord.ui.View):
    """경기 **전에** 맵을 정해두는 화면이에요. 명령어를 쓴 사람에게만 보여요.

    여기서 정해두면 🅰️/🅱️ 승리 버튼을 누를 때 그 맵으로 같이 기록돼요."""

    def __init__(self, message: discord.Message, session: Session):
        super().__init__(timeout=MANUAL_TIMEOUT)
        self._message = message
        self.add_item(_MapSelect(session.map_name))

    async def _set_map(self, interaction: discord.Interaction, name: str | None, text: str):
        # 🚨 `_edit_main`(본 메시지 편집)이 응답보다 앞에 있어요. 받아두고 나서 고쳐요.
        if not await ack(interaction):
            return
        session = Session.load(self._message.id)
        if session is None:
            await interaction.edit_original_response(
                content="이 팀짜기 기록이 없어요. `/팀짜기`를 새로 써주세요.", view=None
            )
            return
        session.map_name = name
        session.save()
        await _edit_main(self._message, session)
        await interaction.edit_original_response(content=text, view=None)

    async def on_map_chosen(self, interaction: discord.Interaction, name: str):
        await self._set_map(
            interaction, name,
            f"🗺️ 맵을 **{name}**으로 정했어요. 승리 버튼을 누르면 이 맵으로 기록돼요.",
        )

    @discord.ui.button(label="맵 지우기", emoji=akg_icon("map", "🗺️"), style=discord.ButtonStyle.secondary, row=1)
    async def clear(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._set_map(interaction, None, "🗺️ 맵을 비웠어요.")


class MatchMapView(discord.ui.View):
    """승리 보고를 **한 뒤에** 맵을 채워 넣는 화면이에요.

    왜 보고 전에 막지 않았나: 맵을 꼭 골라야 기록되게 만들면, 승자만 누르고 맵을 안 고른
    경기는 **아무것도 기록되지 않아요**. 전적이 비는 게 맵이 비는 것보다 나빠서, 경기는
    먼저 기록하고 맵은 이 화면에서 나중에 채우게 했어요.

    결과 메시지에 공개로 붙여요(ephemeral이 아니라서 바로 안 눌러도 10분간 남아 있어요).
    누를 수 있는 사람은 결과를 보고한 사람뿐이에요."""

    def __init__(self, match_id: str, reporter_id: int, summary: str):
        super().__init__(timeout=MAP_FOLLOWUP_TIMEOUT)
        self._match_id = match_id
        self._reporter_id = reporter_id
        self._summary = summary
        self.message: discord.Message | None = None
        self.add_item(_MapSelect())

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self._reporter_id:
            return True
        await interaction.response.send_message(
            "결과를 보고한 사람만 맵을 기록할 수 있어요.", ephemeral=True
        )
        return False

    async def on_map_chosen(self, interaction: discord.Interaction, name: str):
        # 🚨 Atlas 쓰기(`set_match_map`)가 응답보다 앞에 있어요 — 먼저 받아둬요.
        if not await ack(interaction):
            return
        saved = await scrim_record_store.set_match_map(self._match_id, name)
        if not saved:
            await interaction.followup.send(
                "그 경기를 못 찾아서 맵을 기록하지 못했어요.", ephemeral=True
            )
            return
        self.stop()
        await interaction.edit_original_response(
            content=f"{self._summary}\n\n🗺️ 맵: **{name}** 으로 기록했어요.", view=None
        )

    async def on_timeout(self):
        # 시간이 지나면 드롭다운을 떼서, 눌러도 반응 없는 채로 남지 않게 해요.
        if self.message is not None:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class _WagerModal(discord.ui.Modal, title="🎲 얼마나 거시겠어요?"):
    """팀을 고른 뒤 금액만 받는 창이에요. 팀을 글자로 받으면 오타가 나서 버튼으로 받아요."""

    amount = discord.ui.TextInput(
        label="걸 악귀코인",
        placeholder=f"{bet_store.MIN_WAGER} ~ {bet_store.MAX_WAGER} 사이 숫자",
        required=True,
        max_length=4,
    )

    def __init__(self, bet_id, team: int, team_label: str):
        super().__init__()
        self._bet_id = bet_id
        self._team = team
        self.amount.label = f"{team_label}에 걸 악귀코인"

    async def on_submit(self, interaction: discord.Interaction):
        raw = str(self.amount.value).strip()
        if not raw.isdigit():
            await interaction.response.send_message("숫자만 적어주세요.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)

        # 모달을 띄워둔 사이에 마감됐을 수 있어서 **지금 다시 읽어요.**
        doc = await bet_store.get(self._bet_id)
        if doc is None:
            await interaction.followup.send("베팅을 찾을 수 없어요.", ephemeral=True)
            return

        ok, message = await bet_store.place_wager(doc, interaction.user.id, self._team, int(raw))
        if not ok:
            await interaction.followup.send(message, ephemeral=True)
            return

        doc = await bet_store.get(self._bet_id)
        t1, t2 = bet_store.totals(doc)
        await interaction.followup.send(
            f"✅ {message}\n-# 지금 판돈 — {bet_store.team_name(doc, 1)} {t1}코인 · "
            f"{bet_store.team_name(doc, 2)} {t2}코인",
            ephemeral=True,
        )
        # 건 사람이 누군지 채널에도 알려줘야 베팅이 눈에 보여요(판이 커지는 재미).
        if interaction.channel is not None:
            try:
                await interaction.channel.send(
                    f"🎲 {interaction.user.mention}님이 {message}"
                    f"\n-# 판돈 {t1 + t2}코인 · 경기 결과가 보고되면 자동 정산돼요"
                )
            except discord.HTTPException:
                log.warning("베팅 알림을 채널에 못 보냈어요", exc_info=True)


class BetPanelView(discord.ui.View):
    """🎲 버튼을 누른 사람에게만 보이는 패널이에요(ephemeral).

    팀짜기 메시지 자체에 팀별 버튼을 더 붙이면 버튼이 7개가 되어 복잡해져서, 한 단계 안으로
    넣었어요. 이 패널은 누른 사람만 보니까 `timeout`을 둬도 안전해요(영속일 필요가 없어요).
    """

    def __init__(self, bet_id, team1_label: str, team2_label: str):
        super().__init__(timeout=300)
        self._bet_id = bet_id
        self.team1.label = f"🅰️ {team1_label}"
        self.team2.label = f"🅱️ {team2_label}"

    @discord.ui.button(label="🅰️", style=discord.ButtonStyle.primary)
    async def team1(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            _WagerModal(self._bet_id, 1, button.label or "🅰️ A팀")
        )

    @discord.ui.button(label="🅱️", style=discord.ButtonStyle.primary)
    async def team2(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            _WagerModal(self._bet_id, 2, button.label or "🅱️ B팀")
        )


class TeamSplitView(discord.ui.View):
    """`/팀짜기` 메시지에 붙는 버튼들이에요.

    ## 영속 버튼 (timeout=None + 고정 custom_id)

    예전에는 10분 타임아웃이 있는 보통 View였어요. 그래서 팀을 짜고 **게임에 들어가면 10분
    만에 버튼이 전부 꺼졌고**(발로란트 한 판은 30~45분), 봇을 재시작하면 눌러도 '상호작용
    실패'가 났어요. 경기가 끝나고 돌아오면 승리 보고를 누를 수가 없어서, 내전 전적이 한 건도
    쌓이지 못했어요(운영 DB에 `scrim_matches`가 아예 없었어요).

    그래서 영속 버튼으로 바꿨어요. 대신 **이 객체는 상태를 들고 있지 않아요** - 봇 전체에
    하나만 등록되고(`bot.add_view`), 누른 메시지의 id로 `Session`을 읽어 씁니다.
    ⚠️ 그래서 `self`에 편성·팀장·맵 같은 걸 담아두면 안 돼요(여러 메시지가 이 하나를 공유해요).
    """

    def __init__(self, bot: commands.Bot | None = None):
        super().__init__(timeout=None)
        # 승리 보고 뒤에 HenrikDev를 부를 때 `/전적`의 aiohttp 세션을 빌리려고 들고 있어요.
        # (봇/세션은 메시지별 상태가 아니라 여기 둬도 괜찮아요)
        self._bot = bot
        self._fallback_session: aiohttp.ClientSession | None = None
        # 경기 기록 재시도 작업들. 참조를 들고 있지 않으면 중간에 치워질 수 있어요.
        self._stats_retries: set[asyncio.Task] = set()

    async def _session(
        self, interaction: discord.Interaction, *, require_editable: bool = True
    ) -> Session | None:
        """누른 메시지의 상태를 읽어요. 못 읽거나 권한이 없으면 안내하고 None."""
        session = Session.load(interaction.message.id) if interaction.message else None
        if session is None:
            await interaction.response.send_message(
                "이 팀짜기 기록이 없어요. 너무 오래됐거나 정리됐어요 — "
                "`/팀짜기`를 새로 써주세요.",
                ephemeral=True,
            )
            return None
        if interaction.user.id != session.owner_id:
            await interaction.response.send_message(
                "`/팀짜기`를 실행한 사람만 편성을 바꾸거나 결과를 기록할 수 있어요. "
                "직접 `/팀짜기`를 써주세요.",
                ephemeral=True,
            )
            return None
        if require_editable and session.reported:
            await interaction.response.send_message(
                "이 경기는 이미 결과가 기록돼서 편성을 바꿀 수 없어요. "
                "다음 경기는 `/팀짜기`를 새로 써주세요.",
                ephemeral=True,
            )
            return None
        return session

    @discord.ui.button(
        label="다시 섞기", emoji="🔄", style=discord.ButtonStyle.primary,
        custom_id="akgui:team:reshuffle",
    )
    async def reshuffle(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = await self._session(interaction)
        if session is None:
            return
        # 후보 편성은 저장하지 않고 그때그때 다시 구해요.
        # 지금 편성과 다른 걸 보여주려고, 첫 후보가 지금과 같으면 다음 걸 집어요.
        # 🚨 **지금 세션은 쌍 이력에서 빼요.** 안 빼면 방금 자기가 만든 편성을 피하려고
        #    매번 멀쩡한 편성을 버려요(이력은 `save_session` 안에서 이미 남았어요).
        weights = _pair_weights(session.guild_id, exclude_message_id=session.message_id)
        candidates, best = team_balance.rotated_splits(
            session.players, limit=CANDIDATE_COUNT, pair_weights=weights
        )
        current_keys = {p.key for p in session.team_a}
        picked = next(
            (c for c in candidates if {p.key for p in c[0]} != current_keys), candidates[0]
        )
        session.team_a, session.team_b, session.diff = picked
        session.rotated = _is_rotated(session.diff, best)
        session.mode = team_store.MODE_BALANCED
        # 편성이 통째로 바뀌니 팀장은 지워요(엉뚱한 팀의 팀장으로 남으면 안 돼요).
        session.captains = (None, None)
        session.save()
        await interaction.response.edit_message(embed=session.embed())

    @discord.ui.button(
        label="완전 랜덤", emoji=akg_icon("dice", "🎲"), style=discord.ButtonStyle.secondary,
        custom_id="akgui:team:random",
    )
    async def pure_random(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = await self._session(interaction)
        if session is None:
            return
        session.team_a, session.team_b, session.diff = team_balance.random_split(session.players)
        session.mode = team_store.MODE_RANDOM
        # 완전 랜덤은 실력도 쌍 이력도 안 봐요 — "반복을 피했다"고 쓰면 안 돼요.
        session.rotated = False
        session.captains = (None, None)
        session.save()
        await interaction.response.edit_message(embed=session.embed())

    @discord.ui.button(
        label="직접 조정", emoji="🔀", style=discord.ButtonStyle.secondary,
        custom_id="akgui:team:manual",
    )
    async def manual_adjust(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = await self._session(interaction)
        if session is None:
            return
        if max(len(session.team_a), len(session.team_b)) > SELECT_LIMIT:
            await interaction.response.send_message(
                f"한 팀이 {SELECT_LIMIT}명을 넘어서 드롭다운에 담을 수 없어요. "
                "`/팀짜기 인원:`으로 명단을 직접 지정해 주세요.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "바꿀 사람을 고르고 **✅ 적용**을 눌러주세요.\n"
            "-# 양쪽에서 한 명씩 고르면 맞교환하고, 한쪽만 고르면 그 사람만 반대편으로 옮겨요.",
            view=ManualAdjustView(interaction.message, session),
            ephemeral=True,
        )

    @discord.ui.button(
        label="팀장", emoji=akg_icon("crown", "👑"), style=discord.ButtonStyle.secondary,
        custom_id="akgui:team:captain",
    )
    async def pick_captains(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = await self._session(interaction)
        if session is None:
            return
        view = CaptainPickView(interaction.message, session)
        if max(len(session.team_a), len(session.team_b)) > SELECT_LIMIT:
            await interaction.response.send_message(
                f"한 팀이 {SELECT_LIMIT}명을 넘어서 드롭다운에 담을 수 없어요. "
                "🎲 무작위로 뽑는 건 인원과 상관없이 돼요.",
                ephemeral=True,
                view=view,
            )
            return
        await interaction.response.send_message(
            "팀장을 고르고 **✅ 적용**을 눌러주세요. 🎲를 누르면 무작위로 뽑아요.\n"
            "-# 한쪽만 골라도 돼요(안 고른 팀은 지금 팀장을 그대로 둬요).",
            view=view,
            ephemeral=True,
        )

    @discord.ui.button(
        label="맵", emoji=akg_icon("map", "🗺️"), style=discord.ButtonStyle.secondary,
        custom_id="akgui:team:map",
    )
    async def pick_map(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = await self._session(interaction)
        if session is None:
            return
        # 맵은 편성과 무관해서 🔄/🎲로 팀을 다시 짜도 그대로 남아요.
        await interaction.response.send_message(
            "이번 경기 맵을 골라주세요. 승리 버튼을 누르면 이 맵으로 기록돼요.\n"
            "-# 지금 안 골라도 돼요 — 결과를 보고한 뒤에도 맵을 고를 수 있어요.",
            view=MapPickView(interaction.message, session),
            ephemeral=True,
        )

    # ── 경기 결과 보고 ─────────────────────────────────────────────
    #
    # 이 두 버튼이 **내전 전적이 쌓이는 거의 유일한 경로**예요. 팀을 나눈 직후라 출전
    # 명단이 그대로 손에 있어서, 버튼 한 번이면 양 팀 전원의 승/패가 한꺼번에 들어가요.
    # (`/베팅결과`로도 들어가지만 베팅을 안 열면 아무것도 안 남아요.)
    #
    # 결과를 보고하면 팀 편성을 더 못 바꾸게 막아요. 이미 끝난 경기의 명단이 바뀌면
    # 기록과 화면이 어긋나거든요.
    @discord.ui.button(
        label="베팅", emoji=akg_icon("dice", "🎲"), style=discord.ButtonStyle.secondary, row=1,
        custom_id="akgui:team:bet",
    )
    async def bet(self, interaction: discord.Interaction, button: discord.ui.Button):
        """악귀코인을 거는 버튼이에요. **편성 버튼과 달리 누구나 누를 수 있어요.**

        코인이 849개 풀려 있는데 쓸 데가 없어서(2026-10-05 기준 소비 5%), 이미 만들어둔
        베팅 기능이 `/베팅개설`→`/베팅`→`/베팅마감`→`/베팅결과` 네 단계라 아무도 안 썼어요.
        여기 붙여서 **내전 흐름 안에서 자연스럽게 보이게** 했어요.
        """
        # 🚨 베팅 개설(`bet_store.create`)까지 Atlas를 두 번 다녀온 **뒤에** 화면을 띄워요.
        # 그 사이 3초를 넘기면 **베팅은 열렸는데 패널이 안 뜨는** 꼴이 돼요. 먼저 받아둬요.
        if not await ack(interaction, ephemeral=True, thinking=True):
            return

        session = Session.load(interaction.message.id) if interaction.message else None
        if session is None:
            await interaction.followup.send(
                "이 팀짜기 기록이 없어요. `/팀짜기`를 새로 써주세요.", ephemeral=True
            )
            return
        if session.reported:
            await interaction.followup.send(
                "이미 결과가 나온 경기예요.", ephemeral=True
            )
            return

        doc = await bet_store.active(interaction.channel_id)
        if doc is None:
            # 아직 없으면 이 팀짜기에 묶인 베팅을 열어요. 팀장을 안 뽑았으면 `/팀짜기`를 쓴
            # 사람을 양쪽 팀장으로 넣어요(팀장 자리는 `/베팅결과` 수동 보고용이고, 보통은
            # 승리 보고 버튼이 자동 정산해요).
            cap_a, cap_b = session.captains
            doc = await bet_store.create(
                interaction.guild_id, interaction.channel_id, interaction.user.id,
                cap_a or session.owner_id, cap_b or session.owner_id,
                "A팀", "B팀",
                source_message_id=interaction.message.id,
            )
            if doc is None:
                await interaction.followup.send(
                    "이 채널에 이미 다른 베팅이 진행 중이에요.", ephemeral=True
                )
                return
            log.info("🎲 팀짜기에서 베팅 개설: message=%s", interaction.message.id)

        if doc["status"] != bet_store.STATUS_OPEN:
            await interaction.followup.send(
                "베팅이 이미 마감됐어요.", ephemeral=True
            )
            return

        t1, t2 = bet_store.totals(doc)
        my_team, my_total = bet_store.user_wager(doc, interaction.user.id)
        mine = (
            f"\n지금 **{bet_store.team_name(doc, my_team)}**에 {my_total}코인 걸어둔 상태예요."
            if my_team else ""
        )
        await interaction.followup.send(
            f"🎲 **어느 팀에 거시겠어요?**\n"
            f"판돈 — 🅰️ A팀 **{t1}코인** · 🅱️ B팀 **{t2}코인**\n"
            f"진 쪽 판돈을 이긴 쪽이 건 비율대로 나눠 가져요. "
            f"한 사람당 최대 {bet_store.MAX_WAGER}코인이에요.{mine}",
            view=BetPanelView(doc["_id"], "A팀", "B팀"),
            ephemeral=True,
        )

    # ------------------------------------------------------------------
    # 🏁 판수 고르기 (2026-11-01, 사용자 결정: "팀 화면의 버튼으로")
    #
    # 🚨 **첫 판을 보고한 뒤에는 못 바꿔요.** 1:0에서 "5판 3선승"으로 늘리면 이미 끝난
    #    판을 뭐로 셀지가 애매해지고, 베팅 정산 시점도 뒤로 밀려요.
    # 🚨 영속 버튼이라 custom_id가 고정이에요(`akgui:team:series:*`).
    # ------------------------------------------------------------------
    async def _set_series(self, interaction: discord.Interaction, target: int):
        session = await self._session(interaction)
        if session is None:
            return
        if sum(session.wins) > 0:
            await interaction.response.send_message(
                f"이미 **{sum(session.wins)}판**을 보고했어요 — 판수는 "
                f"첫 판 전에만 바꿀 수 있어요. (지금 {session.score_text})",
                ephemeral=True,
            )
            return
        session.series_target = target
        session.save()
        label = Session.SERIES_LABELS.get(target, f"{target}선승")
        await interaction.response.edit_message(embed=session.embed(), view=self)
        await interaction.followup.send(
            f"🏁 **{label}**로 정했어요."
            + ("\n-# 한 판 끝날 때마다 승리 버튼만 누르면 점수가 쌓여요. "
               "맵은 판마다 다시 고를 수 있어요."
               if target > 1 else "\n-# 한 판으로 끝나요(원래 방식)."),
            ephemeral=True,
        )

    @discord.ui.button(
        label="단판", emoji="🏁", style=discord.ButtonStyle.secondary, row=2,
        custom_id="akgui:team:series:1",
    )
    async def series_1(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._set_series(interaction, 1)

    @discord.ui.button(
        label="3판 2선승", emoji="🏁", style=discord.ButtonStyle.secondary, row=2,
        custom_id="akgui:team:series:2",
    )
    async def series_2(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._set_series(interaction, 2)

    @discord.ui.button(
        label="5판 3선승", emoji="🏁", style=discord.ButtonStyle.secondary, row=2,
        custom_id="akgui:team:series:3",
    )
    async def series_3(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._set_series(interaction, 3)

    @discord.ui.button(
        label="🅰️ A팀 승리", style=discord.ButtonStyle.success, row=1,
        custom_id="akgui:team:win:a",
    )
    async def report_a(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._report(interaction, winner_index=0)

    @discord.ui.button(
        label="🅱️ B팀 승리", style=discord.ButtonStyle.success, row=1,
        custom_id="akgui:team:win:b",
    )
    async def report_b(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._report(interaction, winner_index=1)

    async def _report(self, interaction: discord.Interaction, winner_index: int):
        session = await self._session(interaction)
        if session is None:
            return

        teams = [session.team_a, session.team_b]
        winners = [p.key for p in teams[winner_index]]
        losers = [p.key for p in teams[1 - winner_index]]

        await interaction.response.defer()

        match_id = await scrim_record_store.record_match(
            interaction.guild_id, winners, losers,
            reported_by=interaction.user.id,
            note=f"/팀짜기 · {session.source_label}",
            map_name=session.map_name,
        )
        if match_id is None:
            await interaction.followup.send(
                "한쪽 팀이 비어 있어서 기록하지 못했어요.", ephemeral=True
            )
            return

        # 🏁 다전제: 한 판 결과를 점수에 더해요. 판 기록(`record_match`)은 **판마다**
        #    들어가니 전적·KDA·맵별 집계는 전처럼 쌓여요.
        session.wins[winner_index] += 1
        session.match_ids.append(match_id)
        session.winner = winner_index
        session.match_id = match_id

        done = session.series_winner       # 선승을 채웠나 (단판이면 1승에 바로 참)
        if done is None:
            # 🚨 **아직 안 끝났어요 — 버튼을 떼지 않아요.** 이게 이번 기능의 핵심이에요.
            #    맵은 판마다 다르니 **비워서** 다음 판에 다시 고를 수 있게 해요.
            session.reported = False
            session.map_name = None
            session.save()
            if interaction.message is not None:
                try:
                    await interaction.message.edit(embed=session.embed(), view=self)
                except discord.HTTPException:
                    log.warning("중간 점수 반영 실패 (message=%s)",
                                interaction.message.id, exc_info=True)
        else:
            # 결과가 나온 뒤에는 편성을 못 바꾸게 잠가요. 영속 버튼은 '꺼진 상태'로 남겨두면
            # 눌러도 되는 것처럼 보여서, **아예 떼어내요.**
            session.reported = True
            session.save()
            if interaction.message is not None:
                try:
                    await interaction.message.edit(embed=session.embed(), view=None)
                except discord.HTTPException:
                    log.warning("보고 뒤 버튼을 못 떼어냈어요 (message=%s)",
                                interaction.message.id, exc_info=True)

        won_name = "🅰️ A팀" if winner_index == 0 else "🅱️ B팀"
        map_text = f" · 🗺️ **{session.map_name}**" if session.map_name else ""
        if session.is_series:
            game_no = sum(session.wins)
            if done is None:
                head = (f"🏆 **{game_no}판째 — {won_name} 승리**{map_text}\n"
                        f"🏁 **{session.score_text}** · {session.series_label} "
                        f"(먼저 **{session.series_target}승**)\n"
                        f"-# 다음 판을 하고 다시 승리 버튼을 눌러주세요. "
                        f"맵은 비워뒀어요 — 🗺️ 버튼으로 다시 정할 수 있어요.")
            else:
                head = (f"🎉 **{won_name} 시리즈 승리!** "
                        f"({session.series_label} · {session.score_text}){map_text}")
        else:
            head = (f"🏆 **{won_name} 승리**로 기록했어요!{map_text} "
                    f"(기록: {interaction.user.display_name})")
        lines = [
            head,
            "",
            f"**승리** {', '.join(p.label for p in teams[winner_index])}",
            f"**패배** {', '.join(p.label for p in teams[1 - winner_index])}",
        ]

        # 이번 경기로 업적이 열린 사람이 있으면 같이 알려줘요(내전 업적은 여기서만 열려요).
        unlocked_lines = await _announce_achievements(interaction, winners + losers)
        if unlocked_lines:
            lines.append("")
            lines.extend(unlocked_lines)

        # 이 팀짜기에서 연 베팅이 있으면 같이 정산해요. 예전엔 `/베팅마감` + 양 팀장의
        # `/베팅결과`까지 받아야 해서 2번 쓰이고 멈췄어요. 승리를 보고하는 이 순간이
        # 곧 결과라서, 여기서 끝내요.
        #
        # 🏁 **다전제에서는 시리즈가 끝날 때 한 번만** 정산해요(사용자 결정 2026-11-01).
        #    베팅은 "누가 이기나"에 거는 거라, 1판 결과로 정산하면 3판 2선승에서 1:0일 때
        #    이미 돈이 나가버려요. `done`이 None이면(= 아직 진행 중) 건드리지 않아요.
        if done is not None:
            bet_lines = await self._settle_bet(interaction, done)
            if bet_lines:
                lines.append("")
                lines.extend(bet_lines)
        elif await self._has_open_bet(interaction):
            lines.append("")
            lines.append("-# 🎲 걸린 베팅은 **시리즈가 끝나면** 한 번에 정산돼요.")

        lines.append("")
        lines.append("-# `/내전전적`으로 내 승패·연승·맵별 성적·KDA를 볼 수 있어요.")
        summary = "\n".join(lines)

        # 맵을 안 정해뒀으면 여기서 고를 수 있게 드롭다운을 붙여요. 기록은 이미 들어갔으니
        # 안 고르고 넘어가도 전적은 남아요(맵별 집계에서만 빠져요).
        if session.map_name:
            await interaction.followup.send(summary)
        else:
            map_view = MatchMapView(match_id, interaction.user.id, summary)
            map_view.message = await interaction.followup.send(
                summary + "\n\n🗺️ **어느 맵이었나요?** 골라두면 맵별 승률이 쌓여요 "
                "(안 골라도 전적은 기록됐어요)",
                view=map_view,
                wait=True,
            )

        # 실제 경기 기록(KDA)을 찾아 붙여요. **여기서 실패해도 위 보고는 이미 끝났어요.**
        await self._attach_real_stats(interaction, match_id, winners + losers, winner_index)

    async def _has_open_bet(self, interaction: discord.Interaction) -> bool:
        """이 팀짜기에서 연 베팅이 **아직 열려 있나**. 다전제 중간 보고에서
        "시리즈 끝에 정산된다"고 알려줄지 판단하는 데만 써요.

        ⚠️ 여기서 실패해도 본 흐름은 멀쩡해야 해요 — 조용히 False를 돌려줘요."""
        try:
            doc = await bet_store.active(interaction.channel_id)
            if doc is None:
                return False
            source = doc.get("sourceMessageId")
            mine = str(interaction.message.id) if interaction.message else ""
            return bool(source) and str(source) == mine
        except Exception:                              # noqa: BLE001
            log.warning("베팅 확인 실패 (중간 보고 안내만 빠져요)", exc_info=True)
            return False

    async def _settle_bet(self, interaction: discord.Interaction, winner_index: int) -> list[str]:
        """이 팀짜기에서 연 베팅을 정산하고, 보고 메시지에 붙일 줄들을 돌려줘요.

        ⚠️ **이 팀짜기에서 연 베팅만** 건드려요(`sourceMessageId` 대조). 누가 `/베팅개설`로
        따로 연 베팅이 같은 채널에 있을 수 있는데, 그걸 엉뚱하게 정산하면 안 되니까요.
        ⚠️ 여기서 실패해도 **경기 기록은 이미 끝났어요.** 예외를 먹고 빈 목록을 돌려줘요.
        """
        try:
            doc = await bet_store.active(interaction.channel_id)
            if doc is None:
                return []
            source = doc.get("sourceMessageId")
            if not source or str(source) != str(interaction.message.id if interaction.message else ""):
                return []

            wagers = doc.get("wagers", [])
            winner = winner_index + 1   # 베팅은 1/2, 팀 인덱스는 0/1이에요.

            if not wagers:
                # 아무도 안 걸었으면 조용히 닫기만 해요(빈 정산 메시지는 지저분해요).
                await bet_store.set_status(doc["_id"], bet_store.STATUS_CANCELLED,
                                           bet_store.STATUS_OPEN)
                return []

            result = await bet_store.settle(doc["_id"], winner, expected=bet_store.STATUS_OPEN)
            if result is None:
                return []
            payouts, refunded = result

            t1, t2 = bet_store.totals(doc)
            if refunded:
                return [f"🎲 **베팅 전원 환불** — 이긴 팀에 아무도 걸지 않았어요. (판돈 {t1 + t2}코인)"]
            got = [f"<@{uid}> **+{amount}코인**"
                   for uid, amount in sorted(payouts.items(), key=lambda x: -x[1])]
            return [f"🎲 **베팅 정산** (판돈 {t1 + t2}코인) — " + ", ".join(got)]
        except Exception:
            log.warning("베팅 자동 정산에 실패했어요 (경기 기록은 이미 끝났어요)", exc_info=True)
            return []

    async def _attach_real_stats(
        self,
        interaction: discord.Interaction,
        match_id: str,
        roster: list[int],
        winner_index: int,
    ) -> None:
        """HenrikDev에서 그 내전의 실제 경기 기록을 찾아 저장하고 화면에 띄워요.

        조회가 실패하거나 경기를 못 찾는 건 **흔한 일**이에요(계정 미등록, 아직 전적 서버에
        안 올라옴, API 한도). 그래서 조용히 넘어가고, 승패 기록은 그대로 둬요.

        ⚠️ 경기가 끝난 **직후**엔 라이엇 전적에 아직 안 올라와 있을 수 있어요. 그래서 못 찾으면
        한 번만 더(STATS_RETRY_SECONDS 뒤에) 시도해요. 이건 기다리지 않고 뒤로 떼어내요 -
        안 그러면 승리 보고 응답이 몇 분 멈춰요."""
        if await self._try_attach_stats(interaction, match_id, roster, winner_index):
            return
        # ⚠️ 참조를 들고 있어야 가비지 컬렉터가 중간에 치우지 않아요. 이 View는 봇 전체에
        # 하나뿐이라 여러 경기가 동시에 재시도할 수 있어서, 하나짜리 변수가 아니라 set에 담아요
        # (예전엔 변수 하나여서 뒤에 들어온 경기가 앞의 작업 참조를 덮어썼어요).
        task = asyncio.create_task(
            self._retry_attach_stats(interaction, match_id, roster, winner_index)
        )
        self._stats_retries.add(task)
        task.add_done_callback(self._stats_retries.discard)

    async def _try_attach_stats(
        self, interaction: discord.Interaction, match_id: str,
        roster: list[int], winner_index: int,
    ) -> bool:
        try:
            stats = await scrim_stats_fetch.fetch_for_match(
                self._bot_session(),
                set(roster),
                reported_at=discord.utils.utcnow().timestamp(),
                prefer=interaction.user.id,
            )
        except Exception:
            log.warning("내전 KDA 조회에서 예외 (match=%s)", match_id, exc_info=True)
            return False
        if stats is None:
            return False

        await scrim_record_store.attach_stats(match_id, stats)
        try:
            await interaction.followup.send(embed=build_stats_embed(stats, winner_index))
        except discord.HTTPException:
            log.warning("내전 KDA 화면을 못 보냈어요 (match=%s)", match_id, exc_info=True)
        return True

    async def _retry_attach_stats(
        self, interaction: discord.Interaction, match_id: str,
        roster: list[int], winner_index: int,
    ) -> None:
        """잠시 뒤 한 번만 더 찾아봐요. 그래도 없으면 조용히 포기해요.

        ⚠️ followup은 상호작용 토큰이 살아있는 15분 안에만 보낼 수 있어요. 재시도 간격을
        그보다 훨씬 짧게 둔 이유예요."""
        await asyncio.sleep(STATS_RETRY_SECONDS)
        try:
            if not await self._try_attach_stats(interaction, match_id, roster, winner_index):
                log.info("내전 KDA를 재시도에서도 못 찾았어요 (match=%s)", match_id)
        except Exception:
            # 떼어낸 작업이라 여기서 터지면 'Task exception was never retrieved'만 남아요.
            log.warning("내전 KDA 재시도에서 예외 (match=%s)", match_id, exc_info=True)

    def _bot_session(self) -> "aiohttp.ClientSession":
        """HenrikDev를 부를 aiohttp 세션이에요.

        `/전적`(cogs/rank.py)이 쓰는 세션을 재사용해요 - 매번 세션을 새로 만들면 커넥션이
        쌓이고 'Unclosed client session' 경고가 나요. 없으면 그때 하나 만들어 들고 있어요."""
        rank_cog = self._bot.get_cog("Rank") if self._bot else None
        session = getattr(rank_cog, "session", None)
        if session is not None and not session.closed:
            return session
        if self._fallback_session is None or self._fallback_session.closed:
            self._fallback_session = aiohttp.ClientSession()
        return self._fallback_session

    async def close_session(self) -> None:
        """직접 만든 폴백 세션을 닫아요(cog가 내려갈 때 불러요).

        영속 뷰는 봇이 살아있는 동안 계속 남아서, 안 닫으면 종료할 때 'Unclosed client
        session' 경고가 나요. `/전적`에서 빌린 세션은 그쪽이 닫으니 건드리지 않아요."""
        if self._fallback_session is not None and not self._fallback_session.closed:
            await self._fallback_session.close()


async def _announce_achievements(interaction: discord.Interaction, user_ids: list[int]) -> list[str]:
    """경기 참가자들의 업적을 판정하고, 새로 열린 게 있으면 알림 줄을 만들어요.

    사람 수만큼 DB를 왕복하지만 내전 한 판이 끝날 때 한 번뿐이라 부담이 크지 않아요.
    여기서 실패해도 경기 기록 자체는 이미 들어간 뒤라, 조용히 넘어가요."""
    lines = []
    for user_id in user_ids:
        try:
            member = interaction.guild.get_member(user_id) if interaction.guild else None
            stats = await achievement_store.collect_stats(
                user_id,
                tier_index=tier_roles.member_tier_index(member) if member else None,
                riot_linked=riot_account_store.get_account(user_id) is not None,
            )
            newly = await achievement_store.evaluate(user_id, stats)
            for achievement in newly:
                lines.append(
                    f"{achievement['emoji']} <@{user_id}> **{achievement['name']}** 업적 달성!"
                    + (f" (+{achievement['reward']}코인)" if achievement['reward'] else "")
                )
        except Exception:
            log.warning("업적 판정 실패 (user=%s)", user_id, exc_info=True)
    # 한 판에 10명이 동시에 여러 개를 열 수 있어서, 메시지가 2000자를 넘지 않게 잘라요.
    if len(lines) > 8:
        extra = len(lines) - 8
        lines = lines[:8] + [f"-# 그 외 업적 {extra}개가 더 열렸어요. `/업적`에서 확인하세요."]
    return lines


class Team(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.view: TeamSplitView | None = None

    async def cog_load(self):
        # 영속 버튼은 봇이 뜰 때 **한 번 등록**해둬야 재시작 전에 올라간 메시지의 버튼도
        # 동작해요. 상태는 메시지 id로 찾으니 인스턴스는 하나로 충분해요.
        self.view = TeamSplitView(self.bot)
        self.bot.add_view(self.view)
        removed = await asyncio.to_thread(team_store.prune)
        if removed:
            log.info("🧹 오래된 팀짜기 세션 %d개를 정리했어요.", removed)
        # 🔁 쌍 이력도 같이 정리해요(세션보다 오래 남겨서 따로 재야 해요).
        try:
            dropped = await asyncio.to_thread(team_history.prune)
            if dropped:
                log.info("🧹 오래된 팀 쌍 이력 %d개를 정리했어요.", dropped)
        except Exception:
            # 정리가 실패해도 봇은 떠야 해요(이력은 없어도 /팀짜기가 돌아가요).
            log.warning("팀 쌍 이력 정리 실패", exc_info=True)

    async def cog_unload(self):
        if self.view is not None:
            await self.view.close_session()

    @app_commands.command(
        name="팀짜기",
        description="[운영진] 음성채널 인원을 티어·전적 기준으로 두 팀으로 나눠요.",
    )
    # 2026-10-05부터 운영진 전용이에요. 아무나 열면 같은 방에서 편성이 덮어쓰이고, 여기 딸린
    # 👑 팀장 뽑기·🎲 베팅·🗡️ KDA 자동기록까지 같이 흔들려요.
    # ⚠️ 명령어 자체는 모두에게 보여요(목록에서 숨기려면 디스코드 권한 기반이어야 하는데,
    #    담당자 역할엔 특별한 권한이 없어서 역할로는 표현이 안 돼요). 누르면 안내가 떠요.
    # 🎲 베팅 버튼은 **그대로 누구나** 눌러요 — 코인 소비처라 좁히면 안 돼요.
    @restrict_to_staff(
        "`/팀짜기`",
        hint="편성은 `/팀보기` 로 다시 볼 수 있어요. 내전을 열고 싶으면 운영진에게 말해주세요.",
    )
    @app_commands.describe(
        인원="직접 지정할 때만 적어요. @로 멘션해서 나열하세요. 비우면 지금 있는 음성채널 인원으로 해요.",
        방식="균형(기본)은 티어·악귀 스코어를 맞춰요. 랜덤은 실력을 무시해요.",
    )
    @app_commands.choices(
        방식=[
            app_commands.Choice(name="실력 균형 (기본)", value="balanced"),
            app_commands.Choice(name="완전 랜덤", value="random"),
        ]
    )
    async def team_split(
        self, interaction: discord.Interaction, 인원: str | None = None, 방식: str = "balanced"
    ):
        # `인원`을 적었으면 그 사람들로만 짜요. 음성채널에 안 들어가 있어도 되고, 방에 있는
        # 사람 중 일부만 빼서 짤 수도 있어요(관전자가 섞여 있는 내전에서 이게 필요했어요).
        if 인원 and 인원.strip():
            if interaction.guild is None:
                await interaction.response.send_message(
                    "`인원`을 직접 적는 건 서버 안에서만 쓸 수 있어요.", ephemeral=True
                )
                return
            try:
                members = parse_members(interaction.guild, 인원)
            except MemberParseError as error:
                await interaction.response.send_message(str(error), ephemeral=True)
                return
            if len(members) < 2:
                await interaction.response.send_message(
                    "팀을 나누려면 최소 2명은 적어야 해요. (봇은 세지 않아요)", ephemeral=True
                )
                return
            source_label = f"✍️ 직접 지정 ({len(members)}명)"
        else:
            voice_state = (
                interaction.user.voice if isinstance(interaction.user, discord.Member) else None
            )
            if voice_state is None or voice_state.channel is None:
                await interaction.response.send_message(
                    "먼저 음성 채널에 입장한 뒤 사용해주세요. "
                    "아니면 `인원`에 `@`로 멤버를 나열해서 직접 지정할 수도 있어요.",
                    ephemeral=True,
                )
                return
            members = [m for m in voice_state.channel.members if not m.bot]
            if len(members) < 2:
                await interaction.response.send_message(
                    "팀을 나누려면 음성 채널에 최소 2명은 있어야 해요.", ephemeral=True
                )
                return
            source_label = f"🎧 {voice_state.channel.name}"

        # 역할 확인 + 저장된 전적 조회가 있어서 3초를 넘길 수 있어요.
        await interaction.response.defer()

        players = _collect_players(members)

        rotated = False
        if 방식 == "random":
            team_a, team_b, diff = team_balance.random_split(players)
            mode = team_store.MODE_RANDOM
        else:
            # 🔁 최근에 같은 팀이던 조합을 피해요(2026-10-31 서아의 불만).
            #    이력이 없으면 무게가 비어서 **옛 동작과 똑같이** 최적 편성이 나와요.
            weights = _pair_weights(interaction.guild_id)
            splits, best = team_balance.rotated_splits(
                players, limit=1, pair_weights=weights
            )
            team_a, team_b, diff = splits[0]
            rotated = _is_rotated(diff, best)
            mode = team_store.MODE_BALANCED

        embed = _build_embed(
            team_a, team_b, diff, mode=mode, source_label=source_label, rotated=rotated
        )
        message = await interaction.followup.send(
            embed=embed, view=TeamSplitView(self.bot), wait=True
        )
        # ⚠️ 메시지를 **받은 뒤에** 저장해요. 영속 버튼은 눌린 메시지의 id로 상태를 찾으니까
        # id를 알기 전엔 저장할 수가 없어요. (jump_url도 이때야 알 수 있어요)
        def _save():
            team_store.save_session(
                message.id,
                guild_id=interaction.guild_id,
                owner_id=interaction.user.id,
                players=players,
                team_a=team_a, team_b=team_b,
                mode=mode, diff=diff,
                source_label=source_label,
                message_url=message.jump_url,
                rotated=rotated,
            )

        try:
            _save()
        except Exception:
            # 저장이 깨지면 버튼이 "기록이 없어요"만 뱉게 되니, 그건 알려줘야 해요.
            log.warning("팀짜기 세션 저장 실패 (message=%s)", message.id, exc_info=True)
            await interaction.followup.send(
                "⚠️ 편성은 나왔지만 버튼 상태를 저장하지 못했어요. "
                "버튼이 안 먹으면 `/팀짜기`를 다시 써주세요.",
                ephemeral=True,
            )

    @app_commands.command(
        name="팀보기",
        description="이 서버에서 마지막으로 짠 팀 편성을 다시 봐요.",
    )
    async def team_last(self, interaction: discord.Interaction):
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "`/팀보기`는 서버 안에서만 쓸 수 있어요.", ephemeral=True
            )
            return

        record = team_store.latest_for_guild(interaction.guild_id)
        if record is None:
            await interaction.response.send_message(
                "아직 짠 팀이 없어요. `/팀짜기`로 먼저 팀을 나눠주세요.", ephemeral=True
            )
            return

        team_a, team_b = team_store.load_teams(record)
        if not team_a and not team_b:
            await interaction.response.send_message(
                "저장된 편성이 비어 있어요. `/팀짜기`로 다시 나눠주세요.", ephemeral=True
            )
            return

        embed = _build_embed(
            team_a, team_b, record.get("diff"),
            mode=record.get("mode") or team_store.MODE_BALANCED,
            source_label=record.get("source_label") or "",
            captains=team_store.load_captains(record),
            map_name=record.get("map"),
            # 본 메시지와 **같은 문구**가 나와야 해요(옛 기록엔 없는 필드라 기본 False).
            rotated=bool(record.get("rotated")),
        )

        # 언제 짠 편성인지가 제일 중요해요 - 어제 것을 오늘 것으로 착각하면 안 되니까요.
        notes = [f"🕒 {_when_text(record.get('saved_at'))}에 짠 편성이에요."]
        winner = record.get("winner")
        if winner in (0, 1):
            notes.append(
                f"🏆 결과는 **{'🅰️ A팀' if winner == 0 else '🅱️ B팀'} 승리**로 기록됐어요."
            )
        if record.get("message_url"):
            notes.append(f"-# [원래 메시지로 가기]({record['message_url']})")
        embed.description = "\n".join(notes)

        # 팀 확인은 여러 사람이 같이 봐야 하니 공개로 보내요. 버튼은 안 붙여요 -
        # 편성을 바꾸는 건 `/팀짜기` 쪽 화면의 몫이에요.
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Team(bot))
