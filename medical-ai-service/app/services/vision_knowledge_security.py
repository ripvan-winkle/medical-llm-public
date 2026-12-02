"""Server-side invitation signatures for Vision knowledge requests."""

import hashlib
import hmac
import math
import re
import time
from pathlib import Path
from uuid import UUID

from fastapi import Request

from app.services.vision_pilot_receipt import canonical, failure
from app.vision_pilot_server import read_private

PROTOCOL = "vision-knowledge-v1"
IDENTITY_HEADERS = (
    "x-vision-actor",
    "x-vision-record",
    "x-vision-run",
    "x-vision-conversation",
    "x-vision-body-revision",
)
MAX_SIGNATURE_AGE_SECONDS = 60


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def invitation(keys, actor: str, *, trust_invites: bool):
    explicit = keys["invitees"].get(actor)
    trusted = keys.get("trusted_invite_signer") if trust_invites else None
    if trusted is None:
        return keys["invitees"][actor]
    if set(trusted) != {"epoch", "revoked_actors", "actor_epochs"} or str(UUID(trusted["epoch"])) != trusted["epoch"]:
        raise ValueError
    revoked = trusted["revoked_actors"]
    epochs = trusted["actor_epochs"]
    if (not isinstance(revoked, list) or not isinstance(epochs, dict) or actor in revoked
            or any(str(UUID(value)) != value for value in revoked)):
        raise ValueError
    if explicit is None:
        explicit = {"role": "invited", "epoch": trusted["epoch"]}
    return {**explicit, "epoch": epochs.get(actor, explicit["epoch"])}


def unexpired(value, now: float, *, optional: bool) -> bool:
    if value is None and optional:
        return True
    expiry = float(value)
    return math.isfinite(expiry) and now < expiry


def authorize(request: Request, keyring: Path, body: bytes, *, trust_invites: bool = False) -> str:
    try:
        supplied = request.headers["authorization"]
        parts = tuple(request.headers[name] for name in IDENTITY_HEADERS)
        stamp = request.headers["x-vision-time"]
        signature = request.headers["x-vision-signature"]
        if (
            request.scope["query_string"]
            or any(str(UUID(value)) != value for value in parts[:4])
            or not re.fullmatch(r"[0-9a-f]{64}", parts[4])
            or not re.fullmatch(r"[0-9]{10}", stamp)
            or not re.fullmatch(r"[0-9a-f]{64}", signature)
        ):
            raise ValueError
        keys = read_private(keyring)
        grant = invitation(keys, parts[0], trust_invites=trust_invites)
        dynamic = trust_invites and keys.get("trusted_invite_signer") is not None
        secret = bytes.fromhex(keys["actor_signing"])
        token = keys["query"]
        now = time.time()
        if (
            grant["role"] != "invited"
            or not unexpired(keys.get("expires_at"), now, optional=dynamic)
            or not unexpired(grant.get("expires_at"), now, optional=dynamic)
            or abs(now - int(stamp)) > MAX_SIGNATURE_AGE_SECONDS
            or str(UUID(grant["epoch"])) != grant["epoch"]
            or len(secret) != 32
            or len(token) < 32
            or not hmac.compare_digest(supplied.encode(), ("Bearer " + token).encode())
        ):
            raise ValueError
        signed = "\n".join((PROTOCOL, request.method, request.url.path, *parts, stamp, digest(body)))
        expected = hmac.new(secret, signed.encode(), "sha256").hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError
        return digest(canonical([*parts, grant["epoch"]]))
    except (KeyError, OSError, ValueError, TypeError, AttributeError, OverflowError):
        raise failure(403, "ACCESS_CHANGED") from None
