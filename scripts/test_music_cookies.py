"""🍪 노래방 유튜브 쿠키 테스트 (2026-12-19) — 디스코드·유튜브·Fly에 붙지 않아요. 쿠키는 전부 가짜.

yt-dlp가 깔려 있으면 실제 YoutubeDL이 쿠키 파일을 읽는지·경고가 우리 로거로 오는지도 봐요.
(로컬엔 보통 없어요 — `PYTHONPATH=<yt-dlp 깔린 폴더>`로 돌리면 그 부분까지 확인)
"""
import asyncio
import base64
import os
import sys
import tempfile
import types

BOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BOT_DIR)
sys.path.insert(0, os.path.join(BOT_DIR, "scripts"))
os.chdir(BOT_DIR)
sys.stdout.reconfigure(encoding="utf-8")

try:
    import yt_dlp  # noqa: F401
    REAL_YTDLP = True
except ImportError:
    sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=None)
    REAL_YTDLP = False

from cogs import music  # noqa: E402
import set_yt_cookies  # noqa: E402

failed: list[str] = []


def check(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failed.append(name)


FAKE = "\n".join([
    "# Netscape HTTP Cookie File",
    "# 가짜 쿠키예요",
    ".youtube.com\tTRUE\t/\tTRUE\t2000000000\tPREF\tf6=fake",
    "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t2000000000\tLOGIN_INFO\tFAKE_LOGIN",
    ".youtube.com\tTRUE\t/\tTRUE\t2000000000\tSAPISID\tFAKE_SAPISID",
    "#HttpOnly_.google.com\tTRUE\t/\tTRUE\t2000000000\tSID\tFAKE_SID",
    ".example.com\tTRUE\t/\tFALSE\t2000000000\tOTHER\tnope",
]) + "\n"
OPTS = (music.YTDL_OPTIONS, music.SEARCH_YTDL_OPTIONS, music.PLAYLIST_PROBE_OPTIONS)


def reset():
    for o in OPTS:
        o.pop("cookiefile", None)
        o.pop("logger", None)
    music._cookie_state.update(path=None, invalid_at=0.0, bot=None, loop=None)


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


print("[1] 쿠키 없음·잘못된 값 → 예전처럼 로그인 없이")
reset()
os.environ.pop(music.YT_COOKIES_ENV, None)
check("환경변수 없으면 None", music._install_cookies() is None)
check("옵션에 cookiefile 없음", all("cookiefile" not in o for o in OPTS))
check("cookies_on False", not music.cookies_on())
os.environ[music.YT_COOKIES_ENV] = "이건-base64가-아님!!"
check("base64 아니면 None", music._install_cookies() is None)
os.environ[music.YT_COOKIES_ENV] = b64(".example.com\tTRUE\t/\tFALSE\t0\tA\tB\n")
check("유튜브 쿠키 줄 없으면 None", music._install_cookies() is None)
check("그래도 옵션은 그대로", all("cookiefile" not in o for o in OPTS))

print("[2] 쿠키 있음 → 세 옵션 모두 같은 파일")
reset()
os.environ[music.YT_COOKIES_ENV] = b64(FAKE)
path = music._install_cookies()
check("파일 경로 돌려줌", bool(path) and os.path.exists(path))
check("임시 폴더 안(볼륨 data/ 아님)", path.startswith(tempfile.gettempdir()))
with open(path, encoding="utf-8") as f:
    check("내용 그대로", f.read() == FAKE)
check("세 옵션에 cookiefile", all(o.get("cookiefile") == path for o in OPTS))
check("세 옵션에 logger", all(isinstance(o.get("logger"), music._YtLogger) for o in OPTS))
check("#HttpOnly_ 줄도 쿠키로 셈", len(music._cookie_lines(FAKE)) == 5, str(len(music._cookie_lines(FAKE))))
wrapped = "\n".join(b64(FAKE)[i:i + 60] for i in range(0, len(b64(FAKE)), 60))
check("줄바꿈 섞인 base64도 풀림", music._decode_cookies(wrapped) == FAKE)

print("[3] 차단 알림 끝 줄")
reset()
check("쿠키 없을 때", "쿠키 없음" in music._cookie_hint())
music._cookie_state["path"] = "x"
check("쿠키 있을 때", "로그인했는데도" in music._cookie_hint())
music._cookie_state["invalid_at"] = 1.0
check("만료됐을 때", "만료" in music._cookie_hint())

print("[4] 만료 경고 → 스레드에서 와도 이벤트 루프로 알림 한 번")
reset()
sent = []
orig_notify = music.ops_alert.notify
music.ops_alert.notify = lambda bot, kind, text, **kw: sent.append((kind, text))
WARN = ("The provided YouTube account cookies are no longer valid. They have likely been rotated "
        "in the browser as a security measure.")


async def run_warning():
    music._cookie_state["bot"] = object()
    music._cookie_state["loop"] = asyncio.get_running_loop()
    lg = music._YtLogger()
    await asyncio.to_thread(lg.warning, "Some other warning")
    await asyncio.to_thread(lg.warning, WARN)
    await asyncio.to_thread(lg.warning, WARN)   # 두 번째는 알림 안 함
    await asyncio.sleep(0.05)

asyncio.run(run_warning())
music.ops_alert.notify = orig_notify
check("다른 경고는 무시하고 만료만 기록", music._cookie_state["invalid_at"] > 0)
check("알림은 한 번", len(sent) == 1, str(sent))
check("알림 종류 karaoke_cookie", sent and sent[0][0] == "karaoke_cookie")

print("[5] set_yt_cookies — 유튜브·구글만 남기고 로그인 쿠키 확인")
with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8-sig") as f:
    f.write(FAKE)
    fake_path = f.name
text, names = set_yt_cookies.load(fake_path)
check("example.com 버림", "example.com" not in text and "OTHER" not in names)
check("HttpOnly 로그인 쿠키 남김", "LOGIN_INFO" in names and "SID" in names)
check("봇 쪽 검사도 통과", music._decode_cookies(b64(text)) == text)
sys.argv = ["set_yt_cookies.py", fake_path, "--check"]
check("--check는 0으로 끝(아무것도 안 넣음)", set_yt_cookies.main() == 0)
with open(fake_path, "w", encoding="utf-8") as f:
    f.write(FAKE.replace("LOGIN_INFO", "NOT_LOGIN"))
check("로그인 쿠키 없으면 1", set_yt_cookies.main() == 1)
os.unlink(fake_path)

if REAL_YTDLP:
    print(f"[6] 실제 yt-dlp {yt_dlp.version.__version__} — 쿠키 파일 읽기·경고 경로")
    reset()
    os.environ[music.YT_COOKIES_ENV] = b64(FAKE)
    music._install_cookies()
    music._cookie_state.update(bot=None, loop=None)   # 알림은 안 보냄
    with yt_dlp.YoutubeDL(dict(music.YTDL_OPTIONS)) as ydl:
        got = {c.name for c in ydl.cookiejar}
        check("cookiejar에 로그인 쿠키", {"LOGIN_INFO", "SAPISID", "SID"} <= got, str(got))
        ydl.report_warning(WARN)
    check("report_warning이 우리 로거로 와서 만료 기록", music._cookie_state["invalid_at"] > 0)
else:
    print("[6] 실제 yt-dlp 없음 — 건너뜀")

reset()
os.environ.pop(music.YT_COOKIES_ENV, None)
print("\n" + ("✅ 전부 통과" if not failed else f"❌ 실패 {len(failed)}개: {failed}"))
sys.exit(1 if failed else 0)
