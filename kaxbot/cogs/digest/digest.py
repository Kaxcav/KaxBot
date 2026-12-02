from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple, Union

import discord

from kaxbot.core import Config, ai, app_commands, commands
from kaxbot.core.bot import KaxBot
from kaxbot.core.i18n import Translator, cog_i18n, set_contextual_locales_from_guild
from kaxbot.core.utils.chat_formatting import box, humanize_list, humanize_number

from .core import (
    TLDR_CHAR_BUDGET,
    TLDR_MAX_MESSAGES,
    TLDR_MIN_MESSAGES,
    TLDR_SYSTEM_PROMPT,
    WEEKLY_CHAR_BUDGET,
    WEEKLY_MAX_CHANNELS,
    WEEKLY_MIN_CHANNEL_BUDGET,
    WEEKLY_MIN_MESSAGES,
    WEEKLY_SCAN_LIMIT,
    WEEKLY_SYSTEM_PROMPT,
    ChannelActivity,
    TranscriptLine,
    WeeklyStats,
    allocate_budget,
    fit_lines,
    message_to_line,
    next_run_after,
    parse_weekday,
    parse_window,
    render_transcript,
    truncate,
)

_ = Translator("Digest", __file__)

log = logging.getLogger("kaxbot.cogs.digest")

SummarisableChannel = Union[discord.TextChannel, discord.VoiceChannel, discord.Thread]

#: How often the scheduler looks for due weekly digests.
SCHEDULER_INTERVAL = 300
#: Retry delay after a transient provider error, and how long to keep retrying.
RETRY_DELAY = 3600
GIVE_UP_AFTER = timedelta(hours=12)

EMBED_DESCRIPTION_LIMIT = 4000


def _weekday_names() -> List[str]:
    return [
        _("Monday"),
        _("Tuesday"),
        _("Wednesday"),
        _("Thursday"),
        _("Friday"),
        _("Saturday"),
        _("Sunday"),
    ]


def _utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _readable(channel: discord.abc.GuildChannel, member: discord.Member) -> bool:
    perms = channel.permissions_for(member)
    return perms.view_channel and perms.read_message_history


@cog_i18n(_)
class Digest(commands.Cog):
    """AI conversation summaries: `/tldr` on demand and an automatic weekly server digest.

    Both features use the shared AI layer, so they follow `[p]aiset` (provider,
    model, per-server token budget and per-user rate limit).
    """

    default_guild: Dict[str, Any] = {
        "enabled": False,
        "channel": None,
        "weekday": 0,
        "hour": 18,
        # Schedule is computed from max(anchor, last_run): changing the schedule
        # or enabling the digest never fires one immediately.
        "anchor": 0.0,
        "last_run": 0.0,
        "excluded_channels": [],
        "included_channels": [],
    }

    def __init__(self, bot: KaxBot):
        super().__init__()
        self.bot = bot
        self.config = Config.get_conf(self, identifier=0x4B415844, force_registration=True)
        self.config.register_guild(**self.default_guild)
        self._scheduler_task: Optional[asyncio.Task] = None
        self._retry_at: Dict[int, float] = {}
        self._in_progress: set = set()

    async def kax_delete_data_for_user(self, **kwargs):
        """Nothing to delete: transcripts are never stored, only per-server settings."""
        return

    async def cog_load(self) -> None:
        self._scheduler_task = asyncio.create_task(self._scheduler())

    async def cog_unload(self) -> None:
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()

    # ------------------------------------------------------------------- /tldr

    @commands.hybrid_command(name="tldr")
    @commands.guild_only()
    @commands.cooldown(1, 30, commands.BucketType.user)
    @app_commands.describe(
        channel="Channel or thread to summarise (defaults to this one)",
        window="How far back: a message count (e.g. 200) or a duration (e.g. 3h, 2d)",
    )
    async def tldr(
        self,
        ctx: commands.Context,
        channel: Optional[SummarisableChannel] = None,
        *,
        window: Optional[str] = None,
    ):
        """Summarise the recent conversation in a channel with AI.

        `[window]` is either a message count (5 to 500, default 100) or a
        duration of up to 7 days, like `3h` or `2d`.

        Slash command answers are only visible to you. With the prefix command,
        summaries of another channel are sent to you by DM.

        **Examples:**
        - `[p]tldr` - the last 100 messages here.
        - `[p]tldr 300` - the last 300 messages here.
        - `[p]tldr #general 6h` - the last 6 hours of #general.
        """
        target = channel or ctx.channel
        try:
            parsed = parse_window(window)
        except ValueError:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send(
                _(
                    "`{window}` is not a valid window. Use a message count from {min} to {max} "
                    "or a duration of up to 7 days, like `3h` or `2d`."
                ).format(window=window, min=TLDR_MIN_MESSAGES, max=TLDR_MAX_MESSAGES),
                ephemeral=True,
            )

        error = await self._check_tldr_target(ctx, target)
        if error:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send(error, ephemeral=True)

        via_dm = ctx.interaction is None and target.id != ctx.channel.id
        async with ctx.typing(ephemeral=True):
            before = ctx.message if ctx.interaction is None and target == ctx.channel else None
            lines = await self._collect_tldr(target, parsed, before=before)
            if len(lines) < TLDR_MIN_MESSAGES:
                ctx.command.reset_cooldown(ctx)
                return await ctx.send(
                    _("There are not enough messages in that window to summarise."),
                    ephemeral=True,
                )
            try:
                response = await ai.complete(
                    self._tldr_prompt(target, lines),
                    system=TLDR_SYSTEM_PROMPT,
                    guild=ctx.guild,
                    user=ctx.author,
                    max_tokens=1200,
                )
            except ai.AIError as exc:
                return await ctx.send(exc.user_message(), ephemeral=True)

        embed = discord.Embed(
            title=_("TL;DR: #{channel}").format(channel=target.name),
            description=truncate(response.text, EMBED_DESCRIPTION_LIMIT),
            colour=await ctx.embed_colour(),
            timestamp=discord.utils.snowflake_time(lines[-1].message_id),
        )
        embed.add_field(
            name=_("Start of the conversation"),
            value=_("[Jump to message]({url})").format(
                url=f"https://discord.com/channels/{ctx.guild.id}/{target.id}/"
                f"{lines[0].message_id}"
            ),
        )
        embed.set_footer(
            text=_("Summary of {count} messages, AI-generated and may be inaccurate").format(
                count=humanize_number(len(lines))
            )
        )

        if via_dm:
            try:
                await ctx.author.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                return await ctx.send(
                    _("I couldn't DM you the summary. Enable DMs from this server and try again.")
                )
            return await ctx.tick()
        await ctx.send(
            embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )

    async def _check_tldr_target(
        self, ctx: commands.Context, target: discord.abc.GuildChannel
    ) -> Optional[str]:
        if not await ai.is_available(ctx.guild):
            return _("AI features are not available in this server.")
        if not _readable(target, ctx.author):
            return _("You can't read the message history of that channel.")
        if not _readable(target, ctx.guild.me):
            return _("I can't read the message history of that channel.")
        if (
            ctx.interaction is None
            and target.id == ctx.channel.id
            and not ctx.channel.permissions_for(ctx.guild.me).embed_links
        ):
            return _("I need the Embed Links permission here.")
        return None

    async def _collect_tldr(
        self,
        channel: SummarisableChannel,
        window: Union[int, timedelta],
        *,
        before: Optional[discord.abc.Snowflake] = None,
    ) -> List[TranscriptLine]:
        if isinstance(window, int):
            history = channel.history(limit=window, before=before)
        else:
            history = channel.history(
                limit=TLDR_MAX_MESSAGES,
                before=before,
                after=discord.utils.utcnow() - window,
                oldest_first=False,
            )
        lines: List[TranscriptLine] = []
        async for message in history:
            if message.author.id == self.bot.user.id:
                continue
            line = message_to_line(message)
            if line is not None:
                lines.append(line)
        lines.reverse()
        return fit_lines(lines, TLDR_CHAR_BUDGET)

    @staticmethod
    def _tldr_prompt(channel: SummarisableChannel, lines: List[TranscriptLine]) -> str:
        first = discord.utils.snowflake_time(lines[0].message_id)
        last = discord.utils.snowflake_time(lines[-1].message_id)
        return (
            f"Channel: #{channel.name}\n"
            f"Messages: {len(lines)}, from {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC\n"
            f"<transcript>\n{render_transcript(lines)}\n</transcript>"
        )

    # ------------------------------------------------------------------- weekly digest

    async def _scheduler(self) -> None:
        await self.bot.wait_until_kax_ready()
        while True:
            try:
                await self._run_due_digests()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Weekly digest scheduler iteration failed")
            await asyncio.sleep(SCHEDULER_INTERVAL)

    @staticmethod
    def next_run(settings: Dict[str, Any]) -> datetime:
        """When the next weekly digest is due for a guild's settings."""
        after = _utc(max(settings["anchor"], settings["last_run"]))
        return next_run_after(after, settings["weekday"], settings["hour"])

    async def _run_due_digests(self) -> None:
        now = discord.utils.utcnow()
        for guild_id, settings in (await self.config.all_guilds()).items():
            if not settings.get("enabled") or not settings.get("channel"):
                continue
            if guild_id in self._in_progress or self._retry_at.get(guild_id, 0) > time.time():
                continue
            due = self.next_run(settings)
            if now < due:
                continue
            guild = self.bot.get_guild(guild_id)
            if guild is None or guild.unavailable:
                continue
            if await self.bot.cog_disabled_in_guild(self, guild):
                continue
            self._in_progress.add(guild_id)
            try:
                await self._post_weekly(guild, settings, due)
            finally:
                self._in_progress.discard(guild_id)

    async def _post_weekly(self, guild: discord.Guild, settings: Dict[str, Any], due: datetime):
        conf = self.config.guild(guild)
        now = discord.utils.utcnow()
        channel = guild.get_channel(settings["channel"])
        perms = channel.permissions_for(guild.me) if channel is not None else None
        if perms is None or not (perms.send_messages and perms.embed_links):
            log.warning(
                "Skipping weekly digest in guild %s: channel %s missing or not writable",
                guild.id,
                settings["channel"],
            )
            await conf.last_run.set(now.timestamp())
            return

        await set_contextual_locales_from_guild(self.bot, guild)
        try:
            embed = await self.build_weekly_digest(guild, settings, end=now, location=channel)
        except ai.AIProviderError as exc:
            if now - due < GIVE_UP_AFTER:
                log.warning("Weekly digest for guild %s failed, retrying later: %s", guild.id, exc)
                self._retry_at[guild.id] = time.time() + RETRY_DELAY
                return
            log.error("Weekly digest for guild %s failed, skipping this week: %s", guild.id, exc)
            embed = None
        except ai.AIError as exc:
            log.warning("Weekly digest for guild %s skipped: %r", guild.id, exc)
            embed = None

        self._retry_at.pop(guild.id, None)
        if embed is not None:
            try:
                await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                log.exception("Could not post the weekly digest in guild %s", guild.id)
        await conf.last_run.set(now.timestamp())

    async def build_weekly_digest(
        self,
        guild: discord.Guild,
        settings: Dict[str, Any],
        *,
        end: datetime,
        location: discord.abc.Messageable,
        user: Optional[discord.abc.User] = None,
    ) -> Optional[discord.Embed]:
        """Build the weekly digest embed for the 7 days before ``end``.

        Returns ``None`` when the week was too quiet to summarise.

        Raises
        ------
        kaxbot.core.ai.AIError
            When the AI request fails or is not allowed.
        """
        start = end - timedelta(days=7)
        stats = await self._collect_week(guild, settings, start, end)
        if stats.total_messages < WEEKLY_MIN_MESSAGES:
            return None

        response = await ai.complete(
            self._weekly_prompt(guild, stats, start, end),
            system=WEEKLY_SYSTEM_PROMPT,
            guild=guild,
            user=user,
            max_tokens=2048,
        )

        embed = discord.Embed(
            title=_("Weekly digest: {guild}").format(guild=guild.name),
            description=truncate(response.text, EMBED_DESCRIPTION_LIMIT),
            colour=await self.bot.get_embed_color(location),
            timestamp=end,
        )
        embed.add_field(name=_("Messages"), value=humanize_number(stats.total_messages))
        embed.add_field(name=_("Active members"), value=humanize_number(stats.active_members))
        if stats.new_members:
            embed.add_field(name=_("New members"), value=humanize_number(stats.new_members))
        top_channels = stats.top_channels()
        if top_channels:
            embed.add_field(
                name=_("Busiest channels"),
                value="\n".join(
                    f"<#{c.channel_id}>: {humanize_number(c.message_count)}" for c in top_channels
                ),
                inline=False,
            )
        top_authors = stats.top_authors()
        if top_authors:
            embed.add_field(
                name=_("Most active members"),
                value="\n".join(
                    f"<@{user_id}>: {humanize_number(count)}" for user_id, count in top_authors
                ),
                inline=False,
            )
        embed.set_footer(
            text=_("{start} to {end} (UTC), AI-generated and may be inaccurate").format(
                start=f"{start:%Y-%m-%d}", end=f"{end:%Y-%m-%d}"
            )
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        return embed

    def _digest_channels(
        self, guild: discord.Guild, settings: Dict[str, Any], start: datetime
    ) -> List[SummarisableChannel]:
        """Channels the digest may read: public ones plus opted-in private ones.

        The digest is posted where many people can read it, so channels that
        ``@everyone`` cannot read, NSFW channels and private threads are left
        out unless an admin includes them with ``[p]digestset include``.
        """
        excluded = set(settings["excluded_channels"])
        included = set(settings["included_channels"])
        everyone = guild.default_role
        candidates: List[SummarisableChannel] = [
            *guild.text_channels,
            *guild.voice_channels,
            *(t for t in guild.threads if not t.is_private()),
        ]
        selected = []
        for channel in candidates:
            base = channel.parent if isinstance(channel, discord.Thread) else channel
            if base is None or channel.id in excluded or base.id in excluded:
                continue
            if channel.last_message_id is None:
                continue
            if discord.utils.snowflake_time(channel.last_message_id) < start:
                continue
            if not _readable(channel, guild.me):
                continue
            if channel.id not in included and base.id not in included:
                if base.is_nsfw() or not _readable(base, everyone):
                    continue
            selected.append(channel)
        selected.sort(key=lambda c: c.last_message_id or 0, reverse=True)
        return selected[:WEEKLY_MAX_CHANNELS]

    async def _collect_week(
        self, guild: discord.Guild, settings: Dict[str, Any], start: datetime, end: datetime
    ) -> WeeklyStats:
        stats = WeeklyStats()
        authors: Counter = Counter()
        for channel in self._digest_channels(guild, settings, start):
            activity = ChannelActivity(channel.id, channel.name)
            kept_chars = 0
            try:
                async for message in channel.history(
                    limit=WEEKLY_SCAN_LIMIT, after=start, before=end, oldest_first=False
                ):
                    if message.author.bot or message.webhook_id is not None:
                        continue
                    activity.message_count += 1
                    authors[message.author.id] += 1
                    if kept_chars >= WEEKLY_CHAR_BUDGET:
                        continue
                    line = message_to_line(message)
                    if line is not None:
                        activity.lines.append(line)
                        kept_chars += len(line.text) + 1
            except discord.HTTPException as exc:
                log.debug("Skipping channel %s in weekly digest: %s", channel.id, exc)
                continue
            activity.lines.reverse()
            stats.channels.append(activity)
            stats.total_messages += activity.message_count

        stats.authors = dict(authors)
        budgets = allocate_budget(
            {c.channel_id: c.message_count for c in stats.channels},
            WEEKLY_CHAR_BUDGET,
            WEEKLY_MIN_CHANNEL_BUDGET,
        )
        for activity in stats.channels:
            activity.lines = fit_lines(activity.lines, budgets.get(activity.channel_id, 0))
        stats.new_members = sum(
            1 for m in guild.members if not m.bot and m.joined_at and m.joined_at >= start
        )
        return stats

    @staticmethod
    def _weekly_prompt(
        guild: discord.Guild, stats: WeeklyStats, start: datetime, end: datetime
    ) -> str:
        sections = []
        for activity in sorted(stats.channels, key=lambda c: -c.message_count):
            if not activity.lines:
                continue
            name = activity.name.replace('"', "'")
            sections.append(
                f'<channel name="{name}" messages="{activity.message_count}">\n'
                f"{render_transcript(activity.lines)}\n</channel>"
            )
        return (
            f"Server: {guild.name}\n"
            f"Period: {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC\n"
            f"Statistics: {stats.total_messages} messages from {stats.active_members} members "
            f"in {len([c for c in stats.channels if c.message_count])} channels, "
            f"{stats.new_members} new members.\n"
            "<transcript>\n" + "\n".join(sections) + "\n</transcript>"
        )

    # ------------------------------------------------------------------- settings

    @commands.group(name="digestset")
    @commands.guild_only()
    @commands.admin_or_permissions(manage_guild=True)
    async def digestset(self, ctx: commands.Context):
        """Configure the automatic weekly server digest."""

    @digestset.command(name="channel")
    async def digestset_channel(
        self,
        ctx: commands.Context,
        channel: Optional[Union[discord.TextChannel, discord.VoiceChannel]] = None,
    ):
        """Set the channel the weekly digest is posted in.

        Leave it empty to clear it, which also stops the digest.
        """
        conf = self.config.guild(ctx.guild)
        if channel is None:
            await conf.channel.clear()
            await conf.enabled.set(False)
            return await ctx.send(_("Digest channel cleared. The weekly digest is off."))
        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await ctx.send(
                _("I need View Channel, Send Messages and Embed Links in {channel}.").format(
                    channel=channel.mention
                )
            )
        await conf.channel.set(channel.id)
        await ctx.send(
            _("The weekly digest will be posted in {channel}.").format(channel=channel.mention)
        )

    @digestset.command(name="toggle")
    async def digestset_toggle(self, ctx: commands.Context, enabled: Optional[bool] = None):
        """Turn the weekly digest on or off."""
        conf = self.config.guild(ctx.guild)
        if enabled is None:
            enabled = not await conf.enabled()
        if enabled:
            if await conf.channel() is None:
                return await ctx.send(
                    _("Set a channel first with `{prefix}digestset channel`.").format(
                        prefix=ctx.clean_prefix
                    )
                )
            if not await ai.is_available(ctx.guild):
                await ctx.send(
                    _(
                        "Warning: AI is not available here right now, so digests will be skipped "
                        "until it is. Check `{prefix}aiset status`."
                    ).format(prefix=ctx.clean_prefix)
                )
            await conf.anchor.set(time.time())
        await conf.enabled.set(enabled)
        if enabled:
            next_run = self.next_run(await conf.all())
            await ctx.send(
                _("Weekly digest enabled. Next one: {when}.").format(
                    when=discord.utils.format_dt(next_run, "F")
                )
            )
        else:
            await ctx.send(_("Weekly digest disabled."))

    @digestset.command(name="schedule")
    async def digestset_schedule(self, ctx: commands.Context, weekday: str, hour: int):
        """Set the weekday and UTC hour (0-23) of the weekly digest.

        The weekday can be a name (`monday`, `segunda`) or a number from 0
        (Monday) to 6 (Sunday).

        **Example:**
        - `[p]digestset schedule friday 21` - Fridays at 21:00 UTC.
        """
        try:
            day = parse_weekday(weekday)
        except ValueError:
            return await ctx.send(
                _("`{weekday}` is not a weekday. Use a name or a number from 0 to 6.").format(
                    weekday=weekday
                )
            )
        if not 0 <= hour <= 23:
            return await ctx.send(_("The hour must be between 0 and 23 (UTC)."))
        conf = self.config.guild(ctx.guild)
        async with conf.all() as settings:
            settings["weekday"] = day
            settings["hour"] = hour
            settings["anchor"] = time.time()
            next_run = self.next_run(settings)
        await ctx.send(
            _(
                "Weekly digest scheduled for {weekday} at {hour:02d}:00 UTC. Next one: {when}."
            ).format(
                weekday=_weekday_names()[day],
                hour=hour,
                when=discord.utils.format_dt(next_run, "F"),
            )
        )

    @digestset.command(name="exclude")
    async def digestset_exclude(self, ctx: commands.Context, channel: SummarisableChannel):
        """Toggle whether a channel (and its threads) is left out of the digest."""
        async with self.config.guild(ctx.guild).excluded_channels() as excluded:
            if channel.id in excluded:
                excluded.remove(channel.id)
                msg = _("{channel} is back in the weekly digest.")
            else:
                excluded.append(channel.id)
                msg = _("{channel} will be left out of the weekly digest.")
        await ctx.send(msg.format(channel=channel.mention))

    @digestset.command(name="include")
    async def digestset_include(self, ctx: commands.Context, channel: SummarisableChannel):
        """Toggle whether a private or NSFW channel is read for the digest.

        Only public channels are read by default, because the digest is posted
        where everyone can see it. Include a channel only if its content may be
        shared with everyone who can read the digest channel.
        """
        async with self.config.guild(ctx.guild).included_channels() as included:
            if channel.id in included:
                included.remove(channel.id)
                msg = _("{channel} is no longer explicitly included in the weekly digest.")
            else:
                included.append(channel.id)
                msg = _("{channel} will be included in the weekly digest even if it is private.")
        await ctx.send(msg.format(channel=channel.mention))

    @digestset.command(name="preview")
    @commands.cooldown(1, 300, commands.BucketType.guild)
    @commands.bot_has_permissions(embed_links=True)
    async def digestset_preview(self, ctx: commands.Context):
        """Generate the digest for the last 7 days and post it here, without changing the schedule."""
        settings = await self.config.guild(ctx.guild).all()
        async with ctx.typing():
            try:
                embed = await self.build_weekly_digest(
                    guild=ctx.guild,
                    settings=settings,
                    end=discord.utils.utcnow(),
                    location=ctx.channel,
                    user=ctx.author,
                )
            except ai.AIError as exc:
                ctx.command.reset_cooldown(ctx)
                return await ctx.send(exc.user_message())
        if embed is None:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send(
                _(
                    "The last 7 days had fewer than {count} messages, so there is nothing to digest."
                ).format(count=WEEKLY_MIN_MESSAGES)
            )
        await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    @digestset.command(name="settings", aliases=["status"])
    async def digestset_settings(self, ctx: commands.Context):
        """Show the weekly digest settings and when the next one is due."""
        settings = await self.config.guild(ctx.guild).all()
        channel = ctx.guild.get_channel(settings["channel"]) if settings["channel"] else None

        def mentions(ids: List[int]) -> str:
            names = []
            for channel_id in ids:
                found = ctx.guild.get_channel_or_thread(channel_id)
                names.append(f"#{found.name}" if found else str(channel_id))
            return humanize_list(names) if names else _("none")

        lines: List[Tuple[str, str]] = [
            (_("Enabled"), _("yes") if settings["enabled"] else _("no")),
            (_("Channel"), f"#{channel.name}" if channel else _("not set")),
            (
                _("Schedule"),
                _("{weekday} at {hour:02d}:00 UTC").format(
                    weekday=_weekday_names()[settings["weekday"]], hour=settings["hour"]
                ),
            ),
            (_("Excluded"), mentions(settings["excluded_channels"])),
            (_("Included private"), mentions(settings["included_channels"])),
        ]
        if settings["last_run"]:
            lines.append((_("Last run"), f"{_utc(settings['last_run']):%Y-%m-%d %H:%M} UTC"))
        width = max(len(label) for label, _value in lines)
        text = box("\n".join(f"{label:<{width}} : {value}" for label, value in lines))
        if settings["enabled"] and channel is not None:
            text += _("Next digest: {when} ({relative})").format(
                when=discord.utils.format_dt(self.next_run(settings), "F"),
                relative=discord.utils.format_dt(self.next_run(settings), "R"),
            )
        await ctx.send(text)
