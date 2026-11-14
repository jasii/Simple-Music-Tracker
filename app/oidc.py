"""Single sign-on (OpenID Connect). Filled in by a later step; for now SSO
is never configured."""


def configured():
    return False


def public_state():
    return {"enabled": False, "configured": False, "label": "Sign in with SSO"}
