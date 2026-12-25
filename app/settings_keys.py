"""Which settings keys may be written from outside: the UI and a backup."""

from . import auth, db, plugins, secrets_policy


def writable():
    """Every settings key the UI may write.

    The defaults table plus whatever the plugins declare, because a plugin that
    adds a field shouldn't also have to register a default somewhere else --
    that mismatch silently dropped the value on save.
    """
    allowed = set(db.DEFAULT_SETTINGS)
    for kind in plugins.kinds():
        for plugin in plugins.get_plugins(kind):
            described = plugin.describe()
            for field in described.get("config_fields") or []:
                if field.get("key"):
                    allowed.add(field["key"])
            if described.get("enabled_setting"):
                allowed.add(described["enabled_setting"])
    # Sign-in settings change only through /api/auth/* and the setup
    # wizard, which check that the change can't lock the owner out.
    return {key for key in allowed if not auth.is_protected(key)}


def restorable():
    """Every settings key a backup carries and a restore writes."""
    secrets = {k for k in secrets_policy.secret_keys() if not auth.is_protected(k)}
    # The Subsonic password is only ever turned into a salt and token.
    return (writable() | secrets) - {"subsonic_password"}
