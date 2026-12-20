"""🎴 새 카드 몇 장만 도감에 덧붙여요 (기존 카드는 건드리지 않음).

## 왜 따로 있나

`build_card_assets.py`는 원본 폴더(`악귀카드수정본`) **전체를 다시 변환**하고 키를 가나다순으로
새로 붙여요. 원본 폴더가 지금 PC에 없고, 키는 DB(`cards`)에 저장돼 있어서 다시 붙이면 안 돼요.
그래서 새 카드는 **다음 빈 키**(예: 레전드면 l14)를 받아 뒤에만 붙여요.

## 쓰는 법

    python scripts/add_card.py "C:\\...\\레전드_피츄악귀.png" [더 많은 파일...]

- 파일명은 `등급_이름.png` (등급: 일반·레어·에픽·레전드). 이름의 공백은 지워져요.
- 카드에 **그려진 번호**는 그 등급의 다음 번호여야 해요(레전드 13장이면 L-014부터).
  파일을 여러 개 주면 준 순서대로 번호가 붙어요.
- `assets/cards/<key>.webp`·`thumbs/<key>.webp`를 만들고 `utils/card_data.py`와
  `build_card_assets.py`의 `CARD_NUMBERS`에 한 줄씩 추가해요.
- 같은 이름의 카드가 이미 있으면 멈춰요(두 번 돌려도 중복이 안 생기게).
"""
import re
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_card_assets as B  # noqa: E402


def _load_registry() -> dict[str, list[dict]]:
    ns: dict = {}
    exec((ROOT / "utils" / "card_data.py").read_text(encoding="utf-8"), ns)
    return {g: [dict(c) for c in rows] for g, rows in ns["CARDS"].items()}


def _add_number(key: str, no: int) -> None:
    """`build_card_assets.py`의 CARD_NUMBERS 표 끝에 한 줄 넣어요 (`--registry-only`가 계속 돌도록)."""
    path = ROOT / "scripts" / "build_card_assets.py"
    src = path.read_text(encoding="utf-8")
    marker = "\n}\n\n\ndef _number_cards"
    if src.count(marker) != 1:
        raise SystemExit("❌ build_card_assets.py에서 CARD_NUMBERS 끝을 못 찾았어요")
    if re.search(rf'"{key}":', src):
        raise SystemExit(f"❌ CARD_NUMBERS에 {key}가 이미 있어요")
    path.write_text(src.replace(marker, f'\n    "{key}": {no},{marker}'), encoding="utf-8")


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 1
    registry = _load_registry()
    names = {c["name"] for rows in registry.values() for c in rows}
    added: list[tuple[str, int]] = []

    for raw in paths:
        path = Path(raw)
        grade, sep, rest = path.stem.partition("_")
        if not sep or grade not in B.GRADES:
            raise SystemExit(f"❌ 파일명이 '등급_이름.png'가 아니에요: {path.name}")
        name = rest.replace(" ", "")
        if name in names:
            raise SystemExit(f"❌ 이미 있는 카드 이름이에요: {name}")
        prefix = B.GRADES[grade]
        rows = registry.setdefault(grade, [])
        used = [int(c["key"][len(prefix):]) for c in rows]
        key = f"{prefix}{max(used, default=0) + 1:02d}"
        no = max((c["no"] for c in rows), default=0) + 1

        with Image.open(path) as im:
            im = ImageOps.contain(im.convert("RGBA"), (B.MAX_LONG_SIDE, B.MAX_LONG_SIDE), Image.LANCZOS)
            im.save(B.OUT_IMG / f"{key}.webp", "WEBP", quality=B.WEBP_QUALITY, method=6)
            ImageOps.contain(im, B.THUMB_SIZE, Image.LANCZOS).save(
                B.OUT_THUMB / f"{key}.webp", "WEBP", quality=B.THUMB_QUALITY, method=6)

        rows.append({"key": key, "name": name, "file": f"{key}.webp", "no": no})
        names.add(name)
        added.append((key, no))
        print(f"  ✅ {grade} {name} → {key}.webp ({B.NO_PREFIX[grade]}-{no:03d})")

    # 표 두 곳은 전부 검사가 끝난 뒤 마지막에 써요 (중간에 멈추면 반쪽만 바뀌지 않게).
    B._write_registry(registry)
    for key, no in added:
        _add_number(key, no)
    print(f"\n레지스트리 갱신: utils/card_data.py")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
