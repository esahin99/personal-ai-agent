from datetime import datetime

import pytest

from personal_agent.config import Settings
from personal_agent.storage import Store
from personal_agent.tools import build_registry


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path / "data",
        approval="risky",
        web=False,
        timezone="Europe/Berlin",
        now=datetime(2027, 1, 4, 9, 30),  # a Monday
        max_steps=10,
    )


@pytest.fixture
def registry(settings):
    return build_registry(settings, Store(":memory:"))
