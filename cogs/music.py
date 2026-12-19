"""
🎤 노래방 음성채널 음악 재생 기능이에요.

- /재생 <검색어 또는 유튜브 링크> 를 치면 노래를 대기열에 추가해요.
  아무것도 재생 중이 아니면 바로 재생을 시작하고, 봇이 음성채널에 없으면
  명령어를 실행한 사람이 있는 음성채널에 자동으로 들어가요.
- /일시정지, /재개, /스킵, /정지 로 재생을 제어해요.
- /음량 으로 재생 음량을 0~200%로 조절해요. (기본 100%, 서버별로 다음 곡에도 유지돼요)
- /대기열 로 지금 재생 중인 곡 + 대기 중인 곡 목록을 확인해요.
- /대기열삭제 로 특정 곡만 뺄 수 있고, /대기열섞기 로 순서를 무작위로 섞을 수 있어요.
- 봇 혼자 음성채널에 남으면 자동으로 나가고 대기열도 비워요.
- 재생 중/일시정지 상태로 5분 넘게 대기열이 비어있으면 자동으로 나가요.
- yt-dlp로 유튜브에서 오디오 스트림을 뽑아서 ffmpeg로 재생해요.
  검색어를 넣으면 유튜브 검색 결과 상위 5개를 드롭다운으로 보여주고 직접 고를 수 있어요.
  (유튜브 링크를 바로 넣으면 고를 것 없이 그 영상이 바로 재생돼요)
- 재생목록(플레이리스트) 링크를 넣으면 목록 전체(최대 50곡)를 한 번에 대기열에 담아요.
- 모든 명령어는 "노래방" 음성채널에 들어가 있어야만 사용할 수 있어요.

필요 패키지: yt-dlp, PyNaCl (requirements.txt). ffmpeg/libopus0는 Dockerfile에 설치돼있어요.

설정 방법 (.env):
  KARAOKE_VOICE_CHANNEL_ID=노래방_채널ID   ← 없으면 채널 제한 없이 아무 음성채널에서나 동작해요.
"""
import logging
import asyncio
import base64
import binascii
import io
import os
import random
import re
import shutil
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands, tasks

from utils import karaoke_panel, ops_alert, voice_status
from utils.interaction_ack import ack
from utils.channel_check import get_allowed_channel_id

log = logging.getLogger(__name__)

YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch1",
    "source_address": "0.0.0.0",
}
SEARCH_YTDL_OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": "in_playlist",  # 스트림 URL까지는 필요 없고 후보 목록만 빠르게 뽑아요.
    "default_search": "ytsearch5",
}
PLAYLIST_PROBE_OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": "in_playlist",
    "noplaylist": False,  # 링크가 재생목록이면 전체 항목을 훑어볼 수 있게 허용해요.
    # 🛡️ 링크가 영상 하나면 이 결과의 재생 주소를 그대로 써요(2026-12-18) — 그러려면 소리 형식을
    #    여기서 골라둬야 해요(안 고르면 영상+소리 합본이라 info["url"]이 비어요).
    "format": "bestaudio/best",
}

# ============================================================
# 🍪 2026-12-19 유튜브 로그인 쿠키 — 12/18~19 "Sign in to confirm you're not a bot"이 하루 두 번,
#   새벽엔 한 곡 틀 때마다 막혔어요. Fly(데이터센터 IP)에서 로그인 없이 묻는 게 원인이라,
#   노래방 전용 구글 계정의 쿠키로 로그인한 채 물어요. 집 PC로 옮기는 안은 PC가 늘 켜져 있지 않아 접음.
#   - 쿠키(cookies.txt, Netscape 형식)는 base64로 Fly secret `YTDL_COOKIES_B64`에. 저장소엔 없어요.
#     넣는 법: `python scripts/set_yt_cookies.py <cookies.txt>`
#   - 없으면 예전과 똑같이 로그인 없이 물어요.
#   - yt-dlp는 끝날 때 갱신된 쿠키를 파일에 다시 써요 → 여러 스레드가 같은 파일을 동시에 쓰지 않게
#     유튜브 호출을 한 번에 하나씩(_YTDL_LOCK). 한 번에 몰아 묻지 않는 것도 차단에 덜 걸려요.
#   - 만료되면 yt-dlp가 "cookies are no longer valid" 경고를 내요 → 서버 주인에게 DM.
# ============================================================
YT_COOKIES_ENV = "YTDL_COOKIES_B64"
_YTDL_LOCK = threading.Lock()
_cookie_state = {"path": None, "invalid_at": 0.0, "bot": None, "loop": None}


def _cookie_lines(text: str) -> list[str]:
    """쿠키 줄만. `#HttpOnly_`로 시작하는 줄은 주석이 아니라 쿠키예요(로그인 쿠키가 대부분 이것)."""
    return [ln for ln in text.splitlines()
            if ln.strip() and (not ln.startswith("#") or ln.startswith("#HttpOnly_"))
            and len(ln.split("\t")) >= 7]


def _decode_cookies(raw: str) -> str | None:
    """base64 → cookies.txt 글. 형식이 아니면 None."""
    try:
        text = base64.b64decode("".join(raw.split()), validate=True).decode("utf-8-sig")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    # 쿠키 줄은 탭으로 7칸: 도메인 · 하위도메인 · 경로 · 보안 · 만료 · 이름 · 값
    good = [ln for ln in _cookie_lines(text) if "youtube.com" in ln.split("\t")[0]]
    return text if good else None


def _install_cookies(bot=None) -> str | None:
    """환경변수에 쿠키가 있으면 임시 파일로 풀고 세 옵션에 걸어요. 건 파일 경로를 돌려줘요."""
    raw = os.getenv(YT_COOKIES_ENV, "").strip()
    if bot is not None:
        _cookie_state["bot"] = bot
    if not raw:
        log.info("🍪 유튜브 쿠키 없음 — 로그인 없이 물어요")
        return None
    text = _decode_cookies(raw)
    if text is None:
        log.error(f"🍪 {YT_COOKIES_ENV}가 cookies.txt 형식이 아니에요(유튜브 쿠키 줄 없음) — 쿠키 없이 물어요")
        return None
    path = os.path.join(tempfile.gettempdir(), "akgui_yt_cookies.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    for opts in (YTDL_OPTIONS, SEARCH_YTDL_OPTIONS, PLAYLIST_PROBE_OPTIONS):
        opts["cookiefile"] = path
        opts["logger"] = _YtLogger()
    _cookie_state["path"] = path
    count = len(_cookie_lines(text))
    log.info(f"🍪 유튜브 쿠키 {count}개로 로그인해서 물어요")
    # 로그인하면 yt-dlp가 JS로 서명을 풀어야 해요 — deno 없으면 모든 곡이 "format is not available".
    if shutil.which("deno"):
        log.info("🍪 JS 실행기 deno 있음")
    else:
        log.error("🍪 JS 실행기 deno가 없어요 — 쿠키로 물으면 곡을 못 받아요(Dockerfile 확인)")
    return path


def cookies_on() -> bool:
    return _cookie_state["path"] is not None


def _on_cookie_invalid(message: str) -> None:
    """yt-dlp 스레드에서 불려요 → 알림은 이벤트 루프로 넘겨서."""
    first = not _cookie_state["invalid_at"]
    _cookie_state["invalid_at"] = time.time()
    log.warning(f"🍪 유튜브 쿠키가 만료됐어요: {message[:160]}")
    bot, loop = _cookie_state["bot"], _cookie_state["loop"]
    if not first or bot is None or loop is None or loop.is_closed():
        return
    loop.call_soon_threadsafe(
        ops_alert.notify, bot, "karaoke_cookie",
        "🍪 **노래방 유튜브 쿠키가 만료됐어요** — 지금은 로그인 없이 물어서 다시 막히기 쉬워요.\n"
        "노래방 전용 계정으로 cookies.txt를 새로 뽑아 `python scripts/set_yt_cookies.py <파일>` → \"악귀봇진행하자\"")


class _YtLogger:
    """yt-dlp 메시지 받기. 경고 중 쿠키 만료만 골라요(오류는 예외로 따로 올라와요)."""

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        low = msg.lower()
        if "cookies" in low and "no longer valid" in low:
            _on_cookie_invalid(msg)

    def error(self, msg: str) -> None:
        pass


def _cookie_hint() -> str:
    """차단 알림 끝에 붙일 한 줄 — 쿠키를 넣었는데도 막혔으면 만료부터 의심."""
    if not cookies_on():
        return "\n(유튜브 쿠키 없음 — 로그인 없이 묻는 중)"
    if _cookie_state["invalid_at"]:
        return "\n🍪 쿠키가 만료된 상태예요 — 새로 넣어야 해요."
    return "\n🍪 쿠키로 로그인했는데도 막혔어요 — 계속되면 쿠키 만료·계정 제한을 확인하세요."


FFMPEG_BEFORE_OPTIONS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
FFMPEG_OPTIONS = "-vn"

# ============================================================
# 🔊 2026-11-25 끊김 대책 — "가끔 몇 초씩 멈춘다"는 제보
#
# 예전: FFmpegPCMAudio(날 PCM) + PCMVolumeTransformer → **봇(파이썬)이 20ms마다** 음량을 곱하고
#   Opus로 압축했어요. 같은 봇이 GIF·카드·전적 그림을 CPU 1개로 같이 그려서, 겹치면 20ms 마감을 놓쳐요.
#   그리고 ffmpeg↔봇 파이프(64KB)에 PCM은 **0.33초**밖에 안 쌓여서 유튜브가 잠깐만 늦어도 끊겼어요.
# 지금: FFmpegOpusAudio → 음량(-af volume)·Opus 압축을 **ffmpeg(별도 프로세스)**가 해요.
#   파이프도 1MB로 넓혀서(리눅스 F_SETPIPE_SZ) 256kbps 기준 **약 30초어치**를 미리 받아둬요.
# 대가: 재생 중 음량을 바꾸면 ffmpeg를 그 위치부터 다시 띄워요(0.5~1초 끊김).
# 같은 날 Fly 지표 확인: 최근 7일 CPU 스로틀 0시간, 메모리 여유 → 그쪽 원인은 아니었어요.
# ============================================================
PIPE_BUFFER_BYTES = 1 << 20
_F_SETPIPE_SZ = 1031          # 리눅스 fcntl 상수 (윈도우엔 fcntl이 없어서 그냥 건너뛰어요)
STALL_SECONDS = 0.3           # 이보다 오래 소리 조각을 못 보냈으면 '끊김'으로 기록해요
FRAME_SECONDS = 0.02          # 디스코드 음성 한 조각 = 20ms


# ============================================================
# 🌐 2026-11-25 (v233 직후) 실측: 끊김 로그가 **곡 시작부터 1~2초마다 "유튜브 전송이 늦음"**
#   (0.6~2.1초씩, 🧠 봇 바쁨은 0번). ffmpeg가 googlevideo 주소를 **연결 하나로 길게** 받으면
#   유튜브가 그 연결을 재생 속도 근처로 늦춰서, 버퍼를 아무리 넓혀도 채울 게 안 들어와요.
#   → 봇이 직접 **2MB씩 Range 요청을 나눠** 받아 ffmpeg 표준입력에 넣어요(yt-dlp가 쓰는 방식).
#   새 요청마다 처음 속도가 빨라서 재생보다 한참 앞서 받아둬요.
# ============================================================
CHUNK_BYTES = 2 * 1024 * 1024
CHUNK_RETRIES = 3


class ChunkedHTTPReader(io.RawIOBase):
    """유튜브 스트림 주소를 구간(Range)으로 나눠 받는 읽기 객체. discord.py의 파이프 쓰기 스레드가
    `read()`를 불러요(이벤트 루프가 아니라서 막혀도 괜찮아요)."""

    def __init__(self, url: str, headers: dict | None = None, chunk: int = CHUNK_BYTES):
        self.url = url
        self.headers = {k: v for k, v in (headers or {}).items() if k.lower() != "range"}
        self.chunk = chunk
        self.pos = 0
        self.buf = b""
        self.eof = False
        self._closed = False
        self.failed = False   # 재시도까지 다 실패해서 멈췄으면 True(곡 끝/스킵과 구분)

    def readable(self) -> bool:
        return True

    def close(self) -> None:
        self._closed = True
        super().close()

    def _fetch(self) -> bytes:
        import time
        import urllib.error
        import urllib.request
        end = self.pos + self.chunk - 1
        last_exc: Exception | None = None
        for attempt in range(CHUNK_RETRIES):
            if self._closed:
                return b""
            req = urllib.request.Request(
                self.url, headers={**self.headers, "Range": f"bytes={self.pos}-{end}"})
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = resp.read()
                    if resp.status == 200:
                        # 서버가 Range를 무시하고 통째로 줬어요 — 이게 전부예요.
                        self.eof = True
                    elif len(data) < self.chunk:
                        self.eof = True
                    return data
            except urllib.error.HTTPError as e:
                if e.code == 416:          # 끝을 넘겨 요청 = 다 받았어요
                    self.eof = True
                    return b""
                last_exc = e
            except Exception as e:  # noqa: BLE001 — 끊긴 연결은 잠깐 쉬고 다시
                last_exc = e
            time.sleep(0.5 * (attempt + 1))
        log.warning(f"🎤 스트림 구간 받기 실패({self.pos}바이트 지점): {last_exc}")
        self.failed = True
        self.eof = True
        return b""

    def read(self, n: int = -1) -> bytes:
        if self._closed:
            return b""
        while not self.buf and not self.eof:
            got = self._fetch()
            self.pos += len(got)
            self.buf = got
            if not got:
                break
        if n is None or n < 0:
            out, self.buf = self.buf, b""
        else:
            out, self.buf = self.buf[:n], self.buf[n:]
        return out


class TimedOpusSource(discord.AudioSource):
    """FFmpegOpusAudio를 감싸서 ① 재생 위치를 세고 ② 끊김을 원인별로 기록해요.

    - 🌐 **전송**: ffmpeg에서 다음 조각을 받는 데(read) 오래 걸림 → 유튜브가 늦게 줌
    - 🧠 **봇이 바쁨**: read를 부르는 간격 자체가 벌어짐 → 재생 스레드가 차례를 못 받음
    """

    copied = False   # 🔋 다시 압축하지 않고 유튜브 Opus를 그대로 보내는 중인지(_start_source가 정해요)

    def __init__(self, inner: discord.FFmpegOpusAudio, start: float = 0.0, label: str = "",
                 reader: "ChunkedHTTPReader | None" = None):
        self.inner = inner
        self.reader = reader
        self.start = start
        self.label = label
        self.frames = 0
        self._last: float | None = None
        self.stalls = {"net": 0, "busy": 0}
        self.worst = 0.0
        try:
            import fcntl
            fcntl.fcntl(inner._stdout.fileno(), _F_SETPIPE_SZ, PIPE_BUFFER_BYTES)
        except Exception:  # noqa: BLE001 — 버퍼를 못 넓혀도 재생은 돼요
            pass

    @property
    def position(self) -> float:
        return self.start + self.frames * FRAME_SECONDS

    def reset_clock(self) -> None:
        """일시정지 → 재개 사이 간격을 끊김으로 세지 않게."""
        self._last = None

    def is_opus(self) -> bool:
        return True

    def read(self) -> bytes:
        import time
        t0 = time.perf_counter()
        if self._last is not None:
            gap = t0 - self._last
            if gap > STALL_SECONDS:
                self._note("busy", gap)
        data = self.inner.read()
        took = time.perf_counter() - t0
        # 첫 조각 전은 ffmpeg가 뜨고 처음 받는 시간이라 끊김이 아니에요(들리는 소리도 없어요).
        if took > STALL_SECONDS and self.frames > 0:
            self._note("net", took)
        self._last = time.perf_counter()
        if data:
            self.frames += 1
        return data

    def _note(self, kind: str, seconds: float) -> None:
        self.stalls[kind] += 1
        self.worst = max(self.worst, seconds)
        why = "🌐 유튜브 전송이 늦음" if kind == "net" else "🧠 봇이 바빠 늦게 보냄"
        log.warning(f"🎤 끊김 {seconds:.2f}초 ({why}) · {self.position:.0f}초 지점 · {self.label}")

    def summary(self) -> str | None:
        if not (self.stalls["net"] or self.stalls["busy"]):
            return None
        return (f"🎤 곡 끝 끊김 요약: 전송 {self.stalls['net']}번 · 봇 바쁨 {self.stalls['busy']}번 · "
                f"최장 {self.worst:.2f}초 · {self.position:.0f}초 재생 · {self.label}")

    def cleanup(self) -> None:
        if self.reader is not None:
            self.reader.close()      # 받던 구간 요청을 멈춰요(다음 곡으로 넘어갈 때)
        self.inner.cleanup()

IDLE_LEAVE_SECONDS = 300  # 대기열이 비고 이 시간 동안 다음 곡이 없으면 자동으로 나가요.
SEARCH_PICK_TIMEOUT_SECONDS = 60  # 검색 결과 드롭다운이 유효한 시간
MAX_PLAYLIST_TRACKS = 50  # 재생목록 링크 하나로 한 번에 담을 수 있는 최대 곡 수
EMBED_COLOR = 0x9B59B6


def _is_url(text: str) -> bool:
    return text.startswith("http://") or text.startswith("https://")


def _extract_sync(query: str) -> dict:
    """블로킹 호출이라 항상 executor 안에서 돌려야 해요."""
    with _YTDL_LOCK, yt_dlp.YoutubeDL(YTDL_OPTIONS) as ydl:
        info = ydl.extract_info(query, download=False)
        if "entries" in info:
            entries = [e for e in info["entries"] if e]
            if not entries:
                raise ValueError("검색 결과가 없어요.")
            info = entries[0]
        return info


def _search_sync(query: str) -> list[dict]:
    """블로킹 호출이라 항상 executor 안에서 돌려야 해요. 검색 결과 후보 목록(최대 5개)을 반환해요."""
    with _YTDL_LOCK, yt_dlp.YoutubeDL(SEARCH_YTDL_OPTIONS) as ydl:
        info = ydl.extract_info(query, download=False)
        entries = info.get("entries", [info]) if isinstance(info, dict) else []
        return [e for e in entries if e][:5]


def _probe_playlist_sync(url: str) -> dict:
    """블로킹 호출이라 항상 executor 안에서 돌려야 해요. 링크가 재생목록이면 entries가 들어있어요."""
    with _YTDL_LOCK, yt_dlp.YoutubeDL(PLAYLIST_PROBE_OPTIONS) as ydl:
        return ydl.extract_info(url, download=False)


def _entry_url(entry: dict) -> str | None:
    if entry.get("url"):
        return entry["url"]
    if entry.get("webpage_url"):
        return entry["webpage_url"]
    if entry.get("id"):
        return f"https://www.youtube.com/watch?v={entry['id']}"
    return None


def _entry_thumbnail(entry: dict) -> str | None:
    if entry.get("thumbnail"):
        return entry["thumbnail"]
    thumbnails = entry.get("thumbnails") or []
    return thumbnails[-1]["url"] if thumbnails else None


# ============================================================
# 🛡️ 2026-12-18 유튜브 봇 차단 대책 — 노래방 채팅에 10분 동안 ⚠️ 오류 10번
#   (`Sign in to confirm you're not a bot`). 첫 곡부터 막혔고, 대기열에 넣을 땐 됐다가
#   **틀 때 다시 물어보다** 막힌 곡이 3번이었어요. 사람들은 같은 링크를 계속 다시 넣었고,
#   그게 유튜브를 더 자극했어요.
#   ① 넣을 때 받은 재생 주소를 곡에 저장해 두고, 만료 전이면 틀 때 다시 묻지 않아요.
#   ② 차단되면 2분 동안 유튜브에 아무것도 묻지 않고, 대기열은 그대로 둔 채 2분 뒤 자동으로
#      다시 틀어봐요(최대 3번). 영어 원문 대신 한국어 한 줄로 알려요.
# ============================================================
YT_BLOCK_COOLDOWN_SECONDS = 120   # 차단되면 이만큼 유튜브에 묻지 않아요
YT_BLOCK_AUTO_RETRIES = 3         # 차단으로 멈춘 대기열을 자동으로 다시 틀어보는 횟수
STREAM_SAFETY_SECONDS = 600       # 저장한 재생 주소가 곡 길이 + 이만큼 남아 있어야 그대로 써요
STREAM_DEFAULT_TTL = 3600         # 주소에 만료 시각이 없으면 받은 뒤 이만큼만 믿어요

_EXPIRE_RE = re.compile(r"[/?&]expire[=/](\d{9,})")


def _is_bot_block(e: object) -> bool:
    """유튜브가 '로봇 아닌지 로그인해서 확인하라'며 막은 오류인지."""
    low = str(e).lower()
    return "not a bot" in low and "sign in" in low


def _friendly_error(e: object) -> str:
    """yt-dlp 영어 오류를 사람이 읽을 한 줄로."""
    if _is_bot_block(e):
        return f"유튜브가 봇 서버를 잠깐 막았어요. {YT_BLOCK_COOLDOWN_SECONDS // 60}분쯤 뒤에 다시 해주세요."
    text = str(e)
    low = text.lower()
    if "members" in low and ("join this channel" in low or "members-only" in low or "channel's members" in low):
        return "채널 멤버십 전용 영상이라 틀 수 없어요."
    if "private video" in low:
        return "비공개 영상이라 틀 수 없어요."
    if "confirm your age" in low or "age-restricted" in low or "inappropriate for some users" in low:
        return "연령 제한 영상이라 틀 수 없어요."
    if "video unavailable" in low or "not available" in low:
        return "볼 수 없는 영상이에요. (삭제됐거나 지역 제한)"
    line = text.strip().splitlines()[0] if text.strip() else type(e).__name__
    line = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]+:\s*)?", "", line)
    return line[:150]


def _stream_expiry(url: str, now: float | None = None) -> float:
    """googlevideo 주소의 `expire=` (HLS는 `/expire/…/`) 값. 없으면 지금부터 1시간."""
    m = _EXPIRE_RE.search(url)
    if m:
        return float(m.group(1))
    return (now if now is not None else time.time()) + STREAM_DEFAULT_TTL


def _stream_from_info(info: dict) -> dict | None:
    """yt-dlp 결과에서 재생에 필요한 것만 떼어 둬요. 재생 주소가 없으면 None."""
    if not isinstance(info, dict) or info.get("_type", "video") != "video" or not info.get("format_id"):
        return None   # 덜 풀린 결과(_type=url)의 "url"은 영상 페이지 주소라 재생 주소가 아니에요
    url = info.get("url")
    if not url:
        return None
    return {
        "url": url,
        "headers": dict(info.get("http_headers") or {}),
        "protocol": str(info.get("protocol") or "https"),
        "expires": _stream_expiry(url),
        # 🔋 그대로 보내기(2026-12-19) 판단용 — 유튜브 251 형식은 opus·48kHz
        "acodec": str(info.get("acodec") or ""),
        "asr": info.get("asr"),
    }


def _format_duration(seconds: int | None) -> str:
    if not seconds:
        return "?"
    minutes, sec = divmod(int(seconds), 60)
    return f"{minutes}:{sec:02d}"


def _build_track_embed(track: "Track", *, status: str, extra_field: tuple[str, str] | None = None) -> discord.Embed:
    embed = discord.Embed(title=track.title, url=track.webpage_url, color=EMBED_COLOR)
    embed.set_author(name=status)
    if track.thumbnail:
        embed.set_thumbnail(url=track.thumbnail)
    embed.add_field(name="길이", value=_format_duration(track.duration), inline=True)
    embed.add_field(name="신청자", value=track.requester_name, inline=True)
    if extra_field:
        name, value = extra_field
        embed.add_field(name=name, value=value, inline=True)
    return embed


# 노래방 음성채널도 /채널설정("노래방 음성채널")로 지정해요.
# .env의 KARAOKE_VOICE_CHANNEL_ID는 설정이 없을 때만 쓰는 기본값으로 남겨뒀어요.
KARAOKE_CHANNEL_GROUP = "karaoke"
KARAOKE_CHANNEL_ENV = "KARAOKE_VOICE_CHANNEL_ID"


def _get_karaoke_channel_id() -> int | None:
    return get_allowed_channel_id(KARAOKE_CHANNEL_GROUP, KARAOKE_CHANNEL_ENV)


def _made_room_ids(bot) -> set[int]:
    """`/방만들기`(cogs/room.py)로 만든 방들의 채널 ID. Room cog가 없으면 빈 집합."""
    engine = getattr(bot.get_cog("Room"), "engine", None)
    return set(getattr(engine, "channel_to_kind", None) or ())


def require_karaoke_channel(play: bool = False):
    """노래 명령어를 **어느 음성채널에서** 쓸 수 있는지 판단해요.

    🎤 2026-12-04 `#💡｜기능-추천방` 건의("노래방도 따로 만들 수 있도록")로 넓혔어요.
       전에는 지정한 노래방 한 곳뿐이었고, 이제 **`/방만들기`로 만든 방**에서도 돼요.
       (설정도 .env도 없으면 예전처럼 아무 음성채널에서나 돼요.)

    🚨🚨 **봇은 한 서버에서 한 번에 음성채널 한 곳에만** 들어갈 수 있어요. 방을 넓히면서
       두 가지를 같이 막아요 — 노래방 한 곳일 땐 모두 같은 방이라 필요 없던 검사예요.
       ⒜ `/재생`(play=True): 봇이 **다른 방에서 노래 중**이면 거절해요. 안 막으면
          `add_track_and_play`의 `move_to`가 봇을 그 방에서 끌고 와요.
          (다른 방에 있어도 노래가 끝나 쉬는 중이면 옮겨 와도 돼요.)
       ⒝ 나머지(일시정지·스킵·정지·음량…): **봇과 같은 방 사람만.** 안 막으면 다른 방
          사람이 남의 노래를 끄거나 넘겨요.

    ⚠️ "명령어를 친 채널"이 아니라 "지금 들어가 있는 음성채널"을 보기 때문에
    공용 restrict_to_channel을 쓰지 않고 여기서 따로 판단해요."""

    async def predicate(interaction: discord.Interaction) -> bool:
        channel_id = _get_karaoke_channel_id()
        member = interaction.user
        here = (member.voice.channel
                if isinstance(member, discord.Member) and member.voice is not None
                else None)
        guild = interaction.guild
        vc = guild.voice_client if guild is not None else None
        bot_ch = getattr(vc, "channel", None)

        async def deny(text: str) -> bool:
            await interaction.response.send_message(text, ephemeral=True)
            return False

        if here is None:
            if channel_id is None:
                return True     # 각 명령어가 "먼저 음성채널에 들어가주세요"를 따로 말해요
            return await deny(f"노래방(<#{channel_id}>)이나 `/방만들기`로 만든 방에 "
                              "들어가서 써주세요.")

        allowed = (channel_id is None or here.id == channel_id
                   or here.id in _made_room_ids(interaction.client)
                   or (bot_ch is not None and bot_ch.id == here.id))
        if not allowed:
            return await deny(f"🎤 노래는 노래방(<#{channel_id}>)이나 `/방만들기`로 만든 방에서 "
                              "틀 수 있어요.")

        if bot_ch is not None and bot_ch.id != here.id:
            if not play:
                return await deny(f"봇은 지금 <#{bot_ch.id}>에 있어요. "
                                  "그 방에 있는 사람만 조작할 수 있어요.")
            cog = interaction.client.get_cog("Music")
            if cog is not None and cog.busy_elsewhere(guild, here) is not None:
                return await deny(f"🎤 지금 <#{bot_ch.id}>에서 노래가 나오는 중이에요. "
                                  "봇은 한 번에 한 방에만 들어갈 수 있어서, 그쪽이 끝나면 "
                                  "틀 수 있어요.")
        return True

    return app_commands.check(predicate)


@dataclass
class Track:
    title: str
    webpage_url: str
    duration: int | None
    requester_name: str
    thumbnail: str | None = None
    # 🛡️ 넣을 때 받은 재생 주소(_stream_from_info). 만료 전이면 틀 때 유튜브에 다시 묻지 않아요.
    stream: dict | None = field(default=None, repr=False)
    # 저장한 주소로 틀었는데 첫 소리도 못 받았을 때 새 주소로 한 번만 다시 틀어요.
    stream_retried: bool = False
    # 🎤 리모컨 '내 곡 빼기'용(2026-12-19). 이름은 바뀔 수 있어서 ID로 봐요.
    requester_id: int | None = None
    # 🔋 그대로 보내기로 소리가 안 나왔으면 이 곡은 다시 압축해서 틀어요.
    copy_failed: bool = False

    def fresh_stream(self, now: float | None = None) -> dict | None:
        """곡이 끝날 때까지 안 끊길 만큼 남은 저장 주소면 그걸, 아니면 None."""
        if not self.stream:
            return None
        now = now if now is not None else time.time()
        need = (self.duration or 600) + STREAM_SAFETY_SECONDS
        return self.stream if self.stream["expires"] - now >= need else None


# 반복 재생 모드예요. /반복 으로 바꿔요.
REPEAT_OFF = "off"
REPEAT_ONE = "one"
REPEAT_ALL = "all"

REPEAT_LABELS = {
    REPEAT_OFF: "➡️ 반복 끄기",
    REPEAT_ONE: "🔂 한 곡 반복",
    REPEAT_ALL: "🔁 전체 반복",
}


@dataclass
class GuildMusicState:
    queue: deque[Track] = field(default_factory=deque)
    current: Track | None = None
    text_channel: discord.abc.Messageable | None = None
    idle_task: asyncio.Task | None = None
    volume: float = 1.0  # 0.0~2.0 (0~200%)
    repeat_mode: str = REPEAT_OFF
    # /스킵으로 넘어온 경우엔 "한 곡 반복"이라도 같은 곡을 다시 틀면 안 되니까(영원히 안 넘어가요)
    # 이 표시를 세워두고 _play_next에서 한 번만 건너뛰어요.
    skip_repeat_once: bool = False
    # 🔊 지금 곡의 스트림 주소·소스 — /음량을 바꾸면 이 주소로 그 위치부터 다시 틀어요.
    stream_url: str | None = None
    stream_headers: dict = field(default_factory=dict)   # yt-dlp가 준 요청 헤더(구간 받기에 써요)
    stream_protocol: str = "https"                       # http/https만 구간 받기, m3u8 등은 ffmpeg 직접
    stream_acodec: str = ""                              # "opus"면 음량 100%일 때 다시 압축하지 않아요
    stream_asr: int | None = None
    source: "TimedOpusSource | None" = None
    restart_at: float | None = None
    # 🛡️ 유튜브 차단으로 멈춘 대기열을 자동으로 다시 틀어본 횟수 · 그 예약 작업
    block_retries: int = 0
    retry_task: asyncio.Task | None = None
    # 🎤 리모컨 패널(2026-12-19): 곡을 새로 틀 때마다 +1 → 바뀌면 패널을 맨 아래로 다시 올려요.
    play_serial: int = 0
    last_action: str | None = None   # "⏭️ 이름" — 버튼 답은 본인만 보여서 패널에 남겨요


# ============================================================
# 검색 결과 중 하나를 고르는 드롭다운 UI
# ============================================================
class SongPickView(discord.ui.View):
    def __init__(
        self,
        cog: "Music",
        guild: discord.Guild,
        voice_channel: discord.VoiceChannel,
        requester: discord.Member,
    ):
        super().__init__(timeout=SEARCH_PICK_TIMEOUT_SECONDS)
        self.cog = cog
        self.guild = guild
        self.voice_channel = voice_channel
        self.requester = requester
        self.message: discord.Message | None = None

        self.select: discord.ui.Select = discord.ui.Select(placeholder="원하는 곡을 선택하세요")
        self.select.callback = self._on_select
        self.add_item(self.select)

    def add_option(self, entry: dict):
        title = entry.get("title") or "제목 없음"
        duration = _format_duration(entry.get("duration"))
        channel_name = entry.get("channel") or entry.get("uploader") or ""
        url = entry.get("url") or entry.get("webpage_url") or f"https://www.youtube.com/watch?v={entry.get('id')}"
        self.select.add_option(label=title[:100], description=f"{duration} · {channel_name}"[:100], value=url)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester.id:
            await interaction.response.send_message("이 검색 결과는 요청한 사람만 고를 수 있어요.", ephemeral=True)
            return False
        return True

    async def _on_select(self, interaction: discord.Interaction):
        await interaction.response.defer()
        url = self.select.values[0]
        chosen_label = next((o.label for o in self.select.options if o.value == url), "선택한 곡")
        self.select.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(content=f"✅ **{chosen_label}** 선택했어요!", view=self)
            except discord.HTTPException:
                pass
        self.stop()
        await self.cog.add_track_and_play(
            self.guild, self.voice_channel, interaction.channel, self.requester.display_name, url,
            requester=self.requester, notify=interaction,
        )

    async def on_timeout(self):
        self.select.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(content="⌛ 선택 시간이 지났어요. 다시 `/재생`으로 검색해주세요.", view=self)
            except discord.HTTPException:
                pass


async def _credit_karaoke_mission(requester, voice_channel, notify) -> None:
    """🎯 '같이 노래 듣기' 미션(2026-11-26). 곡이 대기열에 **들어간 뒤에만** 불러요
    (불러오기 실패·검색 결과 없음은 그 전에 return).

    🚨 혼자 접속해서 깨는 걸 막으려고 통화 미션과 같은 규칙을 써요 — 봇 빼고
    `VOICE_MIN_MEMBERS`명 이상. 😴 숙면방은 노래방이 아니니 따로 막지 않아요.
    on_action이 예외를 삼켜서 미션 때문에 노래가 안 나오는 일은 없어요."""
    if requester is None or voice_channel is None:
        return
    from cogs import mission
    from utils import mission_store
    humans = [m for m in getattr(voice_channel, "members", []) if not m.bot]
    if len(humans) < mission_store.VOICE_MIN_MEMBERS:
        return
    await mission.on_action(requester.id, "karaoke_together", notify, requester)


async def _tell(notify, text: str) -> None:
    """🎤 리모컨이 있는 노래방에선 '예약했어요'를 채팅 대신 **신청한 사람에게만** 알려요."""
    if not isinstance(notify, discord.Interaction):
        return
    try:
        await notify.followup.send(text, ephemeral=True)
    except discord.HTTPException:
        pass


# ============================================================
# 🎤 노래방 리모컨 패널 (2026-12-19) — 화면은 utils/karaoke_panel.py
# ============================================================
# 영속 뷰라 봇 전체에 하나예요 → 상태는 self에 두지 않고 누를 때마다 Music cog에서 읽어요.
PANEL_ADD = "akgui:karaoke:add"
PANEL_PAUSE = "akgui:karaoke:pause"
PANEL_SKIP = "akgui:karaoke:skip"
PANEL_REPEAT = "akgui:karaoke:repeat"
PANEL_SHUFFLE = "akgui:karaoke:shuffle"
PANEL_MINE = "akgui:karaoke:mine"
REPEAT_CYCLE = {REPEAT_OFF: REPEAT_ONE, REPEAT_ONE: REPEAT_ALL, REPEAT_ALL: REPEAT_OFF}


def _music(interaction: discord.Interaction) -> "Music | None":
    return interaction.client.get_cog("Music")


class ReserveModal(discord.ui.Modal, title="🎤 곡 예약"):
    query = discord.ui.TextInput(label="노래 제목 또는 유튜브 링크", placeholder="예) 아이유 밤편지",
                                 max_length=200)

    async def on_submit(self, interaction: discord.Interaction):
        cog = _music(interaction)
        if cog is None or not await ack(interaction, ephemeral=True, thinking=True):
            return
        # 입력하는 사이에 방을 나갔거나 다른 방이 먼저 틀었을 수 있어서 한 번 더 봐요.
        problem = cog.panel_access(interaction, reserve=True)
        if problem:
            await interaction.followup.send(problem, ephemeral=True)
            return
        await cog.request_song(interaction, interaction.user.voice.channel, str(self.query.value).strip(),
                               private=True)


class MyTracksView(discord.ui.View):
    """🗑️ 내 곡 빼기 — 내가 예약한 곡만 골라서 빼요(본인에게만 보이는 메시지)."""

    def __init__(self, cog: "Music", guild_id: int, user_id: int, tracks: list[Track]):
        super().__init__(timeout=120)
        self.cog, self.guild_id, self.user_id = cog, guild_id, user_id
        self.tracks = {str(id(t)): t for t in tracks}
        select = discord.ui.Select(placeholder="뺄 곡을 골라 주세요 (여러 곡 가능)",
                                   min_values=1, max_values=len(self.tracks))
        for key, t in self.tracks.items():
            select.add_option(label=(t.title or "제목 없음")[:100], value=key,
                              description=karaoke_panel.fmt_duration(t.duration))
        select.callback = self._on_select
        self.select = select
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction):
        state = self.cog.states.get(self.guild_id)
        removed = []
        if state is not None:
            for key in self.select.values:
                track = self.tracks.get(key)
                # dataclass의 ==는 내용 비교라 같은 곡을 두 번 넣으면 엉뚱한 쪽이 빠져요 → `is`로 찾아요.
                idx = next((i for i, t in enumerate(state.queue) if t is track), None)
                if idx is not None:
                    del state.queue[idx]
                    removed.append(track.title)
        if removed:
            state.last_action = f"🗑️ {interaction.user.display_name}"
            self.cog.kick_panel()
            text = "🗑️ 뺐어요: " + ", ".join(f"**{karaoke_panel.clean_title(t, 40)}**" for t in removed)
        else:
            text = "이미 재생됐거나 빠진 곡이에요."
        await interaction.response.edit_message(content=text, view=None)


class KaraokePanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _control(self, interaction: discord.Interaction) -> "tuple[Music, discord.VoiceClient] | None":
        """조작 버튼 공통: 봇과 같은 방 사람만."""
        cog = _music(interaction)
        if cog is None:
            await interaction.response.send_message("노래방이 잠깐 준비 중이에요.", ephemeral=True)
            return None
        problem = cog.panel_access(interaction, reserve=False)
        if problem:
            await interaction.response.send_message(problem, ephemeral=True)
            return None
        return cog, interaction.guild.voice_client

    @discord.ui.button(label="곡 예약", emoji="➕", style=discord.ButtonStyle.primary, custom_id=PANEL_ADD, row=0)
    async def add(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = _music(interaction)
        if cog is None:
            await interaction.response.send_message("노래방이 잠깐 준비 중이에요.", ephemeral=True)
            return
        problem = cog.panel_access(interaction, reserve=True)
        if problem:
            await interaction.response.send_message(problem, ephemeral=True)
            return
        if cog.yt_block_wait():
            await interaction.response.send_message(cog._block_wait_text(), ephemeral=True)
            return
        await interaction.response.send_modal(ReserveModal())

    @discord.ui.button(label="일시정지·재개", emoji="⏯️", style=discord.ButtonStyle.secondary,
                       custom_id=PANEL_PAUSE, row=0)
    async def pause(self, interaction: discord.Interaction, button: discord.ui.Button):
        got = await self._control(interaction)
        if got is None:
            return
        cog, vc = got
        state = cog._get_state(interaction.guild.id)
        if vc.is_paused():
            if state.source is not None:
                state.source.reset_clock()   # 멈춰 있던 시간을 '끊김'으로 세지 않게
            vc.resume()
            state.last_action = f"▶️ {interaction.user.display_name}"
            text = "▶️ 다시 틀게요."
        elif vc.is_playing():
            vc.pause()
            state.last_action = f"⏸️ {interaction.user.display_name}"
            text = "⏸️ 일시정지했어요."
        else:
            text = "지금 나오는 곡이 없어요."
        await interaction.response.send_message(text, ephemeral=True)
        cog.kick_panel()

    @discord.ui.button(label="스킵", emoji="⏭️", style=discord.ButtonStyle.secondary, custom_id=PANEL_SKIP, row=0)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        got = await self._control(interaction)
        if got is None:
            return
        cog, vc = got
        if not vc.is_playing() and not vc.is_paused():
            await interaction.response.send_message("지금 나오는 곡이 없어요.", ephemeral=True)
            return
        state = cog._get_state(interaction.guild.id)
        state.skip_repeat_once = True   # '한 곡 반복'이어도 이번엔 넘어가게
        state.last_action = f"⏭️ {interaction.user.display_name}"
        vc.stop()                       # after 콜백이 다음 곡을 틀어요
        await interaction.response.send_message("⏭️ 건너뛸게요.", ephemeral=True)

    @discord.ui.button(label="반복", emoji="🔁", style=discord.ButtonStyle.secondary, custom_id=PANEL_REPEAT, row=1)
    async def repeat(self, interaction: discord.Interaction, button: discord.ui.Button):
        got = await self._control(interaction)
        if got is None:
            return
        cog, _vc = got
        state = cog._get_state(interaction.guild.id)
        state.repeat_mode = REPEAT_CYCLE.get(state.repeat_mode, REPEAT_OFF)
        label = REPEAT_LABELS[state.repeat_mode]
        state.last_action = f"{label} {interaction.user.display_name}"
        await interaction.response.send_message(f"{label}(으)로 바꿨어요. 한 번 더 누르면 다음 설정으로 가요.",
                                                ephemeral=True)
        cog.kick_panel()

    @discord.ui.button(label="섞기", emoji="🔀", style=discord.ButtonStyle.secondary, custom_id=PANEL_SHUFFLE, row=1)
    async def shuffle(self, interaction: discord.Interaction, button: discord.ui.Button):
        got = await self._control(interaction)
        if got is None:
            return
        cog, _vc = got
        state = cog._get_state(interaction.guild.id)
        if len(state.queue) < 2:
            await interaction.response.send_message("섞을 만큼 예약된 곡이 없어요.", ephemeral=True)
            return
        items = list(state.queue)
        random.shuffle(items)
        state.queue = deque(items)
        state.last_action = f"🔀 {interaction.user.display_name}"
        await interaction.response.send_message(f"🔀 예약 {len(items)}곡을 섞었어요.", ephemeral=True)
        cog.kick_panel()

    @discord.ui.button(label="내 곡 빼기", emoji="🗑️", style=discord.ButtonStyle.secondary,
                       custom_id=PANEL_MINE, row=1)
    async def mine(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = _music(interaction)
        state = cog.states.get(interaction.guild.id) if cog is not None else None
        mine = [t for t in (state.queue if state else []) if t.requester_id == interaction.user.id][:25]
        if not mine:
            await interaction.response.send_message("예약해 둔 내 곡이 없어요.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"내가 예약한 곡 {len(mine)}개예요.", ephemeral=True,
            view=MyTracksView(cog, interaction.guild.id, interaction.user.id, mine))


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.states: dict[int, GuildMusicState] = {}
        # 🛡️ 유튜브 차단은 서버(IP) 단위라 길드 상태가 아니라 봇 전체에 하나 둬요.
        self.yt_blocked_until = 0.0
        # 🔋 그대로 보내기(Opus 복사)가 소리를 못 냈으면 켜요 → 재시작 전까지 늘 다시 압축해요.
        self.copy_broken = False
        _install_cookies(bot)
        # 🎤 리모컨 패널: 마지막으로 그린 모양(바뀔 때만 고쳐요)·그때의 곡 번호
        self._panel_lock = asyncio.Lock()
        self._panel_sig = None
        self._panel_serial = None
        self._panel_wake: asyncio.Event | None = None

    async def cog_load(self) -> None:
        # 쿠키 만료 경고는 yt-dlp 스레드에서 와요 → 알림을 넘길 이벤트 루프를 기억해 둬요.
        _cookie_state["loop"] = asyncio.get_running_loop()
        self.bot.add_view(KaraokePanelView())     # 재시작해도 패널 버튼이 살아 있게
        self._panel_wake = asyncio.Event()
        self.panel_loop.start()

    async def cog_unload(self) -> None:
        self.panel_loop.cancel()

    # ============================================================
    # 🎤 노래방 리모컨 패널 (2026-12-19)
    # ============================================================
    def _panel_covers(self, voice_channel) -> bool:
        """이 방의 노래를 리모컨 패널이 맡나 — 패널이 올라가 있고 그 방이 노래방이면.
        맡으면 곡마다 오던 채팅 메시지를 안 보내요(`/방만들기` 방은 예전 그대로)."""
        karaoke_id = _get_karaoke_channel_id()
        return (voice_channel is not None and karaoke_id is not None
                and voice_channel.id == karaoke_id and karaoke_panel.load_location() is not None)

    def panel_access(self, interaction: discord.Interaction, *, reserve: bool) -> str | None:
        """버튼을 눌러도 되면 None, 안 되면 본인에게 보여줄 안내문.
        예약(reserve): **노래방 통화방 안**(사용자 결정) + 봇이 다른 방에서 노래 중이 아님.
        조작: 봇과 같은 방(`require_karaoke_channel` ⒝와 같은 규칙)."""
        member = interaction.user
        here = member.voice.channel if isinstance(member, discord.Member) and member.voice else None
        karaoke_id = _get_karaoke_channel_id()
        room = f"<#{karaoke_id}>" if karaoke_id else "노래방 통화방"
        vc = interaction.guild.voice_client if interaction.guild else None
        bot_ch = getattr(vc, "channel", None)
        if reserve:
            if here is None or (karaoke_id is not None and here.id != karaoke_id):
                return f"🎤 곡 예약은 {room}에 들어가서 해 주세요."
            busy = self.busy_elsewhere(interaction.guild, here)
            if busy is not None:
                return f"🎤 지금 <#{busy.id}>에서 노래가 나오는 중이에요. 그쪽이 끝나면 예약할 수 있어요."
            return None
        if vc is None or bot_ch is None:
            return "지금 노래가 안 나오고 있어요. **➕ 곡 예약**으로 먼저 곡을 넣어 주세요."
        if here is None or here.id != bot_ch.id:
            return f"봇은 지금 <#{bot_ch.id}>에 있어요. 그 방에 있는 사람만 조작할 수 있어요."
        return None

    def kick_panel(self) -> None:
        """패널을 곧(1초 안) 다시 그려요. 여러 번 불러도 한 번만 고쳐요."""
        if self._panel_wake is not None:
            self._panel_wake.set()

    def _panel_view_args(self, guild: discord.Guild) -> dict:
        karaoke_id = _get_karaoke_channel_id()
        vc = guild.voice_client
        bot_ch = getattr(vc, "channel", None)
        if bot_ch is not None and karaoke_id is not None and bot_ch.id != karaoke_id:
            return {"current": None, "queue": [], "elsewhere_id": bot_ch.id, "karaoke_id": karaoke_id}
        state = self.states.get(guild.id)
        if state is None:
            return {"current": None, "queue": [], "karaoke_id": karaoke_id}
        blocked = bool(self.yt_block_wait()) or (state.retry_task is not None and not state.retry_task.done())
        return {
            "current": state.current,
            "queue": list(state.queue),
            "paused": bool(vc is not None and vc.is_paused()),
            "repeat_label": REPEAT_LABELS[state.repeat_mode] if state.repeat_mode != REPEAT_OFF else None,
            "volume_pct": int(round(state.volume * 100)),
            "blocked": blocked and not (vc is not None and vc.is_playing()),
            "karaoke_id": karaoke_id,
            "last_action": state.last_action,
        }

    async def refresh_panel(self) -> None:
        """바뀐 게 있으면 패널을 고쳐요. 새 곡이 시작됐으면 맨 아래로 다시 올려요(사용자 결정)."""
        loc = karaoke_panel.load_location()
        if loc is None:
            return
        channel = self.bot.get_channel(int(loc["channel"]))
        if channel is None or not hasattr(channel, "send"):
            return
        guild = channel.guild
        args = self._panel_view_args(guild)
        state = self.states.get(guild.id)
        serial = state.play_serial if state is not None and args.get("elsewhere_id") is None else None
        cur, queue = args.get("current"), args.get("queue") or []
        sig = (args.get("elsewhere_id"), serial, id(cur) if cur else None,
               tuple(id(t) for t in queue), args.get("paused"), args.get("repeat_label"),
               args.get("volume_pct"), args.get("blocked"), args.get("last_action"))
        async with self._panel_lock:
            if sig == self._panel_sig:
                return
            new_song = serial is not None and cur is not None and serial != self._panel_serial
            embed = karaoke_panel.build_embed(**args)
            message_id = int(loc["message"])
            # 새 곡인데 패널 뒤로 다른 메시지가 쌓였으면 → 지우고 맨 아래에 다시 올려요.
            repost = new_song and getattr(channel, "last_message_id", None) != message_id
            try:
                if repost:
                    new = await channel.send(embed=embed, view=KaraokePanelView())
                    karaoke_panel.save_location(channel.id, new.id)
                    try:
                        await channel.get_partial_message(message_id).delete()
                    except discord.HTTPException:
                        pass
                else:
                    await channel.get_partial_message(message_id).edit(embed=embed, view=KaraokePanelView())
            except discord.NotFound:
                # 누가 패널을 지웠으면 새로 올려요(버튼이 사라지면 안 되니까).
                new = await channel.send(embed=embed, view=KaraokePanelView())
                karaoke_panel.save_location(channel.id, new.id)
            except discord.HTTPException as e:
                log.warning(f"🎤 리모컨 패널을 못 고쳤어요: {e}")
                return
            self._panel_sig = sig
            if serial is not None and cur is not None:
                self._panel_serial = serial

    @tasks.loop(seconds=0.5)   # 안에서 최대 5초 기다려요(아래)
    async def panel_loop(self):
        """5초마다(또는 kick_panel로 깨우면 곧바로) 패널이 지금 상태와 같은지 봐요.
        모든 경로(곡 끝·퇴장·차단·/명령어)에 갱신을 일일이 달지 않아도 놓치지 않게요."""
        try:
            await asyncio.wait_for(self._panel_wake.wait(), timeout=5)
            await asyncio.sleep(1)      # 연달아 바뀌는 걸 한 번에 모아서
        except asyncio.TimeoutError:
            pass
        self._panel_wake.clear()
        await self.refresh_panel()

    @panel_loop.before_loop
    async def before_panel_loop(self):
        await self.bot.wait_until_ready()

    @panel_loop.error
    async def panel_loop_error(self, exc: BaseException):
        log.error("🎤 리모컨 패널 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.panel_loop.restart()

    async def panel(self, interaction: discord.Interaction):
        """`/패널 종류:노래방` — 이 채널(노래방 채팅)에 리모컨을 올려요. 서버 소유자만."""
        if not await ack(interaction, ephemeral=True):
            return
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.followup.send("이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return
        channel = interaction.channel
        if not isinstance(channel, (discord.TextChannel, discord.VoiceChannel)):
            await interaction.followup.send("텍스트 채널이나 통화방 채팅에서 써 주세요.", ephemeral=True)
            return
        old = karaoke_panel.load_location()
        embed = karaoke_panel.build_embed(**self._panel_view_args(interaction.guild))
        message = await channel.send(embed=embed, view=KaraokePanelView())
        karaoke_panel.save_location(channel.id, message.id)
        self._panel_sig = None
        log.info("🎤 노래방 리모컨 패널 게시: 채널 %s", channel.id)
        if old and int(old["message"]) != message.id:
            old_channel = self.bot.get_channel(int(old["channel"]))
            if old_channel is not None:
                try:
                    await old_channel.get_partial_message(int(old["message"])).delete()
                except discord.HTTPException:
                    pass
        # 2026-12-19: '🎤 노래방' 카테고리에 리모컨 글 채널 + 노래방 통화방을 같이 둬요(사용자 결정).
        #   노래방 통화방 채팅이나 **같은 카테고리**의 채널이면 제자리예요.
        karaoke_id = _get_karaoke_channel_id()
        karaoke_ch = interaction.guild.get_channel(karaoke_id) if karaoke_id else None
        same_home = (karaoke_ch is None or channel.id == karaoke_ch.id
                     or (channel.category_id is not None and channel.category_id == karaoke_ch.category_id))
        note = ("" if same_home
                else f"\n⚠️ 노래방 통화방(<#{karaoke_id}>)과 다른 곳이에요. 버튼은 되지만 보통은 노래방 카테고리의 리모컨 채널에 올려요.")
        await interaction.followup.send("🎤 노래방 리모컨을 올렸어요." + note, ephemeral=True)

    # ============================================================
    # 헬퍼
    # ============================================================
    def yt_block_wait(self) -> int:
        """유튜브 차단 뒤 쉬는 중이면 남은 초, 아니면 0."""
        return max(0, int(self.yt_blocked_until - time.time() + 0.999))

    def _note_yt_block(self) -> None:
        self.yt_blocked_until = time.time() + YT_BLOCK_COOLDOWN_SECONDS
        log.warning(f"🛡️ 유튜브 봇 차단 — {YT_BLOCK_COOLDOWN_SECONDS}초 동안 유튜브에 묻지 않아요")

    def _block_wait_text(self) -> str:
        wait = self.yt_block_wait()
        when = f"{wait}초" if wait < 60 else f"{(wait + 59) // 60}분"
        return f"⏳ 유튜브가 봇 서버를 잠깐 막아서 쉬는 중이에요. **{when} 뒤에** 다시 해주세요."

    async def _report_fail(self, send, prefix: str, e: Exception) -> None:
        """불러오기/검색 실패를 한 줄로 알려요. 차단이면 쉬는 시간도 걸어요."""
        if _is_bot_block(e):
            self._note_yt_block()
            ops_alert.notify(self.bot, "karaoke_block",
                             f"🎤 **노래방이 유튜브에 막혔어요** — 곡을 넣다가 차단({prefix}).\n"
                             f"{YT_BLOCK_COOLDOWN_SECONDS // 60}분 동안 `/재생`을 받지 않아요."
                             + _cookie_hint())
        await send(f"⚠️ {prefix}: {_friendly_error(e)}")

    def _get_state(self, guild_id: int) -> GuildMusicState:
        if guild_id not in self.states:
            self.states[guild_id] = GuildMusicState()
        return self.states[guild_id]

    def busy_elsewhere(self, guild: discord.Guild, target) -> "discord.VoiceChannel | None":
        """봇이 `target`이 **아닌** 방에서 노래 중(재생·일시정지·다음 곡 대기)이면 그 방.

        쉬는 중(대기열 비고 멈춤)이면 None → 새 방으로 옮겨 가도 돼요."""
        vc = guild.voice_client
        if vc is None or vc.channel is None or vc.channel.id == target.id:
            return None
        state = self.states.get(guild.id)
        if vc.is_playing() or vc.is_paused() or (state is not None and state.queue):
            return vc.channel
        return None

    async def _join(self, guild: discord.Guild, voice_channel) -> discord.VoiceClient:
        """봇을 그 방으로 불러요. 다른 방에서 쉬고 있었으면 옮겨 오면서
        반복·음량을 기본값으로 돌려요(앞 방 사람들이 정한 설정이라서요).

        🚨 곡은 이 함수를 부른 **뒤에** 대기열에 넣어요 — 새로 접속할 때 남은 대기열을 비워요.
           `/방만들기` 방은 방장이 나가면 지워지는데, 그때 봇은 강제로 끊기고 대기열·반복이
           남아요(정상 퇴장 경로만 `states`를 지워요). 안 비우면 다음 방에서 남의 곡이 나와요."""
        voice_client = guild.voice_client
        if voice_client is None:
            state = self._get_state(guild.id)
            state.queue.clear()
            state.current = None
            state.repeat_mode = REPEAT_OFF
            state.volume = 1.0
            return await voice_channel.connect()
        if voice_client.channel.id != voice_channel.id:
            state = self._get_state(guild.id)
            state.repeat_mode = REPEAT_OFF
            state.volume = 1.0
            before = voice_client.channel.name
            await voice_client.move_to(voice_channel)
            log.info("🎤 '%s' → '%s'로 옮겨 왔어요", before, voice_channel.name)
        return voice_client

    async def _refuse_if_busy(self, guild, voice_channel, text_channel) -> bool:
        """🚨 검색 결과를 고르는 사이 다른 방이 먼저 틀 수 있어서 넣기 직전에 한 번 더 봐요.
        안 보면 이 곡이 **다른 방 대기열에** 들어가요(대기열은 서버에 하나)."""
        busy = self.busy_elsewhere(guild, voice_channel)
        if busy is None:
            return False
        await text_channel.send(f"🎤 지금 <#{busy.id}>에서 노래가 나오는 중이라 못 넣었어요. "
                                "그쪽이 끝나면 다시 `/재생` 해주세요.")
        return True

    def _cancel_idle_timer(self, guild_id: int):
        state = self._get_state(guild_id)
        if state.idle_task is not None and not state.idle_task.done():
            state.idle_task.cancel()
        state.idle_task = None

    def _schedule_idle_leave(self, guild: discord.Guild):
        self._cancel_idle_timer(guild.id)
        state = self._get_state(guild.id)
        state.idle_task = asyncio.create_task(self._leave_if_idle(guild.id))

    async def _leave_if_idle(self, guild_id: int):
        try:
            await asyncio.sleep(IDLE_LEAVE_SECONDS)
        except asyncio.CancelledError:
            return
        guild = self.bot.get_guild(guild_id)
        if guild is None or guild.voice_client is None:
            return
        if guild.voice_client.is_playing() or guild.voice_client.is_paused():
            return
        log.info(f"🎤 대기열이 빈 채로 {IDLE_LEAVE_SECONDS // 60}분이 지나서 나갔어요 ('{guild.voice_client.channel.name}')")
        await voice_status.set_status(guild.voice_client.channel, None)   # 🔊 상태 글 지우기
        await guild.voice_client.disconnect(force=True)
        self.states.pop(guild_id, None)

    async def _play_next(self, guild: discord.Guild):
        state = self._get_state(guild.id)
        voice_client = guild.voice_client
        if voice_client is None or not voice_client.is_connected():
            # 🔎 2026-12-13 "2곡 틀고 나면 꺼진다" 조사용 — 전엔 여기서 말없이 끝나서 원인을 몰랐어요.
            log.warning(
                f"🎤 다음 곡을 못 틀었어요 — 봇이 음성채널에 연결돼 있지 않아요 "
                f"(voice_client={'없음' if voice_client is None else '끊김'}, 남은 대기열 {len(state.queue)}곡)"
            )
            return

        # 🛡️ 저장해 둔 주소로 틀었는데 소리를 하나도 못 받았으면(주소 만료·거부) 그 곡을
        #    새 주소로 **한 번만** 다시 틀어요. /스킵이나 정상 종료는 reader.failed가 False예요.
        retry_track = None
        if state.source is not None:
            summary = state.source.summary()
            if summary:
                log.warning(summary)
            reader = state.source.reader
            if (reader is not None and reader.failed and state.source.frames == 0
                    and state.current is not None and not state.current.stream_retried
                    and state.restart_at is None):
                retry_track = state.current
                retry_track.stream_retried = True
                retry_track.stream = None
                log.warning(f"🎤 저장한 주소로 소리를 못 받아서 새로 받아 다시 틀어요: {retry_track.title[:40]}")
            elif (state.source.copied and state.source.frames == 0
                    and (reader is None or not reader.failed)
                    and state.current is not None and not state.current.copy_failed
                    and state.restart_at is None and not state.skip_repeat_once):
                # 🔋 그대로 보내기로 한 조각도 못 냈어요(받기는 멀쩡) → 이 곡은 압축해서 다시,
                #    그리고 재시작 전까지 그대로 보내기를 꺼요. 같은 주소를 쓰니 유튜브엔 안 물어요.
                retry_track = state.current
                retry_track.copy_failed = True
                self.copy_broken = True
                log.error(f"🔋 그대로 보내기로 소리가 안 나서 압축으로 다시 틀어요(이후 계속 압축): "
                          f"{retry_track.title[:40]}")
            state.source = None

        # 🔊 /음량으로 멈춘 거면 같은 곡을 그 위치부터 새 음량으로 이어 틀어요(대기열·반복은 그대로).
        restart_at, state.restart_at = state.restart_at, None
        if restart_at is not None and state.current is not None and state.stream_url:
            self._start_source(guild, state, state.current, state.stream_url, start=restart_at)
            return

        # 방금 끝난 곡을 반복 설정에 따라 대기열에 돌려놔요. 큐가 비었는지 확인하기 **전에**
        # 해야, 마지막 곡이 끝나도 반복이 이어져요.
        previous = state.current
        if retry_track is not None:
            state.queue.appendleft(retry_track)   # 반복 설정과 상관없이 같은 곡을 바로 다시
        elif previous is not None:
            if state.repeat_mode == REPEAT_ONE and not state.skip_repeat_once:
                state.queue.appendleft(previous)  # 같은 곡을 바로 다시
            elif state.repeat_mode == REPEAT_ALL:
                state.queue.append(previous)  # 맨 뒤로 보내서 한 바퀴 돌게
        state.skip_repeat_once = False

        # 추출에 실패한 곡은 건너뛰고 다음 곡으로 넘어가요. 예전엔 여기서 자기 자신을
        # 다시 호출(재귀)했는데, 연속으로 실패하면 재귀가 계속 깊어져서 반복문으로 바꿨어요.
        loop = asyncio.get_running_loop()
        while True:
            if not state.queue:
                state.current = None
                await voice_status.set_status(voice_client.channel, None)   # 🔊 대기열이 비면 지워요
                self._schedule_idle_leave(guild)
                return

            track = state.queue.popleft()
            state.current = track

            stream = track.fresh_stream()
            cached = stream is not None
            if stream is None:
                if self.yt_block_wait():
                    # 쉬는 중엔 유튜브에 묻지 않고 바로 멈춰요(묻는 것 자체가 차단을 늘려요).
                    await self._pause_for_yt_block(guild, state, track)
                    return
                try:
                    info = await loop.run_in_executor(None, _extract_sync, track.webpage_url)
                    stream = _stream_from_info(info)
                    if stream is None:
                        raise ValueError("재생 주소를 못 받았어요.")
                    track.stream = stream
                except Exception as e:  # noqa: BLE001
                    if _is_bot_block(e):
                        log.warning(f"🎤 재생 준비 중 유튜브 차단: {track.title[:40]}")
                        self._note_yt_block()
                        await self._pause_for_yt_block(guild, state, track)
                        return
                    log.warning(f"🎤 재생 준비 실패(건너뜀): {track.title[:40]} — {str(e)[:200]}")
                    if state.text_channel is not None:
                        await state.text_channel.send(
                            f"⚠️ **{track.title}** — {_friendly_error(e)} 다음 곡으로 넘어갈게요."
                        )
                    continue
            break

        if state.block_retries:
            ops_alert.notify(self.bot, "karaoke_recover",
                             f"✅ **노래방이 다시 재생돼요** — 차단 뒤 {state.block_retries}번째 시도에 풀렸어요.")
        state.block_retries = 0
        state.stream_url = stream["url"]
        state.stream_headers = dict(stream["headers"])
        state.stream_protocol = stream["protocol"]
        state.stream_acodec = str(stream.get("acodec") or "")
        state.stream_asr = stream.get("asr")
        self._start_source(guild, state, track, stream["url"])
        state.play_serial += 1
        copied = state.source is not None and state.source.copied
        log.info(f"🎶 재생 시작: {track.title[:40]} (남은 대기열 {len(state.queue)}곡"
                 f"{', 저장한 주소' if cached else ''}{', 🔋 그대로 전송' if copied else ', 압축'}"
                 f" {state.stream_acodec or '?'})")
        # 🔊 채널 이름 아래에 지금 곡(2026-12-09). 실패해도 재생엔 영향 없어요.
        await voice_status.set_status(voice_client.channel, f"🎵 {track.title}")

        if self._panel_covers(voice_client.channel):
            self.kick_panel()          # 🎤 노래방은 곡마다 메시지 대신 리모컨 패널을 바꿔요
        elif state.text_channel is not None:
            await state.text_channel.send(embed=_build_track_embed(track, status="🎶 지금 재생 중"))

    async def _pause_for_yt_block(self, guild: discord.Guild, state: GuildMusicState, track: Track) -> None:
        """🛡️ 유튜브가 막았을 때: 곡을 대기열 맨 앞에 되돌려 두고 멈춰요. 남은 곡을 줄줄이
        건너뛰며 계속 묻지 않아요. 쉬는 시간이 끝나면 자동으로 다시 틀어봐요(최대 N번)."""
        state.queue.appendleft(track)
        state.current = None
        voice_client = guild.voice_client
        if voice_client is not None and voice_client.channel is not None:
            await voice_status.set_status(voice_client.channel, None)

        if state.block_retries < YT_BLOCK_AUTO_RETRIES:
            state.block_retries += 1
            wait = max(self.yt_block_wait(), 5)
            if state.retry_task is not None and not state.retry_task.done():
                state.retry_task.cancel()
            state.retry_task = asyncio.create_task(self._retry_after_block(guild.id, state, wait))
            log.warning(f"🛡️ 대기열 멈춤 — {wait}초 뒤 자동으로 다시 틀어봐요 "
                        f"({state.block_retries}/{YT_BLOCK_AUTO_RETRIES}, 대기열 {len(state.queue)}곡)")
            if state.block_retries == 1:
                ops_alert.notify(self.bot, "karaoke_block",
                                 f"🎤 **노래방이 유튜브에 막혔어요** — **{track.title}** 재생 준비 중 차단.\n"
                                 f"대기열 {len(state.queue)}곡은 그대로, {wait // 60 or 1}분 뒤 자동 재시도"
                                 f"(최대 {YT_BLOCK_AUTO_RETRIES}번)." + _cookie_hint())
            # 채팅은 처음 막혔을 때 한 번만(다시 시도할 때마다 알리면 또 도배예요).
            if state.block_retries == 1 and state.text_channel is not None:
                minutes = max(1, (wait + 59) // 60)
                await state.text_channel.send(
                    f"⏸️ 유튜브가 봇 서버를 잠깐 막아서 **{track.title}**을(를) 못 틀었어요. "
                    f"대기열 {len(state.queue)}곡은 그대로 두고, **{minutes}분 뒤 자동으로 다시** 틀어볼게요."
                )
            return

        log.warning(f"🛡️ 자동 재시도 {YT_BLOCK_AUTO_RETRIES}번 모두 막혀서 멈춰요 (대기열 {len(state.queue)}곡)")
        state.block_retries = 0
        if (state.retry_task is not None and not state.retry_task.done()
                and state.retry_task is not asyncio.current_task()):
            state.retry_task.cancel()
        ops_alert.notify(self.bot, "karaoke_giveup",
                         f"⏹️ **노래방 자동 재시도 {YT_BLOCK_AUTO_RETRIES}번이 다 막혀서 멈췄어요** "
                         f"(대기열 {len(state.queue)}곡)." + _cookie_hint())
        if state.text_channel is not None:
            await state.text_channel.send(
                "⏹️ 유튜브가 계속 막고 있어서 멈출게요. 조금 뒤 `/재생`으로 곡을 넣으면 "
                "멈춘 곡부터 이어서 틀어요. (5분 동안 아무것도 안 틀면 봇은 나가요)"
            )
        self._schedule_idle_leave(guild)

    async def _retry_after_block(self, guild_id: int, state: GuildMusicState, wait: int) -> None:
        try:
            await asyncio.sleep(wait)
        except asyncio.CancelledError:
            return
        guild = self.bot.get_guild(guild_id)
        # 그새 /정지·모두 퇴장으로 상태가 바뀌었거나, 누가 /재생으로 먼저 틀었으면 그만둬요.
        if guild is None or self.states.get(guild_id) is not state:
            return
        vc = guild.voice_client
        if vc is None or not vc.is_connected() or vc.is_playing() or vc.is_paused() or not state.queue:
            return
        log.info(f"🛡️ 차단 뒤 자동으로 다시 틀어봐요 ({state.block_retries}/{YT_BLOCK_AUTO_RETRIES})")
        await self._play_next(guild)

    def _can_copy(self, state: GuildMusicState, track: Track) -> bool:
        """🔋 다시 압축하지 않고 그대로 보내도 되나: 음량 100% · Opus · 48kHz · 구간 받기(https).
        그대로 보내기가 한 번이라도 소리를 못 냈으면(`copy_broken`) 재시작 전까지 안 써요."""
        return (not self.copy_broken and not track.copy_failed
                and abs(state.volume - 1.0) < 1e-6
                and state.stream_acodec.lower().startswith("opus")
                and state.stream_asr in (None, 48000)
                and state.stream_protocol in ("http", "https"))

    def _start_source(self, guild: discord.Guild, state: GuildMusicState, track: Track,
                      stream_url: str, *, start: float = 0.0) -> None:
        """ffmpeg를 띄워 재생을 시작해요. `start`초부터(=/음량 변경 뒤 이어 틀기)."""
        voice_client = guild.voice_client
        if voice_client is None:
            return

        # 🔊 인코더 비트레이트를 **채널 음질에 맞춰요**(2026-11-15 부스트 2레벨 → 채널 256kbps).
        #    채널 값보다 높게 보내봐야 의미가 없고, 512가 Opus 상한이에요.
        #    2026-11-25부터는 이 값으로 **ffmpeg가** 압축해요(봇은 다 된 조각을 보내기만).
        channel_kbps = getattr(voice_client.channel, "bitrate", 128_000) // 1000
        bitrate = max(64, min(channel_kbps, 512))
        # 🌐 ffmpeg는 이제 주소를 직접 받지 않고 표준입력(pipe)으로 받아요 → -reconnect 옵션은 안 써요
        #    (끊긴 구간은 ChunkedHTTPReader가 다시 요청해요). 파이프는 되감기가 안 돼서 -ss는
        #    ffmpeg가 그 지점까지 읽고 버리는 방식이에요(구간 받기가 빨라서 몇 초 안 걸려요).
        options = f"{FFMPEG_OPTIONS} -af volume={state.volume:.2f}"
        seek = f"-ss {start:.2f}" if start > 0 else ""
        copy = self._can_copy(state, track)
        if state.stream_protocol in ("http", "https"):
            reader = ChunkedHTTPReader(stream_url, state.stream_headers)
            if copy:
                # 🔋 2026-12-19: 유튜브 소리가 이미 Opus라 **다시 압축하지 않고 그대로** 보내요.
                #    Fly 공유 CPU가 노래 재생 중 압축 때문에 바닥나서(잔고 0 → 스로틀) 끊기고
                #    /재생이 3초 안에 응답을 못 했어요. 음량 필터는 압축할 때만 쓸 수 있어서
                #    음량이 100%일 때만 이 길로 가요(바꾸면 이어 틀 때 압축으로 돌아가요).
                inner = discord.FFmpegOpusAudio(reader, pipe=True, codec="copy",
                                                before_options=seek or None, options=FFMPEG_OPTIONS)
            else:
                inner = discord.FFmpegOpusAudio(reader, pipe=True, bitrate=bitrate,
                                                before_options=seek or None, options=options)
        else:
            # m3u8(HLS) 같은 건 여러 파일을 따라가야 해서 ffmpeg가 직접 받아요(예전 방식).
            reader = None
            inner = discord.FFmpegOpusAudio(stream_url, bitrate=bitrate,
                                            before_options=f"{FFMPEG_BEFORE_OPTIONS} {seek}".strip(),
                                            options=options)
        source = TimedOpusSource(inner, start=start, label=track.title[:40], reader=reader)
        source.copied = copy and reader is not None
        state.source = source

        def _after(error):
            # ⚠️ 이 콜백은 이벤트 루프가 아니라 **오디오 재생 스레드**에서 불려요.
            # 예전엔 여기서 fut.result()로 다음 곡 준비가 끝날 때까지 기다렸는데, 그러면
            # 재생 스레드가 묶인 채 이벤트 루프까지 같은 락을 기다리다 통째로 멈춰버려요.
            # (2026-09-02 프로덕션에서 "heartbeat blocked for more than 10 seconds" 발생 →
            #  소리가 끊기고 봇이 잠깐 먹통이 됨.) 그래서 기다리지 않고 예약만 하고,
            # 실패하면 콜백으로 로그만 남겨요.
            if error:
                log.warning(f"⚠️ 음악 재생 중 오류: {error}")

            future = asyncio.run_coroutine_threadsafe(self._play_next(guild), self.bot.loop)

            def _log_failure(done):
                try:
                    done.result()
                except Exception as e:  # noqa: BLE001
                    log.warning(f"⚠️ 다음 곡 재생 예약 실패: {e}")

            future.add_done_callback(_log_failure)

        voice_client.play(source, after=_after, bitrate=bitrate, signal_type="music")

    async def add_track_and_play(
        self,
        guild: discord.Guild,
        voice_channel: discord.VoiceChannel,
        text_channel: discord.abc.Messageable,
        requester_name: str,
        webpage_url: str,
        requester: discord.Member | None = None,
        notify=None,
        info: dict | None = None,
    ):
        """검색/링크로 확정된 영상 하나를 대기열에 넣고, 필요하면 바로 재생을 시작해요.

        `requester`·`notify`(interaction)는 🎯 '같이 노래 듣기' 미션 판정에만 써요.
        `info`: 링크 확인 때 이미 받은 yt-dlp 결과(있으면 유튜브에 다시 묻지 않아요)."""
        if await self._refuse_if_busy(guild, voice_channel, text_channel):
            return
        state = self._get_state(guild.id)

        if info is None or _stream_from_info(info) is None:
            if self.yt_block_wait():
                await text_channel.send(self._block_wait_text())
                return
            self._cancel_idle_timer(guild.id)
            try:
                loop = asyncio.get_running_loop()
                info = await loop.run_in_executor(None, _extract_sync, webpage_url)
            except Exception as e:  # noqa: BLE001
                log.warning(f"🎤 곡 불러오기 실패: {webpage_url} — {str(e)[:200]}")
                await self._report_fail(text_channel.send, "불러오기에 실패했어요", e)
                return
        self._cancel_idle_timer(guild.id)
        # 불러오는 몇 초 사이에 다른 방이 먼저 틀었을 수 있어요.
        if await self._refuse_if_busy(guild, voice_channel, text_channel):
            return
        state.text_channel = text_channel

        track = Track(
            title=info.get("title", "제목 없음"),
            webpage_url=info.get("webpage_url") or webpage_url,
            duration=info.get("duration"),
            requester_name=requester_name,
            thumbnail=info.get("thumbnail"),
            stream=_stream_from_info(info),   # 🛡️ 틀 때 다시 묻지 않게 저장
            requester_id=getattr(requester, "id", None),
        )
        voice_client = await self._join(guild, voice_channel)
        state.queue.append(track)
        panel = self._panel_covers(voice_channel)

        if not voice_client.is_playing() and not voice_client.is_paused():
            # 차단으로 멈춰 있던 대기열이면 자동 재시도 대신 지금 바로 이어서 틀어요.
            if state.retry_task is not None and not state.retry_task.done():
                state.retry_task.cancel()
            state.block_retries = 0
            if panel:
                await _tell(notify, f"🎶 **{karaoke_panel.clean_title(track.title, 60)}** 바로 틀게요!")
            else:
                await text_channel.send(embed=_build_track_embed(track, status="🎵 대기열에 추가했어요"))
            await self._play_next(guild)
        else:
            position = len(state.queue)
            if panel:
                await _tell(notify, f"📋 **{karaoke_panel.clean_title(track.title, 60)}** 예약했어요 "
                                    f"({position}번째). 순서는 노래방 리모컨에서 볼 수 있어요.")
                self.kick_panel()
            else:
                embed = _build_track_embed(
                    track, status="📋 대기열에 추가했어요", extra_field=("대기 순서", f"{position}번째")
                )
                await text_channel.send(embed=embed)
        await _credit_karaoke_mission(requester, voice_channel, notify)

    async def add_playlist_and_play(
        self,
        guild: discord.Guild,
        voice_channel: discord.VoiceChannel,
        text_channel: discord.abc.Messageable,
        requester_name: str,
        entries: list[dict],
        requester: discord.Member | None = None,
        notify=None,
    ):
        """재생목록 링크로 확정된 여러 곡을 한 번에 대기열에 넣어요."""
        if await self._refuse_if_busy(guild, voice_channel, text_channel):
            return
        state = self._get_state(guild.id)
        state.text_channel = text_channel
        self._cancel_idle_timer(guild.id)

        tracks = []
        for entry in entries[:MAX_PLAYLIST_TRACKS]:
            url = _entry_url(entry)
            if not url:
                continue
            tracks.append(
                Track(
                    title=entry.get("title") or "제목 없음",
                    webpage_url=url,
                    duration=entry.get("duration"),
                    requester_name=requester_name,
                    thumbnail=_entry_thumbnail(entry),
                    requester_id=getattr(requester, "id", None),
                )
            )
        added = len(tracks)

        if added == 0:
            await text_channel.send("⚠️ 재생목록에서 곡을 하나도 못 가져왔어요.")
            return

        # 🚨 `_join`이 남은 대기열을 비울 수 있어서 **들어간 다음에** 담아요.
        voice_client = await self._join(guild, voice_channel)
        state.queue.extend(tracks)

        skipped = len(entries) - added
        note = f" (최대 {MAX_PLAYLIST_TRACKS}곡까지만 담았어요)" if skipped > 0 else ""
        if self._panel_covers(voice_channel):
            await _tell(notify, f"📃 재생목록에서 **{added}곡**을 예약했어요!{note}")
            self.kick_panel()
        else:
            await text_channel.send(f"📃 재생목록에서 **{added}곡**을 대기열에 추가했어요!{note}")

        if not voice_client.is_playing() and not voice_client.is_paused():
            if state.retry_task is not None and not state.retry_task.done():
                state.retry_task.cancel()
            state.block_retries = 0
            await self._play_next(guild)
        await _credit_karaoke_mission(requester, voice_channel, notify)

    # ============================================================
    # 슬래시 명령어
    # ============================================================
    @app_commands.command(name="재생", description="노래방이나 직접 만든 방에서 노래를 재생해요. (검색어 또는 유튜브 링크)")
    @app_commands.describe(검색어="재생할 노래 제목 또는 유튜브 링크")
    @require_karaoke_channel(play=True)
    async def play(self, interaction: discord.Interaction, 검색어: str):
        # 🎤 노래방(리모컨이 맡는 방)이면 안내·검색 결과를 본인에게만 → 리모컨 채널이 깔끔해요.
        #    defer 전에 정해야 해서 여기서 봐요(설정 파일 한 번 읽는 가벼운 검사, DB·유튜브 안 물어요).
        voice = getattr(interaction.user, "voice", None)
        private = self._panel_covers(voice.channel if voice is not None else None)
        await interaction.response.defer(ephemeral=private)

        if (
            not isinstance(interaction.user, discord.Member)
            or interaction.user.voice is None
            or interaction.user.voice.channel is None
        ):
            await interaction.followup.send("❌ 먼저 음성채널에 들어가주세요.")
            return

        await self.request_song(interaction, interaction.user.voice.channel, 검색어, private=private)

    async def request_song(self, interaction: discord.Interaction, voice_channel, query: str,
                           *, private: bool) -> None:
        """검색어나 링크 하나를 받아 대기열에 넣어요. `/재생`과 🎤 리모컨 ➕ 예약이 같이 써요.
        `interaction`은 이미 defer된 상태여야 해요. `private`면 안내를 본인에게만 보여요."""
        guild = interaction.guild

        async def say(content, **kw):
            return await interaction.followup.send(content, ephemeral=private, **kw)

        # 🛡️ 유튜브가 막은 직후엔 묻지 않아요 — 같은 링크를 거듭 넣으면 차단이 길어져요.
        if self.yt_block_wait():
            await say(self._block_wait_text())
            return

        if _is_url(query):
            await say("🔎 불러오는 중...")
            try:
                loop = asyncio.get_running_loop()
                probed = await loop.run_in_executor(None, _probe_playlist_sync, query)
            except Exception as e:  # noqa: BLE001
                log.warning(f"🎤 링크 불러오기 실패: {query[:80]} — {str(e)[:200]}")
                await self._report_fail(say if private else interaction.channel.send, "불러오기에 실패했어요", e)
                return

            entries = [e for e in probed.get("entries", []) if e] if isinstance(probed, dict) else []
            if len(entries) > 1:
                await self.add_playlist_and_play(
                    guild, voice_channel, interaction.channel, interaction.user.display_name, entries,
                    requester=interaction.user, notify=interaction,
                )
            else:
                # 영상 하나짜리 링크면 방금 받은 결과를 그대로 넘겨요(유튜브에 또 묻지 않게).
                single = probed if isinstance(probed, dict) and not entries else None
                await self.add_track_and_play(
                    guild, voice_channel, interaction.channel, interaction.user.display_name, query,
                    requester=interaction.user, notify=interaction, info=single,
                )
            return

        try:
            loop = asyncio.get_running_loop()
            results = await loop.run_in_executor(None, _search_sync, query)
        except Exception as e:  # noqa: BLE001
            log.warning(f"🎤 검색 실패: {query[:40]} — {str(e)[:200]}")
            await self._report_fail(say, "검색에 실패했어요", e)
            return

        if not results:
            await say("검색 결과가 없어요.")
            return

        view = SongPickView(self, guild, voice_channel, interaction.user)
        for entry in results:
            view.add_option(entry)
        message = await say("🔎 검색 결과 중 하나를 골라주세요:", view=view)
        view.message = message

    @app_commands.command(name="일시정지", description="지금 재생 중인 노래를 일시정지해요.")
    @require_karaoke_channel()
    async def pause(self, interaction: discord.Interaction):
        voice_client = interaction.guild.voice_client
        if voice_client is None or not voice_client.is_playing():
            await interaction.response.send_message("지금 재생 중인 노래가 없어요.", ephemeral=True)
            return
        voice_client.pause()
        await interaction.response.send_message("⏸️ 일시정지했어요.")

    @app_commands.command(name="재개", description="일시정지한 노래를 다시 재생해요.")
    @require_karaoke_channel()
    async def resume(self, interaction: discord.Interaction):
        voice_client = interaction.guild.voice_client
        if voice_client is None or not voice_client.is_paused():
            await interaction.response.send_message("일시정지된 노래가 없어요.", ephemeral=True)
            return
        state = self._get_state(interaction.guild.id)
        if state.source is not None:
            state.source.reset_clock()   # 멈춰 있던 시간을 '끊김'으로 세지 않게
        voice_client.resume()
        await interaction.response.send_message("▶️ 다시 재생할게요.")

    @app_commands.command(name="스킵", description="지금 노래를 건너뛰고 다음 곡을 재생해요.")
    @require_karaoke_channel()
    async def skip(self, interaction: discord.Interaction):
        voice_client = interaction.guild.voice_client
        if voice_client is None or (not voice_client.is_playing() and not voice_client.is_paused()):
            await interaction.response.send_message("지금 재생 중인 노래가 없어요.", ephemeral=True)
            return
        # "한 곡 반복" 중에 스킵하면 같은 곡이 또 나와서 영영 안 넘어가요. 이번 한 번만
        # 반복을 건너뛰게 표시해두고 넘겨요(반복 설정 자체는 그대로 유지돼요).
        self._get_state(interaction.guild.id).skip_repeat_once = True
        voice_client.stop()  # after 콜백이 자동으로 다음 곡을 재생해요.
        await interaction.response.send_message("⏭️ 건너뛸게요.")

    @app_commands.command(name="반복", description="반복 재생을 설정해요. (끄기 / 한 곡 반복 / 전체 반복)")
    @app_commands.describe(모드="비우면 지금 설정이 뭔지만 알려줘요.")
    @app_commands.choices(모드=[
        app_commands.Choice(name="➡️ 반복 끄기", value=REPEAT_OFF),
        app_commands.Choice(name="🔂 한 곡 반복 (지금 곡만 계속)", value=REPEAT_ONE),
        app_commands.Choice(name="🔁 전체 반복 (대기열을 한 바퀴씩)", value=REPEAT_ALL),
    ])
    @require_karaoke_channel()
    async def repeat(self, interaction: discord.Interaction, 모드: app_commands.Choice[str] = None):
        state = self._get_state(interaction.guild.id)

        if 모드 is None:
            await interaction.response.send_message(
                f"지금 반복 설정: **{REPEAT_LABELS[state.repeat_mode]}**", ephemeral=True
            )
            return

        state.repeat_mode = 모드.value
        if 모드.value == REPEAT_OFF:
            message = "➡️ 반복을 껐어요. 대기열이 끝나면 그대로 멈춰요."
        elif 모드.value == REPEAT_ONE:
            message = "🔂 **한 곡 반복**으로 바꿨어요. 지금 곡이 계속 다시 재생돼요. (`/스킵`으로 다음 곡 이동)"
        else:
            message = "🔁 **전체 반복**으로 바꿨어요. 대기열이 끝나면 처음부터 다시 돌아요."
        await interaction.response.send_message(message)

    @app_commands.command(name="정지", description="재생을 멈추고 대기열을 비운 뒤 음성채널에서 나가요.")
    @require_karaoke_channel()
    async def stop(self, interaction: discord.Interaction):
        guild = interaction.guild
        voice_client = guild.voice_client
        if voice_client is None:
            await interaction.response.send_message("지금 음성채널에 있지 않아요.", ephemeral=True)
            return

        # 음성 연결 끊기는 게이트웨이 상태가 나쁠 때 늘어질 수 있어요(2026-09-04 사고 때
        # 음성 재연결이 계속 실패했었죠). 응답을 먼저 잡아두고 진행해요.
        await interaction.response.defer()

        self._cancel_idle_timer(guild.id)
        state = self._get_state(guild.id)
        state.queue.clear()
        log.info(f"🎤 /정지로 나갔어요 (누른 사람 {interaction.user.display_name})")
        await voice_status.set_status(voice_client.channel, None)   # 🔊 상태 글 지우기
        await voice_client.disconnect(force=True)
        self.states.pop(guild.id, None)
        await interaction.followup.send("🛑 재생을 멈추고 나갔어요.")

    @app_commands.command(name="음량", description="재생 음량을 조절해요. (0~200%, 기본 100%)")
    @app_commands.describe(퍼센트="설정할 음량 (0~200). 비우면 현재 음량만 확인해요.")
    @require_karaoke_channel()
    async def volume(self, interaction: discord.Interaction, 퍼센트: app_commands.Range[int, 0, 200] = None):
        guild = interaction.guild
        state = self._get_state(guild.id)

        if 퍼센트 is None:
            await interaction.response.send_message(f"🔊 현재 음량: {int(state.volume * 100)}%", ephemeral=True)
            return

        changed = abs(state.volume - 퍼센트 / 100) > 1e-6
        state.volume = 퍼센트 / 100
        voice_client = guild.voice_client
        # 🔊 음량은 ffmpeg가 정해요(2026-11-25). 재생 중이면 지금 위치부터 새 음량으로 다시 틀어요.
        #    stop() → after 콜백 → _play_next가 restart_at을 보고 같은 곡을 이어 틀어요.
        if (changed and voice_client is not None and voice_client.is_playing()
                and state.source is not None and state.stream_url):
            state.restart_at = state.source.position
            voice_client.stop()
            await interaction.response.send_message(
                f"🔊 음량을 {퍼센트}%로 바꿨어요. (지금 곡을 이 자리부터 새 음량으로 이어서 틀어요)")
            return
        if changed and voice_client is not None and voice_client.is_paused():
            await interaction.response.send_message(
                f"🔊 음량을 {퍼센트}%로 설정했어요. 일시정지 중이라 **다음 곡부터** 적용돼요.")
            return

        await interaction.response.send_message(f"🔊 음량을 {퍼센트}%로 설정했어요.")

    @app_commands.command(name="대기열", description="지금 재생 중인 곡과 대기 중인 곡 목록을 봐요.")
    @require_karaoke_channel()
    async def queue_(self, interaction: discord.Interaction):
        guild = interaction.guild
        voice_client = guild.voice_client
        state = self._get_state(guild.id)

        # 유튜브 차단으로 잠깐 멈춘 동안에도 남은 대기열은 보여줘요.
        if voice_client is None or (not voice_client.is_playing() and not voice_client.is_paused()
                                    and not state.queue):
            await interaction.response.send_message("지금 재생 중인 노래가 없어요.", ephemeral=True)
            return

        embed = discord.Embed(title="🎶 대기열", color=EMBED_COLOR)
        if self.yt_block_wait() or state.retry_task is not None and not state.retry_task.done():
            embed.description = "⏸️ 유튜브 차단으로 잠깐 멈춰 있어요. 곧 자동으로 이어서 틀어요."

        if state.current is not None:
            embed.add_field(
                name="지금 재생 중",
                value=(
                    f"[{state.current.title}]({state.current.webpage_url}) "
                    f"({_format_duration(state.current.duration)}) — 신청: {state.current.requester_name}"
                ),
                inline=False,
            )
            if state.current.thumbnail:
                embed.set_thumbnail(url=state.current.thumbnail)

        if state.queue:
            lines = [
                f"{i}. [{t.title}]({t.webpage_url}) ({_format_duration(t.duration)}) — 신청: {t.requester_name}"
                for i, t in enumerate(state.queue, start=1)
            ]
            embed.add_field(name=f"대기 중 ({len(state.queue)}곡)", value="\n".join(lines)[:1024], inline=False)
        else:
            embed.add_field(name="대기 중", value="(없음)", inline=False)

        # 반복이 켜져 있으면 "대기열이 비었는데 왜 안 끝나지?" 하고 헷갈리니 같이 보여줘요.
        if state.repeat_mode != REPEAT_OFF:
            embed.set_footer(text=f"{REPEAT_LABELS[state.repeat_mode]} 중 · /반복 으로 변경")

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="대기열삭제", description="대기열에서 특정 곡을 삭제해요.")
    @app_commands.describe(순번="/대기열에서 보이는 번호")
    @require_karaoke_channel()
    async def remove_from_queue(self, interaction: discord.Interaction, 순번: app_commands.Range[int, 1, 200]):
        state = self._get_state(interaction.guild.id)
        if 순번 > len(state.queue):
            await interaction.response.send_message("그 번호의 곡이 없어요. `/대기열`로 다시 확인해주세요.", ephemeral=True)
            return
        removed = state.queue[순번 - 1]
        del state.queue[순번 - 1]
        await interaction.response.send_message(f"🗑️ 대기열에서 삭제했어요: **{removed.title}**")

    @app_commands.command(name="대기열섞기", description="대기열 순서를 무작위로 섞어요.")
    @require_karaoke_channel()
    async def shuffle_queue(self, interaction: discord.Interaction):
        state = self._get_state(interaction.guild.id)
        if len(state.queue) < 2:
            await interaction.response.send_message("섞을 만큼 대기열에 곡이 충분하지 않아요.", ephemeral=True)
            return
        items = list(state.queue)
        random.shuffle(items)
        state.queue = deque(items)
        await interaction.response.send_message(f"🔀 대기열 {len(items)}곡을 섞었어요.")

    # ============================================================
    # 봇 혼자 남으면 자동으로 나가기
    # ============================================================
    @commands.Cog.listener()
    async def on_voice_state_update(
        self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
    ):
        if member.id == self.bot.user.id:
            return
        if before.channel is None:
            return
        if after.channel is not None and after.channel.id == before.channel.id:
            return  # 같은 채널에 그대로 있음 (음소거 등 상태 변경일 뿐 실제 퇴장이 아니에요)

        guild = before.channel.guild
        voice_client = guild.voice_client
        if voice_client is None or voice_client.channel.id != before.channel.id:
            return

        if len([m for m in before.channel.members if not m.bot]) == 0:
            self._cancel_idle_timer(guild.id)
            state = self._get_state(guild.id)
            state.queue.clear()
            await voice_status.set_status(voice_client.channel, None)   # 🔊 상태 글 지우기
            await voice_client.disconnect(force=True)
            self.states.pop(guild.id, None)
            log.info(f"🎤 '{before.channel.name}'에 아무도 없어서 음악 재생을 멈추고 나갔어요.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Music(bot))
