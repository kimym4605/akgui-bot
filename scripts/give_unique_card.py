"""💠 유일 카드를 정해진 사람들에게 1장씩 줘요. (뽑기로는 안 나오는 카드 - utils/card_unique.py)

    python scripts/give_unique_card.py u01 <명단.md>            # 미리보기 (DB를 안 바꿔요)
    python scripts/give_unique_card.py u01 <명단.md> --apply    # 실제 지급

- 명단은 표 줄에서 `✅`가 있는 줄의 디스코드 ID만 읽어요(송년회 참가자 명단 형식).
- 이미 가진 사람은 건너뛰어요. 여러 번 돌려도 2장이 되지 않아요.
- `--apply`는 바꾸기 전 보유 기록을 명단 옆 `지급전_<키>.json`에 남겨요.
"""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from utils.card_store import _cards  # noqa: E402
from utils.card_unique import UNIQUE_BY_KEY  # noqa: E402


def read_people(path: Path) -> list[tuple[str, str]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if "✅" in cells and re.fullmatch(r"\d{17,20}", cells[-1]):
            out.append((cells[-1], cells[1]))
    assert len({i for i, _ in out}) == len(out), "명단에 같은 ID가 두 번 있어요"
    return out


def main() -> int:
    key, path, apply = sys.argv[1], Path(sys.argv[2]), "--apply" in sys.argv
    card = UNIQUE_BY_KEY[key]
    people = read_people(path)
    before = {d["_id"]: d for d in _cards.find({"_id": {"$in": [i for i, _ in people]}})}
    print(f"{card['name']}({key}) · 대상 {len(people)}명 · {'지급' if apply else '미리보기'}")
    if apply:
        backup = path.parent / f"지급전_{key}.json"
        if not backup.exists():
            backup.write_text(json.dumps(before, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    for uid, name in people:
        have = ((before.get(uid) or {}).get("counts") or {}).get(key, 0)
        if have:
            print(f"  이미 있음  {name} ({have}장)")
            continue
        if apply:
            # 조건에 "아직 없음"을 걸어서 동시에 두 번 돌려도 한 장만 들어가요.
            if uid not in before:
                _cards.update_one({"_id": uid}, {"$setOnInsert": {"counts": {}}}, upsert=True)
            res = _cards.update_one({"_id": uid, f"counts.{key}": {"$exists": False}},
                                    {"$set": {f"counts.{key}": 1}})
            print(f"  {'지급함   ' if res.modified_count else '실패!    '}  {name}")
        else:
            print(f"  줄 예정    {name}{'' if uid in before else ' (카드 기록이 처음)'}")

    now = {d["_id"]: d["counts"].get(key, 0) for d in _cards.find({"_id": {"$in": [i for i, _ in people]}})}
    print(f"지금 가진 사람 {sum(1 for v in now.values() if v == 1)}/{len(people)}명"
          f" · 서버 전체 {_cards.count_documents({f'counts.{key}': {'$gte': 1}})}명")
    return 0


if __name__ == "__main__":
    sys.exit(main())
