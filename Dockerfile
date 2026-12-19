FROM python:3.12-slim

# fonts-nanum은 악귀 프로필 카드(utils/profile_card.py)가 쓰는 한글 폰트예요.
# ⚠️ 이 이미지(python:3.12-slim)에는 폰트가 하나도 없어서, 빼면 카드의 한글이
#    전부 두부(□)로 나와요. Pillow만 깔고 끝내면 안 돼요.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libopus0 fonts-nanum \
    && rm -rf /var/lib/apt/lists/*

# 🍪 2026-12-19 deno(자바스크립트 실행기) — 유튜브 쿠키로 로그인해서 물으면 yt-dlp가 쓰는 방식이 바뀌어
#    유튜브의 서명·n 문제를 JS로 풀어야 해요. 없으면 "Signature solving failed … Ensure you have a
#    supported JavaScript runtime" → "Requested format is not available"로 **모든 곡이 실패**해요.
#    (로그인 없을 땐 JS가 필요 없는 방식이라 몰랐어요.) yt-dlp 기본 실행기가 deno예요.
#    추출은 cogs/music.py의 _YTDL_LOCK으로 한 번에 하나라 deno도 한 번에 하나만 떠요.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app

# 버전이 == 로 고정돼 있어서, 이 레이어는 requirements.txt가 바뀔 때만 다시 돌아요(빠름).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# ★ yt-dlp만 일부러 `COPY . .` **뒤에** 둬요.
#
# 유튜브가 추출 방식을 자주 바꿔서 yt-dlp는 낡으면 노래방이 깨지는데,
# requirements.txt에 같이 적어두면 도커 캐시에 얼어붙어 오히려 업데이트가 안 됐어요.
# 여기 두면 코드가 한 줄이라도 바뀔 때마다 이 레이어가 무효화돼서,
# 배포할 때마다 자동으로 최신 yt-dlp가 들어가요. (플래그 챙길 필요 없음)
# yt-dlp-ejs = 위 deno로 돌릴 풀이 스크립트(yt-dlp가 따로 나눠 배포). yt-dlp와 같이 최신으로.
# `yt-dlp[default]`는 requests·urllib3 등 고정된 패키지까지 올려 버려서 둘만 따로 깔아요.
RUN pip install --no-cache-dir --upgrade yt-dlp yt-dlp-ejs \
    && python -c "import yt_dlp, yt_dlp_ejs; print('설치된 yt-dlp:', yt_dlp.version.__version__)" \
    && deno --version

CMD ["python", "-u", "bot.py"]
