FROM python:3.12-slim

# fonts-nanum은 악귀 프로필 카드(utils/profile_card.py)가 쓰는 한글 폰트예요.
# ⚠️ 이 이미지(python:3.12-slim)에는 폰트가 하나도 없어서, 빼면 카드의 한글이
#    전부 두부(□)로 나와요. Pillow만 깔고 끝내면 안 돼요.
# 🎤 2026-12-20 노래 기능(cogs/music.py)을 없애면서 ffmpeg·libopus0·deno·yt-dlp도 뺐어요
#    (그것들만 쓰던 것). 노래방은 외부 노래봇이 맡아요.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 버전이 == 로 고정돼 있어서, 이 레이어는 requirements.txt가 바뀔 때만 다시 돌아요(빠름).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "-u", "bot.py"]
