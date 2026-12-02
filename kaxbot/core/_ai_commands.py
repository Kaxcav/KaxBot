from __future__ import annotations

from typing import Optional

import discord

from . import ai, commands
from .i18n import Translator, cog_i18n
from .utils.chat_formatting import box, humanize_number, inline, pagify

_ = Translator("AISettings", __file__)


@cog_i18n(_)
class AISettings(commands.Cog):
    """Configure the shared AI (LLM) layer used by AI-powered cogs."""

    async def kax_delete_data_for_user(self, **kwargs):
        """Nothing to delete: the AI layer stores only per-guild token totals."""
        return

    @commands.group(name="aiset")
    async def aiset(self, ctx: commands.Context):
        """Manage AI features, models, budgets and rate limits."""

    @aiset.command(name="status")
    async def aiset_status(self, ctx: commands.Context):
        """Show whether AI is available here and today's token usage."""
        available = await ai.is_available(ctx.guild)
        enabled = await ai.is_enabled()
        lines = [
            _("Available here: {value}").format(value=_("yes") if available else _("no")),
            _("Enabled bot-wide: {value}").format(value=_("yes") if enabled else _("no")),
        ]
        if ctx.guild is not None:
            guild_enabled = await ai.is_guild_enabled(ctx.guild)
            lines.append(
                _("Enabled in this server: {value}").format(
                    value=_("yes") if guild_enabled else _("no")
                )
            )
        setting = await ai.get_provider_name()
        active = await ai.get_active_provider_name()
        lines.append(
            _("Provider: {active} (setting: {setting})").format(
                active=active or _("none, no API key"), setting=setting
            )
        )
        for tier in ai.TIERS:
            lines.append(
                _("Model ({tier}): {model}, effort {effort}").format(
                    tier=tier, model=await ai.get_model(tier), effort=await ai.get_effort(tier)
                )
            )
        usage = await ai.get_usage(ctx.guild)
        budget = await ai.get_guild_budget(ctx.guild)
        lines.append(
            _("Tokens today: {used} of {budget} ({requests} requests)").format(
                used=humanize_number(usage["total"]),
                budget=humanize_number(budget) if budget else _("unlimited"),
                requests=humanize_number(usage["requests"]),
            )
        )
        limits = await ai.get_rate_limit()
        if limits["calls"]:
            lines.append(
                _("Per-user limit: {calls} requests every {per} seconds").format(**limits)
            )
        else:
            lines.append(_("Per-user limit: off"))
        await ctx.send(box("\n".join(lines)))

    @aiset.command(name="toggle")
    @commands.is_owner()
    async def aiset_toggle(self, ctx: commands.Context, enabled: Optional[bool] = None):
        """Enable or disable AI features bot-wide."""
        if enabled is None:
            enabled = not await ai.is_enabled()
        await ai.set_enabled(enabled)
        if enabled:
            await ctx.send(_("AI features are now enabled bot-wide."))
        else:
            await ctx.send(_("AI features are now disabled bot-wide."))

    @aiset.command(name="provider")
    @commands.is_owner()
    async def aiset_provider(self, ctx: commands.Context, provider: str):
        """Choose the AI provider: `auto`, `anthropic` or `gemini`.

        `auto` uses Anthropic when its key is set and Gemini otherwise.
        Keys come from `[p]set api anthropic api_key,<key>` / `[p]set api gemini api_key,<key>`
        or the `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` environment variables.
        """
        provider = provider.lower()
        try:
            await ai.set_provider_name(provider)
        except ValueError:
            return await ctx.send(_("The provider must be `auto`, `anthropic` or `gemini`."))
        active = await ai.get_active_provider_name()
        if active is None:
            await ctx.send(
                _("Provider set to {provider}, but no matching API key is configured yet.").format(
                    provider=inline(provider)
                )
            )
        else:
            await ctx.send(
                _("Provider set to {provider}. Requests now go to {active}.").format(
                    provider=inline(provider), active=inline(active)
                )
            )

    @aiset.command(name="model")
    @commands.is_owner()
    async def aiset_model(self, ctx: commands.Context, tier: str, model: Optional[str] = None):
        """Set the model for a tier (`default` or `fast`). Omit the model to reset it.

        Models starting with `claude-` are saved for Anthropic and `gemini-` for Gemini.
        Other names, and resets, apply to the active provider.

        **Examples:**
        - `[p]aiset model default claude-opus-5-5`
        - `[p]aiset model default gemini-3.1-pro-preview`
        - `[p]aiset model fast`
        """
        tier = tier.lower()
        if tier not in ai.TIERS:
            return await ctx.send(_("The tier must be `default` or `fast`."))
        provider = None
        if model is not None:
            if model.startswith("claude-"):
                provider = "anthropic"
            elif model.startswith("gemini-"):
                provider = "gemini"
        await ai.set_model(tier, model, provider)
        await ctx.send(
            _("Model for {tier} is now {model}.").format(
                tier=inline(tier), model=inline(await ai.get_model(tier, provider))
            )
        )

    @aiset.command(name="effort")
    @commands.is_owner()
    async def aiset_effort(self, ctx: commands.Context, tier: str, effort: Optional[str] = None):
        """Set the effort for a tier: `low`, `medium`, `high`, `xhigh` or `max`.

        Higher effort thinks longer and costs more tokens. Omit it to reset.
        """
        tier = tier.lower()
        if tier not in ai.TIERS:
            return await ctx.send(_("The tier must be `default` or `fast`."))
        if effort is not None:
            effort = effort.lower()
            if effort not in ai.EFFORT_LEVELS:
                return await ctx.send(
                    _("The effort must be one of: {levels}.").format(
                        levels=", ".join(ai.EFFORT_LEVELS)
                    )
                )
        await ai.set_effort(tier, effort)
        await ctx.send(
            _("Effort for {tier} is now {effort}.").format(
                tier=inline(tier), effort=inline(await ai.get_effort(tier))
            )
        )

    @aiset.command(name="ratelimit")
    @commands.is_owner()
    async def aiset_ratelimit(self, ctx: commands.Context, calls: int, per: int = 60):
        """Limit each user to `<calls>` AI requests every `[per]` seconds. 0 turns it off."""
        if calls < 0 or per <= 0:
            return await ctx.send(_("Use a call count of 0 or more and a window above 0."))
        await ai.set_rate_limit(calls, per)
        if calls:
            await ctx.send(
                _("Users can now make {calls} AI requests every {per} seconds.").format(
                    calls=calls, per=per
                )
            )
        else:
            await ctx.send(_("The per-user AI rate limit is now off."))

    @aiset.command(name="budget")
    @commands.is_owner()
    async def aiset_budget(
        self, ctx: commands.Context, tokens: int, server: Optional[discord.Guild] = None
    ):
        """Set the daily token budget for a server (current one by default). 0 means unlimited.

        Used in DMs without a server, it sets the budget shared by all DM conversations.
        """
        if tokens < 0:
            return await ctx.send(_("The budget cannot be negative."))
        target = server or ctx.guild
        await ai.set_guild_budget(target, tokens)
        where = target.name if target is not None else _("direct messages")
        if tokens:
            await ctx.send(
                _("Daily AI budget for {where} is now {tokens} tokens.").format(
                    where=where, tokens=humanize_number(tokens)
                )
            )
        else:
            await ctx.send(_("Daily AI budget for {where} is now unlimited.").format(where=where))

    @aiset.command(name="server", aliases=["guild"])
    @commands.guild_only()
    @commands.admin_or_permissions(manage_guild=True)
    async def aiset_server(self, ctx: commands.Context, enabled: Optional[bool] = None):
        """Enable or disable AI features in this server."""
        if enabled is None:
            enabled = not await ai.is_guild_enabled(ctx.guild)
        await ai.set_guild_enabled(ctx.guild, enabled)
        if enabled:
            await ctx.send(_("AI features are now enabled in this server."))
        else:
            await ctx.send(_("AI features are now disabled in this server."))

    @aiset.command(name="test")
    @commands.is_owner()
    async def aiset_test(self, ctx: commands.Context, *, prompt: Optional[str] = None):
        """Send one request to check that the API key and model work."""
        prompt = prompt or "Reply with one short sentence confirming you are reachable."
        async with ctx.typing():
            try:
                response = await ai.complete(
                    prompt, guild=ctx.guild, user=ctx.author, max_tokens=512, enforce_limits=False
                )
            except ai.AIError as exc:
                return await ctx.send(
                    _("The test failed: {reason}").format(
                        reason=inline(str(exc) or type(exc).__name__)
                    )
                )
        footer = _("{model}, {tokens} tokens").format(
            model=response.model, tokens=humanize_number(response.usage.total_tokens)
        )
        for page in pagify(f"{response.text}\n\n-# {footer}"):
            await ctx.send(page)
