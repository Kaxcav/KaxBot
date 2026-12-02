import functools
from unittest.mock import AsyncMock

import discord
import pytest

from kaxbot.cogs.assistant import tools as T
from kaxbot.cogs.assistant.assistant import Assistant
from kaxbot.pytest.ai import *


@functools.total_ordering
class FakeRole:
    def __init__(self, position, role_id=None, name="role", managed=False):
        self.position = position
        self.id = role_id or 1000 + position
        self.name = name
        self.managed = managed
        self.mention = f"<@&{self.id}>"

    def is_default(self):
        return self.position == 0

    def __eq__(self, other):
        return isinstance(other, FakeRole) and self.position == other.position

    def __lt__(self, other):
        return self.position < other.position

    def __hash__(self):
        return hash(self.id)


class FakeMember:
    def __init__(self, member_id, top, perms=None, name=None):
        self.id = member_id
        self.top_role = top
        self.roles = [FakeRole(0), top]
        self.guild_permissions = perms or discord.Permissions.none()
        self.name = name or f"user{member_id}"
        self.display_name = self.name
        self.global_name = None
        self.bot = False
        self.mention = f"<@{member_id}>"
        self.timed_out = False
        self.timeout = AsyncMock()

    def is_timed_out(self):
        return self.timed_out

    def __str__(self):
        return self.name


class FakeGuild:
    def __init__(self, owner_id, me, members):
        self.id = 4242
        self.name = "Guild"
        self.description = None
        self.created_at = None
        self.member_count = 5
        self.premium_tier = 0
        self.premium_subscription_count = 0
        self.text_channels = []
        self.voice_channels = []
        self.roles = []
        self.owner_id = owner_id
        self.me = me
        self._members = {m.id: m for m in members + [me]}
        self.kick = AsyncMock()
        self.ban = AsyncMock()

    @property
    def members(self):
        return list(self._members.values())

    def get_member(self, member_id):
        return self._members.get(member_id)

    async def fetch_member(self, member_id):
        raise discord.NotFound(type("R", (), {"status": 404, "reason": "x"})(), "unknown")


BOT_ID, OWNER_ID, MOD_ID, USER_ID, ADMIN_ID = (
    111111111111111111,
    222222222222222222,
    333333333333333333,
    444444444444444444,
    555555555555555555,
)


@pytest.fixture()
def world():
    me = FakeMember(BOT_ID, FakeRole(50), discord.Permissions.all())
    mod = FakeMember(MOD_ID, FakeRole(20), discord.Permissions(kick_members=True), "mod")
    user = FakeMember(USER_ID, FakeRole(5), name="spammer")
    admin = FakeMember(ADMIN_ID, FakeRole(30), discord.Permissions(administrator=True), "boss")
    owner = FakeMember(OWNER_ID, FakeRole(1), discord.Permissions.all(), "owner")
    guild = FakeGuild(OWNER_ID, me, [mod, user, admin, owner])
    channel = type("Chan", (), {"id": 9, "name": "general", "mention": "<#9>"})()

    def ctx_for(author):
        return T.ToolContext(bot=None, guild=guild, author=author, channel=channel)

    return {
        "me": me,
        "mod": mod,
        "user": user,
        "admin": admin,
        "owner": owner,
        "guild": guild,
        "ctx_for": ctx_for,
    }


def _names(tools):
    return {tool.name for tool in tools}


def test_tools_follow_member_and_bot_permissions(world):
    plain = _names(T.available_tools(world["ctx_for"](world["user"])))
    assert "kick_member" not in plain and "ban_member" not in plain
    assert {"server_info", "read_messages", "send_message", "set_nickname"} <= plain

    mod = _names(T.available_tools(world["ctx_for"](world["mod"])))
    assert "kick_member" in mod
    assert "ban_member" not in mod and "timeout_member" not in mod

    world["me"].guild_permissions = discord.Permissions(view_channel=True)
    assert "kick_member" not in _names(T.available_tools(world["ctx_for"](world["mod"])))


def test_tools_respect_guild_settings(world):
    ctx = world["ctx_for"](world["admin"])
    read_only = T.available_tools(ctx, actions_enabled=False)
    assert not any(tool.write for tool in read_only)
    assert "kick_member" not in _names(T.available_tools(ctx, disabled=["kick_member"]))


def test_tool_schemas_are_plain_json_schema():
    for tool in T.TOOLS:
        schema = T.schema_for(tool)
        assert schema["input_schema"]["type"] == "object"
        assert set(schema["input_schema"]["required"]) <= set(tool.parameters)


async def test_kick_respects_role_hierarchy(world):
    ctx = world["ctx_for"](world["mod"])
    with pytest.raises(T.ToolError, match="higher than the member"):
        await T.kick_member(ctx, {"member_id": str(ADMIN_ID)})
    with pytest.raises(T.ToolError, match="owner"):
        await T.kick_member(ctx, {"member_id": str(OWNER_ID)})
    with pytest.raises(T.ToolError, match="themselves"):
        await T.kick_member(ctx, {"member_id": f"<@{MOD_ID}>"})
    with pytest.raises(T.ToolError, match="itself"):
        await T.kick_member(ctx, {"member_id": str(BOT_ID)})

    action = await T.kick_member(ctx, {"member_id": str(USER_ID), "reason": "spam"})
    assert isinstance(action, T.Action)
    world["guild"].kick.assert_not_awaited()  # nothing happens before confirmation


async def test_owner_bypasses_member_hierarchy_but_not_bot(world):
    ctx = world["ctx_for"](world["owner"])
    await T.kick_member(ctx, {"member_id": str(ADMIN_ID)})
    world["admin"].top_role = FakeRole(60)
    with pytest.raises(T.ToolError, match="bot's top role"):
        await T.kick_member(ctx, {"member_id": str(ADMIN_ID)})


async def test_handler_rechecks_permissions(world):
    ctx = world["ctx_for"](world["user"])
    with pytest.raises(T.ToolError, match="kick_members"):
        await T.kick_member(ctx, {"member_id": str(MOD_ID)})


async def test_role_rules(world):
    ctx = world["ctx_for"](world["admin"])
    with pytest.raises(T.ToolError, match="member's top role"):
        T._check_role(ctx, FakeRole(30))
    with pytest.raises(T.ToolError, match="manually"):
        T._check_role(ctx, FakeRole(10, managed=True))
    T._check_role(ctx, FakeRole(10))


async def test_find_members_by_name(world, ai):
    ctx = world["ctx_for"](world["mod"])
    result = await T.find_members(ctx, {"query": "spam"})
    assert str(USER_ID) in result


# ---------------------------------------------------------------------- loop


def _cog(world):
    cog = Assistant.__new__(Assistant)
    cog.bot = None
    return cog


def _command_ctx(world, author):
    ctx = AsyncMock()
    ctx.guild = world["guild"]
    ctx.author = author
    return ctx


def _tool_use(name, call_id="call_1", **args):
    return {"type": "tool_use", "id": call_id, "name": name, "input": args}


async def test_loop_runs_confirmed_action(world, ai, fake_ai_provider, monkeypatch):
    monkeypatch.setattr(T.modlog, "create_case", AsyncMock())
    cog = _cog(world)
    confirm = AsyncMock(return_value=True)
    monkeypatch.setattr(cog, "_confirm", confirm)
    tool_ctx = world["ctx_for"](world["mod"])
    tools = T.available_tools(tool_ctx)

    fake_ai_provider.queue(
        "",
        stop_reason="tool_use",
        content=[_tool_use("kick_member", member_id=str(USER_ID), reason="spam")],
    )
    fake_ai_provider.queue("Kicked spammer.")
    answer, done = await cog._run(
        _command_ctx(world, world["mod"]), "kick spammer", tool_ctx, tools
    )

    assert answer == "Kicked spammer."
    assert len(done) == 1
    confirm.assert_awaited_once()
    world["guild"].kick.assert_awaited_once()
    assert "via /ask by mod" in world["guild"].kick.await_args.kwargs["reason"]
    T.modlog.create_case.assert_awaited_once()

    second = fake_ai_provider.requests[1]
    result = second.messages[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "call_1"
    assert "is_error" not in result
    assert {t["name"] for t in second.tools} == _names(tools)


async def test_loop_cancelled_action_does_not_run(world, ai, fake_ai_provider, monkeypatch):
    cog = _cog(world)
    monkeypatch.setattr(cog, "_confirm", AsyncMock(return_value=False))
    tool_ctx = world["ctx_for"](world["mod"])
    fake_ai_provider.queue(
        "", stop_reason="tool_use", content=[_tool_use("kick_member", member_id=str(USER_ID))]
    )
    fake_ai_provider.queue("Okay, not kicking.")
    answer, done = await cog._run(
        _command_ctx(world, world["mod"]), "kick", tool_ctx, T.available_tools(tool_ctx)
    )
    assert done == []
    world["guild"].kick.assert_not_awaited()
    result = fake_ai_provider.requests[1].messages[-1]["content"][0]
    assert "cancelled" in result["content"]


async def test_loop_rejects_tools_not_offered(world, ai, fake_ai_provider, monkeypatch):
    cog = _cog(world)
    confirm = AsyncMock(return_value=True)
    monkeypatch.setattr(cog, "_confirm", confirm)
    tool_ctx = world["ctx_for"](world["user"])
    fake_ai_provider.queue(
        "",
        stop_reason="tool_use",
        content=[
            _tool_use("ban_member", "a", member_id=str(MOD_ID)),
            _tool_use("server_info", "b"),
            _tool_use("made_up", "c"),
        ],
    )
    fake_ai_provider.queue("No.")
    await cog._run(
        _command_ctx(world, world["user"]), "ban mod", tool_ctx, T.available_tools(tool_ctx)
    )
    confirm.assert_not_awaited()
    world["guild"].ban.assert_not_awaited()
    results = fake_ai_provider.requests[1].messages[-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b", "c"]
    assert results[0]["is_error"] and "not allowed" in results[0]["content"]
    assert "is_error" not in results[1] and '"name":"Guild"' in results[1]["content"]
    assert results[2]["is_error"]


async def test_rate_limit_counts_one_ask_once(world, ai, fake_ai_provider, monkeypatch):
    await ai.set_rate_limit(1, 60)
    cog = _cog(world)
    tool_ctx = world["ctx_for"](world["user"])
    for _ in range(3):
        fake_ai_provider.queue("", stop_reason="tool_use", content=[_tool_use("server_info")])
    fake_ai_provider.queue("done")
    answer, _done = await cog._run(
        _command_ctx(world, world["user"]), "info", tool_ctx, T.available_tools(tool_ctx)
    )
    assert answer == "done"
    with pytest.raises(ai.AIRateLimited):
        await cog._run(_command_ctx(world, world["user"]), "again", tool_ctx, [])


async def test_loop_stops_after_max_steps(world, ai, fake_ai_provider):
    cog = _cog(world)
    tool_ctx = world["ctx_for"](world["user"])
    for _ in range(20):
        fake_ai_provider.queue("", stop_reason="tool_use", content=[_tool_use("server_info")])
    answer, _done = await cog._run(
        _command_ctx(world, world["user"]), "loop", tool_ctx, T.available_tools(tool_ctx)
    )
    assert len(fake_ai_provider.requests) == 8
    assert "8" in answer


async def test_dm_gets_no_tools(world, ai, fake_ai_provider):
    cog = _cog(world)
    ctx = _command_ctx(world, world["user"])
    ctx.guild = None
    fake_ai_provider.queue("hello")
    answer, _done = await cog._run(ctx, "hi", None, [])
    assert answer == "hello"
    assert fake_ai_provider.requests[0].tools is None
