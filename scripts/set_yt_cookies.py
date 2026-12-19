"""🍪 노래방 유튜브 쿠키를 Fly secret `YTDL_COOKIES_B64`로 넣어요 (2026-12-19).

쓰는 법 (봇 폴더에서):
    python scripts/set_yt_cookies.py <cookies.txt 경로>            # 확인 후 Fly에 넣기(봇 재시작됨)
    python scripts/set_yt_cookies.py <cookies.txt 경로> --check    # 형식만 확인, 아무것도 안 넣음
    python scripts/set_yt_cookies.py <cookies.txt 경로> --stage    # 넣기만, 다음 flyctl deploy 때 적용

cookies.txt 뽑는 법(yt-dlp 공식 안내 방식):
  1. 크롬 시크릿 창을 열고 **노래방 전용 구글 계정**으로 유튜브에 로그인
  2. 같은 탭에서 https://www.youtube.com/robots.txt 로 이동
  3. 확장 프로그램 "Get cookies.txt LOCALLY"로 youtube.com 쿠키를 Netscape 형식으로 저장
  4. **시크릿 창을 바로 닫기** (창을 계속 쓰면 유튜브가 쿠키를 바꿔 버려 금방 만료돼요)

- 유튜브·구글 도메인 줄만 남겨요(다른 사이트 쿠키는 버림).
- 값은 화면·명령줄에 찍지 않고 `flyctl secrets import`의 표준입력으로 넘겨요(BOM 문제도 없음).
- 넣고 나면 cookies.txt 파일은 지우세요.
"""
import base64
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8")

KEEP_DOMAINS = ("youtube.com", "google.com")
SAPISIDS = ("SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID")  # yt-dlp 로그인 판정: LOGIN_INFO + 이 중 하나


def load(path: str) -> tuple[str, list[str]]:
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    kept, names = ["# Netscape HTTP Cookie File"], []
    for line in text.splitlines():
        if not line.strip() or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        cols = line.split("\t")
        if len(cols) < 7:
            continue
        domain = cols[0].removeprefix("#HttpOnly_").lstrip(".")
        if any(domain == d or domain.endswith("." + d) for d in KEEP_DOMAINS):
            kept.append(line)
            names.append(cols[5])
    return "\n".join(kept) + "\n", names


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    text, names = load(args[0])
    yt = sum(1 for ln in text.splitlines()[1:] if "youtube.com" in ln.split("\t")[0])
    print(f"🍪 쿠키 {len(names)}개 (유튜브 {yt}개)")
    if yt == 0:
        print("❌ youtube.com 쿠키가 없어요. 유튜브 탭에서 뽑았는지 확인하세요.")
        return 1
    # yt-dlp가 '로그인됨'으로 보는 기준과 같게(extractor/youtube/_base.py `_has_auth_cookies`)
    if "LOGIN_INFO" not in names or not any(n in names for n in SAPISIDS):
        print("❌ 로그인 쿠키(LOGIN_INFO + SAPISID)가 없어요 — 로그인한 시크릿 창에서 뽑았는지 확인하세요.")
        return 1
    if "--check" in sys.argv:
        print("✅ 형식 확인만 했어요(아무것도 안 넣음).")
        return 0
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    stage = "--stage" in sys.argv   # 넣기만 하고 재시작 안 함 → 다음 `flyctl deploy` 때 적용
    print("⏳ Fly에 넣는 중… " + ("(대기만 — 다음 배포 때 적용)" if stage else "(봇이 다시 시작돼요)"))
    cmd = ["flyctl", "secrets", "import"] + (["--stage"] if stage else [])
    r = subprocess.run(cmd, input=f"YTDL_COOKIES_B64={b64}\n", text=True, encoding="utf-8")
    if r.returncode != 0:
        print("❌ flyctl secrets import 실패")
        return r.returncode
    print("✅ 넣었어요. 재시작 뒤 로그에 '🍪 유튜브 쿠키 N개로 로그인해서 물어요'가 뜨는지 보세요.")
    print("   이제 cookies.txt 파일은 지우세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
