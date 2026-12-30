from contextlib import AsyncExitStack

import pytest

import src.main as main_module
import src.extensions as extensions_module
from src.common.database.repositories.user_repo import UserRepository
from tests.conftest import get_test_password_hash, override_settings


@pytest.mark.asyncio
async def test_lifespan_runs_startup_steps_in_order(monkeypatch):
    calls: list[str] = []

    monkeypatch.setattr(main_module, "check_startup_settings", lambda _settings: calls.append("check_startup_settings"))
    monkeypatch.setattr(main_module, "init_db", lambda: calls.append("init_db"))
    monkeypatch.setattr(main_module, "seed_admin_user", lambda _db, _settings: calls.append("seed_admin_user"))
    monkeypatch.setattr(
        main_module,
        "setup_langfuse_instrumentation",
        lambda: calls.append("setup_langfuse_instrumentation"),
    )
    monkeypatch.setattr(
        main_module.engine,
        "dispose",
        lambda: calls.append("dispose"),
    )
    monkeypatch.setattr(extensions_module, "load_extensions", lambda: calls.append("load_extensions"))

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(main_module.lifespan(main_module.app))

    assert calls == [
        "check_startup_settings",
        "init_db",
        "seed_admin_user",
        "load_extensions",
        "setup_langfuse_instrumentation",
        "dispose",
    ]


@pytest.mark.unit
class TestSeedAdminUser:
    """Tests for the admin user that startup seeds."""

    @pytest.fixture(autouse=True)
    def fast_hash(self, monkeypatch):
        """Skip bcrypt so the tests stay fast."""
        monkeypatch.setattr(main_module, "hash_password", get_test_password_hash)

    def test_seeds_admin_from_seed_settings(self, test_db):
        with override_settings(
            seed_admin_username="owner", seed_admin_password="a-long-operator-password", dev_mode=False
        ) as settings:
            main_module.seed_admin_user(test_db, settings)

        user = UserRepository.get_by_username(test_db, "owner")
        assert user is not None
        assert user.is_admin is True
        assert UserRepository.get_by_username(test_db, main_module.DEV_ADMIN_USERNAME) is None

    def test_seeds_no_user_without_seed_settings_outside_dev_mode(self, test_db):
        with override_settings(seed_admin_username=None, seed_admin_password=None, dev_mode=False) as settings:
            main_module.seed_admin_user(test_db, settings)

        assert UserRepository.get_by_username(test_db, main_module.DEV_ADMIN_USERNAME) is None

    def test_seeds_dev_admin_in_dev_mode(self, test_db):
        with override_settings(seed_admin_username=None, seed_admin_password=None, dev_mode=True) as settings:
            main_module.seed_admin_user(test_db, settings)

        user = UserRepository.get_by_username(test_db, main_module.DEV_ADMIN_USERNAME)
        assert user is not None
        assert user.is_admin is True

    def test_seed_settings_take_priority_over_dev_mode(self, test_db):
        with override_settings(
            seed_admin_username="owner", seed_admin_password="a-long-operator-password", dev_mode=True
        ) as settings:
            main_module.seed_admin_user(test_db, settings)

        assert UserRepository.get_by_username(test_db, "owner") is not None
        assert UserRepository.get_by_username(test_db, main_module.DEV_ADMIN_USERNAME) is None
