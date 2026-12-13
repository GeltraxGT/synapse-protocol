"""Per-tool capability tokens for Synapse Protocol (research toy).

A token grants named ``scopes`` on exactly one ``tool``, until an
``expiry_tick``, for at most ``max_calls`` uses, with a ``nonce`` for replay
tracking by the verifier. Tokens are HMAC-SHA256 signed with a key supplied
by the caller — this module never hardcodes a secret, and callers in this
repo pass an obviously-labelled demo key. HMAC is symmetric: anyone who can
verify can also mint, so this is *not* PKI and not a production credential
design (see SPEC/THREAT_MODEL in slice B). A real design would use
asymmetric signatures or macaroon-style caveat chaining so attenuation does
not need the signing key; here :func:`attenuate` re-signs with the caller's
key after proving the parent token genuine and the child strictly narrower.

A token is valid at tick ``t`` while ``t <= expiry_tick`` and while
``calls_used < max_calls``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass

__all__ = [
    "CapabilityToken",
    "attenuate",
    "issue_token",
    "verify_token",
]


def _key_bytes(key: bytes | str) -> bytes:
    if isinstance(key, str):
        key = key.encode("utf-8")
    key = bytes(key)
    if not key:
        raise ValueError("signing key must not be empty")
    return key


def _validate_fields(tool, scopes, expiry_tick, nonce, max_calls) -> frozenset:
    if not isinstance(tool, str) or not tool:
        raise ValueError("tool must be a non-empty string")
    scopes = frozenset(scopes)
    for scope in scopes:
        if not isinstance(scope, str) or not scope:
            raise ValueError("scopes must be non-empty strings")
    if not isinstance(expiry_tick, int) or isinstance(expiry_tick, bool) or expiry_tick < 0:
        raise ValueError("expiry_tick must be a non-negative int")
    if not isinstance(nonce, str) or not nonce:
        raise ValueError("nonce must be a non-empty string")
    if not isinstance(max_calls, int) or isinstance(max_calls, bool) or max_calls < 1:
        raise ValueError("max_calls must be a positive int")
    return scopes


def _canonical(tool, scopes, expiry_tick, nonce, max_calls) -> bytes:
    return json.dumps(
        {
            "tool": tool,
            "scopes": sorted(scopes),
            "expiry_tick": expiry_tick,
            "nonce": nonce,
            "max_calls": max_calls,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sign(key: bytes, tool, scopes, expiry_tick, nonce, max_calls) -> str:
    return hmac.new(
        key, _canonical(tool, scopes, expiry_tick, nonce, max_calls), hashlib.sha256
    ).hexdigest()


@dataclass(frozen=True)
class CapabilityToken:
    tool: str
    scopes: frozenset
    expiry_tick: int
    nonce: str
    max_calls: int
    signature: str

    def to_dict(self) -> dict:
        return {
            "tool": self.tool,
            "scopes": sorted(self.scopes),
            "expiry_tick": self.expiry_tick,
            "nonce": self.nonce,
            "max_calls": self.max_calls,
            "signature": self.signature,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "CapabilityToken":
        scopes = _validate_fields(
            data["tool"], data["scopes"], data["expiry_tick"],
            data["nonce"], data["max_calls"],
        )
        return cls(
            tool=data["tool"],
            scopes=scopes,
            expiry_tick=data["expiry_tick"],
            nonce=data["nonce"],
            max_calls=data["max_calls"],
            signature=str(data["signature"]),
        )


def issue_token(
    key: bytes | str,
    tool: str,
    scopes,
    expiry_tick: int,
    nonce: str,
    max_calls: int,
) -> CapabilityToken:
    scopes = _validate_fields(tool, scopes, expiry_tick, nonce, max_calls)
    signature = _sign(_key_bytes(key), tool, scopes, expiry_tick, nonce, max_calls)
    return CapabilityToken(tool, scopes, expiry_tick, nonce, max_calls, signature)


def verify_token(
    key: bytes | str,
    token: CapabilityToken,
    *,
    tool: str | None = None,
    required_scope: str | None = None,
    now_tick: int = 0,
    calls_used: int = 0,
) -> bool:
    """Return True only if signature, tool, scope, expiry and call budget
    all check out. Any tampering or mismatch returns False (never raises
    for a merely-invalid token, so callers can count rejections)."""
    try:
        scopes = _validate_fields(
            token.tool, token.scopes, token.expiry_tick, token.nonce, token.max_calls
        )
    except (ValueError, AttributeError, TypeError):
        return False
    expected = _sign(
        _key_bytes(key), token.tool, scopes,
        token.expiry_tick, token.nonce, token.max_calls,
    )
    if not hmac.compare_digest(expected, str(token.signature)):
        return False
    if tool is not None and token.tool != tool:
        return False
    if required_scope is not None and required_scope not in scopes:
        return False
    if now_tick > token.expiry_tick:
        return False
    if calls_used >= token.max_calls:
        return False
    return True


def attenuate(
    key: bytes | str,
    token: CapabilityToken,
    *,
    scopes=None,
    expiry_tick: int | None = None,
    max_calls: int | None = None,
) -> CapabilityToken:
    """Return a strictly-narrower-or-equal child token.

    Scopes may only shrink, expiry may only move earlier, ``max_calls`` may
    only drop. Any widening — or attenuating a token whose signature does
    not verify — raises ``ValueError``. The nonce is inherited so replay
    accounting stays attached to the original grant.
    """
    if not verify_token(key, token):
        raise ValueError("cannot attenuate a token that does not verify")
    new_scopes = token.scopes if scopes is None else frozenset(scopes)
    if not new_scopes <= token.scopes:
        raise ValueError("attenuation may not widen scopes")
    new_expiry = token.expiry_tick if expiry_tick is None else expiry_tick
    if new_expiry > token.expiry_tick:
        raise ValueError("attenuation may not extend expiry")
    new_max = token.max_calls if max_calls is None else max_calls
    if new_max > token.max_calls:
        raise ValueError("attenuation may not raise max_calls")
    # Re-validate narrowed values (e.g. max_calls >= 1, expiry >= 0).
    new_scopes = _validate_fields(
        token.tool, new_scopes, new_expiry, token.nonce, new_max
    )
    signature = _sign(_key_bytes(key), token.tool, new_scopes, new_expiry,
                      token.nonce, new_max)
    return CapabilityToken(token.tool, new_scopes, new_expiry, token.nonce,
                           new_max, signature)
