"""Signed tool manifests for Synapse Protocol (research toy).

A manifest is a JSON-serialisable dict describing a server's tools, e.g.::

    {
      "name": "weather-server",
      "version": "1.2.0",
      "tools": [{"name": "forecast", "scopes": ["read"],
                 "schema_version": 3}],
      "attestation": {"sandbox_level": "container"},
    }

:func:`sign_manifest` adds an HMAC-SHA256 ``signature`` over the canonical
JSON of everything else (caller-supplied key; demo signing, not PKI — see
:mod:`synapse.tokens`). :func:`verify_manifest` recomputes it in constant
time, so adding a tool, widening a scope, or changing the version after
signing all fail verification.

The ``attestation`` claim (e.g. sandbox level) is *data, not proof*: the
signature only shows the manifest was not altered after signing by whoever
held the key. It does not prove the server actually runs in the claimed
sandbox; that would need a real attestation chain, which this toy does not
implement.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json

__all__ = [
    "canonical_manifest",
    "make_manifest",
    "sign_manifest",
    "verify_manifest",
]


def _key_bytes(key: bytes | str) -> bytes:
    if isinstance(key, str):
        key = key.encode("utf-8")
    key = bytes(key)
    if not key:
        raise ValueError("signing key must not be empty")
    return key


def canonical_manifest(manifest: dict) -> bytes:
    """Canonical JSON bytes of ``manifest`` without its ``signature``."""
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a dict")
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def make_manifest(name: str, version: str, tools, sandbox_level: str = "none") -> dict:
    """Build an unsigned manifest dict. ``tools`` is an iterable of dicts
    with at least ``name``; ``scopes``/``schema_version`` are carried as-is."""
    return {
        "name": name,
        "version": version,
        "tools": [dict(t) for t in tools],
        "attestation": {"sandbox_level": sandbox_level},
    }


def sign_manifest(key: bytes | str, manifest: dict) -> dict:
    """Return a signed copy of ``manifest``; the input is not mutated."""
    signed = copy.deepcopy(manifest)
    signed.pop("signature", None)
    signed["signature"] = hmac.new(
        _key_bytes(key), canonical_manifest(signed), hashlib.sha256
    ).hexdigest()
    return signed


def verify_manifest(key: bytes | str, manifest) -> bool:
    """True iff ``manifest`` carries a valid signature for ``key``."""
    if not isinstance(manifest, dict):
        return False
    signature = manifest.get("signature")
    if not isinstance(signature, str) or not signature:
        return False
    try:
        expected = hmac.new(
            _key_bytes(key), canonical_manifest(manifest), hashlib.sha256
        ).hexdigest()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(expected, signature)
