"""Synapse Protocol — research toy for agent/tool communication.

Binary framing, per-tool capability tokens, signed tool manifests, and a
deterministic simulation against a *modelled* MCP-style JSON-RPC baseline
(not a measurement of any real MCP implementation).
"""

from .core import POLICIES, SCENARIOS, run_simulation
from .framing import (
    MAX_PAYLOAD_BYTES,
    Frame,
    FrameType,
    decode_frame,
    decode_frames,
    encode_frame,
)
from .manifest import make_manifest, sign_manifest, verify_manifest
from .tokens import CapabilityToken, attenuate, issue_token, verify_token

__version__ = "0.1.0"

__all__ = [
    "MAX_PAYLOAD_BYTES",
    "POLICIES",
    "SCENARIOS",
    "CapabilityToken",
    "Frame",
    "FrameType",
    "__version__",
    "attenuate",
    "decode_frame",
    "decode_frames",
    "encode_frame",
    "issue_token",
    "make_manifest",
    "run_simulation",
    "sign_manifest",
    "verify_manifest",
    "verify_token",
]
