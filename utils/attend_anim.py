"""📆 출석 도장 연출 — `/출석` 하면 달력 오늘 칸에 **악귀코인**이 '쾅' 찍히는 GIF(12/3 빨간 도장 → 코인).

## 왜 (2026-12-03, 방장 요청 "출석을 찍은 모션")

블랙잭·낚시·카드 뽑기엔 움직이는 연출이 있는데(`casino_art`·`fish_anim`·`card_anim`) 출석은 글뿐이었어요.
방장이 고른 안: **달력 카드에 도장 쾅 + 코인·연속 숫자 올라가기**, 메달 단계가 오른 날은 이어서
**새 메달이 돌며 등장**.

## 규칙 (다른 연출과 같아요)

- 한 번만 돌고 마지막 장에 멈춰요(`loop` 없음). 끝나면 부른 쪽이 **멈춘 그림(PNG)으로 바꿔 끼워요**
  — 디스코드는 화면에 다시 들어올 때마다 GIF를 처음부터 틀어서, 출석 채널을 스크롤할 때마다
  도장이 다시 찍히면 시끄러워요.
- 처음부터 작은 크기(640×360)로 그리고, 팔레트 하나로 프레임을 줄여요(메모리 512MB).
- 🚨 예외를 안 올려요. 못 그리면 None → 부른 쪽은 예전처럼 글과 메달 그림만 보내요.

## 달력에 찍히는 날

출석 기록은 날짜별로 남아 있지 않아요(`lastAttendanceDate`·`attendanceStreak`뿐). 그래서 **지금 연속
일수만큼 거슬러 올라간 날**에 도장을 찍어요. 그 앞의 날은 빈칸으로 둬요(결석이라고 단정하지 않아요).
"""
from __future__ import annotations

import asyncio
import io
import logging
import math
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from utils.profile_card import _RENDER_LOCK, _fit_text, _font

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
STAMP_PATH = ROOT / "assets" / "attend" / "stamp.png"
COIN_PATH = ROOT / "assets" / "coin.png"
MEDAL_DIR = ROOT / "config" / "attend_tier"

W, H = 640, 360
COLORS = 200

BG_TOP, BG_BOTTOM = (14, 18, 36), (24, 28, 52)
CELL = (32, 38, 66)
CELL_LINE = (52, 60, 98)
TEXT = (236, 240, 250)
SUB = (150, 160, 190)
GOLD = (255, 204, 70)
RED = (255, 70, 85)
CYAN = (60, 220, 255)

GRID_X, GRID_Y = 26, 92
CW, CH, GAP = 46, 36, 4
WEEK = "일월화수목금토"

# 프레임 시간(ms) — GIF는 10ms 단위예요(fish_anim 주석)
# 🚨 2026-12-03 첫 배포에서 "도장 찍히는 모션이 안 나왔다"(방장). 도장이 0.6초 안에 다 찍혀서,
#    디스코드가 GIF를 받아 틀기 시작하기 전에 지나가 버렸어요. 그래서 **준비 장면(오늘 칸이
#    깜빡이고 도장이 위에서 대기)**을 앞에 두고, 떨어지는 것도 느리게 했어요.
PREP_FRAMES, PREP_MS = 6, 130
INTRO_MS, DROP_MS, SHAKE_MS, COUNT_MS = 120, 70, 60, 60
HOLD_MS, MEDAL_MS, MEDAL_HOLD_MS = 1300, 50, 1600

_stamp_cache: Image.Image | None = None
_coin_cache: Image.Image | None = None


def _coin_square() -> Image.Image:
    """원래 악귀코인 그림(`assets/coin.png`)을 빈 여백만 잘라 정사각형으로.

    🚨 원본은 320×250에 왼쪽이 비어 있어요. 그대로 정사각형으로 줄이면 코인이 옆으로
    찌그러져요(2026-12-03 첫 연출이 그랬음).
    """
    global _coin_cache
    if _coin_cache is None:
        src = Image.open(COIN_PATH).convert("RGBA")
        src = src.crop(src.getbbox())
        side = max(src.size)
        sq = Image.new("RGBA", (side, side))
        sq.alpha_composite(src, ((side - src.width) // 2, (side - src.height) // 2))
        _coin_cache = sq
    return _coin_cache


def _stamp() -> Image.Image:
    # 2026-12-03 방장 요청: 빨간 도장 대신 **원래 악귀코인 그림**이 찍혀요(stamp.png는 안 씀)
    return _coin_square()


def _coin(size: int) -> Image.Image:
    return _coin_square().resize((size, size), Image.LANCZOS)


def _ease_in(t: float) -> float:
    return t * t * t


def _ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def _cell_box(col: int, row: int) -> tuple[int, int, int, int]:
    x = GRID_X + col * (CW + GAP)
    y = GRID_Y + 22 + row * (CH + GAP)
    return x, y, x + CW, y + CH


def _layout(today: date) -> dict[int, tuple[int, int]]:
    """이번 달 날짜 → (열, 행). 일요일이 첫 열이에요."""
    first = today.replace(day=1)
    offset = (first.weekday() + 1) % 7            # 파이썬은 월요일=0 → 일요일 시작으로
    pos, d = {}, first
    while d.month == today.month:
        i = offset + d.day - 1
        pos[d.day] = (i % 7, i // 7)
        d += timedelta(days=1)
    return pos


def _stamped_days(today: date, streak: int) -> set[int]:
    """연속 일수만큼 거슬러 올라간 날 중 **이번 달**인 날(오늘 제외)."""
    out = set()
    for i in range(1, max(streak, 1)):
        d = today - timedelta(days=i)
        if d.month != today.month:
            break
        out.add(d.day)
    return out


def _paste_center(img: Image.Image, sprite: Image.Image, cx: float, cy: float) -> None:
    img.alpha_composite(sprite, (int(cx - sprite.width / 2), int(cy - sprite.height / 2)))


def _stamp_sprite(size: int, angle: float, alpha: float = 1.0) -> Image.Image:
    s = _stamp().resize((max(size, 2), max(size, 2)), Image.LANCZOS).rotate(angle, expand=True,
                                                                             resample=Image.BICUBIC)
    if alpha < 1:
        a = s.split()[3].point(lambda v: int(v * alpha))
        s.putalpha(a)
    return s


def _base(today: date, name: str, streak: int, total: int) -> tuple[Image.Image, dict]:
    """도장·숫자를 빼고 매 프레임 같은 부분."""
    img = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)))
    # 네온 테두리(왼쪽 위 빨강, 오른쪽 아래 청록 — 서버 꾸미기 그림과 같은 색)
    d.rounded_rectangle((6, 6, W - 7, H - 7), 18, outline=(46, 54, 92), width=2)
    d.line([(24, 6), (180, 6)], fill=RED, width=3)
    d.line([(W - 180, H - 7), (W - 24, H - 7)], fill=CYAN, width=3)

    d.text((GRID_X, 22), f"{today.month}월 출석", font=_font("bold", 28), fill=TEXT)
    who = _fit_text(d, name, _font("regular", 18), 300)
    d.text((GRID_X + 2, 58), who, font=_font("regular", 18), fill=SUB)

    small = _font("bold", 13)
    for i, ch in enumerate(WEEK):
        x = GRID_X + i * (CW + GAP) + CW / 2
        col = RED if i == 0 else (CYAN if i == 6 else SUB)
        d.text((x, GRID_Y + 8), ch, font=small, fill=col, anchor="mm")

    pos = _layout(today)
    stamped = _stamped_days(today, streak)
    for day, (c, r) in pos.items():
        x0, y0, x1, y1 = _cell_box(c, r)
        is_today = day == today.day
        d.rounded_rectangle((x0, y0, x1, y1), 7, fill=CELL,
                            outline=GOLD if is_today else CELL_LINE, width=2 if is_today else 1)
        d.text((x0 + 5, y0 + 3), str(day), font=_font("bold", 11),
               fill=TEXT if day <= today.day else (90, 98, 130))
    for day in stamped:
        c, r = pos[day]
        x0, y0, x1, y1 = _cell_box(c, r)
        _paste_center(img, _stamp_sprite(28, (day * 37) % 16 - 8, 0.95), (x0 + x1) / 2 + 4, (y0 + y1) / 2 + 3)

    # 오른쪽 패널
    px = 400
    ImageDraw.Draw(img).rounded_rectangle((px, 30, W - 26, H - 30), 16, fill=(20, 24, 46), outline=(46, 54, 92))
    return img, {"today_cell": _cell_box(*pos[today.day]), "px": px, "total": total}


def _panel(img: Image.Image, info: dict, coin_now: int, streak_now: int, bounce: float) -> None:
    d = ImageDraw.Draw(img)
    px = info["px"]
    cx = (px + W - 26) / 2
    size = int(78 * (1 + 0.15 * bounce))
    _paste_center(img, _coin(size), cx - 52, 90)
    d.text((cx - 6, 92), f"+{coin_now}", font=_font("bold", 40), fill=GOLD, anchor="lm")
    d.text((cx, 150), "악귀코인", font=_font("regular", 16), fill=SUB, anchor="mm")
    d.line([(px + 24, 176), (W - 50, 176)], fill=(46, 54, 92), width=1)
    d.text((cx, 214), f"연속 {streak_now}일", font=_font("bold", 32), fill=TEXT, anchor="mm")
    d.text((cx, 254), f"누적 {info['total']}일", font=_font("regular", 18), fill=SUB, anchor="mm")
    d.text((cx, 296), "출석 완료!", font=_font("bold", 20), fill=CYAN, anchor="mm")


def _frame(base: Image.Image, info: dict, *, stamp: tuple[int, float, float] | None, shake=(0, 0),
           ring: float = 0.0, coin_now: int, streak_now: int, bounce: float = 0.0) -> Image.Image:
    img = base.copy()
    x0, y0, x1, y1 = info["today_cell"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if ring > 0:  # 찍힐 때 퍼지는 금빛 고리
        d = ImageDraw.Draw(img)
        r = 20 + 46 * ring
        a = int(200 * (1 - ring))
        layer = Image.new("RGBA", (W, H))
        ImageDraw.Draw(layer).ellipse((cx - r, cy - r, cx + r, cy + r), outline=GOLD + (a,), width=3)
        img.alpha_composite(layer)
    if stamp:
        size, angle, alpha = stamp
        if size > 60:  # 떨어지는 동안 그림자
            sh = Image.new("RGBA", (W, H))
            sr = 24 + (size - 60) * 0.15
            ImageDraw.Draw(sh).ellipse((cx - sr, cy - sr * 0.5, cx + sr, cy + sr * 0.5), fill=(0, 0, 0, 90))
            img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
        _paste_center(img, _stamp_sprite(size, angle, alpha), cx + 3, cy + 1)
    _panel(img, info, coin_now, streak_now, bounce)
    if shake != (0, 0):
        moved = Image.new("RGBA", (W, H), BG_TOP + (255,))
        moved.alpha_composite(img, (shake[0], shake[1]))
        img = moved
    return img


def _medal_frames(last: Image.Image, medal_key: str, title: str) -> list[tuple[Image.Image, int]]:
    medal = Image.open(MEDAL_DIR / f"{medal_key}.png").convert("RGBA").resize((170, 170), Image.LANCZOS)
    out = []
    n = 16
    for i in range(n + 1):
        t = i / n
        img = last.copy()
        dark = Image.new("RGBA", (W, H), (6, 8, 18, int(200 * min(1, t * 3))))
        img.alpha_composite(dark)
        if t > 0.15:
            k = (t - 0.15) / 0.85
            # 뒤에서 도는 빛줄기
            rays = Image.new("RGBA", (W, H))
            rd = ImageDraw.Draw(rays)
            for j in range(12):
                ang = math.radians(j * 30 + k * 60)
                rd.polygon([(W / 2, H / 2 - 10),
                            (W / 2 + 260 * math.cos(ang - 0.08), H / 2 - 10 + 260 * math.sin(ang - 0.08)),
                            (W / 2 + 260 * math.cos(ang + 0.08), H / 2 - 10 + 260 * math.sin(ang + 0.08))],
                           fill=(255, 210, 90, int(70 * _ease_out(k))))
            img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(3)))
            # 메달: 커지면서 빙글(가로로 눌렸다 펴짐 = 도는 것처럼)
            s = _ease_out(min(1, k * 1.4))
            spin = abs(math.cos(min(1, k * 1.2) * math.pi * 2))
            mw = max(4, int(170 * s * (0.15 + 0.85 * spin)))
            mh = max(4, int(170 * s))
            _paste_center(img, medal.resize((mw, mh), Image.LANCZOS), W / 2, H / 2 - 10)
        if t > 0.6:
            a = int(255 * min(1, (t - 0.6) / 0.3))
            layer = Image.new("RGBA", (W, H))
            ld = ImageDraw.Draw(layer)
            ld.text((W / 2, 300), "새 메달!", font=_font("bold", 30), fill=GOLD + (a,), anchor="mm")
            ld.text((W / 2, 334), title, font=_font("bold", 18), fill=TEXT + (a,), anchor="mm")
            img.alpha_composite(layer)
        out.append((img, MEDAL_MS if i < n else MEDAL_HOLD_MS))
    return out


def _quantize(frames: list[Image.Image]) -> list[Image.Image]:
    picks = [frames[0], frames[len(frames) // 2], frames[-1]]
    swatch = Image.new("RGB", (W, 40))
    sd = ImageDraw.Draw(swatch)
    keys = [RED, GOLD, CYAN, TEXT, (180, 120, 40), (120, 70, 200), (175, 120, 240), (70, 40, 120)]
    bw = W // len(keys)
    for i, c in enumerate(keys):
        sd.rectangle((i * bw, 0, (i + 1) * bw, 40), fill=c)
    picks = [im.convert("RGB") for im in picks] + [swatch]
    sheet = Image.new("RGB", (W, sum(im.height for im in picks)))
    y = 0
    for im in picks:
        sheet.paste(im, (0, y))
        y += im.height
    palette = sheet.quantize(colors=COLORS, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    return [im.convert("RGB").quantize(palette=palette, dither=Image.Dither.NONE) for im in frames]


def render(*, today: date, name: str, streak: int, total: int, coin_gain: int,
           medal_key: str | None = None, medal_title: str = "") -> tuple[bytes, bytes, float]:
    """(GIF, 마지막 장 PNG, 연출 길이 초)."""
    base, info = _base(today, name, streak, total)
    frames: list[tuple[Image.Image, int]] = []
    prev = max(streak - 1, 0)

    frames.append((_frame(base, info, stamp=None, coin_now=0, streak_now=prev), INTRO_MS))
    # 준비: 오늘 칸이 금빛으로 깜빡이고, 커다란 도장이 위에서 살짝 흔들리며 대기해요
    x0, y0, x1, y1 = info["today_cell"]
    for i in range(PREP_FRAMES):
        f = _frame(base, info, stamp=(200, -8 + 4 * math.sin(i * 1.3), 0.30 + 0.05 * (i % 2)),
                   coin_now=0, streak_now=prev)
        if i % 2 == 0:
            glow = Image.new("RGBA", (W, H))
            ImageDraw.Draw(glow).rounded_rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), 9,
                                                   outline=GOLD + (230,), width=4)
            f.alpha_composite(glow.filter(ImageFilter.GaussianBlur(2)))
        frames.append((f, PREP_MS))
    # 도장이 위에서 내려와요(커다랗게 → 칸 크기)
    n = 7
    for i in range(n):
        t = _ease_in((i + 1) / n)
        size = int(200 + (56 - 200) * t)
        frames.append((_frame(base, info, stamp=(size, -5 + 8 * (1 - t), 0.35 + 0.65 * t),
                              coin_now=0, streak_now=prev), DROP_MS))
    # 쾅! 흔들림 + 잉크 고리
    for i, (dx, dy) in enumerate([(7, -5), (-5, 4), (3, -2), (0, 0)]):
        frames.append((_frame(base, info, stamp=(52 if i == 0 else 56, -5, 1.0), shake=(dx, dy),
                              ring=(i + 1) / 4, coin_now=0, streak_now=prev), SHAKE_MS))
    # 숫자 올라가기
    m = 8
    for i in range(m):
        t = _ease_out((i + 1) / m)
        frames.append((_frame(base, info, stamp=(56, -5, 1.0), coin_now=round(coin_gain * t),
                              streak_now=streak if i >= m // 2 else prev,
                              bounce=math.sin(t * math.pi)), COUNT_MS))
    last = _frame(base, info, stamp=(56, -5, 1.0), coin_now=coin_gain, streak_now=streak)
    frames.append((last, HOLD_MS))

    if medal_key and (MEDAL_DIR / f"{medal_key}.png").exists():
        frames += _medal_frames(last, medal_key, medal_title)

    imgs = [f for f, _ in frames]
    durs = [ms for _, ms in frames]
    q = _quantize(imgs)
    buf = io.BytesIO()
    q[0].save(buf, "GIF", save_all=True, append_images=q[1:], duration=durs, disposal=1, optimize=True)
    still = io.BytesIO()
    imgs[-1].convert("RGB").save(still, "PNG", optimize=True)
    return buf.getvalue(), still.getvalue(), sum(durs) / 1000


async def render_async(**kw) -> tuple[bytes, bytes, float] | None:
    """🚨 예외를 안 올려요. 실패하면 None(부른 쪽은 글·메달 그림만)."""
    async with _RENDER_LOCK:
        try:
            return await asyncio.to_thread(render, **kw)
        except Exception:  # noqa: BLE001
            log.exception("📆 출석 도장 연출을 못 그렸어요")
            return None
