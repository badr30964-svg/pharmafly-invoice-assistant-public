"""The licence file: parse it, canonicalise it, verify its signature, read it.

Nothing here can sign. The shipped program holds the public key and verifies;
the issuer he runs himself (`tools/licence_issue.py`) is the only thing that
signs, and it lives outside the package.

The signed bytes are the payload without `sig`, keys sorted, no whitespace, UTF-8
exactly as `json.dumps(obj, sort_keys=True, separators=(",", ":"),
ensure_ascii=False)` produces them. The signature is RSA-2048 PKCS#1 v1.5 with
SHA-256, checked by modular exponentiation with the public exponent.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import fingerprint as fp
from . import public_key

FORMAT = 1
KINDS = ("owner", "full", "trial")
MIN_TRIAL_HOURS = 1
MAX_TRIAL_HOURS = 24 * 365

# DER prefix for a SHA-256 DigestInfo, RFC 8017 section 9.2 note 1.
_DIGEST_INFO_SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")


class LicenceError(Exception):
    """The licence could not be used. `reason` is one of the guard's states."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason            # "missing" | "corrupt" | "invalid"


# ---------------------------------------------------------------- ISO-8601 UTC

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(text: Any) -> Optional[datetime]:
    if text is None:
        return None
    if not isinstance(text, str) or not text.strip():
        raise ValueError("not a timestamp")
    raw = text.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    stamp = datetime.fromisoformat(raw)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def format_utc(stamp: datetime) -> str:
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------- payload

def canonical(payload: Dict[str, Any]) -> bytes:
    """The exact bytes that are signed: no `sig`, sorted keys, no whitespace."""
    body = {k: v for k, v in payload.items() if k != "sig"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def payload_for(kind: str, holder: str, machine: Optional[str] = None,
                expiry_utc: Optional[datetime] = None,
                trial_hours: Optional[int] = None,
                issued_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """The payload both the issuer and the tests write, before it is signed."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    body: Dict[str, Any] = {
        "format": FORMAT,
        "kind": kind,
        "machine": (machine or "").strip().lower() or None,
        "expiry_utc": format_utc(expiry_utc) if expiry_utc else None,
        "trial_hours": int(trial_hours) if kind == "trial" else None,
        "holder": holder or "",
        "issued_utc": format_utc(issued_utc or utc_now()),
    }
    return body


# ---------------------------------------------------------------- signature

def verify(payload: bytes, sig_b64: str, n: int, e: int) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256, by modular exponentiation."""
    if not isinstance(sig_b64, str) or not sig_b64:
        return False
    size = (n.bit_length() + 7) // 8
    try:
        signature = base64.b64decode(sig_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    if len(signature) != size:
        return False
    value = int.from_bytes(signature, "big")
    if not 0 < value < n:
        return False
    encoded = pow(value, e, n).to_bytes(size, "big")
    digest = hashlib.sha256(payload).digest()
    padding = size - len(_DIGEST_INFO_SHA256) - len(digest) - 3
    if padding < 8:                     # a key too small for PKCS#1 v1.5
        return False
    expected = (b"\x00\x01" + b"\xff" * padding + b"\x00"
                + _DIGEST_INFO_SHA256 + digest)
    return hmac.compare_digest(encoded, expected)


# ------------------------------------------------------------------- reading

@dataclass(frozen=True)
class Licence:
    kind: str                       # owner | full | trial
    machine: Optional[str]          # 64 hex, or None for an unbound licence
    expiry_utc: Optional[datetime]  # set only when the licence itself expires
    trial_hours: Optional[int]
    holder: str
    issued_utc: Optional[datetime]
    raw: Dict[str, Any]

    @property
    def bound(self) -> bool:
        return self.machine is not None

    @property
    def expires(self) -> bool:
        """True when a date is in play, so the clock guard applies."""
        return self.kind == "trial" or self.expiry_utc is not None


def _checked(body: Dict[str, Any]) -> Licence:
    """Every rule the guard relies on, checked once, at load."""
    if not isinstance(body, dict):
        raise LicenceError("corrupt")
    if body.get("format") != FORMAT:
        raise LicenceError("invalid")
    kind = body.get("kind")
    if kind not in KINDS:
        raise LicenceError("invalid")

    machine = body.get("machine")
    if machine in ("", None):
        machine = None
    elif not fp.is_fingerprint_hex(machine):
        raise LicenceError("invalid")
    else:
        machine = machine.lower()

    try:
        expiry = parse_utc(body.get("expiry_utc"))
        issued = parse_utc(body.get("issued_utc"))
    except (ValueError, TypeError):
        raise LicenceError("invalid")

    trial_hours = body.get("trial_hours")
    if trial_hours is not None:
        if not isinstance(trial_hours, int) or isinstance(trial_hours, bool):
            raise LicenceError("invalid")

    # an expiring licence that is not bound could be copied to any machine
    if expiry is not None and machine is None:
        raise LicenceError("invalid")
    if kind == "owner" and (machine is not None or expiry is not None):
        raise LicenceError("invalid")
    if kind == "full" and machine is None:
        raise LicenceError("invalid")
    if kind == "trial":
        if machine is None or expiry is not None:
            raise LicenceError("invalid")
        if trial_hours is None or not (MIN_TRIAL_HOURS <= trial_hours <= MAX_TRIAL_HOURS):
            raise LicenceError("invalid")

    holder = body.get("holder")
    return Licence(kind=kind, machine=machine, expiry_utc=expiry,
                   trial_hours=trial_hours,
                   holder=holder if isinstance(holder, str) else "",
                   issued_utc=issued, raw=dict(body))


def load(path: Path, n: Optional[int] = None, e: Optional[int] = None) -> Licence:
    """Read and verify one licence file. Raises LicenceError on any failure."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise LicenceError("missing")
    except OSError:
        raise LicenceError("missing")
    try:
        body = json.loads(text)
    except ValueError:
        raise LicenceError("corrupt")
    if not isinstance(body, dict):
        raise LicenceError("corrupt")

    sig = body.get("sig")
    try:
        modulus = n if n is not None else public_key.modulus()
        exponent = e if e is not None else public_key.EXPONENT
    except ValueError:
        raise LicenceError("invalid")       # the build still holds the placeholder
    if not verify(canonical(body), sig, modulus, exponent):
        raise LicenceError("invalid")
    return _checked(body)


def trial_expiry(first_run: datetime, trial_hours: int) -> datetime:
    return first_run + timedelta(hours=trial_hours)
