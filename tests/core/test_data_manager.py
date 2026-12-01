import json
from pathlib import Path

import pytest

from kaxbot.pytest.data_manager import *
from kaxbot.core import data_manager


def test_no_basic(cog_instance):
    with pytest.raises(RuntimeError):
        data_manager.core_data_path()

    with pytest.raises(RuntimeError):
        data_manager.cog_data_path(cog_instance)


def test_core_path(data_mgr_config, tmpdir, monkeypatch):
    conf_path = tmpdir.join("config.json")
    conf_path.write(json.dumps({"test_instance": data_mgr_config}))
    monkeypatch.setattr(data_manager, "config_file", Path(str(conf_path)))
    monkeypatch.setattr(data_manager, "_instance_name", None)

    data_manager.load_basic_configuration("test_instance")

    assert data_manager.core_data_path().parent == Path(data_mgr_config["DATA_PATH"]).resolve()
