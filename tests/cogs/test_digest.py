from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord
import pytest

from kaxbot.cogs.digest import core
from kaxbot.cogs.digest.digest import Digest
from kaxbot.core import Config
from kaxbot.pytest.ai import *

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def _author(user_id=1, name="Ana", bot=False):
    return SimpleNamespace(id=user_id, name=name.lower(), display_name=name, bot=bot)


def _message(
    content="hello",
    *,
    author=None,
    when=NOW,
    message_id=None,
    type=discord.MessageType.default,
    attachments=(),
    embeds=(),
    reference=None,
    webhook_id=None,
    channel=None,
):
    return SimpleNamespace(
        id=message_id or discord.utils.time_snowflake(when),
        type=type,
        clean_content=content,
        attachments=list(attachments),
        stickers=[],
        embeds=list(embeds),
        author=author or _author(),
        reference=reference,
        webhook_id=webhook_id,
        channel=channel or SimpleNamespace(id=10, name="general"),
        created_at=when,
    )


# --------------------------------------------------------------------------- parsing


def test_parse_window_defaults_counts_and_durations():
    assert core.parse_window(None) == core.TLDR_DEFAULT_MESSAGES
    assert core.parse_window("  ") == core.TLDR_DEFAULT_MESSAGES
    assert core.parse_window("250") == 250
    assert core.parse_window("3h") == timedelta(hours=3)
    assert core.parse_window("2d") == timedelta(days=2)
    assert core.parse_window("1w") == timedelta(weeks=1)


@pytest.mark.parametrize("value", ["2", "501", "8d", "30s", "banana", "1y"])
def test_parse_window_rejects_bad_values(value):
    with pytest.raises(ValueError):
        core.parse_window(value)


@pytest.mark.parametrize(
    "value, expected",
    [("0", 0), ("6", 6), ("7", 6), ("Monday", 0), ("fri", 4), ("sábado", 5), ("Dom.", 6)],
)
def test_parse_weekday(value, expected):
    assert core.parse_weekday(value) == expected


@pytest.mark.parametrize("value", ["8", "-1", "someday"])
def test_parse_weekday_rejects(value):
    with pytest.raises(ValueError):
        core.parse_weekday(value)


def test_next_run_after():
    # NOW is Wednesday 2026-12-02 12:00 UTC.
    assert NOW.weekday() == 2
    assert core.next_run_after(NOW, 2, 18) == datetime(2026, 12, 2, 18, tzinfo=timezone.utc)
    assert core.next_run_after(NOW, 2, 12) == datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    assert core.next_run_after(NOW, 2, 9) == datetime(2026, 12, 9, 9, tzinfo=timezone.utc)
    assert core.next_run_after(NOW, 0, 0) == datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
    naive = NOW.replace(tzinfo=None)
    assert core.next_run_after(naive, 4, 21) == datetime(2026, 12, 4, 21, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- transcripts


def test_message_to_line_renders_metadata():
    original = _message("first", author=_author(2, "Bia"))
    reference = SimpleNamespace(resolved=original)
    message = _message(
        "  look   at\nthis ",
        reference=reference,
        attachments=[SimpleNamespace(filename="shot.png")],
        embeds=[discord.Embed(title="Release", description="v2 is out")],
    )
    line = core.message_to_line(message)
    assert line.message_id == message.id
    assert line.text == (
        "[2026-12-02 12:00] Ana (reply to Bia): look at this "
        "[attachment: shot.png] [embed: Release - v2 is out]"
    )
    tagged = core.message_to_line(message, include_channel=True)
    assert tagged.text.startswith("[2026-12-02 12:00 #general] Ana")


def test_message_to_line_skips_system_and_empty_messages():
    assert core.message_to_line(_message("joined", type=discord.MessageType.new_member)) is None
    assert core.message_to_line(_message("")) is None
    bot_line = core.message_to_line(_message("beep", author=_author(3, "Helper", bot=True)))
    assert "Helper [bot]: beep" in bot_line.text


def test_message_to_line_caps_length():
    line = core.message_to_line(_message("word " * 500))
    body = line.text.split(": ", 1)[1]
    assert len(body) <= core.MESSAGE_CHAR_LIMIT
    assert body.endswith("...")


def test_truncate():
    assert core.truncate("short", 10) == "short"
    assert core.truncate("one two three four", 12) == "one two..."
    assert len(core.truncate("x" * 50, 10)) == 10


def test_fit_lines_keeps_most_recent():
    lines = [core.TranscriptLine(i, "x" * 9) for i in range(10)]
    kept = core.fit_lines(lines, 35)
    assert [line.message_id for line in kept] == [7, 8, 9]
    assert core.fit_lines(lines, 0) == []


def test_allocate_budget():
    budgets = core.allocate_budget({1: 90, 2: 10, 3: 0}, 10_000, 1_000)
    assert set(budgets) == {1, 2}
    assert budgets[2] >= 1_000
    assert budgets[1] > budgets[2]
    assert sum(budgets.values()) <= 10_000
    assert core.allocate_budget({}, 10_000, 1_000) == {}


def test_weekly_stats_rankings():
    stats = core.WeeklyStats(
        authors={1: 5, 2: 9, 3: 5},
        channels=[
            core.ChannelActivity(10, "a", 3),
            core.ChannelActivity(11, "b", 0),
            core.ChannelActivity(12, "c", 7),
        ],
    )
    assert stats.active_members == 3
    assert stats.top_authors(2) == [(2, 9), (1, 5)]
    assert [c.channel_id for c in stats.top_channels()] == [12, 10]


# --------------------------------------------------------------------------- cog


class _History:
    def __init__(self, messages):
        self._messages = messages

    def __call__(self, *, limit=None, after=None, before=None, oldest_first=None):
        messages = [m for m in self._messages if after is None or m.created_at > after]
        messages = [m for m in messages if before is None or m.created_at < before]
        messages.sort(key=lambda m: m.created_at, reverse=not oldest_first)
        messages = messages[:limit]

        async def gen():
            for message in messages:
                yield message

        return gen()


def _channel(channel_id, name, messages=(), *, public=True, nsfw=False, bot_can_read=True):
    channel = SimpleNamespace(
        id=channel_id,
        name=name,
        mention=f"<#{channel_id}>",
        last_message_id=max((m.id for m in messages), default=None),
        history=_History(list(messages)),
    )

    def permissions_for(target):
        allowed = bot_can_read if getattr(target, "is_me", False) else public
        return SimpleNamespace(view_channel=allowed, read_message_history=allowed)

    channel.permissions_for = permissions_for
    channel.is_nsfw = lambda: nsfw
    return channel


def _guild(channels):
    return SimpleNamespace(
        id=99,
        name="Kax Server",
        icon=None,
        me=SimpleNamespace(is_me=True),
        default_role=SimpleNamespace(is_me=False),
        text_channels=channels,
        voice_channels=[],
        threads=[],
        members=[
            SimpleNamespace(bot=False, joined_at=NOW - timedelta(days=1)),
            SimpleNamespace(bot=False, joined_at=NOW - timedelta(days=30)),
            SimpleNamespace(bot=True, joined_at=NOW - timedelta(days=1)),
        ],
    )


class _StubBot:
    async def get_embed_color(self, location):
        return discord.Colour.blurple()


@pytest.fixture()
async def digest(ai, driver, monkeypatch):
    conf = Config(cog_name="DigestTest", unique_identifier="4242", driver=driver)
    with monkeypatch.context() as m:
        m.setattr(Config, "get_conf", lambda *args, **kwargs: conf)
        cog = Digest(_StubBot())
    await conf.clear_all()
    return cog


def _week_messages(channel_name, count, *, start_id=1):
    channel = SimpleNamespace(id=0, name=channel_name)
    return [
        _message(
            f"{channel_name} message {i}",
            author=_author(start_id + i % 3, f"User{start_id + i % 3}"),
            when=NOW - timedelta(hours=i + 1),
            channel=channel,
        )
        for i in range(count)
    ]


def test_digest_channels_filters_private_nsfw_and_stale(digest):
    old = [_message("old", when=NOW - timedelta(days=10))]
    public = _channel(1, "general", _week_messages("general", 3))
    private = _channel(2, "staff", _week_messages("staff", 3), public=False)
    nsfw = _channel(3, "nsfw", _week_messages("nsfw", 3), nsfw=True)
    stale = _channel(4, "archive", old)
    unreadable = _channel(5, "logs", _week_messages("logs", 3), bot_can_read=False)
    empty = _channel(6, "empty")
    excluded = _channel(7, "memes", _week_messages("memes", 3))
    guild = _guild([public, private, nsfw, stale, unreadable, empty, excluded])
    settings = dict(Digest.default_guild, excluded_channels=[7], included_channels=[2])

    selected = digest._digest_channels(guild, settings, NOW - timedelta(days=7))
    assert {c.id for c in selected} == {1, 2}


async def test_build_weekly_digest(digest, ai, fake_ai_provider):
    general = _channel(1, "general", _week_messages("general", 30))
    dev = _channel(2, "dev", _week_messages("dev", 6, start_id=10))
    bots = [
        _message("noise", author=_author(50, "Bot", bot=True), when=NOW - timedelta(hours=1)),
        _message("hook", author=_author(51, "Hook"), webhook_id=1, when=NOW - timedelta(hours=1)),
    ]
    noisy = _channel(3, "alerts", bots)
    guild = _guild([general, dev, noisy])
    fake_ai_provider.queue("A busy week.\n- #general: lots of talk")

    embed = await digest.build_weekly_digest(
        guild, dict(Digest.default_guild), end=NOW, location=general
    )

    assert embed.description == "A busy week.\n- #general: lots of talk"
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Messages"] == "36"
    assert fields["Active members"] == "6"
    assert fields["New members"] == "1"
    assert fields["Busiest channels"].splitlines() == ["<#1>: 30", "<#2>: 6"]
    assert fields["Most active members"].splitlines()[0] == "<@1>: 10"

    request = fake_ai_provider.requests[-1]
    assert request.system == core.WEEKLY_SYSTEM_PROMPT
    prompt = request.messages[0]["content"]
    assert '<channel name="general" messages="30">' in prompt
    assert '<channel name="dev" messages="6">' in prompt
    assert "noise" not in prompt and "hook" not in prompt
    assert prompt.index("general message 29") < prompt.index("general message 0")
    assert (await ai.get_usage(guild))["requests"] == 1


async def test_build_weekly_digest_skips_quiet_weeks(digest, fake_ai_provider):
    guild = _guild([_channel(1, "general", _week_messages("general", 5))])
    embed = await digest.build_weekly_digest(
        guild, dict(Digest.default_guild), end=NOW, location=None
    )
    assert embed is None
    assert fake_ai_provider.requests == []


async def test_next_run_never_fires_right_after_enabling(digest):
    settings = dict(Digest.default_guild, weekday=NOW.weekday(), hour=11)
    settings["anchor"] = NOW.timestamp()
    assert Digest.next_run(settings) == NOW + timedelta(days=6, hours=23)
    settings["last_run"] = (NOW + timedelta(days=7)).timestamp()
    assert Digest.next_run(settings) == NOW + timedelta(days=13, hours=23)


async def test_post_weekly_retries_transient_errors(digest, ai, fake_ai_provider, monkeypatch):
    general = _channel(1, "general", _week_messages("general", 30))
    sent = []

    async def send(**kwargs):
        sent.append(kwargs)

    general.send = send
    general.permissions_for = lambda target: SimpleNamespace(
        view_channel=True, read_message_history=True, send_messages=True, embed_links=True
    )
    guild = _guild([general])
    guild.get_channel = lambda channel_id: general if channel_id == 1 else None

    async def no_locale(bot, guild):
        return None

    monkeypatch.setattr("kaxbot.cogs.digest.digest.set_contextual_locales_from_guild", no_locale)
    monkeypatch.setattr(discord.utils, "utcnow", lambda: NOW)
    settings = dict(Digest.default_guild, enabled=True, channel=1)
    due = NOW - timedelta(minutes=5)

    fake_ai_provider.queue_error(ai.AIProviderError("overloaded", status=529))
    await digest._post_weekly(guild, settings, due)
    assert sent == []
    assert digest._retry_at[guild.id] > 0
    assert await digest.config.guild(guild).last_run() == 0.0

    fake_ai_provider.queue("Digest text")
    await digest._post_weekly(guild, settings, due)
    assert len(sent) == 1
    assert sent[0]["embed"].description == "Digest text"
    assert guild.id not in digest._retry_at
    assert await digest.config.guild(guild).last_run() == NOW.timestamp()


async def test_post_weekly_skips_unwritable_channel(digest, fake_ai_provider, monkeypatch):
    guild = _guild([])
    guild.get_channel = lambda channel_id: None
    monkeypatch.setattr(discord.utils, "utcnow", lambda: NOW)
    settings = dict(Digest.default_guild, enabled=True, channel=1)
    await digest._post_weekly(guild, settings, NOW)
    assert fake_ai_provider.requests == []
    assert await digest.config.guild(guild).last_run() == NOW.timestamp()


def test_tldr_prompt_wraps_transcript():
    lines = [core.message_to_line(m) for m in reversed(_week_messages("general", 6))]
    prompt = Digest._tldr_prompt(SimpleNamespace(name="general"), lines)
    assert prompt.startswith("Channel: #general\nMessages: 6,")
    assert prompt.endswith("</transcript>")
    assert "<transcript>\n[2026-12-02 06:00] User3: general message 5" in prompt


def test_tldr_is_hybrid_with_slash_options():
    command = Digest.tldr
    assert command.app_command is not None
    params = {p.name: p for p in command.app_command.parameters}
    assert set(params) == {"channel", "window"}
    assert not params["channel"].required and not params["window"].required
