import pytest
from kaxbot.core import modlog

__all__ = ["mod"]


@pytest.fixture
async def mod(config, monkeypatch, kaxbot):
    from kaxbot.core import Config

    with monkeypatch.context() as m:
        m.setattr(Config, "get_conf", lambda *args, **kwargs: config)

        await modlog._init(kaxbot)
        return modlog
