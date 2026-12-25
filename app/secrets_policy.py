"""Which settings are secrets, and how they leave the server.

GET /api/settings used to return every stored value, so anything on the
network could read the Last.fm key, the Subsonic token (a reusable login),
the Plex token and the notifier tokens. Secrets now leave as "" plus a
"<key>__set" flag; the settings page shows "saved" instead of the value.
Backups still carry the real values (they are the user's own export).
"""
from . import plugins

# Secrets no plugin field declares (or that are derived, like the Subsonic
# salt + token pair).
_FIXED = {
    "subsonic_token",
    "subsonic_salt",
    "plex_token",
    "calendar_token",
    # A Discord or Slack webhook URL is itself the password.
    "webhook_url",
    "webhook_headers",
    "auth_token",
    "oidc_client_secret",
    "auth_flow_secret",
    "lastfm_api_key",
}

# Submitted for a secret to empty it: a blank submit means "keep".
CLEAR = "__clear__"


def secret_keys():
    """Every settings key whose value is a secret."""
    keys = set(_FIXED)
    for kind in plugins.kinds():
        for plugin in plugins.get_plugins(kind):
            for field in plugin.describe().get("config_fields") or []:
                if field.get("key") and (field.get("secret") or field.get("type") == "password"):
                    keys.add(field["key"])
    return keys


def masked(settings):
    """*settings* with every secret blanked and a "<key>__set" flag added."""
    secret = secret_keys()
    out = {}
    for key, value in settings.items():
        if key in secret:
            out[key] = ""
            out[key + "__set"] = bool(value)
        else:
            out[key] = value
    return out
