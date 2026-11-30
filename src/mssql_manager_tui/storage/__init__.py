"""Persistent storage: connection profiles (TOML, no secrets), user settings, secret stores.

All files live in the platformdirs config directory and honour the
``MSSQL_MANAGER_CONFIG_DIR`` override (DESIGN §8.3).
"""

from .audit import AuditEntry, AuditLog, AuditLogError, assert_no_credentials
from .paths import (
    APP_NAME,
    audit_log_path,
    config_dir,
    keybindings_path,
    legacy_config_dirs,
    log_file_path,
    migrate_legacy_config,
    profiles_path,
    settings_path,
)
from .profiles import ProfileError, ProfileStore
from .secrets import (
    EphemeralSecretStore,
    KeyringSecretStore,
    SecretStore,
    SecretStoreError,
    default_secret_store,
    resolve_password,
    secret_ref_for,
)
from .settings import Settings, SettingsError, SettingsStore

__all__ = [
    "APP_NAME",
    "AuditEntry",
    "AuditLog",
    "AuditLogError",
    "EphemeralSecretStore",
    "KeyringSecretStore",
    "ProfileError",
    "ProfileStore",
    "SecretStore",
    "SecretStoreError",
    "Settings",
    "SettingsError",
    "SettingsStore",
    "assert_no_credentials",
    "audit_log_path",
    "config_dir",
    "default_secret_store",
    "keybindings_path",
    "legacy_config_dirs",
    "log_file_path",
    "migrate_legacy_config",
    "profiles_path",
    "resolve_password",
    "secret_ref_for",
    "settings_path",
]
