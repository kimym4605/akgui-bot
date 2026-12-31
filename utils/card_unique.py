"""💠 유일 카드 — 뽑기·합성으로는 **절대 안 나오고** 직접 지급만 하는 카드예요.

왜 `card_data.CARDS`에 안 넣나: 뽑기 풀·천장·합성·"전부 N종"·`/카드확률`이 전부 `CARDS`를
그대로 읽어요. 거기에 넣으면 0% 등급을 곳곳에서 예외 처리해야 하고, 하나만 빠뜨려도
뽑기에서 나와요. 그래서 표를 따로 두고 **도감만** 두 표를 합쳐서 보여줘요.

보유는 다른 카드와 똑같이 `cards` 문서의 `counts.<key>`에 저장해요.
🚨 키는 DB에 저장되니 한 번 정하면 바꾸지 마세요.

새 카드를 풀 때: `assets/cards/<key>.webp`(긴 변 768)·`thumbs/<key>.webp`(150x225)를 넣고
아래에 한 줄 추가한 뒤 배포, 그다음 `scripts/give_unique_card.py`로 지급해요.
유일 카드는 모두 4장으로 예고했어요(2026 송년회 공지). 아직 안 푼 카드는 여기 적지 않아요.
"""

UNIQUE_GRADE = "유일"

UNIQUE_CARDS: list[dict] = [
    # 2026-12-26 송년회에서 30분 이상 함께한 사람에게 지급
    {"key": "u01", "name": "군인악귀", "file": "u01.webp", "no": 1, "how": "2026 송년회 참가 기념"},
]

UNIQUE_BY_KEY: dict[str, dict] = {c["key"]: c for c in UNIQUE_CARDS}
