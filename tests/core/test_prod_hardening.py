import json
from unittest.mock import AsyncMock, MagicMock

from packaging.version import Version

from kaxbot import __version__
from kaxbot.cogs.general.general import General
from kaxbot.cogs.modlog.modlog import ModLog
from kaxbot.cogs.reports.reports import Reports
from kaxbot.cogs.streams.streams import Streams
from kaxbot.cogs.warnings.warnings import Warnings
from kaxbot.core._drivers.postgres.postgres import PostgresDriver
from kaxbot.core.core_commands import Core
from kaxbot.core.utils._internal_utils import fetch_latest_version


class _FakeHttpResponse:
    def __init__(self, status: int, payload, content_type: str = "application/json"):
        self.status = status
        self._payload = payload
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeClientSession:
    def __init__(self, responder):
        self._responder = responder

    def get(self, url, headers=None):
        return self._responder(str(url), headers or {})

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


async def test_version_check_github_releases_404_returns_current_without_error(monkeypatch):
    """@REQ-VER-001: Missing GitHub release returns current version cleanly without PyPI errors."""
    monkeypatch.delenv("KAXBOT_SIMPLE_API_URL", raising=False)
    monkeypatch.setenv("KAXBOT_RELEASES_API_URL", "https://api.example.invalid/releases")

    captured = []

    def responder(url, headers):
        captured.append((url, headers))
        return _FakeHttpResponse(404, {"message": "Not Found"})

    monkeypatch.setattr(
        "kaxbot.core.utils._internal_utils.aiohttp.ClientSession",
        lambda *a, **kw: _FakeClientSession(responder),
    )

    latest = await fetch_latest_version()
    assert latest.version == Version(__version__)
    assert captured and captured[0][0] == "https://api.example.invalid/releases"


async def test_version_check_github_releases_parses_latest_non_draft_tag(monkeypatch):
    """@REQ-VER-001: GitHub Releases response selects highest non-draft, non-prerelease tag."""
    monkeypatch.delenv("KAXBOT_SIMPLE_API_URL", raising=False)
    monkeypatch.setenv("KAXBOT_RELEASES_API_URL", "https://api.example.invalid/releases")

    payload = [
        {"tag_name": "v9.9.9", "draft": True, "prerelease": False, "assets": []},
        {"tag_name": "v2.0.0rc1", "draft": False, "prerelease": True, "assets": []},
        {
            "tag_name": "v1.4.2",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "KaxBot-1.4.2-py3-none-any.whl",
                    "browser_download_url": "https://example.invalid/KaxBot-1.4.2.whl",
                    "size": 1234,
                }
            ],
        },
        {"tag_name": "1.2.0", "draft": False, "prerelease": False, "assets": []},
    ]

    monkeypatch.setattr(
        "kaxbot.core.utils._internal_utils.aiohttp.ClientSession",
        lambda *a, **kw: _FakeClientSession(lambda u, h: _FakeHttpResponse(200, payload)),
    )

    latest = await fetch_latest_version(include_prereleases=False)
    assert latest.version == Version("1.4.2")
    assert "KaxBot-1.4.2-py3-none-any.whl" in latest.files


async def test_version_check_preserves_custom_simple_api_when_configured(monkeypatch):
    """@REQ-VER-001: Explicit KAXBOT_SIMPLE_API_URL preserves PEP 691 Simple API parsing."""
    monkeypatch.setenv("KAXBOT_SIMPLE_API_URL", "https://pypi.example.invalid/simple/")
    payload = {
        "meta": {"api-version": "1.1"},
        "files": [
            {
                "filename": "kaxbot-1.3.0-py3-none-any.whl",
                "url": "https://pypi.example.invalid/files/kaxbot-1.3.0-py3-none-any.whl",
                "hashes": {},
                "requires-python": ">=3.8.1,<3.12",
                "yanked": False,
                "size": 4096,
            }
        ],
    }

    monkeypatch.setattr(
        "kaxbot.core.utils._internal_utils.aiohttp.ClientSession",
        lambda *a, **kw: _FakeClientSession(
            lambda u, h: _FakeHttpResponse(200, payload, "application/vnd.pypi.simple.v1+json")
        ),
    )

    latest = await fetch_latest_version(include_prereleases=False)
    assert latest.version == Version("1.3.0")


async def test_shared_api_tokens_hydrate_from_env_without_overwriting_explicit_config(
    kaxbot, monkeypatch
):
    """@REQ-ENVAPI-001: Env vars hydrate shared API tokens while preserving `[p]set api` values."""
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "env-spot-id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "env-spot-secret")
    monkeypatch.setenv("TWITCH_CLIENT_ID", "env-twitch-id")
    monkeypatch.setenv("GIPHY_API_KEY", "env-giphy-key")
    monkeypatch.setenv("KAXBOT_API_CUSTOMSVC__API_KEY", "env-custom-key")
    monkeypatch.setenv(
        "KAXBOT_API_TOKENS_JSON",
        json.dumps({"youtube": {"api_key": "json-yt-key"}}),
    )

    try:
        await kaxbot.set_shared_api_tokens("spotify", client_id="explicit-spot-id")
        await kaxbot._hydrate_env_api_tokens()

        spotify = await kaxbot.get_shared_api_tokens("spotify")
        assert spotify["client_id"] == "explicit-spot-id"
        assert spotify["client_secret"] == "env-spot-secret"

        assert (await kaxbot.get_shared_api_tokens("twitch"))["client_id"] == "env-twitch-id"
        assert (await kaxbot.get_shared_api_tokens("GIPHY"))["api_key"] == "env-giphy-key"
        assert (await kaxbot.get_shared_api_tokens("customsvc"))["api_key"] == "env-custom-key"
        assert (await kaxbot.get_shared_api_tokens("youtube"))["api_key"] == "json-yt-key"

        all_tokens = await kaxbot.get_shared_api_tokens()
        assert all_tokens["spotify"]["client_id"] == "explicit-spot-id"
        assert all_tokens["GIPHY"]["api_key"] == "env-giphy-key"
    finally:
        await kaxbot.close()


async def test_dual_mode_hybrid_commands_register_and_auto_enable_in_tree(kaxbot, monkeypatch):
    """@REQ-SLASH-001: Core and built-in cogs register hybrid commands in both prefix and KaxTree."""
    monkeypatch.setattr(kaxbot, "register_rpc_handler", lambda *a, **kw: None)
    cogs = [
        Core(kaxbot),
        General(kaxbot),
        ModLog(kaxbot),
        Warnings(kaxbot),
        Reports(kaxbot),
        Streams(kaxbot),
    ]
    try:
        for cog in cogs:
            await kaxbot.add_cog(cog)

        expected_slash = {
            "ping",
            "info",
            "uptime",
            "roll",
            "flip",
            "stopwatch",
            "lmgtfy",
            "serverinfo",
            "urban",
            "case",
            "reason",
            "mywarnings",
            "report",
            "twitchstream",
            "youtubestream",
            "picarto",
            "kickstream",
        }

        for cmd_name in expected_slash:
            assert kaxbot.get_command(cmd_name) is not None, f"Missing prefix command {cmd_name}"

        # By default (without KAXBOT_AUTO_ENABLE_SLASH), global slash commands sit in KaxTree's pool
        monkeypatch.delenv("KAXBOT_AUTO_ENABLE_SLASH", raising=False)
        await kaxbot.tree.kax_check_enabled()
        pooled = set(kaxbot.tree._disabled_global_commands.keys()) | {
            c.name for c in kaxbot.tree.get_commands()
        }
        assert expected_slash.issubset(pooled)

        # With KAXBOT_AUTO_ENABLE_SLASH=1, all hybrid slash commands become active in KaxTree
        monkeypatch.setenv("KAXBOT_AUTO_ENABLE_SLASH", "1")
        await kaxbot.tree.kax_check_enabled()
        active_names = {c.name for c in kaxbot.tree.get_commands()}
        assert expected_slash.issubset(active_names)
    finally:
        for cog in cogs:
            if hasattr(cog, "session") and not cog.session.closed:
                await cog.session.close()
        await kaxbot.close()


async def test_postgres_driver_uses_database_url_when_pghost_absent(monkeypatch):
    """@REQ-PG-001: PostgresDriver.initialize maps Railway DATABASE_URL to asyncpg dsn."""
    monkeypatch.delenv("PGHOST", raising=False)
    expected_dsn = "postgresql://db.railway.internal:5432/railway"
    monkeypatch.setenv("DATABASE_URL", expected_dsn)

    fake_pool = MagicMock()
    fake_pool.execute = AsyncMock()
    fake_pool.close = AsyncMock()
    captured_kwargs = {}

    async def fake_create_pool(**kwargs):
        captured_kwargs.update(kwargs)
        return fake_pool

    fake_asyncpg = MagicMock()
    fake_asyncpg.create_pool = fake_create_pool
    monkeypatch.setattr("kaxbot.core._drivers.postgres.postgres.asyncpg", fake_asyncpg)
    monkeypatch.setattr(PostgresDriver, "_pool", None)

    await PostgresDriver.initialize()
    assert captured_kwargs["dsn"] == expected_dsn
    fake_pool.execute.assert_awaited_once()
