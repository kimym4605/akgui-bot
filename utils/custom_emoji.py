"""🎨 서버 전용 네온 아이콘(커스텀 이모지)을 버튼·드롭다운에 쓰게 해 줘요.

2026-12-03 서버 꾸미기 때 만들었어요. 그림은 `악귀봇프로젝트/서버아트/네온아이콘_2026-12-03/`,
서버에 `akg_<키>` 이름으로 올라가 있고, ID는 `config/custom_emoji.json`({키: ID})에 있어요.

## 쓰는 법

    from utils.custom_emoji import akg_icon
    @discord.ui.button(label="낚시대 사기", emoji=akg_icon("rod", "🎣"))

- 두 번째 인자는 **예비 이모지**예요. json이 없거나 키가 없으면 그걸 그대로 써요
  (그림 이모지가 지워져도 봇이 안 죽고 예전 모습으로 돌아가요).
- 🚨 **버튼·드롭다운·본문 글에만** 써요. 임베드 **제목**·작성자 칸은 커스텀 이모지를 못 그려서
  `:akg_coin:` 글자로 보여요.
- 새 아이콘: 서버에 `akg_<키>`로 올리고 json에 한 줄 추가하면 돼요.
"""
from __future__ import annotations

import json
import logging
import os

import discord

log = logging.getLogger(__name__)

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "config", "custom_emoji.json")


def _load() -> dict[str, int]:
    try:
        with open(_PATH, encoding="utf-8") as f:
            return {k: int(v) for k, v in json.load(f).items()}
    except FileNotFoundError:
        return {}
    except Exception:  # noqa: BLE001 — 아이콘 때문에 cog 로드가 깨지면 안 돼요
        log.warning("🎨 custom_emoji.json을 읽지 못했어요 — 기본 이모지로 그려요", exc_info=True)
        return {}


ICONS: dict[str, int] = _load()


def akg_icon(key: str, fallback: str) -> discord.PartialEmoji | str:
    """`akg_<key>` 그림 이모지. 없으면 `fallback`(유니코드 이모지)."""
    emoji_id = ICONS.get(key)
    if not emoji_id:
        return fallback
    return discord.PartialEmoji(name=f"akg_{key}", id=emoji_id)


def akg_text(key: str, fallback: str) -> str:
    """본문 글(임베드 설명·메시지 내용)에 넣을 문자열. 제목에는 쓰지 마세요."""
    emoji_id = ICONS.get(key)
    return f"<:akg_{key}:{emoji_id}>" if emoji_id else fallback
