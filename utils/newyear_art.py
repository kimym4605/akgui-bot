"""🧧 새해 복주머니 그림 — 패널 머리 그림과 운세 카드.

`utils/stat_art.py`의 도구·렌더 자물쇠를 같이 써요. 실패하면 None이고, 부르는 쪽은 글로 보여줘요.
🚨 이모지는 그림 폰트에 없어요. 별도 글자가 아니라 도형으로 그려요.
"""
from __future__ import annotations

import math
from pathlib import Path

from utils.balodle_data import AGENTS
from utils.profile_card import _fit_text, _font
from utils.stat_art import _agent_tile, _canvas, _clean, _open, _png, _run, _text

try:
    from PIL import Image, ImageDraw, ImageFilter
except ImportError:  # pragma: no cover — _run이 PILLOW를 보고 None을 돌려줘요
    pass

ASSETS = Path(__file__).resolve().parent.parent / "assets"
TOP, BOTTOM = (240, 92, 78), (206, 44, 56)
GOLD, GOLD_DIM = (255, 214, 110), (255, 216, 130)
CREAM, ROSE = (255, 250, 238), (255, 232, 214)      # 붉은 바탕 위 글자
BOX, BOX_EDGE = (255, 247, 230), (246, 206, 150)     # 한지 느낌의 밝은 칸
INK, INK_SUB = (110, 24, 32), (164, 92, 74)          # 밝은 칸 위 글자
STAR_ON, STAR_OFF = (240, 158, 24), (238, 222, 196)


def _star(d, cx, cy, r, fill):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        k = r if i % 2 == 0 else r * 0.45
        pts.append((cx + math.cos(a) * k, cy + math.sin(a) * k))
    d.polygon(pts, fill=fill)


def _backdrop(w: int, h: int):
    """붉은 바탕 + 은은한 물결무늬 + 금색 테두리."""
    img = _canvas(w, h, TOP, BOTTOM)
    wave = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(wave)
    step = 60
    for row, y in enumerate(range(0, h + step, step // 2)):
        for x in range(-step, w + step, step):
            cx = x + (step // 2 if row % 2 else 0)
            for r in (28, 18, 8):
                d.arc((cx - r, y - r, cx + r, y + r), 180, 360, fill=(255, 226, 170, 46), width=2)
    img.alpha_composite(wave)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((12, 12, w - 13, h - 13), radius=20, outline=GOLD_DIM, width=2)
    return img


def _pouch(size: int):
    """복주머니 하나(투명 배경). 4배로 그려 줄여서 가장자리가 매끈해요."""
    s = size * 4
    u = s / 100
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    dark, red, light = (158, 18, 38), (214, 32, 50), (244, 92, 92)
    box = lambda a, b, c, e: (a * u, b * u, c * u, e * u)  # noqa: E731
    # 몸통
    d.ellipse(box(10, 36, 90, 96), fill=dark)
    d.ellipse(box(12, 36, 88, 93), fill=red)
    d.polygon([(p[0] * u, p[1] * u) for p in ((36, 32), (64, 32), (82, 54), (18, 54))], fill=red)
    shine = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(shine).ellipse(box(20, 46, 44, 78), fill=(*light, 150))
    im.alpha_composite(shine.filter(ImageFilter.GaussianBlur(5 * u)))
    d = ImageDraw.Draw(im)
    # 주름진 입구
    for x in (40, 60, 30, 50, 70):
        d.ellipse(box(x - 7, 13, x + 7, 29), fill=dark if x in (40, 60) else red)
    d.polygon([(p[0] * u, p[1] * u) for p in ((23, 21), (77, 21), (62, 36), (38, 36))], fill=red)
    for x0, x1 in ((40, 45), (50, 50), (60, 55)):
        d.line([(x0 * u, 22 * u), (x1 * u, 33 * u)], fill=dark, width=int(1.3 * u))
    # 금색 끈과 매듭
    d.rounded_rectangle(box(34, 32, 66, 38), radius=3.5 * u, fill=GOLD)
    for sx in (-1, 1):
        d.arc(box(50 + sx * 9 - 9, 35, 50 + sx * 9 + 9, 50), 0, 360, fill=GOLD, width=int(2.6 * u))
        d.line([(50 * u, 40 * u), ((50 + sx * 10) * u, 60 * u)], fill=GOLD, width=int(2.4 * u))
        d.ellipse(box(50 + sx * 10 - 3, 58, 50 + sx * 10 + 3, 65), fill=GOLD)
    d.ellipse(box(45.5, 35, 54.5, 44), fill=GOLD)
    # 복 글자
    d.ellipse(box(37, 63, 63, 89), fill=GOLD)
    d.text((50 * u, 76 * u), "복", font=_font("bold", int(17 * u)), fill=dark, anchor="mm")
    return im.resize((size, size), Image.LANCZOS)


def _panel() -> bytes:
    W, H = 1000, 360
    img = _backdrop(W, H)
    glow = Image.new("RGBA", (W, H), (255, 232, 150, 0))
    ImageDraw.Draw(glow).ellipse((620, 20, 960, 350), fill=(255, 232, 150, 170))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(50)))
    for size, x, y in ((130, 610, 190), (130, 850, 190), (240, 672, 58)):
        img.alpha_composite(_pouch(size), (x, y))
    d = ImageDraw.Draw(img)
    for x, y, r in ((640, 90, 9), (930, 80, 12), (905, 140, 6), (660, 150, 6), (600, 60, 6)):
        _star(d, x, y, r, GOLD)
    _text(d, (60, 82), "2027", 40, GOLD, bold=True)
    _text(d, (58, 130), "새해 복주머니", 72, CREAM, bold=True)
    _text(d, (62, 228), "세뱃돈과 올해의 운세가 들어 있어요", 27, ROSE)
    return _png(img)


def _fortune(doc: dict, name: str) -> bytes:
    W, H = 900, 560
    img = _backdrop(W, H)
    d = ImageDraw.Draw(img)

    # 머리: 이름 · 세뱃돈
    _text(d, (44, 36), "2027 새해 운세", 21, GOLD, bold=True)
    nf = _font("bold", 36)
    _text(d, (43, 64), _fit_text(d, f"{_clean(name) or '악귀'}님의 복주머니", nf, 560), 36, CREAM, bold=True)
    d.rounded_rectangle((640, 38, 856, 102), radius=32, fill=GOLD)
    coin = _open(ASSETS / "coin.png", "RGBA")
    if coin is not None:
        coin = coin.resize((round(coin.width * 44 / coin.height), 44), Image.LANCZOS)
        img.alpha_composite(coin, (654, 48))
    _text(d, (838, 70), f"세뱃돈 +{doc['coins']}", 26, (84, 26, 20), bold=True, anchor="rm")

    # 왼쪽: 올해의 요원
    d.rounded_rectangle((40, 128, 276, 392), radius=18, fill=BOX, outline=BOX_EDGE)
    _agent_tile(img, doc["agent"], 150, (83, 146), border=GOLD, label=AGENTS[doc["agent"]]["ko"])
    _text(d, (158, 312), "올해의 요원", 18, INK_SUB, anchor="ma")
    _text(d, (158, 338), AGENTS[doc["agent"]]["ko"], 30, INK, bold=True, anchor="ma")

    # 가운데: 별점 4줄
    d.rounded_rectangle((292, 128, 640, 392), radius=18, fill=BOX, outline=BOX_EDGE)
    for i, (label, n) in enumerate(doc["stars"].items()):
        y = 168 + i * 61
        _text(d, (316, y), label, 24, INK, bold=True, anchor="lm")
        for k in range(5):
            _star(d, 444 + k * 40, y, 17, STAR_ON if k < n else STAR_OFF)

    # 오른쪽: 총운 도장
    d.rounded_rectangle((656, 128, 860, 392), radius=18, fill=BOX, outline=BOX_EDGE)
    _text(d, (758, 144), "총운", 20, INK_SUB, anchor="ma")
    d.ellipse((693, 180, 823, 310), fill=(196, 34, 48), outline=GOLD, width=4)
    _text(d, (758, 245), doc["grade"], 34 if len(doc["grade"]) > 2 else 44, CREAM, bold=True, anchor="mm")
    words, f = doc["meaning"].split(), _font("regular", 18)
    lines = [doc["meaning"]]
    if d.textlength(lines[0], font=f) > 180:            # 두 줄 길이가 비슷해지는 자리에서 나눠요
        cuts = [(" ".join(words[:k]), " ".join(words[k:])) for k in range(1, len(words))]
        lines = min(cuts, key=lambda c: max(d.textlength(t, font=f) for t in c))
    for i, line in enumerate(lines):
        _text(d, (758, 326 + i * 26), line, 18, INK, anchor="ma")

    # 아래: 세 칸
    for i, (label, value) in enumerate((("행운의 무기", doc["weapon"]), ("행운의 맵", doc["map"]),
                                        ("조심할 것", doc["caution"]))):
        x0, x1 = ((40, 276), (292, 528), (544, 860))[i]
        d.rounded_rectangle((x0, 408, x1, 482), radius=14, fill=BOX, outline=BOX_EDGE)
        _text(d, (x0 + 18, 420), label, 16, INK_SUB)
        vf = _font("bold", 25)
        _text(d, (x0 + 18, 442), _fit_text(d, value, vf, x1 - x0 - 32), 25, INK, bold=True)

    sf = _font("bold", 24)
    _text(d, (W / 2, 515), _fit_text(d, f"“{doc['saying']}”", sf, W - 100), 24, CREAM, bold=True, anchor="mm")
    return _png(img)


async def panel_card() -> bytes | None:
    return await _run("새해 복주머니 패널", _panel)


async def fortune_card(doc: dict, name: str) -> bytes | None:
    return await _run("새해 운세 카드", _fortune, doc, name)
