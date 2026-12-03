from datetime import datetime, timezone
from unittest.mock import AsyncMock

import aiohttp
import discord
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from kaxbot.cogs.munay import knowledge as K
from kaxbot.cogs.munay.api import MunayAPI, MunayAPIError
from kaxbot.cogs.munay.munay import Munay
from kaxbot.core import Config
from kaxbot.pytest.ai import *  # noqa: F401,F403 - fixtures: ai, fake_ai_provider

NOW = 1_800_000_000
GUILD_ID = 1560559944233783418
CLIENT_ROLE = 1577901523877502996
BUYER = 111111111111111111


# --------------------------------------------------------------------------- knowledge


def test_normalize_strips_decorations_and_accents():
    assert K.normalize("・staff-logs") == "staff logs"
    assert K.normalize("Ping de Atualização") == "ping de atualizacao"
    assert K.normalize("HEAD STAFF") == "head staff"


class Named:
    def __init__(self, name, ident=0):
        self.name = name
        self.id = ident


def test_find_by_name_prefers_exact_normalized_match():
    items = [Named("Suporte Trial", 1), Named("Suporte", 2), Named("・suporte", 3)]
    assert K.find_by_name(items, "Suporte").id == 2
    assert K.find_by_name(items, "missing") is None
    assert K.find_by_name([Named("・changelog", 9)], "changelog").id == 9


def test_license_line_never_shows_the_key_and_flags_expiry():
    lic = {
        "id": 7,
        "tier_name": "VIP",
        "status": "active",
        "key_hint": "Q7ZK",
        "activated": True,
        "expires_at": NOW - 10,
        "bound_accounts": 1,
        "max_accounts": 1,
    }
    line = K.license_line(lic, now=NOW)
    assert "KAX2-...-Q7ZK" in line
    assert "expirada" in line
    assert "#7" in line
    master = dict(lic, tier_name="MASTER", expires_at=None, max_accounts=2)
    assert "vitalicia" in K.license_line(master, now=NOW)
    assert "ativa" in K.license_line(master, now=NOW)


def test_has_active_license():
    assert K.has_active_license([{"status": "active", "expires_at": None}], now=NOW)
    assert not K.has_active_license([{"status": "active", "expires_at": NOW - 1}], now=NOW)
    assert not K.has_active_license([{"status": "revoked", "expires_at": None}], now=NOW)
    assert K.licenses_summary([]).startswith("Nenhuma licenca")


def test_build_history_alternates_and_starts_and_ends_with_user():
    turns = [
        {"bot": True, "content": "panel text"},
        {"bot": False, "author": "ana", "content": "oi"},
        {"bot": False, "author": "ana", "content": "erro BIND_MISMATCH"},
        {"bot": True, "content": "Redefina o HWID no Portal."},
        {"bot": False, "author": "joao", "staff": True, "content": "vou olhar"},
        {"bot": False, "author": "ana", "content": "ok"},
        {"bot": False, "author": "ana", "content": "   "},
    ]
    history = K.build_history(turns)
    assert [m["role"] for m in history] == ["user", "assistant", "user"]
    assert history[0]["content"] == "[ana] oi\n[ana] erro BIND_MISMATCH"
    assert history[2]["content"].startswith("[EQUIPE joao] vou olhar")
    assert K.build_history([{"bot": True, "content": "x"}]) == []


def test_build_history_trims_oldest_turns():
    turns = [{"bot": i % 2 == 1, "author": "a", "content": "x" * 100} for i in range(9)]
    history = K.build_history(turns, max_chars=350)
    assert history[0]["role"] == "user" and history[-1]["role"] == "user"
    assert sum(len(m["content"]) for m in history) <= 350 + 120


def test_ticket_channel_name_and_changelog_body():
    assert K.ticket_channel_name(42, "Fulano Ação!") == "ticket-0042-fulano-acao"
    assert K.ticket_channel_name(1, "!!!") == "ticket-0001-membro"
    assert K.changelog_body("novo fly\n\n- fix noclip\n## Extras") == (
        "- novo fly\n- fix noclip\n## Extras"
    )


def test_transcript_line_lists_attachments():
    when = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
    line = K.transcript_line(when, "ana (1)", "print", ["https://cdn/x.png"])
    assert line == "[2026-12-03 09:00:00 UTC] ana (1): print\n[anexo] https://cdn/x.png"


# --------------------------------------------------------------------------- API client


@pytest.fixture()
async def api_server():
    seen = []
    state = {"fail_once": True}

    async def licenses(request):
        seen.append(request)
        if request.query.get("discord_id") == "404":
            return web.json_response({"error": "customer_not_found"}, status=404)
        return web.json_response({"licenses": [{"id": 1, "status": "active"}]})

    async def link(request):
        seen.append(request)
        if state["fail_once"]:
            state["fail_once"] = False
            return web.json_response({"error": "unavailable"}, status=503)
        return web.json_response({"url": "https://app.example/pt/portal/discord?t=dlk_x"})

    async def bad(request):
        seen.append(request)
        return web.json_response({"error": "invalid_cursor", "message": "nope"}, status=400)

    app = web.Application()
    app.router.add_get("/internal/v1/licenses", licenses)
    app.router.add_post("/internal/v1/discord/link", link)
    app.router.add_get("/internal/v1/events", bad)
    server = TestServer(app)
    await server.start_server()
    async with aiohttp.ClientSession() as session:
        client = MunayAPI(
            session, str(server.make_url("/internal/v1")), "tok", actor="discord:bot"
        )
        yield client, seen
    await server.close()


async def test_api_sends_auth_and_reads_licenses(api_server):
    client, seen = api_server
    assert await client.licenses(5) == [{"id": 1, "status": "active"}]
    request = seen[-1]
    assert request.headers["Authorization"] == "Bearer tok"
    assert request.headers["X-Actor"] == "discord:bot"
    assert "Idempotency-Key" not in request.headers
    assert await client.licenses(404) == []


async def test_api_retries_transient_errors_with_one_idempotency_key(api_server, monkeypatch):
    client, seen = api_server
    monkeypatch.setattr("kaxbot.cogs.munay.api.asyncio.sleep", AsyncMock())
    url = await client.portal_link(77)
    assert url.endswith("t=dlk_x")
    attempts = [r for r in seen if r.path.endswith("/discord/link")]
    assert len(attempts) == 2
    keys = {r.headers["Idempotency-Key"] for r in attempts}
    assert len(keys) == 1
    assert attempts[0].headers["X-Actor"] == "discord:77"


async def test_api_raises_client_errors_without_retry(api_server):
    client, seen = api_server
    with pytest.raises(MunayAPIError) as info:
        await client.events(0, wait=0)
    assert info.value.status == 400 and info.value.code == "invalid_cursor"
    assert len([r for r in seen if r.path.endswith("/events")]) == 1


# --------------------------------------------------------------------------- cog


class FakeRole:
    def __init__(self, role_id, name="role"):
        self.id = role_id
        self.name = name
        self.mention = f"<@&{role_id}>"


class FakeMember:
    def __init__(self, member_id, roles=()):
        self.id = member_id
        self.roles = list(roles)
        self.display_name = f"user{member_id}"
        self.mention = f"<@{member_id}>"
        self.bot = False
        self.send = AsyncMock()
        self.add_roles = AsyncMock(side_effect=lambda role, reason=None: self.roles.append(role))
        self.remove_roles = AsyncMock(
            side_effect=lambda role, reason=None: self.roles.remove(role)
        )


class FakeGuild:
    def __init__(self, members, roles):
        self.id = GUILD_ID
        self.name = "MUNAY ADMIN"
        self._members = {m.id: m for m in members}
        self._roles = {r.id: r for r in roles}

    def get_member(self, member_id):
        return self._members.get(member_id)

    async def fetch_member(self, member_id):
        raise discord.NotFound(type("R", (), {"status": 404, "reason": "nf"})(), "unknown")

    def get_role(self, role_id):
        return self._roles.get(role_id)

    def get_channel(self, channel_id):
        return None


class FakeBot:
    def __init__(self, guild):
        self.guild = guild
        self.user = type("U", (), {"id": 999})()

    def get_guild(self, guild_id):
        return self.guild if guild_id == self.guild.id else None

    def get_user(self, user_id):
        return None

    async def get_shared_api_tokens(self, service):
        return {}

    async def is_owner(self, user):
        return False


class FakeAPI:
    def __init__(self, tier=None, licenses=()):
        self.tier = tier
        self._licenses = list(licenses)

    async def entitlement(self, discord_id):
        return self.tier

    async def licenses(self, discord_id):
        return self._licenses


@pytest.fixture()
def munay(driver, monkeypatch):
    role = FakeRole(CLIENT_ROLE, "Cliente")
    buyer = FakeMember(BUYER)
    guild = FakeGuild([buyer], [role])
    conf = Config(
        cog_name="Munay", unique_identifier="munay-test", driver=driver, force_registration=True
    )
    monkeypatch.setattr(Config, "get_conf", lambda *args, **kwargs: conf)
    cog = Munay(FakeBot(guild))
    cog.staff_log = AsyncMock()
    return cog, guild, buyer, role


async def _bind(cog, guild):
    await cog.config.guild_id.set(guild.id)
    await cog.config.guild_from_id(guild.id).client_role.set(CLIENT_ROLE)


async def test_license_issued_grants_role_and_dms_claim_link(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    event = {
        "type": "license.issued",
        "data": {
            "discord_id": str(BUYER),
            "tier_name": "VIP",
            "order_id": "ord_1",
            "license_id": 3,
            "claim_url": "https://app.sejamunay.com.br/pt/#rc_secret",
        },
    }
    await cog.handle_event(FakeAPI(), event, backfill=False)
    assert role in buyer.roles
    view = buyer.send.await_args.kwargs["view"]
    assert view.children[0].url == "https://app.sejamunay.com.br/pt/#rc_secret"
    logged = cog.staff_log.await_args.args[2]
    assert "rc_secret" not in logged and "VIP" in logged


async def test_backfill_grants_role_without_dm(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    event = {"type": "license.issued", "data": {"discord_id": str(BUYER), "claim_url": "x"}}
    await cog.handle_event(FakeAPI(), event, backfill=True)
    assert role in buyer.roles
    buyer.send.assert_not_awaited()
    cog.staff_log.assert_not_awaited()


async def test_expiry_removes_role_only_without_active_tier(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    buyer.roles.append(role)
    event = {"type": "license.expired", "data": {"discord_id": str(BUYER)}}
    await cog.handle_event(FakeAPI(tier="MASTER"), event, backfill=False)
    assert role in buyer.roles
    await cog.handle_event(FakeAPI(tier=None), event, backfill=False)
    assert role not in buyer.roles


async def test_activation_of_expired_license_does_not_grant(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    event = {
        "type": "license.activated",
        "data": {"discord_id": str(BUYER), "status": "active", "expires_at": 1},
    }
    await cog.handle_event(FakeAPI(), event, backfill=False)
    assert role not in buyer.roles


async def test_ai_tool_loop_reports_only_the_callers_licenses(munay, ai, fake_ai_provider):
    cog, guild, buyer, role = munay
    lic = {"id": 9, "tier_name": "MASTER", "status": "active", "key_hint": "AB12"}
    api = FakeAPI(licenses=[lic])
    cog._api = AsyncMock(return_value=api)
    fake_ai_provider.queue(
        "",
        stop_reason="tool_use",
        content=[{"type": "tool_use", "id": "t1", "name": "minhas_licencas", "input": {}}],
    )
    fake_ai_provider.queue("Sua licenca MASTER esta ativa.")
    channel = type("C", (), {"id": 5, "guild": guild})()
    ticket = {"number": 1, "owner": BUYER}
    answer = await cog._run_ai(
        channel, buyer, [{"role": "user", "content": "minha chave?"}], ticket=ticket
    )
    assert answer == "Sua licenca MASTER esta ativa."
    second = fake_ai_provider.requests[1]
    result = second.messages[-1]["content"][0]
    assert result["type"] == "tool_result" and "KAX2-...-AB12" in result["content"]
    tools = [t["name"] for t in fake_ai_provider.requests[0].tools]
    assert tools == ["minhas_licencas", "chamar_equipe"]


async def test_public_support_channel_gets_no_tools(munay, ai, fake_ai_provider):
    cog, guild, buyer, role = munay
    fake_ai_provider.queue("Use /chave para ver sua licenca.")
    channel = type("C", (), {"id": 6, "guild": guild})()
    answer = await cog._run_ai(
        channel, buyer, [{"role": "user", "content": "qual minha chave?"}], ticket=None
    )
    assert answer.startswith("Use /chave")
    assert fake_ai_provider.requests[0].tools is None


class FeedAPI(FakeAPI):
    def __init__(self, pages, fail_on=None):
        super().__init__()
        self.pages = list(pages)
        self.stored = None
        self.fail_on = fail_on

    async def get_cursor(self, consumer):
        return self.stored

    async def put_cursor(self, consumer, cursor):
        self.stored = cursor

    async def events(self, after, *, wait=25, limit=100):
        if not self.pages:
            raise MunayAPIError("stop", status=503)
        events = [e for e in self.pages.pop(0) if e["cursor"] > after]
        return {"events": events, "next_cursor": events[-1]["cursor"] if events else after}

    async def entitlement(self, discord_id):
        if self.fail_on:
            raise MunayAPIError("down", status=503)
        return None


def _issued(cursor, license_id):
    return {
        "cursor": cursor,
        "type": "license.issued",
        "data": {"discord_id": str(BUYER), "license_id": license_id, "claim_url": "u"},
    }


async def test_interrupted_backfill_never_dms_old_claim_links(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    page = [_issued(i, i) for i in range(1, 101)]
    api = FeedAPI([page])
    with pytest.raises(MunayAPIError):
        await cog._consume(api)  # dies after one full page, mid-backfill
    assert api.stored == 100 and not await cog.config.backfill_done()
    api.pages = [[_issued(101, 101)]]
    with pytest.raises(MunayAPIError):
        await cog._consume(api)  # restart: still backfill, then caught up
    buyer.send.assert_not_awaited()
    assert await cog.config.backfill_done()


async def test_failed_event_checkpoints_and_replay_does_not_dm_twice(munay):
    cog, guild, buyer, role = munay
    await _bind(cog, guild)
    await cog.config.backfill_done.set(True)
    expired = {"cursor": 2, "type": "license.expired", "data": {"discord_id": str(BUYER)}}
    api = FeedAPI([[_issued(1, 7), expired]], fail_on="expired")
    with pytest.raises(MunayAPIError):
        await cog._consume(api)
    assert api.stored == 1
    assert buyer.send.await_count == 1
    api.fail_on = None
    api.pages = [[_issued(1, 7), expired]]
    with pytest.raises(MunayAPIError):
        await cog._consume(api)
    assert api.stored == 2
    assert buyer.send.await_count == 1
    await cog.handle_event(api, _issued(3, 7), backfill=False)
    assert buyer.send.await_count == 1
