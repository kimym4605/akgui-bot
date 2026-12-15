"""📣 파티 구인 — 모집 글 → 🙋 참가 → 다 차면 방을 열고 참가자를 옮겨요 (2026-12-05).

## 왜 작게 냈나
11/25 서버 투표(9명): 자주 쓸 것 2 · 가끔 4 · 채팅으로 충분 4 · 다른 게임도 2. 미리 정한 기준
('자주+가끔' 8명)에 못 미쳤지만 사용자가 **작게 진행**을 골랐어요. 그래서
- 새 슬래시 명령어 없음(전역 100개 한도, 남은 자리 6) — `/패널 종류:파티구인`으로 박는 버튼 하나.
- 코인·미션 보상 없음. 방은 기존 🔒 랭크방 엔진으로 열어요(비면 사라지는 것도 같아요).
- 🚨 출시 1~2주 뒤 `party_posts` 건수를 세어 보고, 안 쓰면 패널을 거둬요.

## 흐름
1. 패널 📣 버튼 → 누른 사람에게만 보이는 설정 화면(게임·인원, 한마디는 선택).
2. 채널에 모집 글. 🙋 참가 / ↩️ 빠지기 / 🚀 지금 출발(모집한 사람) / ❌ 마감(모집한 사람).
3. 다 차면(또는 🚀) 모집한 사람이 방장인 음성방을 열고, 참가자 전원에게 입장 권한.
   이미 음성방에 있는 참가자는 새 방으로 옮기고, 아닌 사람은 멘션으로 알려요.
4. `OPEN_MINUTES`(1시간) 안에 안 차면 "⏰ 모집 종료"로 바뀌어요(1분마다 확인).

## 🚨 버튼은 영속 뷰(고정 custom_id)
모집 글이 몇 개든 버튼 custom_id는 같고, 어느 글인지는 `interaction.message.id`로 알아요.
→ `cog_load`에서 `add_view` 두 개(패널·모집 글)를 꼭 해야 재시작 뒤에도 버튼이 살아요.
"""
from __future__ import annotations

import logging
from datetime import timedelta, timezone
from typing import NamedTuple

import discord
from discord.ext import commands, tasks

from utils import party_store, voice_status
from utils.dynamic_room import _engine_from
from utils.interaction_ack import ack

log = logging.getLogger(__name__)


class Game(NamedTuple):
    label: str
    emoji: str


# 순서 = 선택지 순서. 키는 DB에 남아요(바꾸지 마세요).
GAMES: dict[str, Game] = {
    "val_comp": Game("발로 경쟁전", "🔒"),
    "val_casual": Game("발로 일반·스파이크", "🎯"),
    "lol": Game("롤", "🎮"),
    "etc": Game("다른 게임", "🎲"),
}
SIZES = [2, 3, 4, 5]
DEFAULT_SIZE = 5
NOTE_MAX = 60

COLOR_OPEN = 0x9B59FF
COLOR_DONE = 0x2ECC71
COLOR_END = 0x5D6470


def room_name(game_key: str, host: discord.abc.User) -> str:
    g = GAMES.get(game_key, GAMES["etc"])
    return f"{g.emoji}{host.display_name}의 {g.label} 파티"


def post_embed(doc: dict, room: discord.abc.GuildChannel | None = None) -> discord.Embed:
    g = GAMES.get(doc["game"], GAMES["etc"])
    members = doc["members"]
    size = doc["size"]
    status = doc["status"]
    head = f"{g.emoji} {g.label} 파티 구해요 ({len(members)}/{size})"
    if status == "done":
        head = f"✅ {g.label} 파티 모집 완료 ({len(members)}명)"
        color = COLOR_DONE
    elif status in ("closed", "expired"):
        head = f"{'❌ 모집 마감' if status == 'closed' else '⏰ 모집 시간이 끝났어요'} — {g.label}"
        color = COLOR_END
    else:
        color = COLOR_OPEN
    lines = []
    if doc.get("note"):
        lines.append(f"> {doc['note']}")
        lines.append("")
    for i in range(size if status in ("open", "launching") else len(members)):
        if i < len(members):
            crown = " 👑" if i == 0 else ""
            lines.append(f"`{i + 1}` <@{members[i]}>{crown}")
        else:
            lines.append(f"`{i + 1}` ⬜ 빈자리")
    lines.append("")
    if status == "open":
        exp = doc["expires_at"]
        if exp.tzinfo is None:  # pymongo는 기본으로 시간대 없는 UTC를 돌려줘요
            exp = exp.replace(tzinfo=timezone.utc)
        unix = int(exp.timestamp())
        lines.append(f"⏰ <t:{unix}:R> 모집 종료 · 다 차면 음성방이 자동으로 열려요")
        lines.append("-# 👑 모집한 사람은 🚀 지금 인원으로 출발하거나 ❌ 마감할 수 있어요")
    elif status == "done" and room is not None:
        lines.append(f"🔊 {room.mention} 로 들어가세요!")
    embed = discord.Embed(title=head, description="\n".join(lines), color=color)
    return embed


# 🎯 채널별 패널 (2026-12-15, #💡기능-추천방 Lie 건의 "일반전 구하는 것도, 구하는 방도 따로")
# 기능은 이미 있었는데(게임 선택지에 '발로 일반·스파이크') 패널이 #🏆랭크-파티구인에만 있어서
# 랭크 전용으로 보였어요. → 일반전 채널에 **그 게임이 미리 골라진** 패널을 따로 둬요.
# 키 = 미리 고를 게임(None = 고르지 않음). 🚨 버튼 custom_id에 키가 들어가요 — 바꾸면 올라간 패널 버튼이 죽어요.
PANEL_PRESETS: dict[str | None, str] = {
    None: "📣 파티 구하기",
    "val_casual": "🎯 일반전 파티 구하기",
}


def panel_custom_id(preset: str | None) -> str:
    # 기존 패널(랭크 채널)은 예전 ID 그대로 — 이미 올라간 버튼이 살아 있어야 해요.
    return "akgui:party:new" if preset is None else f"akgui:party:new:{preset}"


def panel_embed(preset: str | None = None) -> discord.Embed:
    if preset is not None:
        g = GAMES[preset]
        lead = (f"**{g.emoji} {g.label}** 같이 할 사람을 모아요. 아래 버튼을 누르고 **인원**만 고르면 "
                "모집 글이 올라가요.\n\n")
    else:
        lead = "같이 할 사람을 모아요. 아래 버튼을 누르고 **게임·인원**만 고르면 모집 글이 올라가요.\n\n"
    return discord.Embed(
        title=PANEL_PRESETS[preset],
        description=(
            lead +
            "🙋 **참가** 버튼으로 자리가 다 차면\n"
            "→ 모집한 사람 이름으로 **음성방이 자동으로 열리고**\n"
            "→ 참가자는 신청 없이 바로 들어갈 수 있어요\n"
            "→ 이미 음성방에 있으면 새 방으로 **자동으로 옮겨** 드려요\n\n"
            f"-# 모집은 {party_store.OPEN_MINUTES}분 동안 열려 있어요 · 한 사람당 모집 글은 하나씩"
        ),
        color=COLOR_OPEN,
    )


# ---------------------------------------------------------------- 설정 화면 (한 사람용, 영속 아님)

class NoteModal(discord.ui.Modal, title="📣 한마디 넣고 올리기"):
    note = discord.ui.TextInput(label="한마디 (예: 골드 이상, 마이크 필수)", max_length=NOTE_MAX,
                                required=False)

    def __init__(self, setup: "SetupView"):
        super().__init__()
        self.setup = setup

    async def on_submit(self, interaction: discord.Interaction):
        await self.setup.publish(interaction, str(self.note.value or "").strip())


class SetupView(discord.ui.View):
    def __init__(self, cog: "Party", host_id: int, preset: str | None = None):
        super().__init__(timeout=300)
        self.cog = cog
        self.host_id = host_id
        self.game: str | None = preset if preset in GAMES else None
        self.size = DEFAULT_SIZE
        self.done = False
        if self.game is not None:   # 🎯 일반전 패널: 게임이 미리 골라져 있어요(바꿀 수는 있어요)
            for o in self.pick_game.options:
                o.default = o.value == self.game

    @discord.ui.select(placeholder="① 무슨 게임?",
                       options=[discord.SelectOption(label=g.label, value=k, emoji=g.emoji)
                                for k, g in GAMES.items()])
    async def pick_game(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.game = select.values[0]
        for o in select.options:
            o.default = o.value == self.game
        await interaction.response.edit_message(view=self)

    @discord.ui.select(placeholder="② 몇 명? (나 포함, 기본 5명)",
                       options=[discord.SelectOption(label=f"{n}명 (나 포함)", value=str(n),
                                                     default=n == DEFAULT_SIZE) for n in SIZES])
    async def pick_size(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.size = int(select.values[0])
        for o in select.options:
            o.default = o.value == select.values[0]
        await interaction.response.edit_message(view=self)

    @discord.ui.button(label="올리기", emoji="📣", style=discord.ButtonStyle.primary)
    async def post(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.game is None:
            await interaction.response.send_message("먼저 **① 무슨 게임?** 을 골라 주세요.", ephemeral=True)
            return
        await self.publish(interaction, "")

    @discord.ui.button(label="한마디 넣고 올리기", emoji="✏️", style=discord.ButtonStyle.secondary)
    async def post_note(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.game is None:
            await interaction.response.send_message("먼저 **① 무슨 게임?** 을 골라 주세요.", ephemeral=True)
            return
        await interaction.response.send_modal(NoteModal(self))

    async def publish(self, interaction: discord.Interaction, note: str):
        if self.done:
            await interaction.response.send_message("이미 올렸어요.", ephemeral=True)
            return
        if not await ack(interaction, ephemeral=True):
            return
        msg = await self.cog.create_post(interaction, self.game, self.size, note)
        if msg:
            self.done = True
            self.stop()
            try:
                await interaction.edit_original_response(
                    content=f"📣 모집 글을 올렸어요 → {msg.jump_url}", view=None)
            except discord.HTTPException:
                pass


# ---------------------------------------------------------------- 영속 뷰

class PartyPanelView(discord.ui.View):
    """패널 버튼. `preset`마다 custom_id가 달라서 패널 종류별로 하나씩 `add_view` 해요."""

    def __init__(self, cog: "Party", preset: str | None = None):
        super().__init__(timeout=None)
        self.cog = cog
        self.preset = preset
        button = discord.ui.Button(label="파티 구하기",
                                   emoji=GAMES[preset].emoji if preset else "📣",
                                   style=discord.ButtonStyle.primary,
                                   custom_id=panel_custom_id(preset))
        button.callback = self.new
        self.add_item(button)

    async def new(self, interaction: discord.Interaction):
        # 🚨 DB를 읽기 전에 응답부터 받아둬요(3초 토큰). 그 뒤로는 followup으로.
        if not await ack(interaction, ephemeral=True, thinking=True):
            return
        existing = await party_store.host_open(interaction.user.id)
        if existing:
            url = f"https://discord.com/channels/{existing['guild_id']}/{existing['channel_id']}/{existing['_id']}"
            await interaction.followup.send(
                f"이미 모집 중인 글이 있어요 → {url}\n먼저 그 글을 ❌ 마감해 주세요.", ephemeral=True)
            return
        await interaction.followup.send(
            "📣 **파티 구하기** — 게임과 인원을 고르고 올려 주세요.",
            view=SetupView(self.cog, interaction.user.id, self.preset), ephemeral=True)


class PartyPostView(discord.ui.View):
    def __init__(self, cog: "Party"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="참가", emoji="🙋", style=discord.ButtonStyle.success, custom_id="akgui:party:join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.on_join(interaction)

    @discord.ui.button(label="빠지기", emoji="↩️", style=discord.ButtonStyle.secondary, custom_id="akgui:party:leave")
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.on_leave(interaction)

    @discord.ui.button(label="지금 출발", emoji="🚀", style=discord.ButtonStyle.primary, custom_id="akgui:party:go")
    async def go(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.on_go(interaction)

    @discord.ui.button(label="마감", emoji="❌", style=discord.ButtonStyle.danger, custom_id="akgui:party:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.on_close(interaction)


# ---------------------------------------------------------------- cog

class Party(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.post_view = PartyPostView(self)

    async def cog_load(self):
        for preset in PANEL_PRESETS:
            self.bot.add_view(PartyPanelView(self, preset))
        self.bot.add_view(self.post_view)
        self.expire_loop.start()

    async def cog_unload(self):
        self.expire_loop.cancel()

    # 🧭 슬래시 명령어가 아니에요 — `/패널 종류:파티구인`(cogs/panels.py)이 불러요.
    async def panel(self, interaction: discord.Interaction, preset: str | None = None):
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("텍스트 채널에서 써주세요.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"📣 {channel.mention} 에 {PANEL_PRESETS[preset]} 패널을 올렸어요.\n"
            "-# 메시지를 **고정(핀)** 해두면 새로 온 사람도 바로 찾아요.", ephemeral=True)
        await channel.send(embed=panel_embed(preset), view=PartyPanelView(self, preset))
        log.info("📣 파티 구인 패널 게시(%s): 채널 %s", preset or "기본", channel.id)

    async def create_post(self, interaction: discord.Interaction, game: str, size: int, note: str):
        channel = interaction.channel
        if interaction.guild is None or not isinstance(channel, discord.TextChannel):
            await interaction.followup.send("서버 텍스트 채널에서만 쓸 수 있어요.", ephemeral=True)
            return None
        if await party_store.host_open(interaction.user.id):
            await interaction.followup.send("이미 모집 중인 글이 있어요. 먼저 ❌ 마감해 주세요.", ephemeral=True)
            return None
        preview = {"game": game, "size": size, "note": note, "members": [interaction.user.id],
                   "status": "open",
                   "expires_at": discord.utils.utcnow() + timedelta(minutes=party_store.OPEN_MINUTES)}
        try:
            msg = await channel.send(embed=post_embed(preview), view=self.post_view)
        except discord.HTTPException as error:
            log.warning("📣 모집 글을 못 올렸어요: %s", error)
            await interaction.followup.send("⚠️ 모집 글을 못 올렸어요. 잠시 뒤 다시 해 주세요.", ephemeral=True)
            return None
        try:
            doc = await party_store.create(msg.id, interaction.guild.id, channel.id,
                                           interaction.user.id, game, size, note)
        except Exception:
            log.exception("📣 모집 글 저장 실패 — 글을 지워요")
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
            await interaction.followup.send("⚠️ 저장에 실패했어요. 잠시 뒤 다시 해 주세요.", ephemeral=True)
            return None
        await msg.edit(embed=post_embed(doc))  # 진짜 마감 시각으로 다시 그려요
        log.info("📣 파티 모집: %s · %s %d명 · 글 %s", interaction.user.id, game, size, msg.id)
        return msg

    async def _refresh(self, message: discord.Message | discord.PartialMessage, doc: dict, room=None):
        view = self.post_view if doc["status"] == "open" else None
        try:
            await message.edit(embed=post_embed(doc, room), view=view)
        except discord.HTTPException as error:
            log.warning("📣 모집 글 갱신 실패 %s: %s", doc["_id"], error)

    async def on_join(self, interaction: discord.Interaction):
        if not await ack(interaction):
            return
        mid = interaction.message.id
        doc = await party_store.join(mid, interaction.user.id)
        if doc is None:
            cur = await party_store.get(mid)
            if cur is None or cur["status"] != "open":
                text = "이미 끝난 모집이에요."
            elif interaction.user.id in cur["members"]:
                text = "이미 참가했어요."
            else:
                text = "자리가 다 찼어요."
            await interaction.followup.send(text, ephemeral=True)
            return
        if len(doc["members"]) >= doc["size"]:
            await self.launch(interaction.message, doc)
        else:
            await self._refresh(interaction.message, doc)

    async def on_leave(self, interaction: discord.Interaction):
        if not await ack(interaction):
            return
        mid = interaction.message.id
        cur = await party_store.get(mid)
        if cur and cur["host_id"] == interaction.user.id:
            await interaction.followup.send("모집한 사람은 빠질 수 없어요. 그만두려면 ❌ **마감**을 눌러 주세요.",
                                            ephemeral=True)
            return
        doc = await party_store.leave(mid, interaction.user.id)
        if doc is None:
            await interaction.followup.send("참가한 상태가 아니에요.", ephemeral=True)
            return
        await self._refresh(interaction.message, doc)

    async def _host_only(self, interaction: discord.Interaction) -> dict | None:
        cur = await party_store.get(interaction.message.id)
        if cur is None or cur["status"] != "open":
            await interaction.followup.send("이미 끝난 모집이에요.", ephemeral=True)
            return None
        if cur["host_id"] != interaction.user.id:
            await interaction.followup.send("👑 모집한 사람만 누를 수 있어요.", ephemeral=True)
            return None
        return cur

    async def on_go(self, interaction: discord.Interaction):
        if not await ack(interaction):
            return
        cur = await self._host_only(interaction)
        if cur is None:
            return
        if len(cur["members"]) < 2:
            await interaction.followup.send("아직 혼자예요. 한 명 이상 모이면 출발할 수 있어요.", ephemeral=True)
            return
        await self.launch(interaction.message, cur)

    async def on_close(self, interaction: discord.Interaction):
        if not await ack(interaction):
            return
        cur = await self._host_only(interaction)
        if cur is None:
            return
        doc = await party_store.set_status(cur["_id"], "open", "closed")
        if doc:
            await self._refresh(interaction.message, doc)
            log.info("📣 파티 모집 마감: 글 %s (%d/%d)", doc["_id"], len(doc["members"]), doc["size"])

    async def launch(self, message: discord.Message, doc: dict):
        """다 찼거나 🚀 — 방을 열고 참가자를 옮겨요. `open → launching`을 먼저 바꾼 쪽만 해요."""
        claimed = await party_store.set_status(doc["_id"], "open", "launching")
        if claimed is None:
            return
        guild = message.guild
        engine = _engine_from(self.bot)
        members: list[discord.Member] = []
        for uid in claimed["members"]:
            m = guild.get_member(uid)
            if m is None:
                try:
                    m = await guild.fetch_member(uid)
                except discord.HTTPException:
                    continue
            members.append(m)
        host = next((m for m in members if m.id == claimed["host_id"]), None)
        room, created = (None, False)
        if engine is not None and host is not None:
            # 🔊 방은 **모집 글이 올라온 채널의 카테고리**에 열어요(2026-12-15 📣 파티 구인 카테고리).
            #    카테고리가 없으면 None → 예전처럼 🏆 랭크 카테고리.
            room, created = await engine.open_party_room(
                guild, host, members, room_name(claimed["game"], host), reason_channel=message.channel,
                category=getattr(message.channel, "category", None))
        if room is None:
            back = await party_store.set_status(doc["_id"], "launching", "open")
            await message.channel.send("⚠️ 음성방을 열지 못했어요. 잠시 뒤 👑 모집한 사람이 🚀 를 다시 눌러 주세요.")
            if back:
                await self._refresh(message, back)
            log.warning("📣 파티 방 열기 실패: 글 %s (engine=%s host=%s)", doc["_id"], engine is not None, host)
            return

        done = await party_store.set_status(doc["_id"], "launching", "done", room_id=room.id)
        # 🔊 채널 이름 아래에 무슨 판인지(2026-12-09) — 들어가 보지 않아도 보여요. 실패해도 그만.
        game = GAMES.get(claimed["game"])
        if game is not None:
            await voice_status.set_status(room, f"{game.emoji} {game.label} · {len(members)}명")
        moved, away = [], []
        for m in members:
            if m.voice and m.voice.channel and m.voice.channel.id != room.id:
                try:
                    await m.move_to(room, reason="📣 파티 구인 완료")
                    moved.append(m)
                    continue
                except discord.HTTPException as error:
                    log.info("📣 %s 옮기기 실패: %s", m.id, error)
            if not (m.voice and m.voice.channel and m.voice.channel.id == room.id):
                away.append(m)
        await self._refresh(message, done or {**claimed, "status": "done"}, room)
        text = f"✅ **파티 완성!** {room.mention} 이 열렸어요. (방장 {host.mention})"
        if moved:
            text += f"\n🔀 옮겨 드렸어요: {' '.join(m.mention for m in moved)}"
        if away:
            text += f"\n🔊 들어와 주세요: {' '.join(m.mention for m in away)}"
        if not created:
            text += "\n-# 모집한 사람에게 이미 열린 방이 있어서 그 방으로 모았어요."
        await message.reply(text, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
        log.info("📣 파티 완성: 글 %s · 방 %s · %d명 (옮김 %d)", doc["_id"], room.id, len(members), len(moved))

    @tasks.loop(minutes=1)
    async def expire_loop(self):
        # 🚨 tasks.loop는 예외가 한 번 나면 멈춰요 — 본문을 통째로 감싸요.
        try:
            await self._expire_due()
        except Exception:
            log.exception("📣 파티 만료 루프 오류")

    @expire_loop.error
    async def expire_error(self, exc: BaseException):
        log.error("📣 파티 만료 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.expire_loop.restart()

    async def _expire_due(self):
        for doc in await party_store.due_expired():
            ended = await party_store.set_status(doc["_id"], "open", "expired")
            if not ended:
                continue
            channel = self.bot.get_channel(ended["channel_id"])
            if isinstance(channel, discord.TextChannel):
                await self._refresh(channel.get_partial_message(ended["_id"]), ended)
            log.info("📣 파티 모집 시간 끝: 글 %s (%d/%d)", ended["_id"], len(ended["members"]), ended["size"])

    @expire_loop.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Party(bot))
