"""💠 유일 카드가 **뽑기·합성·확률에는 안 나오고 도감에만** 보이는지 확인해요. DB·디스코드 없이 돌아요."""
import asyncio
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["MONGODB_URI"] = "mongodb://127.0.0.1:27017"
os.environ["MONGODB_DB_NAME"] = "agwi_card_test"
sys.stdout.reconfigure(encoding="utf-8")

from cogs import card_gacha as cg  # noqa: E402
from utils import card_render, card_store as cs  # noqa: E402
from utils.card_data import BY_KEY, CARDS, TOTAL  # noqa: E402
from utils.card_unique import UNIQUE_BY_KEY, UNIQUE_CARDS, UNIQUE_GRADE  # noqa: E402

fails = []


def check(label, ok, detail=""):
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{(' - ' + str(detail)) if detail != '' else ''}")
    if not ok:
        fails.append(label)


U = UNIQUE_CARDS[0]["key"]

print("[1] 뽑기·합성에서 안 나온다")
check("뽑기 표에 없다", UNIQUE_GRADE not in CARDS and not (set(UNIQUE_BY_KEY) & set(BY_KEY)))
check("가중치·등급 순서에 없다", UNIQUE_GRADE not in cs.GRADE_WEIGHTS and UNIQUE_GRADE not in cs.GRADE_ORDER)
rng = random.Random(7)
drawn, _ = cs.draw_cards({U: 1}, 0, n=30000, rng=rng)
check("3만 장을 뽑아도 안 나온다", not any(d["key"] in UNIQUE_BY_KEY for d in drawn))
res, used = cs.fuse_cards({U: 5, "n01": 60}, 0, rng=rng)
check("합성 재료로 안 먹힌다(여러 장이어도)", U not in used and used, used)
check("합성 결과로 안 나온다", not any(d["key"] in UNIQUE_BY_KEY for d in res))
check("중복 장수에 안 센다", cs.dup_count({U: 5, "n01": 3}) == 2)

print("[2] 도감 숫자")
s = cs.summarize({U: 1, "n01": 2})
check("유일 1/1", s["per_grade"][UNIQUE_GRADE] == {"owned": 1, "total": len(UNIQUE_CARDS)})
check("뽑기 도감 종 수에는 안 섞인다", s["owned"] == 1 and s["total"] == TOTAL)
check("없으면 0", cs.summarize({})["per_grade"][UNIQUE_GRADE]["owned"] == 0)

print("[3] 그림 파일")
for c in UNIQUE_CARDS:
    check(f"{c['name']} 원본", card_render.card_file_path(c["key"]) is not None)
    check(f"{c['name']} 썸네일", (card_render.THUMB_DIR / f"{c['key']}.webp").is_file())


class Resp:
    async def defer(self, **k): pass
    async def edit_message(self, **k): self.k = k


class It:
    def __init__(self): self.response, self.sent = Resp(), []
    async def edit_original_response(self, **k): self.sent.append(k)


async def screens():
    print("[4] 도감 화면")
    for counts in ({U: 1}, {}):
        have = bool(counts)
        v = cg.CollectionView(1, counts, 0)
        check(f"보유={have} 등급 버튼 5개", len(v.children) == 5, [b.label for b in v.children])
        e = cg._overview_embed(v.summary, 0, counts)
        check("전체 화면 맨 위가 유일", UNIQUE_GRADE in e.fields[0].name, e.fields[0].name + e.fields[0].value)
        it = It()
        await v.show_grade(it, UNIQUE_GRADE)
        k = it.sent[-1]
        check("유일 화면에 그림이 붙는다", len(k["attachments"]) == 1 and k["embed"].image.url)
        check("가진 사람만 고르기 메뉴가 있다", (len(v.children) == 2) == have)
        if have:
            await v.show_card(it, U)
            check("한 장 크게 보기", UNIQUE_CARDS[0]["name"] in it.sent[-1]["embed"].title,
                  it.sent[-1]["embed"].description)
        for g in cs.GRADE_ORDER:
            await v.show_grade(it, g)
            check(f"{g} 화면도 그대로", len(it.sent[-1]["attachments"]) == 1)
        await v.show_overview(it)
    old = cg.card_render.render_grid

    async def none(*a): return None
    cg.card_render.render_grid = none
    e, f = await cg._grade_payload(UNIQUE_GRADE, {}, cs.summarize({}))
    cg.card_render.render_grid = old
    check("그림이 안 그려지면 글자로", f is None and "🔒" in e.description)


asyncio.run(screens())
opts = cg.CardGacha.collection._params["등급"].choices
check("/도감 등급 선택지에 유일", any(c.value == UNIQUE_GRADE for c in opts), [c.name for c in opts])

print()
print(f"❌ 실패 {len(fails)}개: {fails}" if fails else "✅ 전부 통과")
sys.exit(1 if fails else 0)
