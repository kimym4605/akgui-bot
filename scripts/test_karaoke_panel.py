"""🎤 노래방 리모컨 패널 (2026-12-19). 디스코드·유튜브에 붙지 않아요(가짜 방·채널).

사용자 결정: ① 곡이 넘어가면 패널을 맨 아래로 다시 올림(예약 변동은 그 자리 수정)
② ➕ 예약은 노래방 통화방 안에서만 ③ 노래방에선 곡마다 오던 메시지 대신 패널만 바꿈.
"""
import asyncio
import os
import sys
import types
from types import SimpleNamespace

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

import discord  # noqa: E402

if "yt_dlp" not in sys.modules:
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=None)

from cogs import music  # noqa: E402
from utils import karaoke_panel  # noqa: E402

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


KARAOKE, MADE, OTHER, PANEL_CH = 100, 200, 300, 900
music._get_karaoke_channel_id = lambda: KARAOKE

# 실제 data/settings.json을 건드리지 않게 위치 저장을 메모리로 바꿔요.
_loc = {"v": None}
karaoke_panel.load_location = lambda: _loc["v"]
karaoke_panel.save_location = lambda c, m: _loc.__setitem__("v", {"channel": c, "message": m})


def T(title, dur=200, who="민영", uid=1):
    return music.Track(title=title, webpage_url=f"https://youtu.be/{abs(hash(title)) % 99999}",
                       duration=dur, requester_name=who, requester_id=uid)


class Ch:
    def __init__(self, cid):
        self.id = cid
        self.name = f"ch{cid}"
        self.members = []


class FakeVC:
    def __init__(self, channel, playing=False, paused=False):
        self.channel = channel
        self.playing, self.paused = playing, paused

    def is_playing(self):
        return self.playing

    def is_paused(self):
        return self.paused


class Guild:
    def __init__(self):
        self.id = 1
        self.voice_client = None


class FakeMember(discord.Member):
    """discord.Member 검사(isinstance)는 통과하고 voice만 가진 가짜 회원."""
    def __init__(self, voice):
        self.__dict__["_fake_voice"] = voice


# discord.Member.voice는 property라 가짜 회원에서 읽게 바꿔요(이 테스트 안에서만).
discord.Member.voice = property(lambda self: self.__dict__.get("_fake_voice"))


def it_for(guild, voice_ch):
    voice = SimpleNamespace(channel=voice_ch) if voice_ch else None
    return SimpleNamespace(user=FakeMember(voice), guild=guild)


def new_cog():
    cog = music.Music.__new__(music.Music)
    cog.bot = SimpleNamespace(get_channel=lambda cid: None)
    cog.states = {}
    cog.yt_blocked_until = 0.0
    cog._panel_lock = asyncio.Lock()
    cog._panel_sig = None
    cog._panel_serial = None
    cog._panel_wake = None
    return cog


print("[1] 화면 그리기")
e = karaoke_panel.build_embed(current=None, queue=[], karaoke_id=KARAOKE)
check("비었을 때 첫 곡 안내", "첫 곡" in e.description and f"<#{KARAOKE}>" in e.description, e.description)
cur = T("[MV] 아이유 - 밤편지 [Official]", 253)
q = [T(f"곡{i}", 180, who=f"사람{i}") for i in range(20)]
e = karaoke_panel.build_embed(current=cur, queue=q, karaoke_id=KARAOKE, paused=True,
                              repeat_label="🔁 전체 반복", volume_pct=120, last_action="⏭️ 웅냥몬")
check("지금 곡·일시정지 표시", "지금 부르는 곡" in e.description and "일시정지" in e.description)
check("제목의 [ ]가 링크를 깨지 않게 바뀜", "(MV) 아이유" in e.description and "[MV]" not in e.description,
      e.description[:120])
check("예약 수·합계 시간", "예약 20곡" in e.description and "약 1시간 0분" in e.description, e.description)
check("15곡까지만 + 나머지 개수", "`15` 곡14" in e.description and "`16`" not in e.description
      and "5곡 더" in e.description)
check("꼬리말에 반복·음량·마지막 조작", all(x in e.footer.text for x in ("전체 반복", "120%", "⏭️ 웅냥몬")),
      e.footer.text)
check("설명 4000자 안", len(e.description) <= 4000)
e = karaoke_panel.build_embed(current=None, queue=[], elsewhere_id=MADE, karaoke_id=KARAOKE)
check("다른 방에서 노래 중이면 그 방 안내", f"<#{MADE}>" in e.description)
check("시간 표기", karaoke_panel.fmt_duration(3725) == "1:02:05" and karaoke_panel.fmt_duration(None) == "?:??")

print("[2] 누가 누를 수 있나")
g = Guild()
cog = new_cog()
karaoke, made = Ch(KARAOKE), Ch(MADE)
check("예약: 통화방 밖이면 거절", "들어가서" in (cog.panel_access(it_for(g, None), reserve=True) or ""))
check("예약: 다른 방(/방만들기 방 포함)이면 거절",
      "들어가서" in (cog.panel_access(it_for(g, made), reserve=True) or ""))
check("예약: 노래방 안이면 통과", cog.panel_access(it_for(g, karaoke), reserve=True) is None)
g.voice_client = FakeVC(made, playing=True)
check("예약: 봇이 다른 방에서 노래 중이면 거절",
      "나오는 중" in (cog.panel_access(it_for(g, karaoke), reserve=True) or ""))
g.voice_client = FakeVC(made, playing=False)
check("예약: 봇이 다른 방에서 쉬는 중이면 통과", cog.panel_access(it_for(g, karaoke), reserve=True) is None)
g.voice_client = None
check("조작: 봇이 없으면 안내", "안 나오고" in (cog.panel_access(it_for(g, karaoke), reserve=False) or ""))
g.voice_client = FakeVC(karaoke, playing=True)
check("조작: 봇과 같은 방이면 통과", cog.panel_access(it_for(g, karaoke), reserve=False) is None)
check("조작: 다른 방이면 거절", "그 방에 있는 사람만" in (cog.panel_access(it_for(g, made), reserve=False) or ""))

print("[3] 노래방이면 패널이 맡음")
_loc["v"] = None
check("패널이 없으면 예전처럼 메시지", not cog._panel_covers(karaoke))
_loc["v"] = {"channel": PANEL_CH, "message": 1}
check("패널이 있으면 노래방은 패널이 맡음", cog._panel_covers(karaoke))
check("/방만들기 방은 예전 그대로", not cog._panel_covers(made))


class PanelChannel:
    def __init__(self, guild):
        self.id = PANEL_CH
        self.guild = guild
        self.last_message_id = 1
        self.sent, self.edited, self.deleted = [], [], []
        self._next = 10

    async def send(self, **kw):
        self._next += 1
        self.sent.append(kw)
        self.last_message_id = self._next
        return SimpleNamespace(id=self._next)

    def get_partial_message(self, mid):
        ch = self

        class PM:
            async def edit(self, **kw):
                ch.edited.append((mid, kw))

            async def delete(self):
                ch.deleted.append(mid)
        return PM()


async def refresh_tests():
    print("[4] 패널 고치기·맨 아래로")
    g = Guild()
    ch = PanelChannel(g)
    cog = new_cog()
    cog.bot = SimpleNamespace(get_channel=lambda cid: ch if cid == PANEL_CH else None)
    _loc["v"] = {"channel": PANEL_CH, "message": 1}
    g.voice_client = FakeVC(Ch(KARAOKE), playing=True)
    st = cog._get_state(g.id)

    await cog.refresh_panel()
    check("처음엔 그 자리에서 고침", len(ch.edited) == 1 and not ch.sent)
    await cog.refresh_panel()
    check("바뀐 게 없으면 안 건드림", len(ch.edited) == 1 and not ch.sent)

    st.current, st.play_serial = T("첫 곡"), 1
    await cog.refresh_panel()
    check("새 곡인데 패널이 맨 아래면 그 자리에서 고침", len(ch.edited) == 2 and not ch.sent)

    st.queue.append(T("예약 곡"))
    ch.last_message_id = 555          # 그새 누가 채팅을 침
    await cog.refresh_panel()
    check("예약만 늘면 맨 아래로 안 옮김", len(ch.edited) == 3 and not ch.sent)

    st.current, st.play_serial = st.queue.popleft(), 2
    await cog.refresh_panel()
    check("곡이 넘어가고 채팅이 쌓였으면 새로 올리고 옛 패널 지움",
          len(ch.sent) == 1 and ch.deleted == [1] and _loc["v"]["message"] == 11, f"{ch.sent} {ch.deleted}")
    check("새 패널에도 버튼", isinstance(ch.sent[0].get("view"), music.KaraokePanelView))

    st.last_action = "⏸️ 민영"
    await cog.refresh_panel()
    check("새 패널 번호로 고침", ch.edited[-1][0] == 11)

    print("[5] 노래방에선 곡마다 메시지 대신 본인에게만")
    g2 = Guild()
    cog2 = new_cog()
    told, public = [], []

    class Notify(discord.Interaction):
        def __init__(self):
            pass
    n = Notify.__new__(Notify)
    n.__dict__["followup"] = SimpleNamespace(send=lambda text, **kw: _rec(told, text, kw))
    text_channel = SimpleNamespace(send=lambda *a, **kw: _rec(public, a, kw))
    vc = FakeVC(Ch(KARAOKE), playing=True)

    async def fake_join(guild, voice_channel):
        guild.voice_client = vc
        return vc
    cog2._join = fake_join
    cog2.kick_panel = lambda: None
    orig_credit = music._credit_karaoke_mission

    async def no_credit(*a, **k):
        return None
    music._credit_karaoke_mission = no_credit
    info = {"title": "노래", "webpage_url": "https://youtu.be/x", "duration": 100, "url": "https://x",
            "format_id": "251"}
    await cog2.add_track_and_play(g2, Ch(KARAOKE), text_channel, "민영", "https://youtu.be/x",
                                  requester=SimpleNamespace(id=7), notify=n, info=info)
    check("노래방: 채팅엔 안 올리고 본인에게만 '예약했어요'",
          not public and told and "예약했어요" in told[0][0] and told[0][1].get("ephemeral"), f"{public} {told}")
    check("곡에 신청자 ID 저장", cog2.states[g2.id].queue[-1].requester_id == 7)
    told.clear()
    vc.channel = Ch(MADE)        # 봇이 /방만들기 방에서 노래 중(다른 방 거절에 걸리지 않게)
    await cog2.add_track_and_play(g2, Ch(MADE), text_channel, "민영", "https://youtu.be/x",
                                  requester=SimpleNamespace(id=7), notify=n, info=info)
    embeds = [kw.get("embed") for _a, kw in public]
    check("/방만들기 방: 예전처럼 채팅에 '대기열에 추가' 카드", not told and len(public) == 1
          and embeds[0] is not None and "대기열에 추가" in (embeds[0].author.name or ""), str(public))
    music._credit_karaoke_mission = orig_credit

    print("[6] 내 곡 빼기")
    st = cog2.states[g2.id]
    a, b = T("같은 곡", uid=7), T("같은 곡", uid=7)
    other = T("남의 곡", uid=8)
    st.queue = music.deque([a, other, b])
    view = music.MyTracksView(cog2, g2.id, 7, [b])
    view.select._values = [str(id(b))]
    edits = []

    class It:
        user = SimpleNamespace(display_name="민영")
        response = SimpleNamespace(edit_message=lambda **kw: _rec(edits, kw, {}))
    await view._on_select(It())
    check("같은 곡 두 개 중 고른 그 예약만 빠짐", list(st.queue) == [a, other] and st.queue[0] is a,
          str([t.title for t in st.queue]))
    check("마지막 조작에 남음", st.last_action == "🗑️ 민영")


async def _rec(bucket, a, kw):
    bucket.append((a, kw))


asyncio.run(refresh_tests())

print()
if failed:
    print("❌ 실패:", ", ".join(failed))
    sys.exit(1)
print("✅ 노래방 리모컨 테스트 모두 통과")
