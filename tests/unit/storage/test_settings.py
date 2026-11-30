"""User settings: defaults, validation, atomic write, theme round-trip (M3)."""

import os
import stat
from pathlib import Path

import pytest

from mssql_manager_tui.storage.settings import (
    DEFAULT_THEME,
    Settings,
    SettingsError,
    SettingsStore,
)
from tests.conftest import posix_modes


def test_absent_file_yields_defaults(tmp_path: Path) -> None:
    """First run is not an error: every setting has a documented default."""
    store = SettingsStore(tmp_path / "settings.toml")
    settings = store.load()
    assert settings.theme == DEFAULT_THEME
    assert settings.fetch_limit == 1000
    assert settings.delete_confirm_threshold == 50
    assert settings.last_profile is None


def test_save_load_round_trip(tmp_path: Path) -> None:
    """The file reloads identically and no scratch file is left behind."""
    store = SettingsStore(tmp_path / "settings.toml")
    saved = Settings(theme="high-contrast", fetch_limit=250, last_profile="catalog-prod")
    store.save(saved)
    assert store.load() == saved
    assert not (tmp_path / "settings.toml.tmp").exists()


@posix_modes
def test_saved_file_is_owner_only(tmp_path: Path) -> None:
    """0600 on the file that names the last profile (S-sec-2)."""
    store = SettingsStore(tmp_path / "settings.toml")
    store.save(Settings())
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600


def test_unknown_keys_are_ignored_for_forward_compatibility(tmp_path: Path) -> None:
    """A file written by a newer version must not break an older one."""
    path = tmp_path / "settings.toml"
    path.write_text('theme = "light"\nfuture_option = 42\n', encoding="utf-8")
    settings = SettingsStore(path).load()
    assert settings.theme == "light"


def test_type_mismatch_is_reported_with_the_key_name(tmp_path: Path) -> None:
    """A malformed value names the setting instead of silently defaulting."""
    path = tmp_path / "settings.toml"
    path.write_text('fetch_limit = "many"\n', encoding="utf-8")
    with pytest.raises(SettingsError, match="fetch_limit"):
        SettingsStore(path).load()


def test_invalid_toml_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("theme = \n", encoding="utf-8")
    with pytest.raises(SettingsError):
        SettingsStore(path).load()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"theme": "  "}, "theme"),
        ({"fetch_limit": 0}, "fetch_limit"),
        ({"delete_confirm_threshold": -1}, "delete_confirm_threshold"),
        ({"rowcount_advisory_above": -5}, "rowcount_advisory_above"),
    ],
)
def test_invalid_settings_are_rejected_at_construction(
    kwargs: dict[str, object], message: str
) -> None:
    """Bad values fail loudly when constructed, not when used later."""
    with pytest.raises(SettingsError, match=message):
        Settings(**kwargs)  # type: ignore[arg-type]


def test_boolean_is_not_accepted_where_a_count_is_expected(tmp_path: Path) -> None:
    """``fetch_limit = true`` is a config mistake, not "one row"."""
    path = tmp_path / "settings.toml"
    path.write_text("fetch_limit = true\n", encoding="utf-8")
    with pytest.raises(SettingsError, match="fetch_limit"):
        SettingsStore(path).load()


def test_with_helpers_return_copies(tmp_path: Path) -> None:
    """``with_*`` returns a new value; the original is untouched (frozen dataclass)."""
    store = SettingsStore(tmp_path / "settings.toml")
    original = Settings()
    switched = original.with_theme("light").with_last_profile("dev")
    assert original.theme == DEFAULT_THEME
    assert original.last_profile is None
    assert switched.theme == "light"
    assert switched.last_profile == "dev"
    assert store.path == tmp_path / "settings.toml"


def test_update_persists_the_change(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.toml")
    updated = store.update(Settings(), theme="high-contrast")
    assert updated.theme == "high-contrast"
    assert SettingsStore(store.path).load().theme == "high-contrast"


def test_allow_keyless_writes_is_off_by_default() -> None:
    """The destructive escape hatch must never be the default."""
    assert Settings().allow_keyless_writes is False


def test_allow_keyless_writes_is_read_from_the_file(tmp_path: Path) -> None:
    """The refusal message names this key, so the key has to actually work."""
    path = tmp_path / "settings.toml"
    path.write_text("allow_keyless_writes = true\n", encoding="utf-8")
    assert SettingsStore(path).load().allow_keyless_writes is True


def test_allow_keyless_writes_rejects_a_non_boolean(tmp_path: Path) -> None:
    """A string "true" must not be silently truthy."""
    path = tmp_path / "settings.toml"
    path.write_text('allow_keyless_writes = "yes"\n', encoding="utf-8")
    with pytest.raises(SettingsError, match="expected a boolean"):
        SettingsStore(path).load()


def test_filter_prompt_threshold_defaults_to_one_hundred() -> None:
    """The large-table prompt fires above 100 rows unless the user says otherwise."""
    assert Settings().filter_prompt_threshold == 100


def test_filter_prompt_threshold_is_read_from_the_file(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text("filter_prompt_threshold = 5000\n", encoding="utf-8")
    assert SettingsStore(path).load().filter_prompt_threshold == 5000


def test_filter_prompt_threshold_may_be_zero_to_opt_out(tmp_path: Path) -> None:
    """0 is the documented "never ask" value, so it must be accepted, not rejected."""
    path = tmp_path / "settings.toml"
    path.write_text("filter_prompt_threshold = 0\n", encoding="utf-8")
    assert SettingsStore(path).load().filter_prompt_threshold == 0


def test_filter_prompt_threshold_rejects_a_negative_value() -> None:
    with pytest.raises(SettingsError, match="filter_prompt_threshold"):
        Settings(filter_prompt_threshold=-1)
