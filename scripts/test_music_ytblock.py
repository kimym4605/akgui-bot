"""🛡️ 노래방 유튜브 봇 차단 대책 테스트 (2026-12-18) — 디스코드·유튜브·ffmpeg에 붙지 않아요.

노래방 채팅에 10분 동안 ⚠️ 10번(`Sign in to confirm you're not a bot`)이 떠서 고친 것:
① 넣을 때 받은 재생 주소를 저장해 틀 때 다시 묻지 않기 ② 차단되면 멈추고 쉬었다 자동 재시도.
"""
import asyncio
import os
import sys
import time
import types
from collections import deque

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


BLOCK = ("ERROR: [youtube] FnqBvyWjHQ4: Sign in to confirm you’re not a bot. This helps protect our "
         "community. Use --cookies-from-browser or --cookies for the authentication.")
MEMBERS = ("ERROR: [youtube] IUEiQTQH_Us: This video is available to this channel's members on level: "
           "시금치의 이파리 (or any higher level). Join this channel to get access to members-only content")

print("[1] 오류 판별 · 한국어 한 줄")
check("차단 문구 판별(굽은 따옴표)", music._is_bot_block(BLOCK))
check("멤버십은 차단 아님", not music._is_bot_block(MEMBERS))
check("차단 안내", "막았어요" in music._friendly_error(BLOCK) and "cookies" not in music._friendly_error(BLOCK))
check("멤버십 안내", music._friendly_error(MEMBERS) == "채널 멤버십 전용 영상이라 틀 수 없어요.")
check("비공개", "비공개" in music._friendly_error("ERROR: [youtube] x: Private video. Sign in if"))
other = music._friendly_error(ValueError("ERROR: [youtube] abc: Something odd happened\nmore"))
check("그 밖엔 접두사 떼고 첫 줄만", other == "Something odd happened", other)

print("[2] 재생 주소 저장 · 만료")
check("query의 expire", music._stream_expiry("https://r1.googlevideo.com/videoplayback?expire=1800000000&ei=x")
      == 1800000000.0)
check("HLS 경로의 expire", music._stream_expiry(
    "https://manifest.googlevideo.com/api/manifest/hls_playlist/expire/1800000123/ei/x") == 1800000123.0)
now = 1_000_000.0
check("expire 없으면 1시간", music._stream_expiry("http://x/a", now=now) == now + music.STREAM_DEFAULT_TTL)

info = {"url": "https://r1.googlevideo.com/videoplayback?expire=1800000000", "format_id": "251",
        "http_headers": {"User-Agent": "u"}, "protocol": "https"}
s = music._stream_from_info(info)
check("결과에서 주소·헤더·만료 뽑기", s and s["url"] == info["url"] and s["headers"] == {"User-Agent": "u"}
      and s["expires"] == 1800000000.0)
check("덜 풀린 결과(_type=url)는 재생 주소 아님",
      music._stream_from_info({"_type": "url", "url": "https://youtube.com/watch?v=x"}) is None)
check("format_id 없으면(형식 안 고름) 아님", music._stream_from_info({"url": "https://x"}) is None)

t = music.Track(title="a", webpage_url="w", duration=200, requester_name="r",
                stream={"url": "s", "headers": {}, "protocol": "https", "expires": now + 3600})
check("곡 길이+10분 넘게 남으면 그대로", t.fresh_stream(now=now) is t.stream)
check("곡이 끝나기 전에 만료되면 다시 받기", t.fresh_stream(now=now + 3000) is None)
check("주소 없으면 None", music.Track("b", "w", 10, "r").fresh_stream() is None)


# ------------------------------------------------------------------
made = []


class FakeOpus:
    def __init__(self, src, *, pipe=False, bitrate=None, before_options=None, options=None):
        self.src = src
        self._stdout = None
        made.append(src)

    def read(self):
        return b""

    def cleanup(self):
        pass


music.discord.FFmpegOpusAudio = FakeOpus


class FakeVC:
    def __init__(self):
        self.channel = type("C", (), {"bitrate": 128_000, "id": 5, "name": "노래방"})()
        self._playing = False

    def play(self, source, *, after, bitrate, signal_type):
        self._playing = True

    def stop(self):
        self._playing = False

    def is_playing(self):
        return self._playing

    def is_paused(self):
        return False

    def is_connected(self):
        return True


class FakeGuild:
    id = 7

    def __init__(self):
        self.voice_client = FakeVC()


class FakeText:
    def __init__(self):
        self.sent = []

    async def send(self, content=None, *, embed=None, **kw):
        self.sent.append(content if content is not None else f"[embed] {embed.description if embed else ''}")


calls = []
behaviour = {"mode": "ok"}


def fake_extract(url):
    calls.append(url)
    if behaviour["mode"] == "block":
        raise Exception(BLOCK)
    if behaviour["mode"] == "members":
        raise Exception(MEMBERS)
    return {"url": f"https://g/videoplayback?expire={int(time.time()) + 20000}&v={url}", "format_id": "251",
            "protocol": "https", "title": url, "duration": 200, "webpage_url": url}


music._extract_sync = fake_extract


def track(name, stream=None):
    return music.Track(title=name, webpage_url=name, duration=200, requester_name="r", stream=stream)


async def run():
    loop = asyncio.get_running_loop()
    guild = FakeGuild()
    bot = types.SimpleNamespace(loop=loop, get_guild=lambda gid: guild if gid == guild.id else None)
    cog = music.Music(bot)
    music.YT_BLOCK_COOLDOWN_SECONDS = 120
    state = cog._get_state(guild.id)
    text = FakeText()
    state.text_channel = text

    print("[3] 저장한 주소로 바로 틀기")
    cached = {"url": "https://g/cached?expire=9999999999", "headers": {"A": "b"}, "protocol": "https",
              "expires": 9999999999.0}
    state.queue = deque([track("곡1", cached)])
    await cog._play_next(guild)
    check("유튜브에 다시 묻지 않음", calls == [], calls)
    check("저장한 주소로 재생", isinstance(made[-1], music.ChunkedHTTPReader) and made[-1].url == cached["url"])
    check("헤더도 저장한 것", state.stream_headers == {"A": "b"})

    print("[4] 저장 주소가 첫 소리부터 막히면 새로 받아 한 번만 다시")
    state.source.reader.failed = True
    guild.voice_client._playing = False
    await cog._play_next(guild)
    check("같은 곡을 새로 받음", calls == ["곡1"], calls)
    check("새 주소로 재생", "v=곡1" in made[-1].url and state.current.title == "곡1")
    state.source.reader.failed = True
    guild.voice_client._playing = False
    await cog._play_next(guild)
    check("두 번째는 다시 안 함(무한 반복 방지)", calls == ["곡1"] and state.current is None, calls)

    print("[5] 차단되면 멈추고 대기열 그대로 · 자동 재시도")
    calls.clear(); text.sent.clear()
    behaviour["mode"] = "block"
    state.queue = deque([track("A"), track("B"), track("C")])
    guild.voice_client._playing = False
    await cog._play_next(guild)
    check("유튜브에 한 번만 물음(줄줄이 건너뛰지 않음)", calls == ["A"], calls)
    check("대기열 3곡 그대로, 맨 앞은 막힌 곡", [x.title for x in state.queue] == ["A", "B", "C"])
    check("지금 곡 없음", state.current is None)
    check("쉬는 시간 걸림", cog.yt_block_wait() > 100, cog.yt_block_wait())
    check("채팅은 한 줄만", len(text.sent) == 1 and "자동으로 다시" in text.sent[0], text.sent)
    check("자동 재시도 예약", state.retry_task is not None and not state.retry_task.done()
          and state.block_retries == 1)

    print("[6] 쉬는 중엔 묻지 않음")
    calls.clear()
    await cog._play_next(guild)
    check("쉬는 중 _play_next는 유튜브에 안 물음", calls == [], calls)
    check("재시도 횟수 2, 채팅 추가 없음", state.block_retries == 2 and len(text.sent) == 1, text.sent)
    await cog._play_next(guild)
    await cog._play_next(guild)
    check("3번 넘으면 멈춘다고 알림", "계속 막고" in text.sent[-1] and len(text.sent) == 2, text.sent)
    check("멈춘 뒤 자동 퇴장 예약", state.idle_task is not None)
    check("대기열은 그대로", [x.title for x in state.queue] == ["A", "B", "C"])

    print("[7] 쉬는 중 /재생 → 바로 안내(유튜브 안 물음)")
    calls.clear(); text.sent.clear()
    await cog.add_track_and_play(guild, guild.voice_client.channel, text, "r", "D")
    check("곡 넣기 거절 + 남은 시간 안내", calls == [] and "뒤에" in text.sent[-1], text.sent)

    print("[8] 쉬는 시간 끝 → 자동 재시도가 이어서 틀어요")
    cog.yt_blocked_until = 0
    behaviour["mode"] = "ok"
    state.block_retries = 1
    await cog._retry_after_block(guild.id, state, 0)
    check("막혔던 곡부터 재생", state.current is not None and state.current.title == "A", state.current)
    check("성공하면 재시도 횟수 초기화", state.block_retries == 0)
    check("남은 대기열", [x.title for x in state.queue] == ["B", "C"])

    print("[9] 상태가 바뀌었으면 자동 재시도 안 함")
    calls.clear()
    cog.states.pop(guild.id)
    await cog._retry_after_block(guild.id, state, 0)
    check("/정지 뒤엔 그만둠", calls == [])
    state = cog._get_state(guild.id)
    state.text_channel = text

    print("[10] 차단 아닌 오류는 예전처럼 건너뛰기")
    calls.clear(); text.sent.clear()
    behaviour["mode"] = "members"
    state.queue = deque([track("M1"), track("M2")])
    guild.voice_client._playing = False
    await cog._play_next(guild)
    check("둘 다 시도하고 넘어감", calls == ["M1", "M2"], calls)
    check("한국어 안내", all("멤버십" in m for m in text.sent) and len(text.sent) == 2, text.sent)
    check("멤버십 오류는 쉬는 시간 안 걸림", cog.yt_block_wait() == 0)

    print("[11] 링크 확인 결과를 넘기면 다시 안 물음")
    calls.clear()
    behaviour["mode"] = "ok"
    guild.voice_client._playing = True   # 재생 중 → 대기열에만 들어가요

    async def fake_join(g, vc):
        return guild.voice_client
    cog._join = fake_join

    async def no_mission(*a, **k):
        return None
    music._credit_karaoke_mission = no_mission
    probed = fake_extract("L"); calls.clear()
    await cog.add_track_and_play(guild, guild.voice_client.channel, text, "r", "L", info=probed)
    check("유튜브 호출 0번", calls == [], calls)
    check("넣은 곡에 주소 저장", state.queue[-1].fresh_stream() is not None)
    await cog.add_track_and_play(guild, guild.voice_client.channel, text, "r", "N")
    check("결과 없이 넣으면 한 번 물음", calls == ["N"] and state.queue[-1].stream is not None, calls)

    print("[12] 차단으로 불러오기 실패하면 쉬는 시간 걸림")
    calls.clear(); text.sent.clear()
    behaviour["mode"] = "block"
    await cog.add_track_and_play(guild, guild.voice_client.channel, text, "r", "Z")
    check("한국어 안내", "막았어요" in text.sent[-1] and "cookies" not in text.sent[-1], text.sent)
    check("쉬는 시간 걸림", cog.yt_block_wait() > 0)

    for st in cog.states.values():
        for task in (st.retry_task, st.idle_task):
            if task is not None:
                task.cancel()


asyncio.run(run())

print()
if failed:
    print(f"❌ 실패 {len(failed)}개: {failed}")
    sys.exit(1)
print("✅ 노래방 유튜브 차단 대책 테스트 전부 통과")
