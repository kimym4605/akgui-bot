"""📰 게임 패치노트 자동 게시 — 발로란트·롤·롤체 (2026-12-16).

공식 한국어 패치노트가 나오면 **그 게임의 패치노트 채널**(그 게임 패널을 박은 채널)에 올려요. 읽어 오는 방법은
`utils/patch_notes.py` 설명을 보세요.

## 사용자가 정한 것 (2026-12-16)

- 채널: **게임마다 따로** — `#🔫｜발로-패치노트`(🔫 발로란트), `#⚔️｜롤-패치노트`·`#♟️｜롤체-패치노트`(🎮 롤).
  처음엔 한 채널에 세 게임을 다 올리기로 했다가, 같은 날 "패치노트는 볼 수 있어야 하니까 따로"로 바꿨어요
  (한 채널에 섞이면 롤만 하는 사람이 롤 패치노트를 찾기 어려워요).
- 알림: **게임별 알림 역할**. 패널 버튼으로 각자 켜고 끄고, 그 게임 패치 때 그 역할만 불러요(@everyone 안 씀).
- 내용: 공식 그림·링크 + **🤖 AI 3~5줄 요약** + (발로란트만) **🕵️ 바뀐 요원을 우리 서버에서 누가 많이 하는지**.
- 범위: **정기 패치노트만**(할인 이벤트·영상·세트 소개는 안 올려요).

## 동작

- 15분마다 세 게임 목록을 한 장씩 읽어요(`CHECK_MINUTES`). 발표된 지 `FRESH_DAYS`일 안 된 글 중 안 올린 것만 올려요
  → 처음 켤 때 지난 패치노트가 줄줄이 올라오지 않아요.
- 단, **그 게임을 한 번도 안 올렸으면 최신 글 하나는 날짜와 상관없이** 올려요(12/16 사용자 질문 "왜 한 개뿐이야?":
  3일 규칙만 두면 채널을 열 때 롤·발로는 지금 적용 중인 패치도 안 보였어요).
- 올릴 채널은 `/패널 종류:발로 패치노트`(롤·롤체도 각각)를 쓴 채널이고, 그런 적이 없으면 `DEFAULT_CHANNELS`
  (12/16에 만든 `📰 패치노트` 카테고리의 세 채널, 패널은 봇 계정으로 REST로 올려 고정함)예요.
  같은 채널에 여러 게임 패널을 박으면 그 채널에 같이 올라가요. 채널을 못 찾는 게임은 읽지도 않아요.
- 🚨 새 슬래시 명령어 없음(전역 100개 한도, 지금 92개). 패널은 `/패널`, 버튼은 DynamicItem이라 재시작해도 살아요.
- 알림 역할은 `mentionable=False`라 봇에 "모든 역할 멘션" 권한이 있어야 울려요(발로들과 같아요).

## 🩺 확인이 멈추면 알려요 (2026-12-31)

새 패치가 없는 2주 동안 아무 로그도 없어서 사용자가 "안 되는 것 같다"고 했어요. 조용한 게 정상인지 고장인지
구분이 안 됐던 거예요. 그래서 `watch_loop`가 게임마다 **마지막으로 끝까지 잘 확인한 시각**(`_ok_at`)을 봐요.
- 다 괜찮으면 하루 한 번 `📰 패치노트 확인 정상` 로그.
- `STALE_HOURS`시간 넘게 못 하면 서버 주인에게 DM(고쳐질 때까지 한 번만). 사이트를 못 읽음 · 목록 모양이 바뀜 ·
  글 올리기 실패 · 확인 루프가 멈춤을 다 잡아요. 멈춘 루프는 스스로 못 알리니까 **따로 도는 루프**예요.
"""
from __future__ import annotations

import asyncio
import datetime
import logging

import discord
from discord.ext import commands, tasks

from utils import duo_stats, ops_alert, patch_note_store, settings_store
from utils import patch_notes as pn
from utils.balodle_data import AGENTS
from utils.interaction_ack import ack

log = logging.getLogger("akgui")

CHECK_MINUTES = 15
FRESH_DAYS = 3                 # 발표된 지 이만큼 안 된 글만 (켜자마자 옛 패치노트가 쏟아지지 않게)
WATCH_MINUTES = 10             # 🩺 확인이 잘 되고 있는지 보는 간격
STALE_HOURS = 3                # 이만큼 제대로 확인하지 못하면 서버 주인에게 DM
MAX_PER_GAME = 2               # 한 번 확인에 게임마다 최대 (사이트가 한꺼번에 여러 개 올려도 도배 안 되게)
KEY_PANEL = "patch:panel:{}"   # 게임 키 → {channel, message}
KEY_ROLE = "patch:role:{}"     # 게임 키 → 역할 ID

# `/패널`을 안 썼을 때 올릴 채널 — 📰 패치노트 카테고리 (2026-12-16 만듦). `/패널`로 박은 채널이 이겨요.
DEFAULT_CHANNELS = {
    "val": 1582693617246404719,    # #🔫｜발로-패치노트
    "lol": 1582698209933918260,    # #⚔️｜롤-패치노트
    "tft": 1582698216527241289,    # #♟️｜롤체-패치노트
}

AGENT_KO = {a["en"]: a["ko"] for a in AGENTS.values() if isinstance(a, dict) and a.get("en")}


# ------------------------------------------------------------------
# 화면
# ------------------------------------------------------------------
def panel_embed(game_key: str) -> discord.Embed:
    game = pn.GAMES[game_key]
    lines = [f"{game.name} 공식 패치노트가 나오면 **이 채널에 자동으로** 올라와요.", "",
             "• 🤖 핵심 변경을 3~5줄로 요약해 드려요",
             "• 📄 버튼으로 공식 전체 패치노트를 바로 열어요"]
    if game_key == "val":
        lines.append("• 🕵️ 바뀐 요원을 **우리 서버에서 누가 많이 하는지**도 같이 보여 드려요")
    lines += ["", f"🔔 아래 버튼으로 **{game.short} 패치 알림**을 켜고 끄세요. 켜 두면 새 패치노트가 나올 때 불러 드려요."]
    embed = discord.Embed(title=f"{game.emoji} {game.name} 패치노트", description="\n".join(lines), color=game.color)
    embed.set_footer(text=f"{CHECK_MINUTES}분마다 라이엇 공식 사이트를 확인해요")
    return embed


def panel_view(game_key: str) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(PatchRoleButton(game_key))
    return view


def post_view(article: pn.Article) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="전체 패치노트", emoji="📄", url=article.url))
    view.add_item(PatchRoleButton(article.game))
    return view


def post_embed(article: pn.Article, summary: str | None, agent_lines: list[str], image: str | None) -> discord.Embed:
    game = pn.GAMES[article.game]
    parts = []
    if article.description:
        parts.append(f"> {article.description[:300]}")
    if summary:
        parts.append(f"**🤖 한눈에 보기**\n{summary}")
    embed = discord.Embed(title=article.title[:256], url=article.url,
                          description="\n\n".join(parts)[:4000] or None, color=game.color,
                          timestamp=article.published)
    if agent_lines:
        value, used = [], 0
        for line in agent_lines:
            if used + len(line) + 1 > 1024:
                break
            value.append(line)
            used += len(line) + 1
        embed.add_field(name=f"🕵️ 바뀐 요원 · 우리 서버 최근 {pn.AGENT_DAYS}일", value="\n".join(value), inline=False)
    if image:
        embed.set_image(url=image)
    footer = f"{game.emoji} {game.name} 공식 패치노트"
    if summary:
        footer += " · 요약은 AI가 해서 틀릴 수 있어요"
    embed.set_footer(text=footer)
    return embed


# ------------------------------------------------------------------
# 🔔 게임별 알림 버튼 (패널·패치노트 글 둘 다)
# ------------------------------------------------------------------
class PatchRoleButton(discord.ui.DynamicItem[discord.ui.Button], template=r"akgui:patch:role:(?P<game>val|lol|tft)"):
    def __init__(self, game: str):
        g = pn.GAMES[game]
        super().__init__(discord.ui.Button(label=f"{g.short} 알림", emoji=g.emoji,
                                           style=discord.ButtonStyle.secondary,
                                           custom_id=f"akgui:patch:role:{game}"))
        self.game = game

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["game"])

    async def callback(self, interaction: discord.Interaction):
        await toggle_role(interaction, self.game)


async def toggle_role(interaction: discord.Interaction, game_key: str) -> None:
    if not await ack(interaction, ephemeral=True, thinking=True):
        return
    cog = interaction.client.get_cog("PatchNotes")
    guild, member = interaction.guild, interaction.user
    if cog is None or guild is None or not isinstance(member, discord.Member):
        await interaction.followup.send("서버 안에서 눌러 주세요.", ephemeral=True)
        return
    game = pn.GAMES[game_key]
    role = await cog.role(guild, game_key, create=True)
    if role is None:
        await interaction.followup.send(
            "알림 역할을 만들 수 없었어요. 운영진에게 알려 주세요. (봇에 역할 관리 권한이 필요해요)", ephemeral=True)
        return
    turn_on = role not in member.roles
    try:
        if turn_on:
            await member.add_roles(role, reason=f"{game.short} 패치 알림 켜기")
        else:
            await member.remove_roles(role, reason=f"{game.short} 패치 알림 끄기")
    except discord.HTTPException:
        log.warning("📰 패치 알림 역할을 바꾸지 못했어요 (user=%s, game=%s)", member.id, game_key, exc_info=True)
        await interaction.followup.send(
            "알림 역할을 바꾸지 못했어요. 운영진에게 알려 주세요. (봇 역할이 알림 역할보다 위에 있어야 해요)",
            ephemeral=True)
        return
    on_now = []
    for key, g in pn.GAMES.items():
        r = role if key == game_key else await cog.role(guild, key, create=False)
        has = turn_on if key == game_key else (r is not None and r in member.roles)
        if has:
            on_now.append(f"{g.emoji} {g.short}")
    text = (f"🔔 {game.emoji} **{game.short}** 패치 알림을 켰어요. 새 패치노트가 나오면 불러 드릴게요." if turn_on
            else f"🔕 {game.emoji} **{game.short}** 패치 알림을 껐어요.")
    text += "\n-# 지금 켠 알림: " + (", ".join(on_now) if on_now else "없음")
    await interaction.followup.send(embed=discord.Embed(description=text, color=game.color), ephemeral=True)


# ------------------------------------------------------------------
# cog
# ------------------------------------------------------------------
class PatchNotes(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self._warned: set[str] = set()     # "패치노트를 못 찾았어요" 경고는 게임마다 한 번만
        self._tasks: set[asyncio.Task] = set()
        self._reset_watch()

    def _reset_watch(self) -> None:
        self._started = datetime.datetime.now(datetime.timezone.utc)
        self._ok_at: dict[str, datetime.datetime] = {}   # 게임 → 마지막으로 끝까지 잘 확인한 시각
        self._problem: dict[str, str] = {}               # 게임 → 마지막 확인이 안 된 까닭
        self._alerted: set[str] = set()                  # DM을 보낸 게임(다시 되면 빠져요)
        self._logged_day: datetime.date | None = None    # '확인 정상' 로그를 남긴 날(KST)

    async def cog_load(self):
        self.check_loop.start()
        self.watch_loop.start()

    async def cog_unload(self):
        self.check_loop.cancel()
        self.watch_loop.cancel()

    # -------------------------- 채널·역할 --------------------------
    def channel(self, game_key: str) -> discord.TextChannel | None:
        """그 게임 패치노트를 올릴 채널: `/패널`로 박은 채널 → 없으면 `DEFAULT_CHANNELS` → 그래도 없으면 None."""
        panel = settings_store.get_setting(KEY_PANEL.format(game_key)) or {}
        cid = panel.get("channel") or DEFAULT_CHANNELS.get(game_key)
        ch = self.bot.get_channel(int(cid)) if cid else None
        return ch if isinstance(ch, discord.TextChannel) else None

    async def role(self, guild: discord.Guild, game_key: str, *, create: bool) -> discord.Role | None:
        """알림 역할을 ID로 찾고, 없으면 **이모지 뗀 이름이 정확히 일치**하는 역할, 그래도 없으면 만들어요."""
        game = pn.GAMES[game_key]
        key = KEY_ROLE.format(game_key)
        saved = settings_store.get_setting(key)
        role = guild.get_role(int(saved)) if saved else None
        if role is None:
            want = pn.plain(game.role_name)
            role = discord.utils.find(lambda r: pn.plain(r.name) == want, guild.roles)
        if role is None and create:
            try:
                role = await guild.create_role(name=game.role_name, mentionable=False,
                                               reason=f"{game.short} 패치노트 알림 역할 자동 생성")
            except discord.HTTPException:
                log.warning("📰 알림 역할을 만들지 못했어요 (guild=%s, game=%s)", guild.id, game_key, exc_info=True)
                return None
        if role is not None and str(role.id) != str(saved):
            settings_store.set_setting(key, role.id)
        return role

    @staticmethod
    def can_ping_roles(guild: discord.Guild) -> bool:
        me = guild.me
        return bool(me and me.guild_permissions.mention_everyone)

    # -------------------------- 확인·게시 --------------------------
    async def check(self) -> list[str]:
        """한 번 확인해서 새 패치노트를 올려요. 올린 글 제목 목록을 돌려줘요."""
        channels = {key: self.channel(key) for key in pn.GAMES}
        channels = {key: ch for key, ch in channels.items() if ch is not None}
        if not channels:
            return []
        posted: list[str] = []
        problem: dict[str, str] = {}
        async with self._lock:
            now = datetime.datetime.now(datetime.timezone.utc)
            fresh_after = now - datetime.timedelta(days=FRESH_DAYS)
            async with pn.new_session() as session:
                todo: list[pn.Article] = []
                for key in channels:                      # 패널이 있는 게임만 읽어요
                    game = pn.GAMES[key]
                    articles = await pn.fetch_list(session, key)
                    if articles is None:
                        problem[key] = "공식 사이트를 못 읽었어요"
                        continue                          # 못 읽었어요(로그는 fetch_page가 남겨요). 다음에 다시.
                    if not articles:
                        problem[key] = "사이트는 열리는데 패치노트를 못 찾았어요 (사이트 모양이 바뀌었을 수 있어요)"
                        if key not in self._warned:
                            log.warning("📰 %s 목록에서 패치노트를 못 찾았어요 — 사이트 모양이 바뀌었는지 확인하세요 (%s)",
                                        game.short, game.list_url)
                            self._warned.add(key)
                        continue
                    self._warned.discard(key)
                    new = [a for a in articles
                           if fresh_after <= a.published <= now + datetime.timedelta(minutes=10)]
                    latest = articles[-1]
                    if (not new or new[-1].url != latest.url) and not await patch_note_store.has_any(key):
                        new.append(latest)                # 처음이면 지금 적용 중인 패치는 보여줘요
                    todo.extend(new[-MAX_PER_GAME:])
                    await asyncio.sleep(1)
                for article in sorted(todo, key=lambda a: a.published):
                    if not await patch_note_store.claim(article.url, article.game, article.title, article.published):
                        continue                          # 이미 올렸어요
                    try:
                        await self.post(channels[article.game], session, article)
                        posted.append(article.title)
                    except Exception:  # noqa: BLE001
                        log.warning("📰 패치노트를 올리지 못했어요 — 다음 확인 때 다시 해요 (%s)", article.url, exc_info=True)
                        problem[article.game] = "새 패치노트를 채널에 올리지 못했어요"
                        await patch_note_store.release(article.url)
            # 여기까지 와야 '확인했다'로 쳐요 — 도중에 멈추거나 오류가 나면 시각이 안 바뀌어서 watch()가 알아채요.
            done_at = datetime.datetime.now(datetime.timezone.utc)
            for key in channels:
                if key in problem:
                    self._problem[key] = problem[key]
                else:
                    self._ok_at[key] = done_at
                    self._problem.pop(key, None)
        return posted

    # -------------------------- 🩺 확인이 잘 되고 있나 --------------------------
    async def watch(self, now: datetime.datetime) -> None:
        """잘 되면 하루 한 번 로그, `STALE_HOURS`시간 넘게 안 되면 서버 주인에게 DM. 올릴 채널이 없는 게임은 안 봐요."""
        keys = [key for key in pn.GAMES if self.channel(key) is not None]
        limit = datetime.timedelta(hours=STALE_HOURS)
        stale = [key for key in keys if now - self._ok_at.get(key, self._started) >= limit]
        for key in sorted(self._alerted - set(stale)):
            log.info("📰 %s 패치노트 확인이 다시 돼요", pn.GAMES[key].short)
        self._alerted &= set(stale)

        new = [key for key in stale if key not in self._alerted]
        if new:
            lines = []
            for key in new:
                game, ok = pn.GAMES[key], self._ok_at.get(key)
                last = f"{ok.astimezone(pn.KST):%m/%d %H:%M}" if ok else "봇이 켜진 뒤로 없음"
                why = self._problem.get(key, "확인이 도중에 멈췄거나 오류가 났어요")
                lines.append(f"{game.emoji} **{game.short}** — {why}\n-# 마지막 정상 확인: {last}")
            log.warning("📰 패치노트 확인이 %d시간 넘게 안 돼요: %s", STALE_HOURS,
                        ", ".join(f"{pn.GAMES[k].short}({self._problem.get(k, '멈춤')})" for k in new))
            text = (f"📰 **게임 패치노트 확인이 {STALE_HOURS}시간 넘게 안 되고 있어요.**\n" + "\n".join(lines)
                    + "\n새 패치가 나와도 안 올라올 수 있어요. 봇은 계속 다시 시도해요.")
            if await ops_alert.send(self.bot, "patch_notes", text, cooldown=0):
                self._alerted.update(new)

        today = now.astimezone(pn.KST).date()
        # 못 읽고 있는 게임이 하나라도 있으면 '정상'이라고 쓰지 않아요.
        if keys and self._logged_day != today and all(k in self._ok_at and k not in self._problem for k in keys) \
                and not stale:
            self._logged_day = today
            last = min(self._ok_at[k] for k in keys).astimezone(pn.KST)
            log.info("📰 패치노트 확인 정상: %s (마지막 확인 %s, 하루 한 번 남기는 로그)",
                     "·".join(pn.GAMES[k].short for k in keys), f"{last:%H:%M}")

    async def post(self, channel: discord.TextChannel, session, article: pn.Article) -> discord.Message:
        game = pn.GAMES[article.game]
        body = await pn.fetch_article_html(session, article.url)
        summary = await pn.summarize(article, pn.html_to_text(body)) if body else None
        image = pn.highlight_image(body) or article.image

        agents: list[str] = []
        lines: list[str] = []
        if article.game == "val" and body:
            agents = pn.changed_agents(body, AGENTS)
            if agents:
                try:
                    accounts = duo_stats.registered_accounts({m.id for m in channel.guild.members})
                    stats = await pn.agent_plays(agents, accounts)
                    lines = pn.agent_lines(agents, stats, AGENT_KO)
                except Exception:  # noqa: BLE001
                    log.warning("📰 우리 서버 요원 기록을 못 셌어요 — 그 칸만 빼고 올려요", exc_info=True)

        role = await self.role(channel.guild, article.game, create=True)
        if role is not None and not self.can_ping_roles(channel.guild):
            log.warning("📰 봇에 '모든 역할 멘션' 권한이 없어요 — 패치노트 알림이 울리지 않아요")
        head = f"{game.emoji} **{game.name}** 새 패치노트가 나왔어요!"
        content = f"{role.mention} {head}" if role is not None else head
        message = await channel.send(
            content=content,
            embed=post_embed(article, summary, lines, image),
            view=post_view(article),
            allowed_mentions=discord.AllowedMentions(everyone=False, users=False,
                                                     roles=[role] if role is not None else False),
        )
        await patch_note_store.done(article.url, channel.id, message.id, agents, bool(summary))
        log.info("📰 %s 패치노트 게시: %s (요약 %s, 바뀐 요원 %d)", game.short, article.title,
                 "있음" if summary else "없음", len(agents))
        return message

    # -------------------------- 패널 --------------------------
    # 🧭 슬래시 명령어가 아니에요 — `/패널 종류:발로 패치노트`(롤·롤체도, cogs/panels.py)가 이 함수를 불러요.
    async def panel(self, interaction: discord.Interaction, game_key: str):
        if not await ack(interaction, ephemeral=True):
            return
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.followup.send("이 명령어는 서버 소유자만 쓸 수 있어요.", ephemeral=True)
            return
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send("텍스트 채널에서 써주세요.", ephemeral=True)
            return
        game = pn.GAMES[game_key]

        key = KEY_PANEL.format(game_key)
        old = settings_store.get_setting(key) or {}
        message = await channel.send(embed=panel_embed(game_key), view=panel_view(game_key))
        settings_store.set_setting(key, {"channel": channel.id, "message": message.id})
        log.info("📰 %s 패치노트 패널 게시: 채널 %s", game.short, channel.id)

        # 예전 패널이 남아 있으면 지워요(버튼이 두 군데 있으면 헷갈려요).
        if old.get("channel") and old.get("message") and int(old["message"]) != message.id:
            old_channel = self.bot.get_channel(int(old["channel"]))
            if isinstance(old_channel, discord.TextChannel):
                try:
                    await old_channel.get_partial_message(int(old["message"])).delete()
                except discord.HTTPException:
                    pass

        role = await self.role(interaction.guild, game_key, create=True)
        notes = [f"{game.emoji} {channel.mention} 에 {game.short} 패치노트 패널을 올렸어요. "
                 f"이제 {game.name} 패치노트가 이 채널에 올라와요.",
                 "-# 지금 최신 패치노트가 곧바로 올라와요(처음 한 번). 그 뒤로는 새 패치만 올라와요.",
                 "-# 메시지를 **고정(핀)** 해두면 새로 온 사람도 바로 찾아요."]
        if role is None:
            notes.append("⚠️ 알림 역할을 만들지 못했어요. 봇에 역할 관리 권한이 있는지 확인해 주세요.")
        elif not self.can_ping_roles(interaction.guild):
            notes.append("⚠️ 봇에 **모든 역할 멘션** 권한이 없어서 알림이 울리지 않아요. 권한을 주면 바로 울려요.")
        await interaction.followup.send("\n".join(notes), ephemeral=True)

        task = asyncio.create_task(self._check_logged("패널을 박은 직후"))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _check_logged(self, why: str) -> None:
        try:
            posted = await self.check()
            if posted:
                log.info("📰 %s 확인: %d개 올림", why, len(posted))
        except Exception:  # noqa: BLE001
            log.warning("📰 %s 확인이 실패했어요", why, exc_info=True)

    # -------------------------- 루프 --------------------------
    @tasks.loop(minutes=CHECK_MINUTES)
    async def check_loop(self):
        await self._check_logged("정기")

    @check_loop.before_loop
    async def before_check(self):
        await self.bot.wait_until_ready()

    @check_loop.error
    async def check_error(self, exc: BaseException):
        log.error("📰 패치노트 확인 루프가 멈췄어요 - 다시 시작해요", exc_info=exc)
        self.check_loop.restart()

    @tasks.loop(minutes=WATCH_MINUTES)
    async def watch_loop(self):
        try:
            await self.watch(datetime.datetime.now(datetime.timezone.utc))
        except Exception:  # noqa: BLE001
            log.warning("📰 패치노트 확인 감시가 실패했어요", exc_info=True)

    @watch_loop.before_loop
    async def before_watch(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(PatchNotes(bot))
    bot.add_dynamic_items(PatchRoleButton)
