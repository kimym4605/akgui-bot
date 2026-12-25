"""🏁 레이싱 뽑기 그림 만들기 — Higgsfield 원본(4x2 한 장)을 잘라 config/race/img/*.webp 로.

python scripts/build_race_assets.py   (원본: 악귀봇프로젝트/레이싱그림/원본_{cars,items,items2,bg}.png, 저장소 밖)
"""
import os
import sys

from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")
BOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(os.path.dirname(BOT), "레이싱그림")
OUT = os.path.join(BOT, "config", "race", "img")
ITEMS = ["oil", "puddle", "tacks", "cone", "boost", "box", "drone", "ice"]
ITEMS2 = ["ghost", "missile", "wall", "boom", "portal", "bomb", "bat", "trophy"]


def cells(name):
    im = Image.open(os.path.join(SRC, f"원본_{name}.png")).convert("RGBA")
    w, h = im.width // 4, im.height // 2
    for k in range(8):
        c = im.crop(((k % 4) * w, (k // 4) * h, (k % 4 + 1) * w, (k // 4 + 1) * h))
        yield c.crop(c.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox())


def save(im, name, width):
    im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    p = os.path.join(OUT, name + ".webp")
    im.save(p, "WEBP", quality=86, method=6)
    print(f"{name}: {im.size} {os.path.getsize(p) // 1024}KB")


os.makedirs(OUT, exist_ok=True)
for i, c in enumerate(cells("cars"), 1):
    save(c, f"car{i}", 300)
for key, c in zip(ITEMS, cells("items")):
    save(c, key, 220)
for key, c in zip(ITEMS2, cells("items2")):
    save(c, key, max(60, round(c.width * 230 / max(c.size))))
save(Image.open(os.path.join(SRC, "원본_bg.png")).convert("RGB"), "bg", 1600)
