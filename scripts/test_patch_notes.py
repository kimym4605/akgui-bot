"""📰 게임 패치노트 자동 게시 테스트 (2026-12-16). 디스코드·DB·인터넷에 붙지 않아요.

    python scripts/test_patch_notes.py          # 가짜 페이지로 전부
    python scripts/test_patch_notes.py --live   # + 실제 라이엇 사이트 목록·최신 글을 읽어 봐요(올리지는 않아요)

보는 것:
  1. 목록에서 '패치 노트' 태그 글만, 영상·외부 링크·다른 사이트 주소는 빼고, 오래된 것부터
  2. 본문: 롤체처럼 칸(`characterChanges`)에 나뉜 변경도 모으고, 관련 글 칸은 빼요
  3. 🕵️ 바뀐 요원: '요원 업데이트' 칸에서 이름이 그 자체로 적힌 것만(스킬 이름·버그 수정 칸은 아님)
  4. 패치 하이라이트 그림, AI 요약 다듬기, 요원 줄, 임베드 길이
  5. 확인 루프: 오래된 글 안 올림(처음 보는 게임은 최신 글 하나는 올림)·게임마다 최대 개수·이미 올린 글 건너뜀·실패하면 다시 하게 풀어 둠
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
os.environ["MONGODB_DB_NAME"] = "agwi_profile_test"
sys.stdout.reconfigure(encoding="utf-8")

import discord  # noqa: E402

from utils import patch_notes as pn  # noqa: E402

failed = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + ("" if ok else f" — {detail}"))
    if not ok:
        failed.append(name)


def page_with(data) -> str:
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data, ensure_ascii=False)}</script></html>'


def card(title, url, at, tags=True, kind="weblink", external=False, desc="", img=None):
    c = {"title": title, "publishedAt": at,
         "action": {"type": kind, "payload": {"url": url, **({"isExternal": True} if external else {})}},
         "description": {"type": "html", "body": desc},
         "tags": [{"machineName": "patch_notes", "title": "패치 노트"}] if tags else []}
    if img:
        c["media"] = {"type": "image", "url": img}
    return c


AGENTS = {
    "jett": {"ko": "제트", "en": "Jett", "aliases": ["젯"]},
    "clove": {"ko": "클로브", "en": "Clove", "aliases": []},
    "kayo": {"ko": "케이/오", "en": "KAY/O", "aliases": ["케이오"]},
    "sage": {"ko": "세이지", "en": "Sage", "aliases": []},
    "omen": {"ko": "오멘", "en": "Omen", "aliases": []},
}


def test_list():
    print("[1] 목록")
    data = {"props": {"pageProps": {"blades": [{"items": [
        card("발로란트 13.11 패치 노트", "/ko-kr/news/game-updates/valorant-patch-notes-13-11", "2026-12-01T14:00:00.000Z",
             desc="<p>워든이&nbsp;상향되었고</p>", img="https://img/1.jpg"),
        card("발로란트 13.10 패치 노트", "/ko-kr/news/game-updates/valorant-patch-notes-13-10", "2026-11-10T14:00:00.000Z"),
        card("할인 이벤트", "/ko-kr/news/game-updates/sale", "2026-12-02T14:00:00.000Z", tags=False),
        card("패치 영상", "https://www.youtube.com/watch?v=x", "2026-12-03T14:00:00.000Z", kind="youtube_video"),
        card("외부 링크", "https://playvalorant.com/ko-kr/x", "2026-12-03T14:00:00.000Z", external=True),
        card("다른 사이트", "https://evil.example/ko-kr/x", "2026-12-03T14:00:00.000Z"),
        card("발로란트 13.11 패치 노트", "/ko-kr/news/game-updates/valorant-patch-notes-13-11", "2026-12-01T14:00:00.000Z"),
    ]}]}}}
    arts = pn.parse_list("val", page_with(data))
    check("패치노트 태그 글 2개만 (이벤트·영상·외부·다른 사이트·중복 빼고)", len(arts) == 2, str([a.title for a in arts]))
    check("오래된 것부터", [a.title for a in arts] == ["발로란트 13.10 패치 노트", "발로란트 13.11 패치 노트"],
          str([a.title for a in arts]))
    a = arts[-1]
    check("상대 주소 → 전체 주소", a.url == "https://playvalorant.com/ko-kr/news/game-updates/valorant-patch-notes-13-11", a.url)
    check("발표 시각은 UTC", a.published == datetime(2026, 12, 1, 14, tzinfo=timezone.utc), str(a.published))
    check("설명은 태그 떼고 한 줄", a.description == "워든이 상향되었고", repr(a.description))
    check("대표 그림", a.image == "https://img/1.jpg", str(a.image))
    check("모양이 바뀐 페이지 → 빈 목록", pn.parse_list("val", "<html>no data</html>") == [])


def test_body():
    print("[2] 본문")
    data = {"props": {"pageProps": {"page": {"blades": [
        {"type": "riotbar", "title": "메뉴"},
        {"type": "articleMasthead", "title": "전략적 팀 전투 19.2 패치"},
        {"type": "patchNotesRichText", "richText": {"type": "html", "body": "<p>머리말&nbsp;입니다</p>"}},
        {"type": "characterChanges", "title": "패치 하이라이트", "characters": [{"changes": [
            {"description": {"type": "html", "body": '<p><img src="https://img/hl.png" width="1"></p>'}}]}]},
        {"type": "characterChanges", "title": "대규모 변경 사항", "characters": [{"changes": [
            {"title": "특성", "description": {"type": "html", "body": "<ul><li>재즈 피해량 10 &gt;&gt;&gt; 12</li></ul>"}}]}]},
        {"type": "articleCardCarousel", "title": "관련 글", "items": [{"title": "제트 이야기"}]},
    ]}}}}
    body = pn.article_html(page_with(data))
    text = pn.html_to_text(body)
    check("칸 제목이 소제목으로", "## 대규모 변경 사항" in text and "### 특성" in text, text)
    check("칸 안 변경도 모음 (롤체)", "- 재즈 피해량 10 >>> 12" in text, text)
    check("메뉴·머리 칸·관련 글 칸은 뺌", "메뉴" not in text and "관련 글" not in text and "19.2 패치" not in text, text)
    check("&nbsp; 풀기", "머리말 입니다" in text, text)
    check("패치 하이라이트 그림", pn.highlight_image(body) == "https://img/hl.png", str(pn.highlight_image(body)))
    no_img = "<h2>패치 하이라이트</h2><p>글만</p><h2>버그 수정</h2><p><img src=\"https://img/bug.png\"></p>"
    check("하이라이트 칸에 그림이 없으면 다음 칸 그림을 안 집음", pn.highlight_image(no_img) is None)
    check("본문 없는 페이지 → 빈 문자열", pn.article_html("<html></html>") == "")


def test_agents():
    print("[3] 🕵️ 바뀐 요원")
    body = (
        "<h1>전체 플랫폼</h1><h2>요원 업데이트</h2><ul>"
        "<li>클로브<br><i>설명</i><ul><li class=\"x\"><strong>활력 회복</strong><ul><li>15% &gt;&gt;&gt; 10%</li></ul></li></ul></li>"
        "<li>젯<ul><li>질풍 조정</li></ul></li>"
        "<li>케이/오<ul><li>억제</li></ul></li>"
        "<li>오멘이 어쩌고 하는 문장</li>"
        "</ul><h2>버그 수정</h2><ul><li>세이지<ul><li>버그</li></ul></li><li><strong>클로브의 활력 회복</strong></li></ul>"
        "<h1>PC 한정</h1><h2><span>요원&nbsp;업데이트</span></h2><ul><li><strong>세이지</strong> 회복</li><li>클로브</li></ul>"
    )
    got = pn.changed_agents(body, AGENTS)
    check("요원 칸의 이름만, 나온 순서, 중복 없이", got == ["Clove", "Jett", "KAY/O"], str(got))
    check("문장 속 이름(오멘)·버그 수정 칸(세이지)은 안 침", "Omen" not in got and "Sage" not in got, str(got))
    check("요원 칸이 없으면 빈 목록", pn.changed_agents("<h2>무기 업데이트</h2><li>제트</li>", AGENTS) == [])

    stats = {"Clove": {"games": 12, "players": [(1, 7), (2, 3), (3, 1), (4, 1)]},
             "Jett": {"games": 30, "players": [(5, 30)]},
             "KAY/O": {"games": 0, "players": []}}
    lines = pn.agent_lines(["Clove", "Jett", "KAY/O"], stats, {"Clove": "클로브", "Jett": "제트", "KAY/O": "케이/오"})
    check("많이 한 요원부터", lines[0].startswith("**제트** 30판") and lines[1].startswith("**클로브** 12판"), str(lines))
    check("사람은 3명까지", lines[1].count("<@") == 3 and "<@1>(7)" in lines[1], lines[1])
    check("안 한 요원은 한 줄로", lines[-1].startswith("-# ") and "케이/오" in lines[-1], lines[-1])


def test_summary_and_embed():
    print("[4] 요약·임베드")
    raw = "다음은 요약입니다.\n• 베인 상향 (상향)\n- 아리 Q 피해량 80 >>> 70 (하향)\n1. 새 아이템 추가\n\n* 버그 수정\n• 하나\n• 둘"
    s = pn.clean_summary(raw)
    lines = s.splitlines() if s else []
    check("머리말은 빼고 '• ' 줄로 맞춤", lines[:3] == ["• 베인 상향 (상향)", "• 아리 Q 피해량 80 >>> 70 (하향)", "• 새 아이템 추가"], str(lines))
    check("최대 5줄", len(lines) == 5, str(lines))
    wrapped = "• 리플레이 북마크 기능 추가: 게임 중 중요한 순간을 북마크하여 리플레이에서\n  빠르게 이동 가능\n• 사이퍼 60초 → 45초 (상향)"
    check("두 줄로 나뉜 줄은 앞 줄에 이어 붙임 (12/16 실제 답)",
          pn.clean_summary(wrapped).splitlines()[0].endswith("리플레이에서 빠르게 이동 가능"), pn.clean_summary(wrapped))
    many = "\n".join(f"• 변경 {i}\n  이어짐 {i}" for i in range(11))
    got_many = pn.clean_summary(many).splitlines()
    check("11줄을 써도 5줄까지, 5번째 줄의 이어짐은 살림", len(got_many) == 5 and got_many[-1] == "• 변경 4 이어짐 4", str(got_many))
    check("줄이 1개뿐이면 None(공식 설명만)", pn.clean_summary("• 하나만") is None)
    src = "## 챔피언\n- 세라핀 피해량 550/825/1,160 >>> 520/780/1,150\n- 그레이브즈 계수 60% >>> 40%\n- 베인 상향"
    kept = pn.drop_unsupported("• 세라핀 550/825/1160 → 520/780/1150 (하향)\n• 그레이브즈 60% → 45% (하향)\n• 베인 상향", src)
    check("원문에 없는 숫자(45%)가 든 줄만 뺌, 쉼표 차이(1,160↔1160)는 같은 숫자",
          kept == "• 세라핀 550/825/1160 → 520/780/1150 (하향)\n• 베인 상향", str(kept))
    check("빼고 나서 1줄만 남으면 None", pn.drop_unsupported("• 그레이브즈 60% → 45%\n• 베인 상향", src) is None)
    wk = ("### W - 분신 전사\n- 분신 피해량: 40/45/50/55/60% ⇒ 35/40/45/50/55%\n"
          "### R - 회전격\n- 재사용 대기시간: 130/110/90초 ⇒ 130/120/110초\n- 연사 속도: 초당 6.5발 → 7발")
    check("범위가 원문 수열과 맞으면 둠 (40~60% → 35~55%)",
          pn._line_problem("• 오공 W 40~60% → 35~55% (하향)", pn._flat(wk), pn._numbers(wk)) is None)
    check("수열을 섞은 범위는 뺌 (v3 시험의 35~60%)",
          "범위" in (pn._line_problem("• 오공 W 35~60% → 35~55% (하향)", pn._flat(wk), pn._numbers(wk)) or ""))
    check("수열·'에서 ~로'·소수 그대로면 둠",
          pn._line_problem("• 오공 R 130/110/90초에서 130/120/110초로 증가, 연사 속도 6.5발 → 7발", pn._flat(wk), pn._numbers(wk)) is None)
    check("화살표 앞뒤가 뒤바뀌면 뺌 (7발 → 6.5발)",
          pn._line_problem("• 연사 속도 7발 → 6.5발", pn._flat(wk), pn._numbers(wk)) is not None)
    check("원문에 없는 수열은 뺌", pn._line_problem("• R 130/100/90초", pn._flat(wk), pn._numbers(wk)) is not None)
    check("15는 115의 일부로 치지 않음", pn._numbers("115%") == {"115"} and
          pn._line_problem("• 15 → 7", pn._flat("115 → 7"), pn._numbers("15 115 → 7")) is not None)
    check("지시문: 상향·하향은 세기가 바뀔 때만", "세기" in pn.SUMMARY_SYSTEM and pn.SUMMARY_VERSION >= 3)
    check("빈 답 → None", pn.clean_summary(None) is None)

    # 요약 모델: Sonnet(생각 끔) → 안 되면 기본 모델
    from utils import ai as ai_mod
    calls = []
    body_src = "## 챔피언\n- 베인 Q 추가 피해량: 75/85/95/105/115% ⇒ 85/95/105/115/125%\n- 레오나 방어력: 43 ⇒ 38\n" * 3

    async def fake_ask(system, user, *, feature, max_tokens=500, model=None, thinking=None, cache_key=None, cache_hours=72.0):
        calls.append((model, thinking, cache_key))
        if model == pn.SUMMARY_MODEL and sonnet_fails:
            return None
        return "• 베인 Q 75~115% → 85~125% (상향)\n• 레오나 방어력 43 → 38 (하향)"

    real_ask, ai_mod.ask = ai_mod.ask, fake_ask
    try:
        art = pn.Article("lol", "https://x/lol", "롤 패치", datetime.now(timezone.utc), "", None)
        sonnet_fails = False
        got = asyncio.run(pn.summarize(art, body_src))
        check("요약은 Sonnet에 생각을 끄고 물어봄", calls == [(pn.SUMMARY_MODEL, {"type": "between_tools"}, calls[0][2])]
              and got and got.count("• ") == 2, str(calls))
        calls.clear(); sonnet_fails = True
        got = asyncio.run(pn.summarize(art, body_src))
        check("Sonnet이 안 되면 기본 모델로 한 번 더", [c[0] for c in calls] == [pn.SUMMARY_MODEL, None] and got is not None, str(calls))
        check("모델마다 캐시 키가 다름", calls[0][2] != calls[1][2])
    finally:
        ai_mod.ask = real_ask

    from cogs import patch_notes as cog
    art = pn.Article("val", "https://playvalorant.com/x", "발로란트 13.12 패치 노트",
                     datetime(2026, 12, 16, tzinfo=timezone.utc), "공식 설명", "https://img/b.jpg")
    long_lines = [f"**요원{i}** {i}판 · " + "<@123456789012345678>(9) " * 3 for i in range(20)]
    e = cog.post_embed(art, "• 하나\n• 둘", long_lines, "https://img/hl.png")
    check("요원 칸은 1024자 안", e.fields and len(e.fields[0].value) <= 1024, str(len(e.fields[0].value) if e.fields else 0))
    check("공식 설명은 인용, 요약은 그 아래", e.description.startswith("> 공식 설명") and "🤖 한눈에 보기" in e.description, e.description)
    check("하이라이트 그림·게임 색", e.image.url == "https://img/hl.png" and e.color.value == pn.GAMES["val"].color)
    check("AI 요약이 있으면 꼬리말에 알림", "AI" in (e.footer.text or ""), e.footer.text)
    e2 = cog.post_embed(art, None, [], None)
    check("요약이 없으면 AI 말도 없음, 요원 칸 없음", "AI" not in (e2.footer.text or "") and not e2.fields, e2.footer.text)

    view = cog.post_view(art)
    ids = [getattr(i, "custom_id", None) for i in view.children]
    check("글 버튼: 원문 링크 + 그 게임 알림", view.children[0].url == art.url and "akgui:patch:role:val" in ids, str(ids))
    for key in pn.GAMES:
        pv = cog.panel_view(key)
        check(f"{key} 패널 버튼 = 그 게임 알림 하나", [i.custom_id for i in pv.children] == [f"akgui:patch:role:{key}"],
              str([i.custom_id for i in pv.children]))
    check("발로 패널에만 🕵️ 요원 안내", "🕵️" in cog.panel_embed("val").description
          and "🕵️" not in cog.panel_embed("lol").description)
    check("패널 제목은 그 게임", cog.panel_embed("tft").title == "♟️ 전략적 팀 전투 패치노트", cog.panel_embed("tft").title)
    check("기본 채널이 게임마다 따로 있음", set(cog.DEFAULT_CHANNELS) == set(pn.GAMES)
          and len(set(cog.DEFAULT_CHANNELS.values())) == len(pn.GAMES), str(cog.DEFAULT_CHANNELS))
    check("역할 이름이 이모지 떼도 서로 다름", len({pn.plain(g.role_name) for g in pn.GAMES.values()}) == 3)


async def test_loop():
    print("[5] 확인 루프")
    from cogs import patch_notes as cog

    now = datetime.now(timezone.utc)

    def art(game, n, days_ago):
        return pn.Article(game, f"{pn.GAMES[game].origin}/p{n}", f"{game} {n}", now - timedelta(days=days_ago))

    lists = {"val": [art("val", 1, 10), art("val", 2, 1)],
             "lol": [art("lol", 3, 2.5), art("lol", 4, 2), art("lol", 5, 0.5)],
             "tft": [art("tft", 6, 20), art("tft", 7, 15)]}   # 한 번도 안 올린 게임, 둘 다 오래됨
    claimed, released, posts, fetched, wrong_channel = set(["https://playvalorant.com/p2"]), [], [], [], []

    async def fake_list(session, key):
        fetched.append(key)
        return lists[key]

    async def fake_claim(url, *a):
        if url in claimed:
            return False
        claimed.add(url)
        return True

    async def fake_has_any(game):
        return any(u.startswith(pn.GAMES[game].origin + "/") for u in claimed)

    async def fake_release(url):
        released.append(url)

    class Ch:
        def __init__(self, game):
            self.game, self.id = game, hash(game)

    c = cog.PatchNotes.__new__(cog.PatchNotes)
    c._lock, c._warned, c._tasks = asyncio.Lock(), set(), set()
    c._reset_watch()

    async def fake_post(channel, session, a):
        if channel.game != a.game:
            wrong_channel.append((channel.game, a.url))
        if a.url.endswith("p4"):
            raise discord.HTTPException(type("R", (), {"status": 500, "reason": "x"})(), "boom")
        posts.append(a.url)

    store = cog.patch_note_store
    old = (pn.fetch_list, store.claim, store.release, store.has_any, asyncio.sleep)

    async def no_sleep(_):
        return None
    pn.fetch_list, store.claim, store.release, store.has_any = fake_list, fake_claim, fake_release, fake_has_any
    cog.asyncio.sleep = no_sleep
    c.post = fake_post
    try:
        c.channel = lambda key: None
        check("패널이 없으면 아무것도 안 함 (목록도 안 읽음)", await c.check() == [] and not posts and not fetched, str(fetched))
        c.channel = lambda key: Ch(key) if key == "val" else None
        await c.check()
        check("패널 있는 게임(발로)만 읽음", fetched == ["val"], str(fetched))
        c.channel = lambda key: Ch(key)
        got = await c.check()
        check("글은 그 게임 채널로", not wrong_channel, str(wrong_channel))
        lists["tft"] = None                                   # 다음 확인: 롤체 목록을 못 읽음
        lists["val"].append(art("val", 8, 20))                # 이미 올린 게임에 오래된 글이 끼어도
        ok_before = dict(c._ok_at)
        got2 = await c.check()
    finally:
        pn.fetch_list, store.claim, store.release, store.has_any, cog.asyncio.sleep = old
    check(f"{cog.FRESH_DAYS}일 지난 글(val 1)은 안 올림", "https://playvalorant.com/p1" not in posts, str(posts))
    check("이미 올린 글(val 2)은 건너뜀", "https://playvalorant.com/p2" not in posts, str(posts))
    check(f"게임마다 최대 {cog.MAX_PER_GAME}개 — 가장 새 것들(lol 4·5), lol 3은 안 함",
          "https://www.leagueoflegends.com/p3" not in claimed, str(sorted(claimed)))
    check("실패한 글(lol 4)은 다시 하게 풀어 둠", "https://www.leagueoflegends.com/p4" in released, str(released))
    check("처음 보는 게임(롤체)은 오래됐어도 최신 글 하나(tft 7)만, 그 전 글(tft 6)은 안 올림",
          "https://teamfighttactics.leagueoflegends.com/p7" in posts
          and "https://teamfighttactics.leagueoflegends.com/p6" not in claimed, str(posts))
    check("첫 확인에서 올린 글 = 롤체 7, 롤 5 (발표 순서대로)", got == ["tft 7", "lol 5"], str(got))
    check("두 번째 확인: 이미 올린 게임은 오래된 글을 안 올림, 목록 못 읽은 게임은 건너뜀",
          "https://playvalorant.com/p8" not in claimed and got2 == [], f"{got2} {sorted(claimed)}")


    # 🩺 확인 시각 기록 (첫 전체 확인: 롤은 lol 4 게시 실패 / 두 번째: 롤체 목록 못 읽음, 롤은 회복)
    check("글 올리기에 실패한 게임은 '잘 확인함'으로 안 침", set(ok_before) == {"val", "tft"}, str(ok_before))
    check("목록을 못 읽으면 까닭이 남고 시각은 그대로, 회복한 게임은 까닭이 지워짐",
          set(c._problem) == {"tft"} and c._ok_at["tft"] == ok_before["tft"] and "lol" in c._ok_at, str(c._problem))


async def test_watch():
    print("[6] 🩺 확인이 잘 되고 있나")
    import logging
    from cogs import patch_notes as cog

    c = cog.PatchNotes.__new__(cog.PatchNotes)
    c.bot = None
    c._reset_watch()
    c.channel = lambda key: object() if key != "tft" else None      # 롤체는 올릴 채널이 없음
    dms, logs, dm_ok = [], [], [True]

    async def fake_send(bot, kind, text, **kw):
        dms.append(text)
        return dm_ok[0]

    class Catch(logging.Handler):
        def emit(self, r):
            logs.append(r.getMessage())

    handler, level = Catch(), cog.log.level
    cog.log.addHandler(handler)
    cog.log.setLevel(logging.INFO)
    old, cog.ops_alert.send = cog.ops_alert.send, fake_send
    normal = lambda: sum("확인 정상" in x for x in logs)  # noqa: E731
    h = lambda n: t0 + timedelta(hours=n)  # noqa: E731
    try:
        t0 = c._started = datetime(2026, 12, 31, 3, 0, tzinfo=timezone.utc)      # 12:00 KST
        await c.watch(h(0))
        check("켜자마자(아직 확인 전)엔 '정상' 로그도 DM도 없음", not logs and not dms, f"{logs} {dms}")
        c._ok_at = {"val": h(0), "lol": h(0)}
        await c.watch(h(0.1))
        await c.watch(h(1))
        check("잘 되면 '정상' 로그는 하루 한 번, 채널 없는 롤체는 안 적음",
              normal() == 1 and "발로·롤 " in logs[0] and not dms, str(logs))
        c._ok_at = {"val": h(12.5), "lol": h(12.5)}
        await c.watch(h(12.6))
        check("KST 날짜가 바뀌면 다시 한 번", normal() == 2, str(logs))
        c._ok_at["val"], c._problem["lol"] = h(15.4), "공식 사이트를 못 읽었어요"
        await c.watch(h(15.4))
        check(f"{cog.STALE_HOURS}시간 전에는 DM 없음", not dms, str(dms))
        dm_ok[0] = False
        await c.watch(h(15.5))
        dm_ok[0] = True
        await c.watch(h(15.6))
        await c.watch(h(15.7))
        check("3시간 넘으면 그 게임만 까닭과 함께 DM, 실패하면 다시, 보낸 뒤엔 또 안 보냄",
              len(dms) == 2 and "롤" in dms[1] and "못 읽었어요" in dms[1] and "발로" not in dms[1], str(dms))
        c._ok_at["lol"] = h(16)
        c._problem.clear()
        await c.watch(h(16.1))
        check("다시 되면 기록하고 DM 표시를 풂", not c._alerted and any("다시 돼요" in x for x in logs), str(logs))
        await c.watch(h(20))
        check("확인 루프가 통째로 멈추면(까닭 없음) 전부 DM", len(dms) == 3 and "발로" in dms[2] and "멈췄거나" in dms[2],
              str(dms[2:]))
        n = normal()
        await c.watch(h(40))
        check("안 되는 동안엔 날이 바뀌어도 '정상'이라고 안 씀", normal() == n, str(logs))
    finally:
        cog.ops_alert.send = old
        cog.log.removeHandler(handler)
        cog.log.setLevel(level)


async def test_live():
    print("[live] 실제 라이엇 사이트 (올리지는 않아요)")
    from utils.balodle_data import AGENTS as REAL_AGENTS
    async with pn.new_session() as session:
        for key, game in pn.GAMES.items():
            arts = await pn.fetch_list(session, key)
            check(f"{game.short} 목록을 읽고 패치노트를 찾음", bool(arts), str(arts))
            if not arts:
                continue
            a = arts[-1]
            body = await pn.fetch_article_html(session, a.url)
            text = pn.html_to_text(body)
            agents = pn.changed_agents(body, REAL_AGENTS) if key == "val" else []
            print(f"     최신: {a.title} ({a.published.astimezone(pn.KST):%m/%d %H:%M} KST) 본문 {len(text)}자 "
                  f"하이라이트 {'있음' if pn.highlight_image(body) else '없음'} 바뀐 요원 {agents}")
            check(f"{game.short} 최신 글 본문을 읽음", len(text) > 200, str(len(text)))
            await asyncio.sleep(1)


test_list()
test_body()
test_agents()
test_summary_and_embed()
asyncio.run(test_loop())
asyncio.run(test_watch())
if "--live" in sys.argv:
    asyncio.run(test_live())

print("\n" + "=" * 50)
if failed:
    print("❌ 실패:", ", ".join(failed))
    sys.stdout.flush()
    os._exit(1)
print("✅ 패치노트 테스트 전부 통과")
sys.stdout.flush()
os._exit(0)
