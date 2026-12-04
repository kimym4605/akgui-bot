"""🎤 노래를 어느 방에서 틀 수 있나 (2026-12-04 `#💡｜기능-추천방` 건의 "노래방도 따로").

노래방 한 곳 → 노래방 + `/방만들기`로 만든 방. 봇은 한 번에 한 방에만 들어가니
⒜ 다른 방에서 노래 중이면 `/재생` 거절 ⒝ 조작 명령은 봇과 같은 방 사람만.
디스코드·유튜브에 붙지 않아요(가짜 방·봇).
"""
import asyncio
import os
import sys
import types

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

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


KARAOKE, MADE, OTHER = 100, 200, 300


class FakeGuild:
    def __init__(self):
        self.id = 1
        self.voice_client = None


class FakeVC:
    def __init__(self, guild, channel, playing=False, paused=False):
        self.guild, self.channel = guild, channel
        self.playing, self.paused = playing, paused

    def is_playing(self):
        return self.playing

    def is_paused(self):
        return self.paused

    async def move_to(self, ch):
        self.channel = ch


class FakeChannel:
    def __init__(self, guild, cid, name=None):
        self.guild, self.id, self.name, self.members = guild, cid, name or str(cid), []

    async def connect(self):
        vc = FakeVC(self.guild, self)
        self.guild.voice_client = vc
        return vc


class FakeMember(discord.Member):
    """isinstance(…, discord.Member)를 통과시키려고 상속만 해요."""
    def __init__(self, channel):  # noqa: D401 — 부모 __init__은 안 불러요
        self._fake_voice = types.SimpleNamespace(channel=channel) if channel else None

    @property
    def voice(self):
        return self._fake_voice


class FakeResponse:
    def __init__(self):
        self.sent = None

    async def send_message(self, text, ephemeral=False):
        self.sent = text


class FakeText:
    def __init__(self):
        self.sent = []

    async def send(self, text=None, **kw):
        self.sent.append(text)


guild = FakeGuild()
ch = {cid: FakeChannel(guild, cid) for cid in (KARAOKE, MADE, OTHER)}
room_cog = types.SimpleNamespace(engine=types.SimpleNamespace(channel_to_kind={MADE: "rank"}))
client = types.SimpleNamespace()
cog = music.Music(client)
client.get_cog = lambda name: {"Room": room_cog, "Music": cog}.get(name)

KARAOKE_SETTING = [KARAOKE]
music._get_karaoke_channel_id = lambda: KARAOKE_SETTING[0]


def predicate(play):
    @music.require_karaoke_channel(play=play)
    async def f(interaction):
        pass
    return f.__discord_app_commands_checks__[0]


def run(play, user_ch, bot_ch=None, playing=False, queue=0):
    guild.voice_client = FakeVC(guild, ch[bot_ch], playing=playing) if bot_ch else None
    state = cog._get_state(guild.id)
    state.queue.clear()
    state.queue.extend([object()] * queue)
    inter = types.SimpleNamespace(user=FakeMember(ch.get(user_ch)), guild=guild,
                                  client=client, response=FakeResponse())
    ok = asyncio.run(predicate(play)(inter))
    return ok, inter.response.sent or ""


print("[1] 어디서 틀 수 있나")
check("노래방에서 /재생", run(True, KARAOKE)[0])
check("만든 방에서 /재생", run(True, MADE)[0])
ok, msg = run(True, OTHER)
check("아무 방은 거절 + 안내", not ok and "방만들기" in msg, msg)
ok, msg = run(True, None)
check("음성채널 밖이면 거절", not ok, msg)
check("봇이 이미 있는 방이면 그 방은 허용", run(False, OTHER, bot_ch=OTHER)[0])

print("[2] 봇은 한 번에 한 방")
ok, msg = run(True, MADE, bot_ch=KARAOKE, playing=True)
check("다른 방 노래 중이면 /재생 거절", not ok and f"<#{KARAOKE}>" in msg, msg)
ok, msg = run(True, MADE, bot_ch=KARAOKE, queue=2)
check("다음 곡 불러오는 중(대기열 있음)도 노래 중으로 봄", not ok, msg)
check("다른 방이 쉬는 중이면 /재생 허용(옮겨 옴)", run(True, MADE, bot_ch=KARAOKE)[0])
ok, msg = run(False, MADE, bot_ch=KARAOKE)
check("조작 명령은 봇과 다른 방이면 거절", not ok and "그 방에 있는 사람만" in msg, msg)
check("조작 명령은 봇과 같은 방이면 허용", run(False, KARAOKE, bot_ch=KARAOKE, playing=True)[0])

print("[3] 노래방 설정이 없을 때(예전처럼 아무 방)")
KARAOKE_SETTING[0] = None
check("아무 방 /재생 허용", run(True, OTHER)[0])
check("그래도 다른 방 노래 중이면 거절", not run(True, OTHER, bot_ch=KARAOKE, playing=True)[0])
KARAOKE_SETTING[0] = KARAOKE

print("[4] 대기열이 다른 방으로 새지 않음")
cog._play_next = lambda g: asyncio.sleep(0)   # 실제 재생은 안 해요
text = FakeText()
guild.voice_client = FakeVC(guild, ch[KARAOKE], playing=True)
st = cog._get_state(guild.id)
st.queue.clear()
asyncio.run(cog.add_playlist_and_play(guild, ch[MADE], text, "x",
                                      [{"url": "https://youtu.be/a", "title": "a"}]))
check("노래 중인 방 대기열에 안 들어감", len(st.queue) == 0, list(st.queue))
check("거절 안내를 보냄", any("노래가 나오는 중" in (t or "") for t in text.sent), text.sent)

print("[5] 옮길 때·새로 들어갈 때 설정 초기화")
guild.voice_client = FakeVC(guild, ch[KARAOKE])          # 쉬는 중
st.repeat_mode, st.volume = music.REPEAT_ALL, 1.8
asyncio.run(cog.add_playlist_and_play(guild, ch[MADE], FakeText(), "x",
                                      [{"url": "https://youtu.be/b", "title": "b"}]))
check("쉬던 봇이 만든 방으로 옮겨 옴", guild.voice_client.channel.id == MADE)
check("반복·음량은 기본값", st.repeat_mode == music.REPEAT_OFF and st.volume == 1.0,
      (st.repeat_mode, st.volume))
check("새 곡은 대기열에 들어감", len(st.queue) == 1)

# 방이 지워져 강제로 끊긴 상황: voice_client 없음 + 옛 대기열 남음
guild.voice_client = None
st.queue.clear()
st.queue.extend(["옛곡1", "옛곡2"])
st.repeat_mode = music.REPEAT_ALL
asyncio.run(cog.add_playlist_and_play(guild, ch[KARAOKE], FakeText(), "x",
                                      [{"url": "https://youtu.be/c", "title": "c"}]))
check("새로 접속하면 옛 대기열을 비움", len(st.queue) == 1 and st.queue[0].title == "c",
      list(st.queue))
check("새로 접속하면 반복도 끔", st.repeat_mode == music.REPEAT_OFF)

print()
if failed:
    print(f"❌ {len(failed)}개 실패: {failed}")
    sys.exit(1)
print("✅ 전부 통과")
