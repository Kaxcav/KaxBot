import pytest

from kaxbot.cogs.permissions import Permissions
from kaxbot.core import Config


@pytest.fixture()
def permissions(config, monkeypatch, kaxbot):
    with monkeypatch.context() as m:
        m.setattr(Config, "get_conf", lambda *args, **kwargs: config)
        return Permissions(kaxbot)
