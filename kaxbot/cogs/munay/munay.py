"""MUNAY ADMIN server operations: tickets, purchases, keys, changelog and AI support.

* **Tickets** - a persistent button in the support channel opens a private
  ``ticket-NNNN-name`` channel visible to the member and the staff roles. Opens,
  claims and closes are logged (with a transcript) to the staff log channel.
  Members with the "Bloqueado no Suporte" role cannot open tickets.
* **Purchases** - a background consumer long-polls the Munay outbox
  (``/internal/v1/events``). ``license.issued`` grants the client role and DMs the
  one-shot claim link of the key; activations keep the role in sync; expiries,
  revocations and refunds remove it when no active license remains.
* **Keys** - ``/chave`` shows the member's licenses (never the full key) and a
  personal portal link where the key is visible.
* **Changelog** - ``/changelog`` posts a formatted update in the changelog
  channel and pings the opt-in update role.
* **AI support** - through :mod:`kaxbot.core.ai`, the bot answers in the support
  channel and inside tickets until a staff member takes over.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union

import aiohttp
import discord

from kaxbot.core import Config, ai, app_commands, commands
from kaxbot.core.bot import KaxBot
from kaxbot.core.i18n import Translator, cog_i18n
from kaxbot.core.utils.chat_formatting import box, humanize_list, pagify

from .api import DEFAULT_BASE_URL, MunayAPI, MunayAPIError
from .knowledge import (
    STAFF_ROLE_NAMES,
    SUPPORT_SYSTEM_PROMPT,
    SUPPORT_TOOLS,
    build_history,
    changelog_body,
    find_by_name,
    licenses_summary,
    ticket_channel_name,
    transcript_line,
)
from .views import ChangelogModal, TicketControlView, TicketPanelView, UpdatePingView

_ = Translator("Munay", __file__)

log = logging.getLogger("kaxbot.munay")

CONSUMER = "kaxbot-munay"
_SERVICE = "munay"
_EMBED_COLOR = discord.Colour(0x4CADD0)
_GRANT_EVENTS = frozenset(
    {
        "license.activated",
        "license.created",
        "license.extended",
        "license.migrated",
        "license.active",
        "license.rekeyed",
        "discord.linked",
    }
)
_REVOKE_EVENTS = frozenset(
    {
        "license.expired",
        "license.revoked",
        "license.refunded",
        "license.suspended",
        "discord.unlinked",
    }
)
_AI_MAX_STEPS = 4
_AI_DEBOUNCE = 3.0
_HISTORY_LIMIT = 30
_TRANSCRIPT_LIMIT = 5000
_NO_MENTIONS = discord.AllowedMentions.none()

_GUILD_DEFAULTS: Dict[str, Any] = {
    "support_channel": 0,
    "log_channel": 0,
    "changelog_channel": 0,
    "ticket_category": 0,
    "client_role": 0,
    "blocked_role": 0,
    "update_role": 0,
    "ping_role": 0,
    "staff_roles": [],
    "panel_message": 0,
    "ai_support_channel": True,
    "ai_tickets": True,
    "ticket_counter": 0,
    "tickets": {},
    "extra_knowledge": "",
}
_GLOBAL_DEFAULTS: Dict[str, Any] = {
    "guild_id": 0,
    "deliver_claim_links": True,
    "remove_role_on_expire": True,
    # False until the first full replay of the outbox finished; survives restarts so an
    # interrupted backfill never turns into a burst of DMs with old claim links.
    "backfill_done": False,
    # license_id -> epoch of the claim-link DM, so replays never DM twice.
    "delivered": {},
}
_DELIVERED_CAP = 5000


def _now() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def _store_only():
    """Restrict a command to the configured MUNAY ADMIN guild.

    Without it, staff of any other server the bot is in could query licenses of
    members they share with the store or redirect the purchase feed.
    """

    async def predicate(ctx: commands.Context) -> bool:
        guild = await ctx.cog.munay_guild()
        return guild is not None and ctx.guild is not None and ctx.guild.id == guild.id

    return commands.check(predicate)


async def _defer(ctx: commands.Context) -> None:
    if ctx.interaction is not None and not ctx.interaction.response.is_done():
        await ctx.defer(ephemeral=True)


@cog_i18n(_)
class Munay(commands.Cog):
    """Tickets, purchases, keys, changelog and AI support for the MUNAY ADMIN server."""

    def __init__(self, bot: KaxBot) -> None:
        super().__init__()
        self.bot = bot
        self.config = Config.get_conf(self, identifier=2026120301, force_registration=True)
        self.config.register_global(**_GLOBAL_DEFAULTS)
        self.config.register_guild(**_GUILD_DEFAULTS)
        self.session: Optional[aiohttp.ClientSession] = None
        self._tasks: List[asyncio.Task] = []
        self._pending_ai: Dict[int, asyncio.Task] = {}
        self._ticket_lock = asyncio.Lock()
        self._ai_running: set = set()
        self._ai_rerun: set = set()
        self._closing: set = set()
        self._views: List[discord.ui.View] = []
        self.consumer_state: Dict[str, Any] = {"cursor": None, "error": None, "last_poll": None}

    # ------------------------------------------------------------------ lifecycle

    async def cog_load(self) -> None:
        self.session = aiohttp.ClientSession()
        self._views = [TicketPanelView(self), TicketControlView(self), UpdatePingView(self)]
        for view in self._views:
            self.bot.add_view(view)
        self._tasks.append(asyncio.create_task(self._bootstrap()))
        self._tasks.append(asyncio.create_task(self._consume_forever()))

    async def cog_unload(self) -> None:
        for task in [*self._tasks, *self._pending_ai.values()]:
            task.cancel()
        for view in self._views:
            view.stop()
        if self.session is not None:
            await self.session.close()
            self.session = None

    async def kax_delete_data_for_user(self, *, requester: str, user_id: int) -> None:
        """Forget ticket ownership records of ``user_id``; transcripts already posted stay."""
        for guild_id, data in (await self.config.all_guilds()).items():
            if not any(t.get("owner") == user_id for t in data.get("tickets", {}).values()):
                continue
            async with self.config.guild_from_id(guild_id).tickets() as tickets:
                for key in [k for k, t in tickets.items() if t.get("owner") == user_id]:
                    tickets.pop(key, None)

    # ------------------------------------------------------------------ helpers

    async def _api(self) -> Optional[MunayAPI]:
        tokens = await self.bot.get_shared_api_tokens(_SERVICE)
        token = tokens.get("token") or os.environ.get("MUNAY_INTERNAL_TOKEN", "").strip()
        if not token or self.session is None:
            return None
        base = (
            tokens.get("base_url")
            or os.environ.get("MUNAY_API_URL", "").strip()
            or DEFAULT_BASE_URL
        )
        actor = f"discord:{self.bot.user.id}" if self.bot.user else "discord:kaxbot"
        return MunayAPI(self.session, base, token, actor=actor)

    async def munay_guild(self) -> Optional[discord.Guild]:
        guild_id = await self.config.guild_id() or int(os.environ.get("MUNAY_GUILD_ID", "0") or 0)
        return self.bot.get_guild(guild_id) if guild_id else None

    async def _member(self, guild: discord.Guild, user_id: int) -> Optional[discord.Member]:
        member = guild.get_member(user_id)
        if member is not None:
            return member
        try:
            return await guild.fetch_member(user_id)
        except discord.NotFound:
            return None

    async def is_staff(self, member: Union[discord.Member, discord.User]) -> bool:
        if not isinstance(member, discord.Member):
            return False
        if await self.bot.is_owner(member):
            return True
        perms = member.guild_permissions
        if perms.administrator or perms.manage_guild:
            return True
        staff = set(await self.config.guild(member.guild).staff_roles())
        return any(role.id in staff for role in member.roles)

    async def _channel(self, guild: discord.Guild, key: str) -> Optional[discord.TextChannel]:
        channel = guild.get_channel(await self.config.guild(guild).get_attr(key)())
        return channel if isinstance(channel, discord.TextChannel) else None

    async def _role(self, guild: discord.Guild, key: str) -> Optional[discord.Role]:
        role_id = await self.config.guild(guild).get_attr(key)()
        return guild.get_role(role_id) if role_id else None

    @staticmethod
    async def _send_with_persistent_view(send, view: discord.ui.View, **kwargs: Any):
        """Send ``view``'s buttons without keeping a per-message view alive.

        The components are dispatched by the instances registered in :meth:`cog_load`
        (matched by ``custom_id``), so the copy attached here is dropped from the view
        store right after sending instead of accumulating forever.
        """
        message = await send(view=view, **kwargs)
        view.stop()
        return message

    async def staff_log(
        self,
        guild: discord.Guild,
        title: str,
        description: str,
        *,
        colour: discord.Colour = _EMBED_COLOR,
        file: Optional[discord.File] = None,
    ) -> None:
        channel = await self._channel(guild, "log_channel")
        if channel is None:
            log.info("[%s] %s: %s", guild.id, title, description)
            return
        embed = discord.Embed(
            title=title,
            description=description[:4000],
            colour=colour,
            timestamp=datetime.now(timezone.utc),
        )
        try:
            await channel.send(embed=embed, file=file, allowed_mentions=_NO_MENTIONS)
        except discord.HTTPException:
            log.exception("Could not write to the staff log channel in guild %s", guild.id)

    # ------------------------------------------------------------------ setup

    async def autosetup(self, guild: discord.Guild) -> List[str]:
        """Bind channels and roles by their names in the MUNAY ADMIN layout.

        Returns the human-readable list of what was found, for the setup reply.
        """
        support = find_by_name(guild.text_channels, "suporte")
        logs = find_by_name(guild.text_channels, "staff-logs", "logs")
        changelog = find_by_name(guild.text_channels, "changelog")
        roles = guild.roles
        found = {
            "support_channel": support,
            "log_channel": logs,
            "changelog_channel": changelog,
            "ticket_category": support.category if support else None,
            "client_role": find_by_name(roles, "Cliente"),
            "blocked_role": find_by_name(roles, "Bloqueado no Suporte"),
            "update_role": find_by_name(roles, "Ping de Atualizacao"),
            "ping_role": find_by_name(roles, "Suporte"),
        }
        staff = [r for r in roles if any(find_by_name([r], n) for n in STAFF_ROLE_NAMES)]
        conf = self.config.guild(guild)
        report = []
        for key, obj in found.items():
            if obj is not None:
                await conf.get_attr(key).set(obj.id)
            report.append(f"{key}: {getattr(obj, 'name', None) or '(nao encontrado)'}")
        await conf.staff_roles.set([r.id for r in staff])
        report.append(f"staff_roles: {humanize_list([r.name for r in staff]) or '(nenhum)'}")
        return report

    async def post_panel(self, guild: discord.Guild) -> Optional[discord.Message]:
        channel = await self._channel(guild, "support_channel")
        if channel is None:
            return None
        conf = self.config.guild(guild)
        old_id = await conf.panel_message()
        if old_id:
            try:
                old = await channel.fetch_message(old_id)
                await old.delete()
            except discord.HTTPException as exc:
                log.info("Previous ticket panel %s not removed: %s", old_id, exc)
        embed = discord.Embed(
            title=_("Suporte MUNAY ADMIN"),
            description=_(
                "Problema com compra, chave ou loader? Escreva aqui que o atendente virtual "
                "responde na hora. Para um atendimento privado com a equipe, clique em "
                "**Abrir ticket**.\n\n"
                "Nunca envie sua chave completa, senha ou cookie do Roblox em canal publico."
            ),
            colour=_EMBED_COLOR,
        )
        message = await self._send_with_persistent_view(
            channel.send, TicketPanelView(self), embed=embed
        )
        await conf.panel_message.set(message.id)
        return message

    async def _bootstrap(self) -> None:
        """First boot: bind the configured guild by names and post the ticket panel."""
        await self.bot.wait_until_kax_ready()
        guild = await self.munay_guild()
        if guild is None:
            return
        if await self.config.guild(guild).support_channel():
            return
        report = await self.autosetup(guild)
        log.info("Munay autosetup for %s: %s", guild.id, "; ".join(report))
        try:
            await self.post_panel(guild)
        except discord.HTTPException:
            log.exception("Could not post the ticket panel in guild %s", guild.id)

    # ------------------------------------------------------------------ tickets

    async def _ticket(self, channel: discord.abc.GuildChannel) -> Optional[Dict[str, Any]]:
        tickets = await self.config.guild(channel.guild).tickets()
        return tickets.get(str(channel.id))

    async def _update_ticket(self, channel: discord.abc.GuildChannel, **changes: Any) -> None:
        async with self.config.guild(channel.guild).tickets() as tickets:
            entry = tickets.get(str(channel.id))
            if entry is not None:
                entry.update(changes)

    async def ticket_refusal(self, interaction: discord.Interaction) -> Optional[str]:
        """Why ``interaction.user`` cannot open a ticket now, or ``None`` when they can."""
        guild, member = interaction.guild, interaction.user
        if guild is None or not isinstance(member, discord.Member):
            return _("Tickets so podem ser abertos no servidor.")
        blocked = await self._role(guild, "blocked_role")
        if blocked is not None and blocked in member.roles:
            return _("Voce esta bloqueado no suporte e nao pode abrir tickets.")
        for channel_id, ticket in (await self.config.guild(guild).tickets()).items():
            if ticket.get("owner") == member.id and guild.get_channel(int(channel_id)):
                return _("Voce ja tem um ticket aberto: <#{channel}>.").format(channel=channel_id)
        return None

    def _ticket_overwrites(
        self, guild: discord.Guild, member: discord.Member, staff: List[discord.Role]
    ) -> Dict[Union[discord.Role, discord.Member], discord.PermissionOverwrite]:
        member_perms = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
            add_reactions=True,
        )
        staff_perms = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
            embed_links=True,
            manage_messages=True,
        )
        overwrites: Dict[Union[discord.Role, discord.Member], discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                embed_links=True,
                attach_files=True,
                manage_messages=True,
                manage_channels=True,
            ),
            member: member_perms,
        }
        for role in staff:
            overwrites[role] = staff_perms
        return overwrites

    async def open_ticket(self, interaction: discord.Interaction, problem: str) -> None:
        guild, member = interaction.guild, interaction.user
        assert guild is not None and isinstance(member, discord.Member)
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._ticket_lock:
            refusal = await self.ticket_refusal(interaction)
            if refusal:
                await interaction.followup.send(refusal, ephemeral=True)
                return
            conf = self.config.guild(guild)
            settings = await conf.all()
            category = guild.get_channel(settings["ticket_category"])
            if not isinstance(category, discord.CategoryChannel):
                support = guild.get_channel(settings["support_channel"])
                category = getattr(support, "category", None)
            staff = [r for r in map(guild.get_role, settings["staff_roles"]) if r is not None]
            number = settings["ticket_counter"] + 1
            try:
                channel = await guild.create_text_channel(
                    ticket_channel_name(number, member.name),
                    category=category,
                    overwrites=self._ticket_overwrites(guild, member, staff),
                    topic=f"Ticket #{number} de {member} ({member.id})",
                    reason=f"Ticket de suporte #{number} aberto por {member} ({member.id})",
                )
            except discord.HTTPException:
                log.exception("Could not create a ticket channel in guild %s", guild.id)
                await interaction.followup.send(
                    _("Nao consegui criar o ticket agora. Avise a equipe no chat."),
                    ephemeral=True,
                )
                return
            await conf.ticket_counter.set(number)
            async with conf.tickets() as tickets:
                tickets[str(channel.id)] = {
                    "owner": member.id,
                    "number": number,
                    "opened_at": _now(),
                    "claimed_by": 0,
                    "ai_paused": not settings["ai_tickets"],
                    "problem": problem[:1000],
                }

        embed = discord.Embed(
            title=_("Ticket #{number}").format(number=number),
            description=_(
                "Ola {member}, obrigado por abrir o ticket. Descreva o que aconteceu com o "
                "maximo de detalhes (codigo do erro, plano, forma de pagamento). Nunca envie a "
                "chave completa, senha ou cookie.\n\n"
                "O atendente virtual responde primeiro; use **Falar com a equipe** quando "
                "quiser uma pessoa."
            ).format(member=member.mention),
            colour=_EMBED_COLOR,
        )
        embed.add_field(name=_("Problema informado"), value=problem[:1000], inline=False)
        await self._send_with_persistent_view(
            channel.send,
            TicketControlView(self),
            content=member.mention,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=[member]),
        )
        await interaction.followup.send(
            _("Ticket criado: {channel}").format(channel=channel.mention), ephemeral=True
        )
        await self.staff_log(
            guild,
            _("Ticket #{number} aberto").format(number=number),
            f"{member.mention} (`{member.id}`) em {channel.mention}\n> {problem[:500]}",
        )
        if settings["ai_tickets"]:
            self._schedule_ai(channel, member, delay=0.5)

    async def claim_ticket(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        ticket = await self._ticket(channel) if isinstance(channel, discord.TextChannel) else None
        if ticket is None:
            await interaction.response.send_message(
                _("Este canal nao e um ticket."), ephemeral=True
            )
            return
        if not await self.is_staff(interaction.user):
            await interaction.response.send_message(
                _("So a equipe pode assumir tickets."), ephemeral=True
            )
            return
        await self._update_ticket(channel, claimed_by=interaction.user.id, ai_paused=True)
        self._cancel_ai(channel.id)
        await interaction.response.send_message(
            _("{staff} assumiu este ticket. O atendente virtual foi pausado.").format(
                staff=interaction.user.mention
            ),
            allowed_mentions=_NO_MENTIONS,
        )
        await self.staff_log(
            channel.guild,
            _("Ticket #{number} assumido").format(number=ticket["number"]),
            f"{interaction.user.mention} em {channel.mention}",
        )

    async def request_human(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        ticket = await self._ticket(channel) if isinstance(channel, discord.TextChannel) else None
        if ticket is None:
            await interaction.response.send_message(
                _("Este canal nao e um ticket."), ephemeral=True
            )
            return
        if interaction.user.id != ticket["owner"] and not await self.is_staff(interaction.user):
            await interaction.response.send_message(
                _("So o dono do ticket pode chamar a equipe."), ephemeral=True
            )
            return
        if ticket.get("ai_paused") and ticket.get("escalated"):
            await interaction.response.send_message(
                _("A equipe ja foi chamada e vai responder aqui."), ephemeral=True
            )
            return
        await interaction.response.defer()
        await self.escalate_ticket(channel, ticket, _("Pedido do cliente pelo botao."))

    async def escalate_ticket(
        self, channel: discord.TextChannel, ticket: Dict[str, Any], summary: str
    ) -> None:
        await self._update_ticket(channel, ai_paused=True, escalated=True)
        ping = await self._role(channel.guild, "ping_role")
        text = _("A equipe foi chamada e vai assumir o atendimento.")
        if ping is not None:
            text = f"{ping.mention} {text}"
        await channel.send(text, allowed_mentions=discord.AllowedMentions(roles=True))
        await self.staff_log(
            channel.guild,
            _("Ticket #{number} precisa de humano").format(number=ticket["number"]),
            f"<@{ticket['owner']}> em {channel.mention}\n> {summary[:500]}",
            colour=discord.Colour.orange(),
        )
        api = await self._api()
        if api is not None:
            try:
                await api.escalate(ticket["owner"], summary)
            except MunayAPIError as exc:
                log.warning("Support escalation failed for ticket %s: %s", channel.id, exc)

    async def _transcript(self, channel: discord.TextChannel) -> discord.File:
        lines = []
        async for message in channel.history(limit=_TRANSCRIPT_LIMIT, oldest_first=True):
            content = message.content
            if not content and message.embeds:
                embed = message.embeds[0]
                content = " | ".join(filter(None, [embed.title, embed.description]))
            lines.append(
                transcript_line(
                    message.created_at,
                    f"{message.author} ({message.author.id})",
                    content,
                    [a.url for a in message.attachments],
                )
            )
        data = "\n".join(lines).encode("utf-8")
        return discord.File(io.BytesIO(data), filename=f"{channel.name}.txt")

    async def close_ticket(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        ticket = await self._ticket(channel) if isinstance(channel, discord.TextChannel) else None
        if ticket is None:
            await interaction.response.send_message(
                _("Este canal nao e um ticket."), ephemeral=True
            )
            return
        if interaction.user.id != ticket["owner"] and not await self.is_staff(interaction.user):
            await interaction.response.send_message(
                _("So o dono do ticket ou a equipe pode fechar."), ephemeral=True
            )
            return
        if channel.id in self._closing:
            await interaction.response.send_message(
                _("Este ticket ja esta sendo fechado."), ephemeral=True
            )
            return
        self._closing.add(channel.id)
        await interaction.response.send_message(
            _("Ticket encerrado por {user}. Este canal sera apagado em 5 segundos.").format(
                user=interaction.user.mention
            ),
            allowed_mentions=_NO_MENTIONS,
        )
        await self._finish_ticket(channel, ticket, interaction.user)

    async def _finish_ticket(
        self, channel: discord.TextChannel, ticket: Dict[str, Any], closer: discord.abc.User
    ) -> None:
        self._closing.add(channel.id)
        self._cancel_ai(channel.id)
        try:
            await self._archive_ticket(channel, ticket, closer)
        finally:
            self._closing.discard(channel.id)

    async def _archive_ticket(
        self, channel: discord.TextChannel, ticket: Dict[str, Any], closer: discord.abc.User
    ) -> None:
        transcript = await self._transcript(channel)
        opened = ticket.get("opened_at")
        await self.staff_log(
            channel.guild,
            _("Ticket #{number} fechado").format(number=ticket["number"]),
            f"Dono: <@{ticket['owner']}> | Fechado por: {closer.mention}"
            + (f" | Assumido por: <@{ticket['claimed_by']}>" if ticket.get("claimed_by") else "")
            + (f" | Aberto <t:{opened}:R>" if opened else ""),
            colour=discord.Colour.dark_grey(),
            file=transcript,
        )
        async with self.config.guild(channel.guild).tickets() as tickets:
            tickets.pop(str(channel.id), None)
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Ticket #{ticket['number']} fechado por {closer}")
        except discord.HTTPException:
            log.exception("Could not delete ticket channel %s", channel.id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if str(channel.id) not in await self.config.guild(channel.guild).tickets():
            return
        async with self.config.guild(channel.guild).tickets() as tickets:
            tickets.pop(str(channel.id), None)
        self._cancel_ai(channel.id)

    # ------------------------------------------------------------------ purchases

    async def _consume_forever(self) -> None:
        await self.bot.wait_until_kax_ready()
        delay = 5.0
        warned = False
        while True:
            api = await self._api()
            if api is None or await self.munay_guild() is None:
                if not warned:
                    log.warning(
                        "Munay purchase sync idle: set MUNAY_INTERNAL_TOKEN (or "
                        "`[p]set api munay token,<TOKEN>`) and the Munay guild."
                    )
                    warned = True
                await asyncio.sleep(60)
                continue
            warned = False
            started = _now()
            try:
                await self._consume(api)
            except asyncio.CancelledError:
                raise
            except MunayAPIError as exc:
                self.consumer_state["error"] = f"{exc.status or 'rede'}: {exc}"
                log.warning("Munay outbox poll failed (%s); retrying in %.0fs", exc, delay)
            except Exception as exc:  # noqa: BLE001 - the consumer must never die
                self.consumer_state["error"] = repr(exc)
                log.exception("Unexpected error in the Munay outbox consumer")
            last = self.consumer_state.get("last_poll") or 0
            delay = 5.0 if last >= started else min(delay * 2, 300.0)
            await asyncio.sleep(delay)

    async def _consume(self, api: MunayAPI) -> None:
        cursor = await api.get_cursor(CONSUMER) or 0
        # Until the first full replay finishes, past purchases only get the role: old
        # claim links are never DMed. The flag lives in Config so a restart mid-replay
        # stays in backfill mode.
        backfill = not await self.config.backfill_done()
        limit = 100
        while True:
            page = await api.events(cursor, wait=0 if backfill else 25, limit=limit)
            events = page.get("events") or []
            try:
                for event in events:
                    try:
                        await self.handle_event(api, event, backfill=backfill)
                    except discord.HTTPException as exc:
                        log.warning(
                            "Discord error handling event %s: %s", event.get("cursor"), exc
                        )
                    except MunayAPIError:
                        raise
                    except Exception:  # noqa: BLE001 - a malformed event must not stall the feed
                        log.exception("Skipping Munay event %s", event.get("cursor"))
                    cursor = int(event.get("cursor") or cursor)
            finally:
                # Checkpoint up to the last handled event even when one fails, so a retry
                # resumes at the failing event instead of replaying the whole page.
                await api.put_cursor(CONSUMER, cursor)
            cursor = max(cursor, int(page.get("next_cursor") or cursor))
            if backfill and len(events) < limit:
                backfill = False
                await self.config.backfill_done.set(True)
                log.info("Munay outbox backfill finished at cursor %s", cursor)
            self.consumer_state.update(cursor=cursor, error=None, last_poll=_now())

    async def handle_event(self, api: MunayAPI, event: Dict[str, Any], *, backfill: bool) -> None:
        kind = event.get("type")
        data = event.get("data") or event.get("payload") or {}
        discord_id = data.get("discord_id")
        if not discord_id or not str(discord_id).isdigit():
            return
        guild = await self.munay_guild()
        if guild is None:
            return
        user_id = int(discord_id)
        if kind == "license.issued":
            await self._on_license_issued(guild, user_id, data, backfill=backfill)
        elif kind in _GRANT_EVENTS:
            if data.get("status", "active") == "active" and (
                data.get("expires_at") is None or int(data["expires_at"]) > _now()
            ):
                if kind != "discord.linked" or data.get("tier"):
                    await self._set_client_role(guild, user_id, True, reason=kind)
        elif kind in _REVOKE_EVENTS and await self.config.remove_role_on_expire():
            if await api.entitlement(user_id) is None:
                removed = await self._set_client_role(guild, user_id, False, reason=kind)
                if removed and not backfill:
                    await self.staff_log(
                        guild,
                        _("Cargo Cliente removido"),
                        f"<@{user_id}> (`{user_id}`): {kind}, sem licenca ativa.",
                        colour=discord.Colour.dark_grey(),
                    )

    async def _set_client_role(
        self, guild: discord.Guild, user_id: int, grant: bool, *, reason: str
    ) -> bool:
        """Add or remove the client role; ``True`` when something changed."""
        role = await self._role(guild, "client_role")
        member = await self._member(guild, user_id) if role else None
        if role is None or member is None or (role in member.roles) == grant:
            return False
        if grant:
            await member.add_roles(role, reason=f"Munay: {reason}")
        else:
            await member.remove_roles(role, reason=f"Munay: {reason}")
        return True

    async def _on_license_issued(
        self, guild: discord.Guild, user_id: int, data: Dict[str, Any], *, backfill: bool
    ) -> None:
        granted = await self._set_client_role(guild, user_id, True, reason="license.issued")
        if backfill:
            return
        tier = data.get("tier_name") or "?"
        claim_url = data.get("claim_url")
        license_key = str(data.get("license_id") or data.get("order_id") or "")
        if license_key and license_key in await self.config.delivered():
            return
        delivered = False
        if claim_url and await self.config.deliver_claim_links():
            # Record before sending: a crash between the two must not cause a second DM.
            await self._mark_delivered(license_key)
            delivered = await self._dm_claim_link(guild, user_id, tier, str(claim_url))
        await self.staff_log(
            guild,
            _("Compra aprovada"),
            f"<@{user_id}> (`{user_id}`) | Plano **{tier}** | Pedido `{data.get('order_id', '?')}`"
            f" | Licenca #{data.get('license_id', '?')}\n"
            f"Cargo Cliente: {'dado' if granted else 'ja tinha ou membro fora do servidor'}"
            " | DM com link da chave: "
            + ("entregue" if delivered else "nao entregue (DM fechada?)"),
            colour=discord.Colour.green(),
        )

    async def _mark_delivered(self, license_key: str) -> None:
        if not license_key:
            return
        async with self.config.delivered() as delivered:
            delivered[license_key] = _now()
            if len(delivered) > _DELIVERED_CAP:
                for old in sorted(delivered, key=delivered.get)[: len(delivered) - _DELIVERED_CAP]:
                    delivered.pop(old, None)

    async def _dm_claim_link(
        self, guild: discord.Guild, user_id: int, tier: str, claim_url: str
    ) -> bool:
        user = guild.get_member(user_id) or self.bot.get_user(user_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(user_id)
            except discord.HTTPException:
                return False
        embed = discord.Embed(
            title=_("Pagamento aprovado - MUNAY ADMIN"),
            description=_(
                "Seu plano **{tier}** esta liberado. Clique no botao abaixo para ver sua chave "
                "(link de uso unico, nao compartilhe).\n\nDepois cole o loader do canal #script "
                "no executor com a sua chave. A chave tambem fica no Portal; use /chave no "
                "servidor para gerar um link de acesso."
            ).format(tier=tier),
            colour=discord.Colour.green(),
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label=_("Pegar minha chave"), url=claim_url))
        try:
            await user.send(embed=embed, view=view)
        except discord.HTTPException:
            return False
        return True

    async def reconcile_roles(self, guild: discord.Guild, api: MunayAPI) -> Tuple[int, int]:
        """Grant the client role to every linked member with an active tier.

        Returns ``(checked, granted)``.
        """
        after, checked, granted = "0", 0, 0
        while True:
            page = await api.entitlements(after)
            for item in page.get("items") or []:
                checked += 1
                if item.get("tier") and str(item.get("discord_id") or "").isdigit():
                    if await self._set_client_role(
                        guild, int(item["discord_id"]), True, reason="reconcile"
                    ):
                        granted += 1
            after = page.get("next")
            if not after:
                return checked, granted

    # ------------------------------------------------------------------ keys

    @commands.hybrid_command(name="chave")
    @commands.guild_only()
    async def chave(self, ctx: commands.Context) -> None:
        """Mostra suas licencas MUNAY ADMIN e um link pessoal para ver a chave no Portal."""
        api = await self._api()
        if api is None:
            await ctx.send(_("A consulta de chaves ainda nao foi configurada."), ephemeral=True)
            return
        if ctx.interaction is not None:
            await ctx.defer(ephemeral=True)
        try:
            licenses = await api.licenses(ctx.author.id)
            portal = await api.portal_link(ctx.author.id)
        except MunayAPIError as exc:
            log.warning("Key lookup failed for %s: %s", ctx.author.id, exc)
            await ctx.send(
                _("Nao consegui consultar agora. Tente de novo em instantes."), ephemeral=True
            )
            return
        embed = discord.Embed(
            title=_("Suas licencas"),
            description=licenses_summary(licenses),
            colour=_EMBED_COLOR,
        )
        embed.set_footer(
            text=_("O botao abre o Portal ja vinculado a esta conta (vale 15 minutos).")
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label=_("Abrir Portal e ver chave"), url=portal))
        if ctx.interaction is not None:
            await ctx.send(embed=embed, view=view, ephemeral=True)
            return
        # Prefix invocation: the portal link is personal, so it goes to DMs only.
        try:
            await ctx.author.send(embed=embed, view=view)
        except discord.HTTPException:
            await ctx.send(_("Abra sua DM para receber o link, ou use /chave."))
            return
        await ctx.tick()

    # ------------------------------------------------------------------ changelog

    async def post_changelog(
        self,
        guild: Optional[discord.Guild],
        author: Union[discord.Member, discord.User],
        version: str,
        headline: str,
        notes: str,
        *,
        ping: bool,
    ) -> str:
        if guild is None:
            return _("Use no servidor.")
        channel = await self._channel(guild, "changelog_channel")
        if channel is None:
            return _("Canal de changelog nao configurado. Use `munayset autosetup`.")
        version = version.strip()
        title = f"MUNAY ADMIN {version}" + (f" - {headline.strip()}" if headline.strip() else "")
        embed = discord.Embed(
            title=title[:256],
            description=changelog_body(notes),
            colour=_EMBED_COLOR,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=_("Publicado por {author}").format(author=author.display_name))
        role = await self._role(guild, "update_role") if ping else None
        message = await self._send_with_persistent_view(
            channel.send,
            UpdatePingView(self),
            content=role.mention if role else None,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(roles=[role] if role else False),
        )
        await self.staff_log(
            guild,
            _("Changelog publicado"),
            f"{version} por {author.mention}: {message.jump_url}",
        )
        return _("Changelog publicado: {url}").format(url=message.jump_url)

    @app_commands.command(name="changelog", description="Publica uma atualizacao no #changelog")
    @app_commands.describe(ping="Mencionar o cargo Ping de Atualizacao (padrao: sim)")
    @app_commands.guild_only()
    async def changelog_slash(self, interaction: discord.Interaction, ping: bool = True) -> None:
        if not await self.is_staff(interaction.user):
            await interaction.response.send_message(
                _("So a equipe pode publicar changelog."), ephemeral=True
            )
            return
        await interaction.response.send_modal(ChangelogModal(self, ping))

    @commands.command(name="changelog")
    @commands.guild_only()
    async def changelog_prefix(self, ctx: commands.Context, version: str, *, notes: str) -> None:
        """Publica uma atualizacao no #changelog. Uma mudanca por linha.

        **Exemplo:** `[p]changelog v2.4.0 Novo comando fly` (quebre linhas para varias mudancas)
        """
        if not await self.is_staff(ctx.author):
            await ctx.send(_("So a equipe pode publicar changelog."))
            return
        await ctx.send(
            await self.post_changelog(ctx.guild, ctx.author, version, "", notes, ping=True)
        )

    async def toggle_update_ping(self, interaction: discord.Interaction) -> None:
        member, guild = interaction.user, interaction.guild
        role = await self._role(guild, "update_role") if guild else None
        if role is None or not isinstance(member, discord.Member):
            await interaction.response.send_message(_("Indisponivel agora."), ephemeral=True)
            return
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Opt-out de avisos de atualizacao")
                text = _("Voce nao vai mais ser avisado das atualizacoes.")
            else:
                await member.add_roles(role, reason="Opt-in de avisos de atualizacao")
                text = _("Pronto, voce vai ser avisado das proximas atualizacoes.")
        except discord.HTTPException as exc:
            log.warning("Update ping toggle failed for %s: %s", member.id, exc)
            text = _("Nao consegui alterar seu cargo agora. Avise a equipe.")
        await interaction.response.send_message(text, ephemeral=True)

    # ------------------------------------------------------------------ AI support

    @commands.Cog.listener()
    async def on_message_without_command(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not message.content.strip():
            return
        if not isinstance(message.channel, discord.TextChannel):
            return
        if not isinstance(message.author, discord.Member):
            return
        if await self.bot.cog_disabled_in_guild(self, message.guild):
            return
        channel = message.channel
        settings = await self.config.guild(message.guild).all()
        ticket = settings["tickets"].get(str(channel.id))
        if ticket is not None:
            await self._on_ticket_message(message, ticket)
        elif channel.id == settings["support_channel"] and settings["ai_support_channel"]:
            await self._answer_support_channel(message)

    async def _on_ticket_message(self, message: discord.Message, ticket: Dict[str, Any]) -> None:
        if message.author.id != ticket["owner"]:
            if not ticket.get("ai_paused") and await self.is_staff(message.author):
                # A human took over by talking: stop the AI for this ticket.
                await self._update_ticket(
                    message.channel, ai_paused=True, claimed_by=message.author.id
                )
                self._cancel_ai(message.channel.id)
            return
        if ticket.get("ai_paused"):
            return
        self._schedule_ai(message.channel, message.author, delay=_AI_DEBOUNCE)

    def _cancel_ai(self, channel_id: int) -> None:
        self._ai_rerun.discard(channel_id)
        pending = self._pending_ai.pop(channel_id, None)
        if pending is not None and channel_id not in self._ai_running:
            pending.cancel()

    def _schedule_ai(
        self, channel: discord.TextChannel, member: discord.Member, *, delay: float
    ) -> None:
        """Debounce bursts of messages into one answer per pause in the conversation.

        A message that arrives while an answer is being generated does not cancel it
        (the tokens are already spent); it queues one more answer right after.
        """
        if channel.id in self._ai_running:
            self._ai_rerun.add(channel.id)
            return
        previous = self._pending_ai.pop(channel.id, None)
        if previous is not None:
            previous.cancel()
        self._pending_ai[channel.id] = asyncio.create_task(
            self._answer_ticket(channel, member, delay)
        )

    async def _answer_ticket(
        self, channel: discord.TextChannel, member: discord.Member, delay: float
    ) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        self._ai_running.add(channel.id)
        try:
            await self._reply_in_ticket(channel, member)
        finally:
            self._ai_running.discard(channel.id)
            if self._pending_ai.get(channel.id) is asyncio.current_task():
                del self._pending_ai[channel.id]
        if channel.id in self._ai_rerun:
            self._ai_rerun.discard(channel.id)
            self._schedule_ai(channel, member, delay=_AI_DEBOUNCE)

    async def _reply_in_ticket(self, channel: discord.TextChannel, member: discord.Member) -> None:
        ticket = await self._ticket(channel)
        if ticket is None or ticket.get("ai_paused") or channel.id in self._closing:
            return
        if not await ai.is_available(channel.guild):
            return
        turns = []
        async for msg in channel.history(limit=_HISTORY_LIMIT, oldest_first=False):
            content = msg.content
            if msg.author.id == self.bot.user.id:
                if msg.embeds or not content:
                    continue
                turns.append({"bot": True, "content": content})
                continue
            staff = msg.author.id != ticket["owner"] and await self.is_staff(msg.author)
            turns.append(
                {
                    "bot": False,
                    "author": msg.author.display_name,
                    "staff": staff,
                    "content": content,
                }
            )
        turns.reverse()
        if ticket.get("problem"):
            turns.insert(
                0,
                {"bot": False, "author": member.display_name, "content": ticket["problem"]},
            )
        history = build_history(turns)
        if not history:
            return
        context = (
            f"[contexto] Ticket privado #{ticket['number']} no servidor {channel.guild.name}. "
            f"Cliente: {member.display_name} (id {member.id}). Hora "
            f"{datetime.now(timezone.utc).isoformat(timespec='minutes')} UTC."
        )
        history[0]["content"] = f"{context}\n\n{history[0]['content']}"
        async with channel.typing():
            answer = await self._run_ai(channel, member, history, ticket=ticket)
        latest = await self._ticket(channel)
        if not answer or latest is None:
            return
        if latest.get("ai_paused") and not latest.get("escalated"):
            # Staff claimed the ticket while the model was answering: drop the reply.
            return
        for page in list(pagify(answer, page_length=1990))[:3]:
            await channel.send(page, allowed_mentions=_NO_MENTIONS)

    async def _answer_support_channel(self, message: discord.Message) -> None:
        member = message.author
        if await self.is_staff(member) or not await ai.is_available(message.guild):
            return
        blocked = await self._role(message.guild, "blocked_role")
        if blocked is not None and blocked in member.roles:
            return
        context = (
            "[contexto] Mensagem publica no canal de suporte. Responda em poucas linhas e nunca "
            "mostre dados de licenca aqui. Para ver a propria chave ou licenca, o membro usa o "
            "comando /chave (resposta privada). Se o caso exigir a equipe, oriente a clicar em "
            "Abrir ticket abaixo. As ferramentas nao estao disponiveis neste canal."
        )
        history = [
            {
                "role": "user",
                "content": f"{context}\n\n[{member.display_name}] {message.content[:1500]}",
            }
        ]
        async with message.channel.typing():
            answer = await self._run_ai(message.channel, member, history, ticket=None)
        if not answer:
            return
        try:
            await self._send_with_persistent_view(
                message.reply,
                TicketPanelView(self),
                content=list(pagify(answer, page_length=1990))[0],
                mention_author=False,
                allowed_mentions=_NO_MENTIONS,
            )
        except discord.HTTPException:
            log.exception("Could not reply in the support channel")

    async def _run_ai(
        self,
        channel: discord.TextChannel,
        member: discord.Member,
        history: List[Dict[str, Any]],
        *,
        ticket: Optional[Dict[str, Any]],
    ) -> Optional[str]:
        extra = (await self.config.guild(channel.guild).extra_knowledge()).strip()
        system = SUPPORT_SYSTEM_PROMPT + (
            f"\n\nInformacoes adicionais da equipe:\n{extra}" if extra else ""
        )
        # Public channel: no tools, so license data can never be posted publicly.
        tools = SUPPORT_TOOLS if ticket is not None else None
        messages = list(history)
        for step in range(_AI_MAX_STEPS):
            try:
                response = await ai.complete(
                    messages=messages,
                    system=system,
                    guild=channel.guild,
                    user=member if step == 0 else None,
                    tools=tools,
                    max_tokens=1500,
                    respect_locale=False,
                )
            except ai.AIRateLimited:
                return None
            except ai.AIError as exc:
                log.warning("AI support reply failed in %s: %r", channel.id, exc)
                if ticket is not None:
                    return _(
                        "O atendente virtual esta indisponivel agora. Clique em **Falar com a "
                        "equipe** para chamar uma pessoa."
                    )
                return None
            calls = response.tool_calls
            if response.stop_reason != "tool_use" or not calls:
                return response.text or None
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for call in calls:
                output, is_error = await self._run_tool(channel, member, ticket, call)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call["id"],
                        "content": output,
                        "is_error": is_error,
                    }
                )
            messages.append({"role": "user", "content": results})
        return _("Vou chamar a equipe para continuar este atendimento.")

    async def _run_tool(
        self,
        channel: discord.TextChannel,
        member: discord.Member,
        ticket: Optional[Dict[str, Any]],
        call: Dict[str, Any],
    ) -> Tuple[str, bool]:
        name = call.get("name")
        args = call.get("input") if isinstance(call.get("input"), dict) else {}
        if name == "minhas_licencas":
            api = await self._api()
            if api is None:
                return "Consulta de licencas indisponivel no momento.", True
            try:
                return licenses_summary(await api.licenses(member.id)), False
            except MunayAPIError as exc:
                return f"Falha ao consultar licencas: {exc}", True
        if name == "chamar_equipe" and ticket is not None:
            await self.escalate_ticket(channel, ticket, str(args.get("resumo") or "")[:400])
            return "Equipe chamada; o atendimento automatico foi pausado neste ticket.", False
        return f"Ferramenta {name!r} indisponivel aqui.", True

    # ------------------------------------------------------------------ staff commands

    @commands.hybrid_group(name="munay")
    @commands.guild_only()
    @_store_only()
    @commands.admin_or_permissions(manage_messages=True)
    async def munay(self, ctx: commands.Context) -> None:
        """Ferramentas da equipe MUNAY ADMIN."""

    @munay.command(name="status")
    async def munay_status(self, ctx: commands.Context) -> None:
        """Mostra a configuracao e o estado da sincronizacao de compras."""
        await _defer(ctx)
        conf = await self.config.guild(ctx.guild).all()
        api = await self._api()
        state = self.consumer_state

        def ref(value: int, prefix: str) -> str:
            return f"{prefix}{value}" if value else "(nao definido)"

        last = state.get("last_poll")
        polled = datetime.fromtimestamp(last, timezone.utc).isoformat() if last else "-"
        guild_id = await self.config.guild_id() or os.environ.get("MUNAY_GUILD_ID")
        text = "\n".join(
            [
                f"guild munay      : {guild_id or '(nao definido)'}",
                f"suporte          : {ref(conf['support_channel'], '#')}",
                f"logs             : {ref(conf['log_channel'], '#')}",
                f"changelog        : {ref(conf['changelog_channel'], '#')}",
                f"cargo cliente    : {ref(conf['client_role'], '@')}",
                f"cargo bloqueado  : {ref(conf['blocked_role'], '@')}",
                f"cargo avisos     : {ref(conf['update_role'], '@')}",
                f"cargo chamado    : {ref(conf['ping_role'], '@')}",
                f"cargos equipe    : {len(conf['staff_roles'])}",
                f"tickets abertos  : {len(conf['tickets'])}",
                f"IA no #suporte   : {conf['ai_support_channel']}",
                f"IA nos tickets   : {conf['ai_tickets']}",
                f"IA disponivel    : {await ai.is_available(ctx.guild)}",
                f"API Munay        : {'configurada' if api else 'SEM TOKEN'}",
                f"cursor outbox    : {state.get('cursor')}",
                f"ultimo poll      : {polled}",
                f"ultimo erro      : {state.get('error') or '-'}",
            ]
        )
        await ctx.send(box(text, lang="ini"), ephemeral=True)

    @munay.command(name="painel")
    async def munay_panel(self, ctx: commands.Context) -> None:
        """(Re)publica o botao de abrir ticket no canal de suporte."""
        await _defer(ctx)
        message = await self.post_panel(ctx.guild)
        if message is None:
            await ctx.send(_("Canal de suporte nao configurado. Use `munayset autosetup`."))
            return
        await ctx.send(_("Painel publicado: {url}").format(url=message.jump_url), ephemeral=True)

    @munay.command(name="sync")
    async def munay_sync(self, ctx: commands.Context) -> None:
        """Da o cargo Cliente a todo membro vinculado com licenca ativa."""
        await _defer(ctx)
        api = await self._api()
        if api is None:
            await ctx.send(_("API Munay sem token configurado."))
            return
        async with ctx.typing():
            try:
                checked, granted = await self.reconcile_roles(ctx.guild, api)
            except MunayAPIError as exc:
                await ctx.send(_("Falha na API Munay: {error}").format(error=exc))
                return
        await ctx.send(
            _("{checked} clientes verificados, {granted} cargos dados.").format(
                checked=checked, granted=granted
            )
        )

    @munay.command(name="licencas")
    @app_commands.describe(member="Membro a consultar")
    async def munay_licenses(self, ctx: commands.Context, member: discord.Member) -> None:
        """Mostra as licencas de um membro (sem a chave completa)."""
        await _defer(ctx)
        api = await self._api()
        if api is None:
            await ctx.send(_("API Munay sem token configurado."))
            return
        try:
            licenses = await api.licenses(member.id)
        except MunayAPIError as exc:
            await ctx.send(_("Falha na API Munay: {error}").format(error=exc))
            return
        embed = discord.Embed(
            title=_("Licencas de {member}").format(member=member.display_name),
            description=licenses_summary(licenses),
            colour=_EMBED_COLOR,
        )
        if ctx.interaction is not None:
            await ctx.send(embed=embed, ephemeral=True)
            return
        # Prefix invocation would post in the channel; keep license data private.
        try:
            await ctx.author.send(embed=embed)
        except discord.HTTPException:
            await ctx.send(_("Abra sua DM ou use /munay licencas."))
            return
        await ctx.tick()

    @munay.command(name="novachave")
    @commands.admin_or_permissions(manage_guild=True)
    @app_commands.describe(
        member="Dono da licenca", license_id="Numero da licenca (veja em /munay licencas)"
    )
    async def munay_rekey(
        self, ctx: commands.Context, member: discord.Member, license_id: int
    ) -> None:
        """Gera chave nova para a licenca (a antiga para de funcionar) e envia na DM do dono.

        O token do bot precisa do escopo `licenses:write` no Worker (alem de `bot`).
        """
        await _defer(ctx)
        api = await self._api()
        if api is None:
            await ctx.send(_("API Munay sem token configurado."))
            return
        try:
            owned = {int(lic["id"]) for lic in await api.licenses(member.id)}
        except MunayAPIError as exc:
            await ctx.send(_("Falha na API Munay: {error}").format(error=exc))
            return
        if license_id not in owned:
            await ctx.send(
                _("A licenca #{id} nao pertence a {member}.").format(
                    id=license_id, member=member.display_name
                ),
                ephemeral=True,
            )
            return
        try:
            result = await api.rekey(license_id, actor=f"discord:{ctx.author.id}")
        except MunayAPIError as exc:
            await ctx.send(_("Falha na API Munay: {error}").format(error=exc))
            return
        key = str(result.get("key") or "")
        embed = discord.Embed(
            title=_("Nova chave MUNAY ADMIN"),
            description=_(
                "A equipe gerou uma chave nova para a sua licenca #{id}. A chave antiga parou "
                "de funcionar.\n\n||{key}||\n\nNao compartilhe esta chave."
            ).format(id=license_id, key=key),
            colour=discord.Colour.green(),
        )
        try:
            await member.send(embed=embed)
            delivered = True
        except discord.HTTPException:
            delivered = False
        await self.staff_log(
            ctx.guild,
            _("Chave regenerada"),
            f"Licenca #{license_id} de {member.mention} por {ctx.author.mention}. "
            f"DM: {'entregue' if delivered else 'falhou - o membro deve usar /chave'}",
            colour=discord.Colour.orange(),
        )
        await ctx.send(
            _("Chave nova gerada. DM {state}.").format(
                state=_("entregue") if delivered else _("falhou (o membro pode usar /chave)")
            ),
            ephemeral=True,
        )

    @munay.command(name="fechar")
    async def munay_close(self, ctx: commands.Context) -> None:
        """Fecha o ticket deste canal, com transcricao no log."""
        ticket = await self._ticket(ctx.channel)
        if ticket is None:
            await ctx.send(_("Este canal nao e um ticket."), ephemeral=True)
            return
        if ctx.channel.id in self._closing:
            await ctx.send(_("Este ticket ja esta sendo fechado."), ephemeral=True)
            return
        self._closing.add(ctx.channel.id)
        await ctx.send(_("Ticket encerrado. Este canal sera apagado em 5 segundos."))
        await self._finish_ticket(ctx.channel, ticket, ctx.author)

    # ------------------------------------------------------------------ configuration

    @commands.group(name="munayset")
    @commands.guild_only()
    @commands.admin_or_permissions(manage_guild=True)
    async def munayset(self, ctx: commands.Context) -> None:
        """Configuracao do modulo MUNAY ADMIN."""

    @munayset.command(name="autosetup")
    async def munayset_autosetup(self, ctx: commands.Context) -> None:
        """Liga canais e cargos pelo nome e publica o painel neste servidor (a loja)."""
        store = await self.munay_guild()
        if store is None:
            if not await self.bot.is_owner(ctx.author):
                await ctx.send(_("So o dono do bot define o servidor da loja (`munayset loja`)."))
                return
            await self.config.guild_id.set(ctx.guild.id)
        elif store.id != ctx.guild.id:
            await ctx.send(_("Este servidor nao e o servidor da loja."))
            return
        report = await self.autosetup(ctx.guild)
        panel = await self.post_panel(ctx.guild)
        report.append(f"painel: {panel.jump_url if panel else '(sem canal de suporte)'}")
        await ctx.send(box("\n".join(report), lang="ini"))

    @munayset.command(name="loja")
    @commands.is_owner()
    async def munayset_store(self, ctx: commands.Context) -> None:
        """Define este servidor como o servidor da loja (cargos, logs e compras)."""
        await self.config.guild_id.set(ctx.guild.id)
        await ctx.tick()

    @munayset.command(name="ai")
    @_store_only()
    async def munayset_ai(self, ctx: commands.Context, where: str, enabled: bool) -> None:
        """Liga ou desliga a IA: `suporte` (canal publico) ou `tickets`."""
        key = {"suporte": "ai_support_channel", "tickets": "ai_tickets"}.get(where.lower())
        if key is None:
            await ctx.send(_("Use `suporte` ou `tickets`."))
            return
        await self.config.guild(ctx.guild).get_attr(key).set(enabled)
        await ctx.tick()

    @munayset.command(name="conhecimento")
    @_store_only()
    async def munayset_knowledge(self, ctx: commands.Context, *, text: str = "") -> None:
        """Define informacoes extras para a IA (precos, avisos, FAQ). Vazio limpa."""
        await self.config.guild(ctx.guild).extra_knowledge.set(text.strip()[:6000])
        await ctx.tick()

    @munayset.command(name="entregadm")
    @commands.is_owner()
    async def munayset_deliver(self, ctx: commands.Context, enabled: bool) -> None:
        """Envia (ou nao) o link da chave na DM quando a compra e aprovada."""
        await self.config.deliver_claim_links.set(enabled)
        await ctx.tick()

    @munayset.command(name="removercargo")
    @commands.is_owner()
    async def munayset_remove_role(self, ctx: commands.Context, enabled: bool) -> None:
        """Remove (ou nao) o cargo Cliente quando nao restar licenca ativa."""
        await self.config.remove_role_on_expire.set(enabled)
        await ctx.tick()
