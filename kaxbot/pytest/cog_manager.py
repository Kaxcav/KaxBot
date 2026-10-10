import pytest

__all__ = ["cog_mgr", "default_dir"]


@pytest.fixture()
def cog_mgr(kaxbot):
    return kaxbot._cog_mgr


@pytest.fixture()
def default_dir(kaxbot):
    return kaxbot._main_dir
