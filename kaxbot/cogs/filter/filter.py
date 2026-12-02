import asyncio
import discord
import logging
import re
import time
from datetime import timedelta
from typing import Union, Set, Literal, Optional, Iterable, Any, List, Dict, Tuple

from kaxbot.core import Config, ai, modlog, commands
from kaxbot.core.bot import KaxBot
from kaxbot.core.i18n import Translator, cog_i18n, set_contextual_locales_from_guild
from kaxbot.core.utils.predicates import MessagePredicate
from kaxbot.core.utils import AsyncIter
from kaxbot.core.utils.chat_formatting import pagify, humanize_list, inline

from . import ai_triage

_ = Translator("Filter", __file__)
log = logging.getLogger("kaxbot.filter")

_AI_FLAG = "AI_FLAG"


@cog_i18n(_)
class Filter(commands.Cog):
    """This cog is designed for "filtering" unwanted words and phrases from a server.

    It provides tools to manage a list of words or sentences, and to customize automatic actions to be taken against users who use those words in channels or in their name/nickname.

    This can be used to prevent inappropriate language, off-topic discussions, invite links, and more.
    """

    def __init__(self, bot: KaxBot):
        super().__init__()
        self.bot = bot
        self.config = Config.get_conf(self, 4766951341)
        default_guild_settings = {
            "filter": [],
            "filterban_count": 0,
            "filterban_time": 0,
            "filter_names": False,
            "filter_default_name": "John Doe",
            "ai_triage": False,
            "ai_queue_channel": None,
            "ai_threshold": 0.9,
            "ai_rules": "",
            "ai_context": 3,
            "ai_timeout_minutes": 60,
        }
        default_member_settings = {"filter_count": 0, "next_reset_time": 0}
        default_channel_settings = {"filter": []}
        self.config.register_guild(**default_guild_settings)
        self.config.register_member(**default_member_settings)
        self.config.register_channel(**default_channel_settings)
        # Pending AI flags keyed by (guild_id, flagged_message_id).
        self.config.init_custom(_AI_FLAG, 2)
        self.config.register_custom(_AI_FLAG)
        self.pattern_cache = {}

    async def kax_delete_data_for_user(
        self,
        *,
        requester: Literal["discord_deleted_user", "owner", "user", "user_strict"],
        user_id: int,
    ):
        # AI flags store message excerpts, so they go for every requester type.
        all_flags = await self.config.custom(_AI_FLAG).all()
        for guild_id, flags in all_flags.items():
            for message_id, record in flags.items():
                if record.get("author_id") == user_id:
                    await self.config.custom(_AI_FLAG, guild_id, message_id).clear()

        if requester != "discord_deleted_user":
            return

        all_members = await self.config.all_members()

        async for guild_id, guild_data in AsyncIter(all_members.items(), steps=100):
            if user_id in guild_data:
                await self.config.member_from_ids(guild_id, user_id).clear()

    async def cog_load(self) -> None:
        await self.register_casetypes()
        self.bot.add_dynamic_items(ai_triage.FlagButton)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(ai_triage.FlagButton)

    @staticmethod
    async def register_casetypes() -> None:
        await modlog.register_casetypes(
            [
                {
                    "name": "filterban",
                    "default_setting": False,
                    "image": "\N{FILE CABINET}\N{VARIATION SELECTOR-16} \N{HAMMER}",
                    "case_str": "Filter ban",
                },
                {
                    "name": "filterhit",
                    "default_setting": False,
                    "image": "\N{FILE CABINET}\N{VARIATION SELECTOR-16}",
                    "case_str": "Filter hit",
                },
                {
                    "name": "ai_flag",
                    "default_setting": True,
                    "image": "",
                    "case_str": "AI flag",
                },
            ]
        )

    @commands.group()
    @commands.guild_only()
    @commands.admin_or_permissions(manage_guild=True)
    async def filterset(self, ctx: commands.Context):
        """Base command to manage filter settings."""
        pass

    @filterset.command(name="defaultname")
    async def filter_default_name(self, ctx: commands.Context, name: str):
        """Set the nickname for users with a filtered name.

        Note that this has no effect if filtering names is disabled
        (to toggle, run `[p]filter names`).

        The default name used is *John Doe*.

        Example:
        - `[p]filterset defaultname Missingno`

        **Arguments:**

        - `<name>` The new nickname to assign.
        """
        guild = ctx.guild
        await self.config.guild(guild).filter_default_name.set(name)
        await ctx.send(_("The name to use on filtered names has been set."))

    @filterset.command(name="ban")
    async def filter_ban(self, ctx: commands.Context, count: int, timeframe: int):
        """Set the filter's autoban conditions.

        Users will be banned if they send `<count>` filtered words in
        `<timeframe>` seconds.

        Set both to zero to disable autoban.

        Examples:
        - `[p]filterset ban 5 5` - Ban users who say 5 filtered words in 5 seconds.
        - `[p]filterset ban 2 20` - Ban users who say 2 filtered words in 20 seconds.

        **Arguments:**

        - `<count>` The amount of filtered words required to trigger a ban.
        - `<timeframe>` The period of time in which too many filtered words will trigger a ban.
        """
        if (count <= 0) != (timeframe <= 0):
            await ctx.send(
                _(
                    "Count and timeframe either both need to be 0 "
                    "or both need to be greater than 0!"
                )
            )
            return
        elif count == 0 and timeframe == 0:
            async with self.config.guild(ctx.guild).all() as guild_data:
                guild_data["filterban_count"] = 0
                guild_data["filterban_time"] = 0
            await ctx.send(_("Autoban disabled."))
        else:
            async with self.config.guild(ctx.guild).all() as guild_data:
                guild_data["filterban_count"] = count
                guild_data["filterban_time"] = timeframe
            await ctx.send(_("Count and time have been set."))

    @filterset.group(name="ai", invoke_without_command=True)
    async def filterset_ai(self, ctx: commands.Context):
        """Configure AI triage of filter hits.

        With AI triage on, every filter hit is judged by the fast AI model before
        anything happens. Confident "fine" verdicts keep the message, confident
        violations run the normal filter action, and everything else opens an
        `ai_flag` case in the review queue, where moderators decide with buttons.

        If the AI is unavailable (no key, disabled, rate limited or over budget),
        the filter behaves exactly as without triage.
        """
        data = await self.config.guild(ctx.guild).all()
        channel_id = data["ai_queue_channel"]
        if channel_id:
            queue = f"<#{channel_id}>"
        else:
            queue = _("modlog channel (no queue channel set)")
        available = await ai.is_available(ctx.guild)
        lines = [
            _("AI triage: {state}").format(
                state=_("enabled") if data["ai_triage"] else _("disabled")
            ),
            _("AI available in this server: {state}").format(
                state=_("yes") if available else _("no")
            ),
            _("Review queue: {queue}").format(queue=queue),
            _("Auto-decision confidence threshold: {threshold:.0%}").format(
                threshold=data["ai_threshold"]
            ),
            _("Context messages sent to the AI: {count}").format(count=data["ai_context"]),
            _("Timeout button duration: {minutes} minutes").format(
                minutes=data["ai_timeout_minutes"]
            ),
            _("Server rules for the AI: {rules}").format(
                rules=inline(data["ai_rules"][:200]) if data["ai_rules"] else _("none")
            ),
        ]
        await ctx.send("\n".join(lines))

    @filterset_ai.command(name="toggle")
    async def filterset_ai_toggle(self, ctx: commands.Context, on_off: Optional[bool] = None):
        """Turn AI triage of filter hits on or off.

        Example:
        - `[p]filterset ai toggle on`

        **Arguments:**

        - `[on_off]` Whether to enable triage. Toggles when omitted.
        """
        conf = self.config.guild(ctx.guild)
        target = (not await conf.ai_triage()) if on_off is None else on_off
        await conf.ai_triage.set(target)
        if not target:
            await ctx.send(_("AI triage disabled. Filter hits are handled without AI."))
            return
        msg = _("AI triage enabled.")
        if not await ai.is_available(ctx.guild):
            msg += " " + _(
                "The AI is not available in this server right now, so the filter keeps its"
                " classic behaviour until it is. Check `{prefix}aiset`."
            ).format(prefix=ctx.clean_prefix)
        if not await conf.ai_queue_channel():
            try:
                await modlog.get_modlog_channel(ctx.guild)
            except RuntimeError:
                msg += " " + _(
                    "No review queue or modlog channel is set, so uncertain hits are"
                    " handled the classic way. Set one with `{prefix}filterset ai channel`."
                ).format(prefix=ctx.clean_prefix)
        await ctx.send(msg)

    @filterset_ai.command(name="channel")
    async def filterset_ai_channel(
        self,
        ctx: commands.Context,
        channel: Optional[Union[discord.TextChannel, discord.Thread]] = None,
    ):
        """Set the channel that receives AI review cards.

        Leave empty to use the modlog channel.

        **Arguments:**

        - `[channel]` The review queue channel.
        """
        if channel is None:
            await self.config.guild(ctx.guild).ai_queue_channel.clear()
            await ctx.send(_("Review cards will go to the modlog channel."))
            return
        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.send_messages and perms.embed_links):
            await ctx.send(
                _("I need Send Messages and Embed Links permissions in {channel}.").format(
                    channel=channel.mention
                )
            )
            return
        await self.config.guild(ctx.guild).ai_queue_channel.set(channel.id)
        await ctx.send(_("Review cards will go to {channel}.").format(channel=channel.mention))

    @filterset_ai.command(name="threshold")
    async def filterset_ai_threshold(self, ctx: commands.Context, percent: int):
        """Set the confidence the AI needs to decide on its own.

        Below it, hits go to the review queue. Higher means more human review.
        Default is 90.

        **Arguments:**

        - `<percent>` A number from 50 to 100. 100 sends every hit to review.
        """
        if not 50 <= percent <= 100:
            await ctx.send(_("The threshold must be between 50 and 100."))
            return
        await self.config.guild(ctx.guild).ai_threshold.set(percent / 100)
        await ctx.send(_("Threshold set to {percent}%.").format(percent=percent))

    @filterset_ai.command(name="context")
    async def filterset_ai_context(self, ctx: commands.Context, messages: int):
        """Set how many earlier channel messages the AI sees.

        Context helps the AI recognise quotes and banter. Default is 3; 0 disables it.

        **Arguments:**

        - `<messages>` A number from 0 to 10.
        """
        if not 0 <= messages <= 10:
            await ctx.send(_("The number of context messages must be between 0 and 10."))
            return
        await self.config.guild(ctx.guild).ai_context.set(messages)
        await ctx.send(_("The AI will see {count} earlier messages.").format(count=messages))

    @filterset_ai.command(name="timeout")
    async def filterset_ai_timeout(self, ctx: commands.Context, minutes: int):
        """Set the duration of the review card's Timeout button.

        **Arguments:**

        - `<minutes>` From 1 to 40320 (28 days).
        """
        if not 1 <= minutes <= 40320:
            await ctx.send(_("The duration must be between 1 and 40320 minutes."))
            return
        await self.config.guild(ctx.guild).ai_timeout_minutes.set(minutes)
        await ctx.send(_("Timeout duration set to {minutes} minutes.").format(minutes=minutes))

    @filterset_ai.command(name="rules")
    async def filterset_ai_rules(self, ctx: commands.Context, *, rules: str = ""):
        """Give the AI this server's own moderation rules.

        Leave empty to clear. Up to 1000 characters.

        Example:
        - `[p]filterset ai rules Swearing is fine in #offtopic, never at other members.`

        **Arguments:**

        - `[rules]` The rules text.
        """
        if len(rules) > 1000:
            await ctx.send(_("The rules text can be at most 1000 characters."))
            return
        await self.config.guild(ctx.guild).ai_rules.set(rules.strip())
        if rules.strip():
            await ctx.send(_("Server rules for the AI saved."))
        else:
            await ctx.send(_("Server rules for the AI cleared."))

    @commands.group(name="filter")
    @commands.guild_only()
    @commands.mod_or_permissions(manage_messages=True)
    async def _filter(self, ctx: commands.Context):
        """Base command to add or remove words from the server filter.

        Use double quotes to add or remove sentences.
        """
        pass

    @_filter.command(name="clear")
    async def _filter_clear(self, ctx: commands.Context):
        """Clears this server's filter list."""
        guild = ctx.guild
        author = ctx.author
        filter_list = await self.config.guild(guild).filter()
        if not filter_list:
            return await ctx.send(_("The filter list for this server is empty."))
        await ctx.send(
            _("Are you sure you want to clear this server's filter list?") + " (yes/no)"
        )
        try:
            pred = MessagePredicate.yes_or_no(ctx, user=author)
            await ctx.bot.wait_for("message", check=pred, timeout=60)
        except asyncio.TimeoutError:
            await ctx.send(_("You took too long to respond."))
            return
        if pred.result:
            await self.config.guild(guild).filter.clear()
            self.invalidate_cache(guild)
            await ctx.send(_("Server filter cleared."))
        else:
            await ctx.send(_("No changes have been made."))

    @_filter.command(name="list")
    async def _global_list(self, ctx: commands.Context):
        """Send a list of this server's filtered words."""
        server = ctx.guild
        author = ctx.author
        word_list = await self.config.guild(server).filter()
        if not word_list:
            await ctx.send(_("There are no current words setup to be filtered in this server."))
            return
        words = humanize_list(word_list)
        words = _("Filtered in this server:") + "\n\n" + words
        try:
            for page in pagify(words, delims=[" ", "\n"], shorten_by=8):
                await author.send(page)
        except discord.Forbidden:
            await ctx.send(_("I can't send direct messages to you."))

    @_filter.command(name="queue")
    async def _filter_queue(self, ctx: commands.Context):
        """List AI flags waiting for a moderator decision."""
        flags = await self.config.custom(_AI_FLAG, str(ctx.guild.id)).all()
        if not flags:
            await ctx.send(_("The AI review queue is empty."))
            return
        lines = []
        for record in sorted(flags.values(), key=lambda r: r["created_at"]):
            card = (
                f"https://discord.com/channels/{ctx.guild.id}/"
                f"{record['card_channel_id']}/{record['card_message_id']}"
                if record.get("card_message_id")
                else record["jump_url"]
            )
            case = (
                _("Case #{number}").format(number=record["case_number"])
                if record.get("case_number")
                else _("No case")
            )
            lines.append(
                _("{case} | <@{author}> in <#{channel}> | <t:{ts}:R> | {card}").format(
                    case=case,
                    author=record["author_id"],
                    channel=record["channel_id"],
                    ts=int(record["created_at"]),
                    card=card,
                )
            )
        header = _("{count} AI flags pending:").format(count=len(lines))
        for page in pagify(header + "\n" + "\n".join(lines)):
            await ctx.send(page, allowed_mentions=discord.AllowedMentions.none())

    @_filter.group(name="channel")
    async def _filter_channel(self, ctx: commands.Context):
        """Base command to add or remove words from the channel filter.

        Use double quotes to add or remove sentences.
        """
        pass

    @_filter_channel.command(name="clear")
    async def _channel_clear(self, ctx: commands.Context):
        """Clears this channel's filter list."""
        channel = ctx.channel
        if isinstance(channel, discord.Thread):
            await ctx.send(
                _(
                    "Threads can't have a filter list set up. If you want to clear this list for"
                    " the parent channel, send the command in that channel."
                )
            )
            return
        author = ctx.author
        filter_list = await self.config.channel(channel).filter()
        if not filter_list:
            return await ctx.send(_("The filter list for this channel is empty."))
        await ctx.send(
            _("Are you sure you want to clear this channel's filter list?") + " (yes/no)"
        )
        try:
            pred = MessagePredicate.yes_or_no(ctx, user=author)
            await ctx.bot.wait_for("message", check=pred, timeout=60)
        except asyncio.TimeoutError:
            await ctx.send(_("You took too long to respond."))
            return
        if pred.result:
            await self.config.channel(channel).filter.clear()
            self.invalidate_cache(ctx.guild, channel)
            await ctx.send(_("Channel filter cleared."))
        else:
            await ctx.send(_("No changes have been made."))

    @_filter_channel.command(name="list")
    async def _channel_list(self, ctx: commands.Context):
        """Send a list of the channel's filtered words."""
        channel = ctx.channel.parent if isinstance(ctx.channel, discord.Thread) else ctx.channel
        author = ctx.author
        word_list = await self.config.channel(channel).filter()
        if not word_list:
            await ctx.send(_("There are no current words setup to be filtered in this channel."))
            return
        words = humanize_list(word_list)
        words = _("Filtered in this channel:") + "\n\n" + words
        try:
            for page in pagify(words, delims=[" ", "\n"], shorten_by=8):
                await author.send(page)
        except discord.Forbidden:
            await ctx.send(_("I can't send direct messages to you."))

    @_filter_channel.command(name="add", require_var_positional=True)
    async def filter_channel_add(
        self,
        ctx: commands.Context,
        channel: Union[
            discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel
        ],
        *words: str,
    ):
        """Add words to the filter.

        Use double quotes to add sentences.

        Examples:
        - `[p]filter channel add #channel word1 word2 word3`
        - `[p]filter channel add #channel "This is a sentence"`

        **Arguments:**

        - `<channel>` The text, voice, stage, or forum channel to add filtered words to.
        - `[words...]` The words or sentences to filter.
        """
        added = await self.add_to_filter(channel, words)
        if added:
            self.invalidate_cache(ctx.guild, ctx.channel)
            await ctx.send(_("Words added to filter."))
        else:
            await ctx.send(_("Words already in the filter."))

    @_filter_channel.command(name="delete", aliases=["remove", "del"], require_var_positional=True)
    async def filter_channel_remove(
        self,
        ctx: commands.Context,
        channel: Union[
            discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.ForumChannel
        ],
        *words: str,
    ):
        """Remove words from the filter.

        Use double quotes to remove sentences.

        Examples:
        - `[p]filter channel remove #channel word1 word2 word3`
        - `[p]filter channel remove #channel "This is a sentence"`

        **Arguments:**

        - `<channel>` The text, voice, stage, or forum channel to add filtered words to.
        - `[words...]` The words or sentences to no longer filter.
        """
        removed = await self.remove_from_filter(channel, words)
        if removed:
            await ctx.send(_("Words removed from filter."))
            self.invalidate_cache(ctx.guild, ctx.channel)
        else:
            await ctx.send(_("Those words weren't in the filter."))

    @_filter.command(name="add", require_var_positional=True)
    async def filter_add(self, ctx: commands.Context, *words: str):
        """Add words to the filter.

        Use double quotes to add sentences.

        Examples:
        - `[p]filter add word1 word2 word3`
        - `[p]filter add "This is a sentence"`

        **Arguments:**

        - `[words...]` The words or sentences to filter.
        """
        server = ctx.guild
        added = await self.add_to_filter(server, words)
        if added:
            self.invalidate_cache(ctx.guild)
            await ctx.send(_("Words successfully added to filter."))
        else:
            await ctx.send(_("Those words were already in the filter."))

    @_filter.command(name="delete", aliases=["remove", "del"], require_var_positional=True)
    async def filter_remove(self, ctx: commands.Context, *words: str):
        """Remove words from the filter.

        Use double quotes to remove sentences.

        Examples:
        - `[p]filter remove word1 word2 word3`
        - `[p]filter remove "This is a sentence"`

        **Arguments:**

        - `[words...]` The words or sentences to no longer filter.
        """
        server = ctx.guild
        removed = await self.remove_from_filter(server, words)
        if removed:
            self.invalidate_cache(ctx.guild)
            await ctx.send(_("Words successfully removed from filter."))
        else:
            await ctx.send(_("Those words weren't in the filter."))

    @_filter.command(name="names")
    async def filter_names(self, ctx: commands.Context):
        """Toggle name and nickname filtering.

        This is disabled by default.
        """
        guild = ctx.guild

        async with self.config.guild(guild).all() as guild_data:
            current_setting = guild_data["filter_names"]
            guild_data["filter_names"] = not current_setting
        if current_setting:
            await ctx.send(_("Names and nicknames will no longer be filtered."))
        else:
            await ctx.send(_("Names and nicknames will now be filtered."))

    def invalidate_cache(
        self,
        guild: discord.Guild,
        channel: Optional[
            Union[
                discord.TextChannel,
                discord.VoiceChannel,
                discord.StageChannel,
                discord.ForumChannel,
            ]
        ] = None,
    ) -> None:
        """Invalidate a cached pattern"""
        self.pattern_cache.pop((guild.id, channel and channel.id), None)
        if channel is None:
            for keyset in list(self.pattern_cache.keys()):  # cast needed, no remove
                if guild.id == keyset[0]:
                    self.pattern_cache.pop(keyset, None)

    async def add_to_filter(
        self,
        server_or_channel: Union[
            discord.Guild,
            discord.TextChannel,
            discord.VoiceChannel,
            discord.StageChannel,
            discord.ForumChannel,
        ],
        words: list,
    ) -> bool:
        added = False
        if isinstance(server_or_channel, discord.Guild):
            async with self.config.guild(server_or_channel).filter() as cur_list:
                for w in words:
                    if w.lower() not in cur_list and w:
                        cur_list.append(w.lower())
                        added = True

        else:
            async with self.config.channel(server_or_channel).filter() as cur_list:
                for w in words:
                    if w.lower() not in cur_list and w:
                        cur_list.append(w.lower())
                        added = True

        return added

    async def remove_from_filter(
        self,
        server_or_channel: Union[
            discord.Guild,
            discord.TextChannel,
            discord.VoiceChannel,
            discord.StageChannel,
            discord.ForumChannel,
        ],
        words: list,
    ) -> bool:
        removed = False
        if isinstance(server_or_channel, discord.Guild):
            async with self.config.guild(server_or_channel).filter() as cur_list:
                for w in words:
                    if w.lower() in cur_list:
                        cur_list.remove(w.lower())
                        removed = True

        else:
            async with self.config.channel(server_or_channel).filter() as cur_list:
                for w in words:
                    if w.lower() in cur_list:
                        cur_list.remove(w.lower())
                        removed = True

        return removed

    async def filter_hits(
        self,
        server_or_channel: Union[
            discord.Guild,
            discord.TextChannel,
            discord.VoiceChannel,
            discord.StageChannel,
            discord.Thread,
        ],
        *texts: str,
    ) -> Set[str]:
        if isinstance(server_or_channel, discord.Guild):
            guild = server_or_channel
            channel = None
        else:
            guild = server_or_channel.guild
            if isinstance(server_or_channel, discord.Thread):
                channel = server_or_channel.parent
            else:
                channel = server_or_channel

        hits: Set[str] = set()

        try:
            pattern = self.pattern_cache[(guild.id, channel and channel.id)]
        except KeyError:
            word_list = set(await self.config.guild(guild).filter())
            if channel:
                word_list |= set(await self.config.channel(channel).filter())

            if word_list:
                pattern = re.compile(
                    "|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in word_list), flags=re.I
                )
            else:
                pattern = None

            self.pattern_cache[(guild.id, channel and channel.id)] = pattern

        if pattern:
            for text in texts:
                hits |= set(pattern.findall(text))
        return hits

    async def check_filter(self, message: discord.Message):
        guild = message.guild
        author = message.author
        guild_data = await self.config.guild(guild).all()
        member_data = await self.config.member(author).all()
        filter_count = guild_data["filterban_count"]
        filter_time = guild_data["filterban_time"]
        user_count = member_data["filter_count"]
        next_reset_time = member_data["next_reset_time"]
        created_at = message.created_at

        if filter_count > 0 and filter_time > 0:
            if created_at.timestamp() >= next_reset_time:
                next_reset_time = created_at.timestamp() + filter_time
                async with self.config.member(author).all() as member_data:
                    member_data["next_reset_time"] = next_reset_time
                    if user_count > 0:
                        user_count = 0
                        member_data["filter_count"] = user_count

        texts = [message.content]
        poll = message.poll
        if poll is not None:
            texts.append(poll.question or "")
            for answer in poll.answers:
                texts.append(answer.text or "")
        for attachment in message.attachments:
            texts.append(attachment.description or "")

        if (
            message.reference is not None
            and message.reference.type is discord.MessageReferenceType.forward
        ):
            # unlike user messages, forwards can include things that bots can send
            # since you can forward a bot's message
            for snapshot in message.message_snapshots:
                texts.append(snapshot.content)
                for attachment in snapshot.attachments:
                    texts.append(attachment.description or "")
                for embed in snapshot.embeds:
                    texts.extend(_extract_string_values(embed.to_dict().values()))
                for component in _walk_all_components(snapshot.components):
                    texts.extend(_extract_string_values_from_component(component))

        hits = await self.filter_hits(message.channel, *texts)

        if hits:
            ai_reason = None
            if guild_data["ai_triage"]:
                handled, ai_reason = await self._triage_hit(message, hits, texts, guild_data)
                if handled:
                    return
            # modlog doesn't accept PartialMessageable
            channel = (
                None
                if isinstance(message.channel, discord.PartialMessageable)
                else message.channel
            )
            reason = (
                _("Filtered words used: {words}").format(words=humanize_list(list(hits)))
                if len(hits) > 1
                else _("Filtered word used: {word}").format(word=list(hits)[0])
            )
            if ai_reason:
                reason += " | " + _("AI: {reason}").format(reason=ai_reason)
            await modlog.create_case(
                bot=self.bot,
                guild=guild,
                created_at=created_at,
                action_type="filterhit",
                user=author,
                moderator=guild.me,
                reason=reason,
                channel=channel,
            )
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            else:
                self.bot.dispatch("filter_message_delete", message, hits)
                if filter_count > 0 and filter_time > 0:
                    user_count += 1
                    await self.config.member(author).filter_count.set(user_count)
                    if user_count >= filter_count and created_at.timestamp() < next_reset_time:
                        reason = _("Autoban (too many filtered messages.)")
                        try:
                            await guild.ban(author, reason=reason)
                        except discord.HTTPException:
                            pass
                        else:
                            await modlog.create_case(
                                self.bot,
                                guild,
                                message.created_at,
                                "filterban",
                                author,
                                guild.me,
                                reason,
                            )

    # ------------------------------------------------------------------ AI triage

    async def _triage_hit(
        self,
        message: discord.Message,
        hits: Set[str],
        texts: List[str],
        guild_data: Dict[str, Any],
    ) -> Tuple[bool, Optional[str]]:
        """Let the AI judge a filter hit.

        Returns ``(handled, ai_reason)``. When ``handled`` is true the classic
        filter action must not run; otherwise it runs, with ``ai_reason`` (if
        any) appended to the case reason.
        """
        guild = message.guild
        flag = self.config.custom(_AI_FLAG, str(guild.id), str(message.id))
        if await flag.all():
            # Already waiting for a moderator (e.g. the message was edited).
            return True, None
        if not await ai.is_available(guild):
            return False, None

        context = []
        limit = guild_data["ai_context"]
        channel = message.channel
        if limit > 0 and not isinstance(channel, discord.PartialMessageable):
            if channel.permissions_for(guild.me).read_message_history:
                try:
                    history = [m async for m in channel.history(limit=limit, before=message)]
                except discord.HTTPException:
                    history = []
                context = ai_triage.context_from_history(history)

        prompt = ai_triage.build_prompt(
            texts=texts,
            hits=hits,
            channel_name=getattr(channel, "name", None) or "",
            context=context,
            rules=guild_data["ai_rules"],
        )
        verdict = await ai_triage.judge(guild=guild, author=message.author, prompt=prompt)
        if verdict is None:
            return False, None

        decision = ai_triage.decide(verdict, guild_data["ai_threshold"])
        if decision == "allow":
            log.debug(
                "AI triage allowed message %s in guild %s (%.2f)",
                message.id,
                guild.id,
                verdict.confidence,
            )
            self.bot.dispatch("filter_ai_allow", message, hits, verdict)
            return True, None
        ai_reason = verdict.reason or ai_triage.category_label(verdict.category)
        if decision == "remove":
            return False, ai_reason
        if await self._open_ai_flag(message, hits, texts, verdict):
            return True, None
        return False, ai_reason

    async def _get_ai_queue_channel(
        self, guild: discord.Guild
    ) -> Optional[discord.abc.Messageable]:
        channel_id = await self.config.guild(guild).ai_queue_channel()
        if channel_id:
            channel = guild.get_channel_or_thread(channel_id)
            if channel is not None:
                return channel
        try:
            return await modlog.get_modlog_channel(guild)
        except RuntimeError:
            return None

    async def _open_ai_flag(
        self,
        message: discord.Message,
        hits: Set[str],
        texts: List[str],
        verdict: ai_triage.Verdict,
    ) -> bool:
        """Post a review card and open an ``ai_flag`` case. False if no card could be posted."""
        guild = message.guild
        queue = await self._get_ai_queue_channel(guild)
        if queue is None:
            return False
        content = "\n".join(t for t in texts if t)
        record = {
            "channel_id": message.channel.id,
            "message_id": message.id,
            "jump_url": message.jump_url,
            "author_id": message.author.id,
            "author_name": str(message.author),
            "content": content[: ai_triage.MAX_CONTENT_CHARS],
            "hits": sorted(hits),
            "verdict": verdict.to_json(),
            "created_at": message.created_at.timestamp(),
            "case_number": None,
            "card_channel_id": queue.id,
            "card_message_id": None,
            "status": "pending",
        }
        try:
            card = await queue.send(
                embed=ai_triage.build_flag_embed(record),
                view=ai_triage.build_flag_view(message.id),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.warning(
                "Could not post an AI review card in guild %s; using the classic filter",
                guild.id,
            )
            return False
        record["card_message_id"] = card.id

        channel = (
            None if isinstance(message.channel, discord.PartialMessageable) else message.channel
        )
        try:
            case = await modlog.create_case(
                self.bot,
                guild,
                message.created_at,
                "ai_flag",
                message.author,
                guild.me,
                ai_triage.flag_case_reason(verdict, hits),
                channel=channel,
            )
        except Exception:
            log.exception("Could not create the ai_flag case in guild %s", guild.id)
            case = None
        if case is not None:
            record["case_number"] = case.case_number
            try:
                await card.edit(embed=ai_triage.build_flag_embed(record))
            except discord.HTTPException:
                pass

        await self.config.custom(_AI_FLAG, str(guild.id), str(message.id)).set(record)
        self.bot.dispatch("filter_ai_flag", message, hits, verdict)
        return True

    async def _can_resolve(self, member: discord.Member, action: str) -> bool:
        needed = {
            "delete": "manage_messages",
            "dismiss": "manage_messages",
            "timeout": "moderate_members",
            "ban": "ban_members",
        }[action]
        if getattr(member.guild_permissions, needed):
            return True
        return await self.bot.is_mod(member) or await self.bot.is_owner(member)

    @staticmethod
    def _hierarchy_error(
        guild: discord.Guild, actor: discord.Member, target: discord.Member
    ) -> Optional[str]:
        if target.id == guild.owner_id:
            return _("I can't act on the server owner.")
        if actor.id != guild.owner_id and actor.top_role <= target.top_role:
            return _("You can't act on a member whose top role is equal to or above yours.")
        if guild.me.top_role <= target.top_role:
            return _("My top role is not above this member's top role.")
        return None

    async def _delete_flagged_message(
        self, guild: discord.Guild, record: Dict[str, Any]
    ) -> Optional[str]:
        channel = guild.get_channel_or_thread(record["channel_id"])
        if channel is None:
            return None
        try:
            await channel.get_partial_message(record["message_id"]).delete()
        except discord.NotFound:
            pass
        except discord.Forbidden:
            return _("I can't delete messages in that channel.")
        except discord.HTTPException:
            return _("Discord refused to delete the message. Try again.")
        return None

    async def _apply_flag_action(
        self, guild: discord.Guild, actor: discord.Member, action: str, record: Dict[str, Any]
    ) -> Optional[str]:
        """Run a review-card action. Returns an error message, or ``None`` on success."""
        if action == "dismiss":
            return None
        if action == "delete":
            return await self._delete_flagged_message(guild, record)

        audit_reason = _("AI flag reviewed by {moderator}").format(moderator=actor)
        target = guild.get_member(record["author_id"])
        if target is not None:
            error = self._hierarchy_error(guild, actor, target)
            if error:
                return error

        if action == "timeout":
            if target is None:
                return _("The author is no longer in this server.")
            minutes = await self.config.guild(guild).ai_timeout_minutes()
            try:
                await target.timeout(timedelta(minutes=minutes), reason=audit_reason)
            except discord.Forbidden:
                return _("I need the Timeout Members permission.")
            except discord.HTTPException:
                return _("Discord refused the timeout. Try again.")
            return None

        # ban
        await self._delete_flagged_message(guild, record)
        try:
            await guild.ban(
                discord.Object(record["author_id"]),
                reason=audit_reason,
                delete_message_seconds=0,
            )
        except discord.Forbidden:
            return _("I need the Ban Members permission.")
        except discord.HTTPException:
            return _("Discord refused the ban. Try again.")
        try:
            await modlog.create_case(
                self.bot,
                guild,
                discord.utils.utcnow(),
                "ban",
                target or record["author_id"],
                actor,
                _("Banned from an AI flag review."),
                last_known_username=record["author_name"],
            )
        except Exception:
            log.exception("Could not create the ban case in guild %s", guild.id)
        return None

    async def resolve_ai_flag(
        self, interaction: discord.Interaction, action: str, message_id: int
    ) -> None:
        """Handle a review-card button press."""
        guild = interaction.guild
        actor = interaction.user
        if guild is None or not isinstance(actor, discord.Member):
            await interaction.response.send_message(
                _("This only works in a server."), ephemeral=True
            )
            return
        await set_contextual_locales_from_guild(self.bot, guild)
        if not await self._can_resolve(actor, action):
            await interaction.response.send_message(
                _("You don't have permission to do that."), ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        flag = self.config.custom(_AI_FLAG, str(guild.id), str(message_id))
        async with flag.get_lock():
            record = await flag.all()
            if not record:
                if interaction.message is not None:
                    try:
                        await interaction.message.edit(view=None)
                    except discord.HTTPException:
                        pass
                await interaction.followup.send(
                    _("This flag was already resolved."), ephemeral=True
                )
                return
            error = await self._apply_flag_action(guild, actor, action, record)
            if error:
                await interaction.followup.send(error, ephemeral=True)
                return
            await flag.clear()

        resolution = ai_triage.resolution_text(action, actor)
        record["status"] = "dismissed" if action == "dismiss" else action
        if interaction.message is not None:
            try:
                await interaction.message.edit(
                    embed=ai_triage.build_flag_embed(record, resolution=resolution), view=None
                )
            except discord.HTTPException:
                pass
        if record.get("case_number"):
            try:
                case = await modlog.get_case(record["case_number"], guild, self.bot)
            except RuntimeError:
                case = None
            if case is not None:
                reason = f"{case.reason or ''}\n{resolution}".strip()
                await case.edit(
                    {"reason": reason, "amended_by": actor, "modified_at": time.time()}
                )
        self.bot.dispatch("filter_ai_flag_resolve", guild, record, action, actor)
        await interaction.followup.send(resolution, ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None:
            return

        if await self.bot.cog_disabled_in_guild(self, message.guild):
            return

        author = message.author
        valid_user = isinstance(author, discord.Member) and not author.bot
        if not valid_user:
            return

        if await self.bot.is_automod_immune(message):
            return

        await set_contextual_locales_from_guild(self.bot, message.guild)

        await self.check_filter(message)

    @commands.Cog.listener()
    async def on_message_edit(self, _prior, message):
        # message content has to change for non-bot's currently.
        # if this changes, we should compare before passing it.
        await self.on_message(message)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if before.display_name != after.display_name:
            await self.maybe_filter_name(after)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.maybe_filter_name(member)

    async def maybe_filter_name(self, member: discord.Member):
        guild = member.guild
        if (not guild) or await self.bot.cog_disabled_in_guild(self, guild):
            return

        if not member.guild.me.guild_permissions.manage_nicknames:
            return  # No permissions to manage nicknames, so can't do anything
        if member.top_role >= member.guild.me.top_role:
            return  # Discord Hierarchy applies to nicks
        if await self.bot.is_automod_immune(member):
            return
        guild_data = await self.config.guild(member.guild).all()
        if not guild_data["filter_names"]:
            return

        await set_contextual_locales_from_guild(self.bot, guild)

        if await self.filter_hits(member.guild, member.display_name):
            name_to_use = guild_data["filter_default_name"]
            reason = _("Filtered nickname") if member.nick else _("Filtered name")
            try:
                await member.edit(nick=name_to_use, reason=reason)
            except discord.HTTPException:
                pass
            return


_ChildComponent = Union[
    discord.Button,
    discord.CheckboxComponent,
    discord.CheckboxGroupComponent,
    discord.FileComponent,
    discord.FileUploadComponent,
    discord.LabelComponent,
    discord.MediaGalleryComponent,
    discord.RadioGroupComponent,
    discord.SelectMenu,
    discord.SeparatorComponent,
    discord.TextDisplay,
    discord.TextInput,
    discord.ThumbnailComponent,
]


def _extract_string_values_from_component(component: _ChildComponent) -> Iterable[str]:
    for value in _extract_values_from_component(component):
        if value:
            yield value


def _extract_values_from_component(component: _ChildComponent) -> Iterable[Optional[str]]:
    if isinstance(component, discord.Button):
        yield component.url
        yield component.label
    elif isinstance(component, discord.MediaGalleryComponent):
        for item in component.items:
            yield item.description
    elif isinstance(component, discord.SelectMenu):
        yield component.placeholder
    elif isinstance(component, discord.TextDisplay):
        yield component.content
    elif isinstance(component, discord.ThumbnailComponent):
        yield component.description
    # The following do not have any user-provided text fields
    # - FileComponent
    # - SeparatorComponent
    # The following are modal-only components:
    # - CheckboxComponent
    # - CheckboxGroupComponent
    # - FileUploadComponent
    # - LabelComponent
    # - TextInput


def _walk_all_components(components: Iterable[discord.Component]) -> Iterable[_ChildComponent]:
    for item in components:
        if isinstance(item, discord.ActionRow):
            yield from item.children
        elif isinstance(item, discord.Container):
            yield from _walk_all_components(item.children)
        elif isinstance(item, discord.SectionComponent):
            yield from item.children
            yield item.accessory
        else:
            yield item


def _extract_string_values(data: Iterable[Any]) -> Iterable[str]:
    for value in data:
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            yield from _extract_string_values(value)
        elif isinstance(value, dict):
            yield from _extract_string_values(value.values())
