"""The machine fingerprint, and the two-of-three match rule.

A fingerprint is 64 lowercase hex characters and holds nothing else. It is
three 80-bit salted SHA-256 digests, one per firmware identifier, plus a format
tag:

    chars  0-19   smbios_uuid        (Win32_ComputerSystemProduct.UUID)
    chars 20-39   baseboard_serial   (Win32_BaseBoard.SerialNumber)
    chars 40-59   processor_id       (Win32_Processor.ProcessorId)
    chars 60-63   format tag, "0001"

Why three digests inside one string instead of one digest over the set: the
match rule is "at least two of the three firmware identifiers must match", and a
single digest cannot answer that question. Truncating each salted SHA-256 to 80
bits still cannot be turned back into a serial number and cannot be produced
without the serial number.

The raw identifiers are never written anywhere. Only the hash is printed by the
reader, stored in the licence, or shown at all.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, Mapping, Optional

SALT = "pharmafly-assistant/machine/1"

FIRMWARE_KEYS = ("smbios_uuid", "baseboard_serial", "processor_id")
DISK_KEYS = ("machine_guid", "volume_serial_c")

CHUNK = 20                  # hex characters per identifier: 80 bits
FORMAT_TAG = "0001"
EMPTY_CHUNK = "0" * CHUNK
LENGTH = CHUNK * len(FIRMWARE_KEYS) + len(FORMAT_TAG)      # 64

# A firmware field that answers one of these is a blank in disguise: it names no
# machine, so it must not count towards the two-of-three rule.
JUNK = {
    "", "0", "NONE", "NULL", "N/A", "NA", "NONE.", "NOT APPLICABLE",
    "NOT SPECIFIED", "UNKNOWN", "INVALID", "NOT AVAILABLE", "OEM", "SERIAL",
    "DEFAULT STRING", "SYSTEM SERIAL NUMBER", "BASE BOARD SERIAL NUMBER",
    "TO BE FILLED BY O.E.M.", "TO BE FILLED BY OEM", "TO BE FILLED BY OEM.",
    "FILLED BY OEM", "XXXXXXX", "XXXXXXXX", "NOT SET",
}


def clean_value(raw: object) -> str:
    """Normalise one identifier, and return "" when it names no machine."""
    if raw is None:
        return ""
    text = " ".join(str(raw).split()).upper()
    text = text.strip().strip("{}").strip()
    if text in JUNK:
        return ""
    if not text.strip("0-"):
        return ""                     # "00000000", "----", all zeros
    return text


def usable(ids: Optional[Mapping[str, object]]) -> Dict[str, str]:
    """The identifiers that are worth anything, blanks and junk dropped."""
    out: Dict[str, str] = {}
    source = ids or {}
    for key in FIRMWARE_KEYS + DISK_KEYS:
        value = clean_value(source.get(key))
        if value:
            out[key] = value
    return out


def chunk_for(key: str, value: str) -> str:
    raw = f"{SALT}\n{key}\n{value}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:CHUNK]


def is_fingerprint_hex(text: object) -> bool:
    if not isinstance(text, str) or len(text) != LENGTH:
        return False
    return all(c in "0123456789abcdef" for c in text.lower())


@dataclass(frozen=True)
class Fingerprint:
    value: str
    firmware_count: int

    @property
    def weak(self) -> bool:
        """Fewer than two of the three firmware identifiers could be read."""
        return self.firmware_count < 2

    @property
    def tag_ok(self) -> bool:
        return self.value[CHUNK * len(FIRMWARE_KEYS):] == FORMAT_TAG


def fingerprint(ids: Optional[Mapping[str, object]]) -> Fingerprint:
    known = usable(ids)
    chunks = [chunk_for(key, known[key]) if key in known else EMPTY_CHUNK
              for key in FIRMWARE_KEYS]
    count = sum(1 for key in FIRMWARE_KEYS if key in known)
    return Fingerprint("".join(chunks) + FORMAT_TAG, count)


def matches(stored: str, ids: Optional[Mapping[str, object]]) -> bool:
    """At least two of the three firmware identifiers match the stored one.

    Not all three: one blank or rewritten field must not refuse a machine whose
    binding is otherwise sound. Not one: one copied identifier is not a machine.
    """
    stored = (stored or "").strip().lower()
    if not is_fingerprint_hex(stored):
        return False
    known = usable(ids)
    hits = 0
    for index, key in enumerate(FIRMWARE_KEYS):
        if key not in known:
            continue
        part = stored[index * CHUNK:(index + 1) * CHUNK]
        if part != EMPTY_CHUNK and part == chunk_for(key, known[key]):
            hits += 1
    return hits >= 2
