"""cog 로딩 + 슬래시 명령 정의 검증. 디스코드에 접속하지 않고 확인해요."""
import asyncio
import os
import subprocess
import sys

# 🚨 절대경로를 박아두면 PC가 바뀔 때 죽어요(2026-11-05 포맷 후 사용자 폴더가 바뀌어 실패).
BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BOT_DIR, ".env"))
os.environ["MONGODB_DB_NAME"] = "agwi_profile_test"
os.environ["BIRTHDAY_DB_NAME"] = "agwi_profile_test"

import discord
from discord.ext import commands

TARGET_COGS = ["attendance", "achievement", "team", "rank", "betting", "mission", "coin",
               "card_gacha", "fishing", "assistant", "ops_report", "weekly_mvp", "weapon_titles", "match_map", "suggestion", "voice_rank", "events", "attend_remind", "fishing_contest",
               # 🚨 2026-10-27까지 **여기 빠져 있었어요.** `bot.py`에는 올라가 있는데
               #    이 관문만 안 보고 있었어요(🪙 상설 패널을 붙이다 드러났어요).
               "akgui_shop",
               # 🚨 `room`도 2026-10-31까지 **같은 이유로 빠져 있었어요**(🔊 방 패널을
               #    붙이다 또 드러났어요). 패널을 달 때마다 이 구멍이 드러나는 중이에요 —
               #    **새 cog를 만들면 `bot.py`와 여기 둘 다** 넣어주세요.
               "room",
               # 🚨 `title_shop`도 2026-11-15까지 빠져 있었어요(🎖️ 칭호 아이콘을 붙이다 드러났어요).
               "title_shop",
               # ✅ 2026-11-01 신설. 아래 "COG_GROUPS 등록 누락" 검사가 생겨서
               #    **`bot.py`에 빠뜨리는 쪽은 이제 자동으로 잡혀요**(그날 실제로 당했어요).
               "meetup",
               # ✅ 2026-11-08 신설. 🛡️ 해킹 계정 스팸 차단 (슬래시 명령 없음, on_message만)
               "anti_spam",
               # ✅ 2026-11-15 신설. 🖼️ 내 그림 카드 테마 (승인 버튼은 DynamicItem)
               "custom_theme",
               # ✅ 2026-11-15 신설. 🖼️ 월요일마다 서버 배너에 MVP·낚시왕
               "weekly_banner",
               # ✅ 2026-11-24 신설. 🧩 발로들 (매일 퍼즐, 상설 패널)
               "balodle",
               # 🤝 서버 공동 목표(2026-11-25)는 2026-12-19에 접었어요 — 4주(W48~W51) 동안 0칸 2주·낚시 1칸 2주, 아무도 안 챙겨 봄
               # ✅ 2026-11-25 신설. 🗺️ 웹 전술판 (봇 안 웹 서버)
               "tactics",
               # ✅ 2026-12-05 신설. 📣 파티 구인 (명령어 없음, /패널로 박는 패널)
               "party",
               # ✅ 2026-12-15 신설. 😴 숙면방 2시간 자동 퇴장 (명령어 없음)
               "sleep_room",
               # ✅ 2026-12-13 신설. 🎬 이주의 클립 (명령어 없음, 🔥 반응 + 일요일 결산 루프)
               "clip_week",
               # ✅ 2026-11-26 신설. 🧭 /패널 — 패널 명령어 7개를 하나로(전역 100개 한도)
               "panels",
               # ✅ 2026-12-09 신설. 🖱️ 사람 우클릭 메뉴 5개 (아래 '우클릭 메뉴' 검사)
               "context_menus",
               # ✅ 2026-12-16 신설. 📰 게임 패치노트 자동 게시 (명령어 없음, /패널로 박는 패널)
               "patch_notes",
               # ✅ 2026-12-25 신설. 🤖 서버 주인 전용 자동 출석 (명령어 없음)
               "auto_attend",
               # ✅ 2026-12-26 신설. 🚪 서버를 나간 사람을 방장-매니저에 알림 (명령어 없음)
               "member_leave"]
NEW_COMMANDS = {"프로필", "업적", "내전전적", "주간랭킹", "내전시즌", "팀짜기", "팀보기",
                "카드뽑기", "도감", "카드확률", "낚시", "어항", "낚시도감", "물고기판매", "낚시왕",
                "낚시확률", "도움", "서버리포트", "주간mvp", "배너갱신","건의", "건의처리", "건의목록", "음성레벨", "음성랭킹", "일정", "일정목록", "낚시대회",
                "카드합성",
                # 🧭 2026-11-26: 상점·낚시·카드·방·발로들·공동목표·정모 패널 7개를 `/패널 종류:` 하나로
                "패널",
                "정모현황",
                # ✅ 2026-11-03 신설. 📮 캐릭터 카드 테마 요청을 표 많은 순으로 봐요.
                "테마요청목록",
                "커스텀테마",
                # ✅ 2026-11-15 칭호 아이콘(부스트 2레벨 역할 아이콘)
                "칭호아이콘",
                # ✅ 2026-11-24 🧩 발로들
                "발로들",
                # ✅ 2026-11-25 🗺️ 웹 전술판. 🚨 명령어는 이것 하나뿐이에요 — 내 작전판·패널 박기는 `/작전판` 메뉴 버튼.
                #    (2026-11-26: 명령어 2개를 더했다가 전역 100개 한도를 넘어 운영 봇이 꺼졌어요. 맨 아래 한도 검사 참고)
                "작전판",
                # 🚨 슬래시가 아니라 **메시지 우클릭 메뉴**예요(`app_commands.ContextMenu`).
                #    `cog_load`에서 `bot.tree.add_command`를 빼먹으면 조용히 사라져요.
                "건의로 등록"}

failed = []

# 디스코드 컴포넌트 타입 번호예요. 2 = 버튼, 3 = 드롭다운(문자열 Select).
_BUTTON, _SELECT = 2, 3
# 한 메시지에 줄은 5개까지, 한 줄에 버튼은 5개까지예요.
_MAX_ROWS, _MAX_PER_ROW = 5, 5


def check_layout(label, view, failed):
    """View가 디스코드 컴포넌트 한도 안에 들어가는지 확인해요.

    `item.row`를 직접 세면 안 돼요 - `add_item`으로 자동 배치하면 None이고, 줄은
    discord.py가 보낼 때 정해요. 그래서 실제 레이아웃 엔진을 돌려서 결과를 봐요."""
    rows = view.to_components()
    shapes = []
    for index, row in enumerate(rows):
        kinds = [c.get("type") for c in row.get("components", [])]
        shapes.append(f"{index}:{len(kinds)}개")
        if len(kinds) > _MAX_PER_ROW:
            failed.append(f"{label} {index}번째 줄에 {len(kinds)}개 (한 줄 {_MAX_PER_ROW}개 초과)")
        # 드롭다운은 한 줄을 통째로 먹어요. 같은 줄에 버튼이 섞이면 디스코드가 거절해요.
        if _SELECT in kinds and len(kinds) > 1:
            failed.append(f"{label} {index}번째 줄에 드롭다운과 다른 항목이 섞임")
    if len(rows) > _MAX_ROWS:
        failed.append(f"{label}이 {len(rows)}줄 ({_MAX_ROWS}줄 초과)")
    print(f"  {label} 레이아웃: {len(rows)}줄 ({', '.join(shapes)})")


async def main():
    intents = discord.Intents.default()
    intents.voice_states = True
    intents.members = True
    bot = commands.Bot(command_prefix="!", intents=intents)

    for name in TARGET_COGS:
        try:
            await bot.load_extension(f"cogs.{name}")
            print(f"  ✅ cogs.{name}")
        except Exception as exc:
            failed.append(name)
            print(f"  ❌ cogs.{name} → {type(exc).__name__}: {exc}")

    print("\n등록된 슬래시 명령:")
    registered = {cmd.name for cmd in bot.tree.get_commands()}
    for name in sorted(NEW_COMMANDS):
        mark = "✅" if name in registered else "❌"
        if name not in registered:
            failed.append(f"/{name}")
        print(f"  {mark} /{name}")

    # 🖱️ 우클릭 메뉴(2026-12-09): 5개가 **사람 메뉴**로 실렸는지 봐요.
    from cogs.context_menus import MENU_NAMES
    user_menus = {c.name for c in bot.tree.get_commands(type=discord.AppCommandType.user)}
    print(f"\n사람 우클릭 메뉴: {sorted(user_menus)}")
    for name in MENU_NAMES:
        if name not in user_menus:
            failed.append(f"우클릭 메뉴 '{name}'")

    # /프로필은 **본인 것만** 봐요. 남을 지정하는 옵션이 다시 생기면 잡아내요.
    profile_cmd = next((c for c in bot.tree.get_commands() if c.name == "프로필"), None)
    if profile_cmd:
        params = {p.name for p in profile_cmd.parameters}
        print(f"\n  /프로필 파라미터: {params or '없음 (본인 전용)'}")
        if params:
            failed.append(f"/프로필에 파라미터가 생겼어요: {params}")

    ach_cmd = next((c for c in bot.tree.get_commands() if c.name == "업적"), None)
    if ach_cmd:
        params = {p.name for p in ach_cmd.parameters}
        print(f"  /업적 파라미터: {params}")
        choices = next((p.choices for p in ach_cmd.parameters if p.name == "분야"), [])
        print(f"  /업적 분야 선택지: {len(choices)}개")
        from utils import achievement_data
        # 6개 = CATEGORIES(출석·코인·내전·발로란트·미션·그 외).
        # 2026-09-30 포켓몬 분야가 빠져서 7 → 6이 됐어요. 분야를 더하거나 뺄 땐
        # 이 숫자와 #🤖-봇-사용법 안내문의 업적 개수도 같이 맞춰주세요.
        if len(choices) != len(achievement_data.CATEGORIES):
            failed.append(
                f"/업적 분야 선택지 수 (선택지 {len(choices)}개 "
                f"≠ CATEGORIES {len(achievement_data.CATEGORIES)}개)"
            )

    # /채널설정의 기능 그룹 — `/내전전적`은 프로필과 **다른 채널**을 쓰게 갈라놨어요.
    channel_cmd = next((c for c in bot.tree.get_commands() if c.name == "채널설정"), None)
    if channel_cmd is None:
        failed.append("/채널설정 명령어")
    else:
        groups = {c.value: c.name for p in channel_cmd.parameters if p.name == "기능"
                  for c in p.choices}
        print(f"\n  /채널설정 기능 {len(groups)}개: {sorted(groups)}")
        if "scrim_record" not in groups:
            failed.append("/채널설정에 내전전적 그룹(scrim_record)이 없어요")
        if "내전전적" in groups.get("profile", ""):
            failed.append("profile 그룹 설명에 아직 /내전전적이 적혀 있어요")
        if "내전전적" not in groups.get("scrim_record", ""):
            failed.append("scrim_record 그룹 설명에 /내전전적이 안 적혀 있어요")
        if len(groups) > 25:
            failed.append(f"/채널설정 선택지가 {len(groups)}개 (디스코드 한도 25개 초과)")

    # /팀짜기 뷰에 승리 보고 버튼이 붙었는지
    from cogs.team import (
        CaptainPickView, MapPickView, MatchMapView, Session, TeamSplitView,
    )
    from utils import team_balance
    view = TeamSplitView(bot)
    labels = [item.label for item in view.children]
    print(f"\n  /팀짜기 버튼: {labels}")
    for needed in ("직접 조정", "팀장", "맵", "A팀 승리", "B팀 승리"):
        if not any(needed in (l or "") for l in labels):
            failed.append(f"{needed} 버튼")
    # 디스코드 한도: 5줄까지, 한 줄에 버튼 5개까지, 드롭다운은 한 줄을 통째로 먹어요.
    # `item.row`는 자동 배치(add_item)하면 None이라 직접 세면 틀려요. discord.py의
    # 실제 레이아웃 엔진(to_components)을 돌려서 나온 줄을 검사해요.
    check_layout("/팀짜기", view, failed)

    # 🚨 영속 버튼 조건: timeout=None + 모든 버튼에 고정 custom_id.
    # 하나라도 빠지면 `bot.add_view`가 거부하거나, 재시작 뒤 버튼이 죽어요.
    if view.timeout is not None:
        failed.append(f"/팀짜기 뷰에 타임아웃이 있어요({view.timeout}초) — 영속이 아니에요")
    missing = [item.label for item in view.children if not getattr(item, "custom_id", None)]
    if missing:
        failed.append(f"custom_id가 없는 버튼: {missing}")
    ids = [item.custom_id for item in view.children]
    if len(set(ids)) != len(ids):
        failed.append(f"custom_id가 겹쳐요: {ids}")
    try:
        bot.add_view(view)
        print(f"  ✅ 영속 버튼 등록됨 (custom_id {len(ids)}개, 전부 고유)")
    except Exception as exc:
        failed.append(f"bot.add_view 실패: {type(exc).__name__}: {exc}")

    # ============================================================
    # 🚨🚨 상설 패널들이 **정말 봇에 등록됐는지** 본다 (2026-10-31 추가).
    #
    # `cog_load`에서 `bot.add_view(...)`를 빼먹으면 재시작 뒤 버튼을 눌러도 봇이
    # custom_id를 알아보지 못해서 **아무 반응이 없어요**(에러도 안 나요). 그래서
    # 로그로도, 유저 신고로도 늦게 발견돼요.
    #
    # 🚨 각 패널의 전용 테스트는 `bot.add_view(view)`를 **직접 불러** "받아들이는지"만
    #    보고, cog_load가 실제로 등록하는지는 **소스 문자열**로만 봐요. 문자열이 있어도
    #    cog_load가 조건부로 건너뛰면 못 잡아요. 여기서 **진짜 등록 결과**를 봐요.
    # ============================================================
    registered_ids = {
        str(getattr(item, "custom_id", ""))
        for pv in bot.persistent_views for item in pv.children
    }
    print(f"\n상설 패널 영속 뷰 (등록된 뷰 {len(bot.persistent_views)}개):")
    PANELS = {
        "🔊 방": ["akgui:room:new:rank", "akgui:room:new:practice",
                "akgui:room:new:premier", "akgui:room:new:scrim",
                "akgui:room:options", "akgui:room:invite",
                "akgui:room:request", "akgui:room:transfer", "akgui:room:close"],
        "🎴 카드": ["akgui:card:pull1", "akgui:card:pull5", "akgui:card:fuse1",
                  "akgui:card:fuse_all", "akgui:card:dex"],
        "🎣 낚시": ["akgui:fish:cast", "akgui:fish:cast_all"],
        "🧩 발로들": ["akgui:balodle:open:agent", "akgui:balodle:open:ability",
                   "akgui:balodle:open:map", "akgui:balodle:stats", "akgui:balodle:notify"],
        "🗺️ 작전판": ["akgui:tac:new", "akgui:tac:mine", "akgui:tac:lib", "akgui:tac:match"],
    }
    for label, want in PANELS.items():
        missing = [c for c in want if c not in registered_ids]
        if missing:
            failed.append(f"{label} 패널 버튼이 등록 안 됨(재시작 뒤 먹통): {missing}")
            print(f"  ❌ {label}: {len(want) - len(missing)}/{len(want)} · 빠짐 {missing}")
        else:
            print(f"  ✅ {label}: {len(want)}개 전부 등록")

    # 🚨 이 View는 봇 전체에 하나만 등록돼서 모든 팀짜기 메시지가 공유해요.
    # 그래서 편성·팀장·맵 같은 **메시지별 상태를 self에 담아두면 안 돼요.**
    # 빈 View의 속성(discord.py 내부용)과 버튼 자체는 빼고, **우리가 담은 것만** 봐요.
    baseline = set(vars(discord.ui.View(timeout=None)))
    allowed = {"_bot", "_fallback_session", "_stats_retries"}
    leaked = [
        name for name, value in vars(view).items()
        if name not in baseline and name not in allowed
        and not isinstance(value, discord.ui.Item)
    ]
    if leaked:
        failed.append(f"뷰에 메시지별 상태가 남아있어요(공유되면 섞여요): {leaked}")
    else:
        print("  ✅ 뷰가 메시지별 상태를 들고 있지 않음")

    # 하위 화면들(ephemeral)은 Session을 받아요. 가짜 세션으로 레이아웃만 봐요.
    players = [
        team_balance.Rated(key=i, label=f"P{i}", rating=10.0, tier_index=10, agwi_score=None)
        for i in range(1, 5)
    ]
    fake = Session(1, {
        "owner_id": 1, "guild_id": None, "mode": "balanced", "diff": 0.1,
        "source_label": "🎧 테스트",
        "players": [{"id": p.key, "label": p.label, "rating": p.rating,
                     "tier_index": p.tier_index} for p in players],
        "teams": [[{"id": 1, "label": "P1", "rating": 10.0, "tier_index": 10},
                   {"id": 2, "label": "P2", "rating": 10.0, "tier_index": 10}],
                  [{"id": 3, "label": "P3", "rating": 10.0, "tier_index": 10},
                   {"id": 4, "label": "P4", "rating": 10.0, "tier_index": 10}]],
    })
    check_layout("👑 팀장 화면", CaptainPickView(None, fake), failed)
    check_layout("🗺️ 맵 지정 화면", MapPickView(None, fake), failed)
    check_layout("🗺️ 보고 후 맵 화면", MatchMapView("x" * 24, 1, "요약"), failed)
    # 맵 드롭다운이 25개 한도를 넘지 않는지 (맵이 늘어나면 여기서 걸려요)
    from utils import valorant_maps
    if len(valorant_maps.MAPS) > valorant_maps.MAX_SELECT_OPTIONS:
        failed.append(
            f"맵이 {len(valorant_maps.MAPS)}개 (드롭다운 한도 "
            f"{valorant_maps.MAX_SELECT_OPTIONS}개 초과 — 목록이 잘려요)"
        )
    else:
        print(f"  ✅ 맵 {len(valorant_maps.MAPS)}개 (드롭다운 한도 안)")

    await bot.close()

    # ── 🚨 3초 토큰 전수 검사 ────────────────────────────────────────
    # 상호작용 핸들러에서 **첫 응답보다 앞에 왕복(DB·네트워크)이 있으면** 토큰이 죽어서
    # "일은 벌어졌는데 화면만 안 뜨는" 사고가 나요. 이름 목록으로는 또 빠뜨리니까
    # ------------------------------------------------------------------
    # 🚨 **`COG_GROUPS`에 안 적힌 cog는 조용히 로드되지 않아요.** 2026-11-01에
    #    `cogs/meetup.py`를 만들고 등록을 빼먹어서, 테스트는 전부 통과했는데
    #    **배포 뒤 봇 로그에만** `COG_GROUPS에 없는 파일들이 cogs 폴더에 있어요
    #    (로드 안 됨): ['meetup']`이 떴어요. 기능이 통째로 없는 거예요.
    #    (bot.py가 경고는 하지만, 배포하고 로그를 봐야 알게 되니 여기서 막아요)
    print("\nCOG_GROUPS 등록 누락:")
    import bot as _bot_module
    _listed = {name for names in _bot_module.COG_GROUPS.values() for name in names}
    _cogs_dir = os.path.join(BOT_DIR, "cogs")
    _on_disk = {
        fname[:-3] for fname in os.listdir(_cogs_dir)
        if fname.endswith(".py") and not fname.startswith("_")
    }
    _unlisted = sorted(_on_disk - _listed)
    _ghost = sorted(_listed - _on_disk)
    if _unlisted:
        for name in _unlisted:
            print(f"  🚨 cogs/{name}.py 가 COG_GROUPS에 없어요 → **로드되지 않아요**")
        failed.append(f"COG_GROUPS 누락 {len(_unlisted)}개: {', '.join(_unlisted)}")
    if _ghost:
        for name in _ghost:
            print(f"  🚨 COG_GROUPS의 '{name}'에 해당하는 파일이 없어요")
        failed.append(f"COG_GROUPS 유령 {len(_ghost)}개: {', '.join(_ghost)}")
    if not _unlisted and not _ghost:
        print(f"  ✅ 디스크의 cog {len(_on_disk)}개가 전부 등록돼 있어요")

    # 배포 전 관문인 이 테스트에 전수 스캔을 묶어둬요(판정 규칙은 그 스크립트 머리말에).
    print("\n3초 토큰 (첫 응답보다 앞에 왕복이 있는 핸들러):")
    import importlib.util
    _scan_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "scan_interaction_latency.py")
    _spec = importlib.util.spec_from_file_location("scan_interaction_latency", _scan_path)
    _scan = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_scan)
    _findings = []
    for _path in sorted(_scan.COGS.glob("*.py")):
        _found, _ = _scan.scan_file(_path)
        _findings.extend(_found)
    if _findings:
        for line in _findings:
            print(f"  🚨 {line}")
        failed.append(f"3초 토큰 위험 {len(_findings)}곳 "
                      "(`python scripts/scan_interaction_latency.py`로 자세히)")
    else:
        print("  ✅ 걸린 핸들러 없음")

    # ------------------------------------------------------------------
    # 🚨 **만들었는데 아무도 안 부르는 저장소 함수.** 2026-10-18에 `fishing_week`를
    #    만들고 `cogs/fishing.py`에 호출을 안 걸어서, 주간 낚시 대회가 멀쩡히 돌면서
    #    영원히 "아무도 낚지 않았어요"를 발표할 상태로 **이 관문을 통과해 배포됐어요.**
    #    기능별 테스트는 저장소를 직접 불러 검증하니 이 누락을 못 잡아요.
    print("\n연결 안 된 저장소 함수:")
    _orphan_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "scan_orphan_modules.py")
    _proc = subprocess.run([sys.executable, _orphan_path],
                           capture_output=True, text=True, encoding="utf-8")
    if _proc.returncode != 0:
        for line in (_proc.stdout or "").splitlines():
            if line.strip().startswith(("-", "🚨", "❌")):
                print(f"  {line.strip()}")
        failed.append("연결 안 된 저장소 함수가 있어요 "
                      "(`python scripts/scan_orphan_modules.py`로 자세히)")
    else:
        print("  ✅ 쓰기 함수가 전부 어딘가에서 불려요")

    # ------------------------------------------------------------------
    # 🚨 **전역 슬래시 명령어는 100개가 한도**예요. 넘으면 봇이 시작하다가 꺼져요.
    #    2026-11-26에 딱 100개인 줄 모르고 2개를 더해 배포했다가 운영 봇이 멈췄어요.
    #    위쪽은 `TARGET_COGS`만 실어서 못 잡으니, **모든 cog를 싣는** 별도 검사를 불러요.
    print("\n전역 슬래시 명령어 한도(100개):")
    _limit_path = os.path.join(BOT_DIR, "scripts", "test_command_limit.py")
    _proc = subprocess.run([sys.executable, _limit_path],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    _lines = [line.strip() for line in (_proc.stdout or "").splitlines()]
    for line in _lines:
        if line.startswith(("전역 슬래시", "우클릭", "❌", "✅")):
            print(f"  {line}")
    if _proc.returncode != 0:
        failed.append("전역 슬래시 명령어 한도 검사 실패 (`python scripts/test_command_limit.py`로 자세히)")

    print("\n" + "=" * 50)
    if failed:
        print("❌ 실패:", ", ".join(failed))
        sys.exit(1)
    print("✅ cog 로딩 · 명령 등록 전부 정상")


asyncio.run(main())
