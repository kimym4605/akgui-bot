"""📰 게임 패치노트 — 발로란트·롤·롤체 공식 **한국어** 패치노트를 읽어 와요 (2026-12-16).

## 어디서 오나

라이엇 공식 사이트(Next.js)의 뉴스 페이지 안 `<script id="__NEXT_DATA__">` JSON에 글마다
제목·발표 시각(`publishedAt`)·설명·대표 그림·태그가 들어 있어요. API 키도 로그인도 필요 없어요.

- 목록: 게임마다 `GAMES[...].list_url` 한 장. **'패치 노트' 태그(`machineName: patch_notes`)가 붙은 글만**
  골라요. 롤체 목록에는 할인 이벤트·영상·세트 소개가 섞여 있는데, 그런 글엔 이 태그가 없어요(12/16 확인).
- 본문: 글 페이지의 같은 JSON → `props.pageProps.page.blades[]`. 발로·롤은 `richText.body`(HTML)에 있지만
  **롤체는 챔피언·증강 변경이 `characterChanges` 칸**(`title` + `characters[].changes[].description.body`)에
  따로 있어요. 그래서 칸 종류를 가리지 않고 `title`과 HTML `body`를 나오는 순서대로 모아요(`article_html`).

## 사이트 모양이 바뀌면

`__NEXT_DATA__`가 없거나 패치노트를 하나도 못 찾으면 `parse_list`는 빈 목록을 돌려줘요 → 아무것도 안 올리고
로그만 남아요. 엉뚱한 글을 올리는 것보다 안 올리는 게 나아요.

## 🕵️ 바뀐 요원 (발로란트만)

본문의 **'요원 업데이트' 소제목 아래**(다음 큰 소제목 전까지)에서, 목록 줄·굵은 글씨가 **요원 이름과 똑같은**
것만 쳐요. '클로브의 활력 회복'처럼 스킬 이름에 섞인 건 안 쳐요(버그 수정 칸에 흔해요). 요원 이름표는
발로들과 같은 `config/balodle/agents.json`이에요 — 새 요원은 거기 한 곳에만 넣으면 돼요.
서버 기록은 📦 전적 저장소(`val_matches`)에 쌓인 것만 읽어요(HenrikDev 호출 0회).
"""
from __future__ import annotations

import asyncio
import html as html_lib
import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

import aiohttp

log = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))

PATCH_TAG = "patch_notes"          # 태그 machineName
PATCH_TAG_TITLE = "패치 노트"        # 태그 이름(machineName이 없을 때)
HTTP_TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (compatible; AkguiBot/1.0; Discord patch notes)"
AI_INPUT_CHARS = 24000             # 롤 패치노트 본문이 글자만 1만 자 남짓이에요(26.24). 넉넉히 잘라요.
SUMMARY_MAX_LINES = 5
AGENT_DAYS = 30                    # 🕵️ 우리 서버 기록은 최근 이만큼
AGENT_TOP_PLAYERS = 3
AGENT_MAX_LINES = 8
# 요원 고르는 게 의미 없는 모드는 빼요(데스매치·팀 데스매치).
AGENT_SKIP_MODES = {"deathmatch", "hurm", "teamdeathmatch"}
# 목록·관련 글 칸은 본문이 아니에요(관련 글 제목에 요원 이름이 섞이면 '바뀐 요원'으로 잘못 잡혀요).
SKIP_BLADES = {"riotbar", "articleMasthead", "articleCardCarousel"}


class Game(NamedTuple):
    key: str
    name: str          # 글 제목 줄에 보이는 이름
    short: str         # 버튼·역할에 보이는 짧은 이름
    emoji: str
    color: int
    origin: str        # 상대 주소 앞에 붙일 사이트
    list_url: str
    role_name: str     # 알림 역할 — **코드가 만들어요**(손으로 이름을 바꾸면 중복이 생겨요)


GAMES: dict[str, Game] = {
    "val": Game("val", "발로란트", "발로", "🔫", 0xFF4655, "https://playvalorant.com",
                "https://playvalorant.com/ko-kr/news/tags/patch-notes/", "🔫 발로 패치 알림"),
    "lol": Game("lol", "리그 오브 레전드", "롤", "⚔️", 0xC8AA6E, "https://www.leagueoflegends.com",
                "https://www.leagueoflegends.com/ko-kr/news/tags/patch-notes/", "⚔️ 롤 패치 알림"),
    "tft": Game("tft", "전략적 팀 전투", "롤체", "♟️", 0x8B5CF6, "https://teamfighttactics.leagueoflegends.com",
                "https://teamfighttactics.leagueoflegends.com/ko-kr/news/game-updates/", "♟️ 롤체 패치 알림"),
}


@dataclass
class Article:
    game: str
    url: str
    title: str
    published: datetime          # UTC
    description: str = ""        # 공식 한 줄 설명
    image: str | None = None     # 공식 대표 그림


# ------------------------------------------------------------------
# 글 다듬기
# ------------------------------------------------------------------
def plain(name: str) -> str:
    """역할 이름에서 이모지·기호를 떼요. 역할은 **이 이름이 정확히 일치**하는 것으로 찾아요."""
    return re.sub(r"[^0-9A-Za-z가-힣 ]", "", name or "").strip()


def html_to_plain(body: str) -> str:
    """태그를 떼고 한 줄로 (짧은 설명용)."""
    text = re.sub(r"<[^>]+>", " ", body or "")
    text = html_lib.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def html_to_text(body: str) -> str:
    """AI에게 줄 본문 — 소제목은 `##`, 목록은 `- `로 남겨 구조를 살려요."""
    s = body or ""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", s, flags=re.S | re.I)
    s = re.sub(r"<h[12][^>]*>", "\n\n## ", s, flags=re.I)
    s = re.sub(r"<h[3-6][^>]*>", "\n### ", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)
    s = re.sub(r"<(br|/p|/div|/h\d|/ul|/ol|/blockquote|/tr)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html_lib.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


# ------------------------------------------------------------------
# 목록
# ------------------------------------------------------------------
def next_data(page: str) -> dict | None:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _iter_cards(obj):
    """목록 JSON 안의 글 카드(`publishedAt`과 `title`이 있는 dict)를 나오는 순서대로."""
    if isinstance(obj, dict):
        if "publishedAt" in obj and "title" in obj:
            yield obj
            return
        for v in obj.values():
            yield from _iter_cards(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_cards(v)


def _is_patch_card(card: dict) -> bool:
    for t in card.get("tags") or []:
        if isinstance(t, dict) and (t.get("machineName") == PATCH_TAG or t.get("title") == PATCH_TAG_TITLE):
            return True
    return False


def _parse_time(raw) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def parse_list(game_key: str, page: str) -> list[Article]:
    """목록 페이지 → 패치노트 글(**오래된 것부터**). 모양이 바뀌어 못 읽으면 빈 목록."""
    game = GAMES[game_key]
    data = next_data(page)
    if data is None:
        return []
    out: list[Article] = []
    seen: set[str] = set()
    for card in _iter_cards(data):
        if not _is_patch_card(card):
            continue
        action = card.get("action") or {}
        payload = action.get("payload") or {}
        url = payload.get("url")
        if action.get("type") != "weblink" or not isinstance(url, str) or payload.get("isExternal"):
            continue
        if url.startswith("/"):
            url = game.origin + url
        if not url.startswith(game.origin + "/") or url in seen:
            continue
        published = _parse_time(card.get("publishedAt"))
        if published is None:
            continue
        seen.add(url)
        desc = card.get("description")
        desc = html_to_plain(desc.get("body") if isinstance(desc, dict) else str(desc or ""))
        media = card.get("media")
        image = media.get("url") if isinstance(media, dict) and media.get("type") == "image" else None
        out.append(Article(game_key, url, str(card.get("title") or "").strip() or "패치 노트",
                           published, desc, image))
    out.sort(key=lambda a: a.published)
    return out


# ------------------------------------------------------------------
# 본문
# ------------------------------------------------------------------
def article_html(page: str) -> str:
    """글 페이지 → 본문 HTML 한 덩어리. 칸 제목은 `<h2>`(바깥)·`<h3>`(안쪽)으로 끼워 넣어요."""
    data = next_data(page)
    page_data = (((data or {}).get("props") or {}).get("pageProps") or {}).get("page") or {}
    blades = page_data.get("blades") if isinstance(page_data, dict) else None
    parts: list[str] = []

    def walk(o, depth: int):
        if isinstance(o, dict):
            title = o.get("title")
            if isinstance(title, str) and title.strip():
                tag = "h2" if depth <= 1 else "h3"
                parts.append(f"<{tag}>{html_lib.escape(title.strip())}</{tag}>")
            body = o.get("body")
            if isinstance(body, str) and o.get("type") == "html":
                parts.append(body)
            for k, v in o.items():
                if k not in ("title", "body") and isinstance(v, (dict, list)):
                    walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth)

    for blade in blades or []:
        if isinstance(blade, dict) and blade.get("type") not in SKIP_BLADES:
            walk(blade, 1)
    return "\n".join(parts)


def highlight_image(body: str) -> str | None:
    """'패치 하이라이트' 그림(롤·롤체의 변경 요약 그림). 있으면 대표 그림보다 이게 더 쓸모 있어요."""
    m = re.search(r"패치\s*하이라이트(.{0,2500}?)<img[^>]+src=\"([^\"]+)\"", body or "", re.S)
    if not m or re.search(r"<h[12][^>]*>", m.group(1)):
        return None                   # 하이라이트 칸에 그림이 없는데 다음 칸 그림을 집지 않게
    return html_lib.unescape(m.group(2))


# ------------------------------------------------------------------
# 🕵️ 바뀐 요원
# ------------------------------------------------------------------
def _norm(name: str) -> str:
    return re.sub(r"\s+", "", html_lib.unescape(name or "")).replace("\xa0", "").lower()


def agent_name_index(agents: dict) -> dict[str, str]:
    """{정규화한 이름: 영문 이름} — 한글 이름과 별칭 둘 다."""
    out = {}
    for a in (agents or {}).values():
        if not isinstance(a, dict) or not a.get("en"):
            continue
        for n in [a.get("ko"), *(a.get("aliases") or [])]:
            if n:
                out[_norm(n)] = a["en"]
    return out


_AGENT_HEADING = re.compile(r"<h([1-4])[^>]*>(?:\s|<[^>]+>)*요원\s*업데이트(?:\s|<[^>]+>)*</h\1>", re.I)


def changed_agents(body: str, agents: dict) -> list[str]:
    """'요원 업데이트' 칸에 이름이 **그 자체로** 적힌 요원(영문 이름, 나온 순서)."""
    names = agent_name_index(agents)
    out: list[str] = []
    for m in _AGENT_HEADING.finditer(body or ""):
        rest = body[m.end():]
        nxt = re.search(r"<h[12][^>]*>", rest)
        section = rest[: nxt.start()] if nxt else rest
        for frag in re.findall(r"<(?:li|strong|b|h3|h4|p)(?:\s[^>]*)?>([^<]*)", section):
            en = names.get(_norm(frag))
            if en and en not in out:
                out.append(en)
    return out


def _agent_plays_sync(agent_ens: list[str], accounts: dict[str, int], days: int) -> dict[str, dict]:
    from utils import match_store

    want = {en.lower(): en for en in agent_ens}
    keys = set(accounts)
    games: dict[str, int] = defaultdict(int)
    per: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    if want and keys:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        owners, names = match_store.owners_query_sync(keys)   # 🪪 아이디를 바꾼 사람도(2026-12-17)
        q = {**owners, "at": {"$gte": since}, "mode": {"$nin": sorted(AGENT_SKIP_MODES)}}
        proj = {"summary.players.all_players.name": 1, "summary.players.all_players.tag": 1,
                "summary.players.all_players.character": 1, "summary.players.all_players.puuid": 1}
        for doc in match_store._matches.find(q, proj):
            summary = match_store.rename_players(doc.get("summary") or {}, names)
            for p in ((summary.get("players") or {}).get("all_players") or []):
                if not isinstance(p, dict):
                    continue
                uid = accounts.get(match_store.riot_key(p.get("name") or "", p.get("tag") or ""))
                en = want.get(str(p.get("character") or "").lower())
                if uid is None or en is None:
                    continue
                games[en] += 1
                per[en][uid] += 1
    return {en: {"games": games[en],
                 "players": sorted(per[en].items(), key=lambda kv: (-kv[1], kv[0]))}
            for en in agent_ens}


async def agent_plays(agent_ens: list[str], accounts: dict[str, int], days: int = AGENT_DAYS) -> dict[str, dict]:
    """{영문 이름: {games: 우리 서버 사람들이 그 요원으로 한 판 수, players: [(uid, 판 수), ...]}}"""
    return await asyncio.to_thread(_agent_plays_sync, agent_ens, accounts, days)


def agent_lines(agent_ens: list[str], stats: dict[str, dict], ko_of: dict[str, str]) -> list[str]:
    """임베드 칸에 넣을 줄. 많이 한 요원부터, 아무도 안 한 요원은 한 줄로 모아요."""
    played = [en for en in agent_ens if (stats.get(en) or {}).get("games")]
    unplayed = [en for en in agent_ens if en not in played]
    played.sort(key=lambda en: -stats[en]["games"])
    lines = []
    for en in played[:AGENT_MAX_LINES]:
        s = stats[en]
        who = " ".join(f"<@{uid}>({n})" for uid, n in s["players"][:AGENT_TOP_PLAYERS])
        lines.append(f"**{ko_of.get(en, en)}** {s['games']}판 · {who}")
    if unplayed:
        names = ", ".join(ko_of.get(en, en) for en in unplayed)
        lines.append(f"-# 최근 {AGENT_DAYS}일 우리 서버에서 안 한 요원: {names}")
    return lines


# ------------------------------------------------------------------
# 🤖 AI 요약
# ------------------------------------------------------------------
# 지시문을 바꾸면 올려요 — 캐시 키에 들어가서 예전 요약을 다시 쓰지 않게 돼요.
# v3(12/16): 롤체 19.2 요약이 '더블 업 경제력 축소'에 (상향)을 붙이고, 원문의 '일반에 더 가깝게'를
#   '일반 모드 수준으로'라고 세게 썼어요 → 상향·하향은 세기가 바뀌는 것에만, 정도는 원문 그대로, 명사형으로.
# v4(12/16): v3 시험에서 오공 '40/…/60% ⇒ 35/…/55%'를 '35~60% → 35~55%'로 잘못 옮기고, '초반 조합 재편성'
#   같은 해석을 붙였어요 → 범위 쓰는 법·해석 금지·'대기시간 상향' 같은 헷갈리는 말 금지. 숫자 검사도 넓혔어요.
# v5(12/16): 그래도 Haiku 4.5는 '~로 메타 다양화' 같은 해석을 계속 붙여서 요약만 Sonnet 5.5로 바꿨어요.
#   같은 원문으로 비교하니 Sonnet은 해석 없이 바뀐 것만, 숫자·내용 전부 원문과 맞았어요(2초, 한 번 약 4센트,
#   패치노트는 한 달에 6건 남짓). Sonnet이 안 되면(거절·크레딧·시간 초과) 기본 모델로 한 번 더 해요.
SUMMARY_VERSION = 5
SUMMARY_MODEL = "claude-sonnet-5-5"
SUMMARY_THINKING = {"type": "between_tools"}     # 🚨 안 넘기면 생각만 하다 빈 답 (utils.ai.ask 설명)
SUMMARY_SYSTEM = (
    "너는 한국 게임 디스코드 서버에서 공식 패치노트를 요약하는 담당이야. 주어진 패치노트 원문만 보고, "
    "플레이어에게 영향이 가장 큰 변경을 한국어로 요약해.\n"
    "규칙:\n"
    "- 딱 3~5줄. 변경이 많으면 가장 큰 것만 골라.\n"
    "- 한 줄에 변경 하나, 각 줄은 '• '로 시작. 길면 줄을 바꾸지 말고 짧게 줄여서 70자 안쪽으로.\n"
    "- '~됩니다' 같은 문장 말고 짧은 명사형으로 끝내. 예: '• 베인 Q 추가 피해량 75~115% → 85~125% (상향)'\n"
    "- (상향)·(하향)은 챔피언·요원·무기·아이템·특성·증강의 **세기**가 바뀔 때만 붙여: 세지면 (상향), 약해지면 (하향). "
    "모드·경제·보상·시스템·편의 기능 변경, 세지고 약해지는 게 섞인 줄에는 아무것도 붙이지 마.\n"
    "- 숫자·이름·정도·방향은 원문 그대로. 원문이 '~에 더 가깝게'라고 하면 '~ 수준으로'처럼 세게 바꾸지 마. "
    "원문에 없는 내용·추측·평가(사기다, 망했다 등)는 쓰지 마.\n"
    "- 단계별 수치는 원문 수열의 **첫 값~끝 값**으로 줄여: '40/45/50/55/60% ⇒ 35/40/45/50/55%'는 "
    "'40~60% → 35~55%'. 다른 수열의 값을 섞지 마.\n"
    "- 무엇이 어떻게 바뀌었는지만 써. '~로 메타 다양화', '~로 조합 재편성' 같은 결과·해석은 원문에 그렇게 써 있어도 붙이지 마.\n"
    "- 재사용 대기시간·비용·사거리처럼 숫자가 늘고 주는 건 '증가'·'감소'로 써. '상향'·'하향'이라는 말은 줄 끝 표시에만 써.\n"
    "- 큰 변경이 적을 때만 버그 수정·장식 요소를 넣어.\n"
    "- 머리말·맺음말·빈 줄 없이 '• ' 줄만 써."
)

_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_N = r"\d+(?:\.\d+)?"
_SEQ = re.compile(rf"{_N}(?:\s*/\s*{_N})+")                                  # 40/45/50/55/60
_RANGE = re.compile(rf"({_N})\s*[~～]\s*({_N})")                              # 40~60
_ARROW = re.compile(rf"({_N})[^\d→⇒]{{0,8}}?(?:→|⇒|->|>>>|에서)[^\d]{{0,12}}?({_N})")   # 60% → 40%, 6.5발에서 7발로
ARROW_WINDOW = 300     # 원문에서 바뀌기 전 값과 바뀐 값이 이만큼 안에 있어야 해요


def _flat(s: str) -> str:
    """쉼표 자리 구분(1,160)을 떼고 공백을 하나로 — 원문과 요약을 같은 모양으로 맞춰 비교해요."""
    return re.sub(r"\s+", " ", re.sub(r"(?<=\d),(?=\d{3})", "", s or ""))


def _numbers(s: str) -> set[str]:
    return set(_NUM.findall(_flat(s)))


def _num_at(n: str) -> str:
    """숫자 n이 더 긴 숫자의 일부(15 ⊂ 115, 6 ⊂ 6.5)가 아닐 때만 맞는 정규식."""
    return rf"(?<![\d.]){re.escape(n)}(?![\d]|\.\d)"


def _line_problem(line: str, src: str, src_nums: set[str]) -> str | None:
    """요약 한 줄이 원문과 안 맞는 까닭. 맞으면 None."""
    flat = _flat(line)
    missing = _numbers(flat) - src_nums
    if missing:
        return f"원문에 없는 숫자 {sorted(missing)}"
    for m in _SEQ.finditer(flat):
        seq = re.sub(r"\s*/\s*", "/", m.group())
        if not re.search(r"\s*/\s*".join(_num_at(p) for p in seq.split("/")), src):
            return f"원문에 없는 수열 {seq}"
    for a, b in _RANGE.findall(flat):
        if not re.search(rf"{_num_at(a)}(?:\s*/\s*{_N})*\s*(?:/|~|～|-|–)\s*{_num_at(b)}", src):
            return f"원문 수열과 안 맞는 범위 {a}~{b}"
    for a, b in _ARROW.findall(flat):
        if not re.search(rf"{_num_at(a)}.{{0,{ARROW_WINDOW}}}?{_num_at(b)}", src):
            return f"원문에서 {a} 다음에 {b}가 안 나옴"
    return None


def drop_unsupported(summary: str | None, source: str) -> str | None:
    """**원문과 숫자가 안 맞는 줄**은 빼요 — AI가 수치를 지어내거나 잘못 옮긴 줄이 그대로 나가지 않게.

    12/16 첫 게시 세 글은 손으로 원문과 대조했어요. 그 대조를 봇이 매번 해요.
    - 숫자 하나하나가 원문에 있는지
    - `a/b/c` 수열이 원문에 그대로 있는지
    - 범위 `a~b`가 원문의 수열 하나(첫 값 a, 끝 값 b)와 맞는지 — v3 시험의 '35~60%'(원문은 40/…/60, 35/…/55)를 잡아요
    - 화살표 `a → b`(또는 'a에서 b로')의 a 뒤에 b가 원문에서 가까이 나오는지
    쉼표만 다른 숫자(1,160 ↔ 1160)는 같은 숫자로 봐요. 2줄 미만 남으면 None(→ 공식 설명만)."""
    if not summary:
        return None
    src = _flat(source)
    src_nums = _numbers(src)
    kept, dropped = [], []
    for line in summary.splitlines():
        why = _line_problem(line, src, src_nums)
        if why:
            dropped.append(f"{line} ({why})")
        else:
            kept.append(line)
    if dropped:
        log.warning("📰 요약에서 원문과 숫자가 안 맞는 줄을 뺐어요: %s", dropped)
    return "\n".join(kept) if len(kept) >= 2 else None


def clean_summary(text: str | None) -> str | None:
    """AI 답에서 '• ' 줄만 남겨요. 모양이 이상하면 None(→ 공식 설명만 보여줘요).

    AI가 지시를 어기고 긴 줄을 두 줄로 나눠 쓰는 일이 있어요(12/16 시험: '…리플레이에서' / '빠르게 이동 가능').
    그래서 '• ' 없이 시작하는 줄은 **앞 줄에 이어 붙여요.** 첫 '• ' 앞의 줄(머리말)만 버려요."""
    lines: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line[0] in "•-*·" or re.match(r"^\d+[.)]\s", line):
            if len(lines) >= SUMMARY_MAX_LINES:
                break
            body = re.sub(r"^\d+[.)]\s*", "", line) if line[0].isdigit() else line.lstrip("•-*· ").strip()
            if body:
                lines.append("• " + body)
        elif lines:
            lines[-1] += " " + line              # 이어지는 줄
    lines = [ln if len(ln) <= 140 else ln[:139] + "…" for ln in lines]
    return "\n".join(lines) if len(lines) >= 2 else None


async def summarize(article: Article, text: str) -> str | None:
    from utils import ai

    body = (text or "")[:AI_INPUT_CHARS]
    if len(body) < 80:
        return None
    user = f"게임: {GAMES[article.game].name}\n제목: {article.title}\n\n{body}"
    out = None
    for model, thinking in ((SUMMARY_MODEL, SUMMARY_THINKING), (None, None)):     # None = 기본 모델
        out = await ai.ask(SUMMARY_SYSTEM, user, feature="패치노트요약", max_tokens=600, model=model, thinking=thinking,
                           cache_key="patchnote:" + ai.fingerprint(SUMMARY_VERSION, model or ai.DEFAULT_MODEL,
                                                                   article.url, len(body)),
                           cache_hours=None)
        if out:
            break
        log.warning("📰 %s 요약 실패: %s", model or ai.DEFAULT_MODEL, article.title)
    return drop_unsupported(clean_summary(out), body)


# ------------------------------------------------------------------
# 가져오기
# ------------------------------------------------------------------
def new_session() -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "ko-KR,ko;q=0.9"},
        timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT))


async def fetch_page(session: aiohttp.ClientSession, url: str) -> str | None:
    try:
        async with session.get(url) as resp:
            if resp.status != 200:
                log.warning("📰 %s 응답 %s", url, resp.status)
                return None
            return await resp.text()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        log.warning("📰 %s 못 읽었어요 (%s)", url, type(exc).__name__)
        return None


async def fetch_list(session: aiohttp.ClientSession, game_key: str) -> list[Article] | None:
    """None = 페이지를 못 읽음, [] = 읽었는데 패치노트를 못 찾음(사이트 모양이 바뀌었을 수 있어요)."""
    page = await fetch_page(session, GAMES[game_key].list_url)
    if page is None:
        return None
    return await asyncio.to_thread(parse_list, game_key, page)


async def fetch_article_html(session: aiohttp.ClientSession, url: str) -> str:
    page = await fetch_page(session, url)
    if page is None:
        return ""
    return await asyncio.to_thread(article_html, page)
