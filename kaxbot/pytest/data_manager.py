import pytest

from kaxbot.core import data_manager

__all__ = ["cleanup_datamanager", "data_mgr_config", "cog_instance"]


@pytest.fixture(autouse=True)
def cleanup_datamanager():
    data_manager.basic_config = None


@pytest.fixture()
def data_mgr_config(tmpdir):
    default = data_manager.basic_config_default.copy()
    default["DATA_PATH"] = str(tmpdir)
    return default


@pytest.fixture()
def cog_instance():
    thing = type("CogTest", (object,), {})
    return thing()
