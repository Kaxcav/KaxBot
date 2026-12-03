"""Persistent Discord UI for the Munay cog.

Every view here uses fixed ``custom_id`` values and ``timeout=None`` so it keeps
working across restarts once :meth:`discord.Client.add_view` registers it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from kaxbot.core.i18n import Translator

if TYPE_CHECKING:
    from .munay import Munay

_ = Translator("Munay", __file__)

OPEN_TICKET_ID = "munay:ticket:open"
CLAIM_TICKET_ID = "munay:ticket:claim"
HUMAN_TICKET_ID = "munay:ticket:human"
CLOSE_TICKET_ID = "munay:ticket:close"
TOGGLE_UPDATES_ID = "munay:updates:toggle"


class OpenTicketModal(discord.ui.Modal):
    def __init__(self, cog: "Munay") -> None:
        super().__init__(title=_("Abrir ticket de suporte"), timeout=600)
        self.cog = cog
        self.problem = discord.ui.TextInput(
            label=_("Qual e o problema?"),
            style=discord.TextStyle.paragraph,
            placeholder=_(
                "Ex.: paguei via Pix e nao recebi a chave; erro BIND_MISMATCH no loader"
            ),
            min_length=5,
            max_length=1000,
        )
        self.add_item(self.problem)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.open_ticket(interaction, str(self.problem.value))


class TicketPanelView(discord.ui.View):
    """The "open ticket" button posted in #suporte."""

    def __init__(self, cog: "Munay") -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.open_button.label = _("Abrir ticket")

    @discord.ui.button(style=discord.ButtonStyle.primary, custom_id=OPEN_TICKET_ID)
    async def open_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        refusal = await self.cog.ticket_refusal(interaction)
        if refusal:
            await interaction.response.send_message(refusal, ephemeral=True)
            return
        await interaction.response.send_modal(OpenTicketModal(self.cog))


class TicketControlView(discord.ui.View):
    """Buttons pinned at the top of every ticket channel."""

    def __init__(self, cog: "Munay") -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.claim_button.label = _("Assumir (equipe)")
        self.human_button.label = _("Falar com a equipe")
        self.close_button.label = _("Fechar ticket")

    @discord.ui.button(style=discord.ButtonStyle.success, custom_id=CLAIM_TICKET_ID)
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.claim_ticket(interaction)

    @discord.ui.button(style=discord.ButtonStyle.secondary, custom_id=HUMAN_TICKET_ID)
    async def human_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.request_human(interaction)

    @discord.ui.button(style=discord.ButtonStyle.danger, custom_id=CLOSE_TICKET_ID)
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.close_ticket(interaction)


class UpdatePingView(discord.ui.View):
    """Opt in or out of the update ping role under each changelog post."""

    def __init__(self, cog: "Munay") -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.toggle_button.label = _("Receber / parar avisos de atualizacao")

    @discord.ui.button(style=discord.ButtonStyle.secondary, custom_id=TOGGLE_UPDATES_ID)
    async def toggle_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.toggle_update_ping(interaction)


class ChangelogModal(discord.ui.Modal):
    def __init__(self, cog: "Munay", ping: bool) -> None:
        super().__init__(title=_("Publicar changelog"), timeout=900)
        self.cog = cog
        self.ping = ping
        self.version = discord.ui.TextInput(label=_("Versao"), placeholder="v2.4.0", max_length=32)
        self.headline = discord.ui.TextInput(
            label=_("Titulo"),
            placeholder=_("Novos comandos e correcoes"),
            max_length=100,
            required=False,
        )
        self.notes = discord.ui.TextInput(
            label=_("Mudancas (uma por linha)"),
            style=discord.TextStyle.paragraph,
            max_length=3800,
        )
        for item in (self.version, self.headline, self.notes):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        message = await self.cog.post_changelog(
            interaction.guild,
            interaction.user,
            str(self.version.value),
            str(self.headline.value or ""),
            str(self.notes.value),
            ping=self.ping,
        )
        await interaction.followup.send(message, ephemeral=True)
