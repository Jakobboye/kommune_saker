import pytest

from app.config import Settings
from app.db import Database


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        request_delay_seconds=0,
        app_timezone="Europe/Oslo",
    )


@pytest.fixture
def database(settings: Settings):
    value = Database(settings.database_path)
    yield value
    value.close()

