"""The one public key the shipped program trusts.

Two constants and nothing else: the RSA-2048 modulus and the public exponent.
The program verifies licence signatures with them and can do nothing else. No
private key, no signing code, no third-party crypto: verification is
`pow(sig, e, n)` plus a SHA-256 comparison, which is plain Python 3.8.

The values are injected by the owner before a build. While MODULUS_HEX is empty
the module is in its placeholder state:

  * `assert_injected()` stops the packaging step with a loud message, so a build
    with the placeholder cannot be produced by accident;
  * verification fails, so a placeholder build refuses every licence instead of
    accepting one.

Nothing in this file is secret. The modulus is public by definition; the private
key never comes near this repository or any artefact built from it.
"""
from __future__ import annotations

# 512 hex characters: the 2048-bit modulus, big endian, no separators.
# Empty means "placeholder": replace it before building for the pharmacy.
MODULUS_HEX = (
    "BFA6D6D87F34135357B611BBDA35FE40E890CF22EC7672E4750D3741DE8C1745"
    "88C9D1B1BB7E295464AF7CE582CAEFF9DE55884ED720ACC85F819F1E46C63E70"
    "1C6AD4550384B6537A908B24786FE92F43E46265B37B76829C507E6402B7C247"
    "59C2BF5145B557479D280A1C905A0285C8A9BA69BC6597D2999428FF8FC9D35D"
    "A504DFF405B509465C39F882942B65C5730842AA6F5AB8DB6EA343547B90A7EF"
    "4C695D7F388590D07A272DAE935D5F00B0861AD72C2DCAA32930FCAD0C500E87"
    "07E1F98650F5742A55507BBDAED66B6AD0B0A42CF28E7846C694B4F3FB0C0FA0"
    "D195E6E4D94DD18F58B3CA59EE32AA9FB5848784037D1A756CA497D89B8E1379"
)

# 65537 is the standard public exponent and the only one the issuer writes.
EXPONENT = 65537


def _clean(text: str) -> str:
    return (text or "").strip().replace(" ", "").replace(":", "").replace("\n", "")


def is_placeholder() -> bool:
    return _clean(MODULUS_HEX) == ""


def modulus() -> int:
    """The modulus as an integer. Raises ValueError on a placeholder or a bad key."""
    text = _clean(MODULUS_HEX)
    if not text:
        raise ValueError("licence public key is still the placeholder (MODULUS_HEX is empty)")
    try:
        value = int(text, 16)
    except ValueError:
        raise ValueError("MODULUS_HEX is not hexadecimal")
    if value.bit_length() != 2048:
        raise ValueError(f"licence public key is not RSA-2048: {value.bit_length()} bits")
    return value


def assert_injected() -> None:
    """Called by the packaging step. A placeholder build must never be produced."""
    if is_placeholder():
        raise SystemExit(
            "BUILD STOPPED: the licence public key is still the placeholder.\n"
            "Put the owner's RSA-2048 public modulus into\n"
            "  src/pharmafly_assistant/licensing/public_key.py  (MODULUS_HEX)\n"
            "as 512 hex characters, and build again.\n"
            "A build with the placeholder refuses every licence, including the "
            "pharmacy's, so it is not shippable.")
    modulus()          # a key of the wrong size is just as unshippable
