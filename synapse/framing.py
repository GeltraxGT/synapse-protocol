"""Binary framing for Synapse Protocol (research toy, stdlib only).

Wire format, all integers unsigned LEB128 varints::

    [type: 1 byte][stream_id: varint][payload_length: varint][payload]

Stream ids multiplex many logical calls over one connection; stream 0 is
reserved for connection-level frames (HELLO / HELLO_ACK / MANIFEST / CREDIT).
Encoding is deterministic: varints must be minimally encoded, so a given
frame has exactly one valid byte representation.

Decoding rejects (with ``ValueError``) truncated frames, payloads larger
than :data:`MAX_PAYLOAD_BYTES`, unknown frame types, overlong/non-canonical
varints, and varints that overflow 63 bits.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

__all__ = [
    "MAX_PAYLOAD_BYTES",
    "MAX_STREAM_ID",
    "Frame",
    "FrameType",
    "decode_frame",
    "decode_frames",
    "decode_varint",
    "encode_frame",
    "encode_varint",
]

#: Hard cap on one frame's payload. Larger results must be chunked
#: (RESULT_CHUNK) under credit-based backpressure; a peer announcing a
#: bigger frame is rejected before its payload is buffered.
MAX_PAYLOAD_BYTES = 1_048_576  # 1 MiB

MAX_STREAM_ID = (1 << 63) - 1

_MAX_VARINT_BYTES = 9  # 9 * 7 = 63 bits


class FrameType(IntEnum):
    HELLO = 1
    HELLO_ACK = 2
    CALL = 3
    RESULT_CHUNK = 4
    RESULT_END = 5
    ERROR = 6
    CREDIT = 7
    CANCEL = 8
    MANIFEST = 9


@dataclass(frozen=True)
class Frame:
    type: FrameType
    stream_id: int
    payload: bytes = b""

    def encode(self) -> bytes:
        return encode_frame(self.type, self.stream_id, self.payload)


def encode_varint(value: int) -> bytes:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("varint value must be an int")
    if value < 0 or value > MAX_STREAM_ID:
        raise ValueError(f"varint value out of range: {value}")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    """Decode one varint at ``offset``; return ``(value, next_offset)``."""
    result = 0
    shift = 0
    pos = offset
    while True:
        if pos >= len(data):
            raise ValueError("truncated varint")
        if pos - offset >= _MAX_VARINT_BYTES:
            raise ValueError("varint too long (overflows 63 bits)")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            break
        shift += 7
    # Canonical-form check: re-encoding must reproduce the same bytes,
    # which rejects overlong encodings such as b"\\x80\\x00" for 0.
    if encode_varint(result) != bytes(data[offset:pos]):
        raise ValueError("non-canonical (overlong) varint")
    return result, pos


def encode_frame(frame_type: FrameType, stream_id: int, payload: bytes = b"") -> bytes:
    try:
        ftype = FrameType(frame_type)
    except ValueError:
        raise ValueError(f"unknown frame type: {frame_type!r}") from None
    if not isinstance(stream_id, int) or isinstance(stream_id, bool):
        raise ValueError("stream_id must be an int")
    if stream_id < 0 or stream_id > MAX_STREAM_ID:
        raise ValueError(f"stream_id out of range: {stream_id}")
    payload = bytes(payload)
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"payload of {len(payload)} bytes exceeds cap {MAX_PAYLOAD_BYTES}; chunk it"
        )
    return (
        bytes([ftype.value])
        + encode_varint(stream_id)
        + encode_varint(len(payload))
        + payload
    )


def decode_frame(data: bytes) -> tuple[Frame, int]:
    """Decode the first frame in ``data``.

    Returns ``(frame, bytes_consumed)`` so callers can walk a stream buffer;
    use :func:`decode_frames` when the buffer must hold whole frames only.
    """
    data = bytes(data)
    if not data:
        raise ValueError("truncated frame: empty input")
    try:
        ftype = FrameType(data[0])
    except ValueError:
        raise ValueError(f"unknown frame type byte: {data[0]}") from None
    stream_id, pos = decode_varint(data, 1)
    length, pos = decode_varint(data, pos)
    if length > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"announced payload of {length} bytes exceeds cap {MAX_PAYLOAD_BYTES}"
        )
    end = pos + length
    if end > len(data):
        raise ValueError(
            f"truncated frame: payload needs {length} bytes, "
            f"only {len(data) - pos} available"
        )
    return Frame(ftype, stream_id, data[pos:end]), end


def decode_frames(data: bytes) -> list[Frame]:
    """Decode a buffer of concatenated frames; trailing bytes are an error."""
    frames: list[Frame] = []
    pos = 0
    data = bytes(data)
    while pos < len(data):
        frame, consumed = decode_frame(data[pos:])
        frames.append(frame)
        pos += consumed
    return frames
