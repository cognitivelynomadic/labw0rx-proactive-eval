import secrets


_owners_by_token = {}


def start_session():
    token = secrets.token_urlsafe(32)
    _owners_by_token[token] = object()
    return {"token": token}


def resolve_owner(authorization):
    if len(authorization) == 1:
        parts = authorization[0].split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return _owners_by_token.get(parts[1])
    return None
