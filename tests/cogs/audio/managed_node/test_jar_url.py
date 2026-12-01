from pathlib import Path
from unittest.mock import MagicMock

import pytest

from kaxbot.cogs.audio.errors import LavalinkDownloadFailed
from kaxbot.cogs.audio.managed_node import version_pins
from kaxbot.cogs.audio.manager import ServerManager

_AUDIO_GUIDE = Path(__file__).resolve().parents[4] / "docs" / "cog_guides" / "audio.rst"


def test_default_lavalink_download_url_points_to_upstream_release(monkeypatch):
    """@REQ-AUDIO-001: Default JAR URL must target Cog-Creators/Lavalink-Jars for JAR_VERSION."""
    monkeypatch.delenv("KAXBOT_LAVALINK_JAR_URL", raising=False)
    expected = (
        "https://github.com/Cog-Creators/Lavalink-Jars/releases/download/"
        f"{version_pins.JAR_VERSION}/Lavalink.jar"
    )
    assert ServerManager.LAVALINK_DOWNLOAD_URL == expected
    assert "KAXCAV/Lavalink-Jars" not in ServerManager.LAVALINK_DOWNLOAD_URL

    manager = ServerManager(MagicMock(), MagicMock())
    assert manager.lavalink_download_url == expected


def test_lavalink_download_url_env_override_is_used_by_downloader(monkeypatch):
    """@REQ-AUDIO-001: KAXBOT_LAVALINK_JAR_URL overrides the download URL at runtime."""
    custom_url = "https://mirror.example.invalid/custom/Lavalink.jar"
    monkeypatch.setenv("KAXBOT_LAVALINK_JAR_URL", custom_url)

    manager = ServerManager(MagicMock(), MagicMock())
    assert manager.lavalink_download_url == custom_url


async def test_download_jar_requests_resolved_url(monkeypatch):
    """@REQ-AUDIO-001: ServerManager._download_jar fetches manager.lavalink_download_url."""
    custom_url = "https://mirror.example.invalid/releases/Lavalink.jar"
    monkeypatch.setenv("KAXBOT_LAVALINK_JAR_URL", custom_url)

    captured_urls = []

    class _FakeResponse:
        status = 404

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        def get(self, url):
            captured_urls.append(url)
            return _FakeResponse()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr("kaxbot.cogs.audio.manager.aiohttp.ClientSession", _FakeSession)

    manager = ServerManager(MagicMock(), MagicMock())
    with pytest.raises(LavalinkDownloadFailed):
        await manager._download_jar()

    assert captured_urls == [custom_url]


def test_audio_docs_reference_upstream_lavalink_jars():
    """@REQ-AUDIO-001: Audio docs must not point users to non-existent KAXCAV/Lavalink-Jars."""
    guide_text = _AUDIO_GUIDE.read_text(encoding="utf-8")
    assert "KAXCAV/Lavalink-Jars" not in guide_text
    assert "Cog-Creators/Lavalink-Jars" in guide_text
