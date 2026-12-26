"""The guard: may this program run on this machine, today.

`check()` answers with one state and, when the answer is no, the one Arabic
sentence that goes on screen. The launch path calls it before it creates any
window; the command line calls it before it does any work.

Three licence states, and the only thing that differs between what he runs and
what the pharmacy runs:

    owner   no machine binding, no expiry: his, on any machine of his
    full    bound to one fingerprint, no expiry
    trial   bound to one fingerprint, 72 hours from the first real launch

`owner` and `full` never read the clock and never write a state file: there is
no date to defend, so a wrong machine clock cannot cause a false refusal.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

from .. import messages_ar
from . import fingerprint as fp
from . import licence as lic
from . import state as st

OK = "ok"
EXPIRED = "expired"
OTHER_MACHINE = "other_machine"
CLOCK_BACK = "clock_back"
CORRUPT = "corrupt"
INVALID = "invalid"
WEAK = "weak"
MISSING = "missing"

# Ten minutes covers a time sync or a daylight-saving change. It does not cover
# winding the clock back a day.
CLOCK_TOLERANCE = timedelta(minutes=10)

# `last_seen` is refreshed while the program runs, but not more often than this.
HEARTBEAT = timedelta(minutes=5)

MESSAGES: Dict[str, str] = {
    EXPIRED: messages_ar.LICENCE_EXPIRED_AR,
    OTHER_MACHINE: messages_ar.LICENCE_OTHER_MACHINE_AR,
    CLOCK_BACK: messages_ar.LICENCE_CLOCK_BACK_AR,
    CORRUPT: messages_ar.LICENCE_INVALID_AR,
    INVALID: messages_ar.LICENCE_INVALID_AR,
    MISSING: messages_ar.LICENCE_MISSING_AR,
    WEAK: messages_ar.LICENCE_WEAK_AR,
}


@dataclass(frozen=True)
class Decision:
    state: str
    message_ar: str
    licence: Optional[lic.Licence] = None
    store: Optional[st.StateStore] = None       # set only when a date is in play
    expiry_utc: Optional[datetime] = None
    fingerprint: Optional[fp.Fingerprint] = None

    @property
    def ok(self) -> bool:
        return self.state == OK


def _refuse(reason: str, licence=None, store=None, expiry=None,
            fingerprint=None) -> Decision:
    return Decision(reason, MESSAGES[reason], licence, store, expiry, fingerprint)


def _identifiers() -> Dict[str, str]:
    """The machine's raw identifiers. Only called when a licence is bound."""
    from .windows_ids import read_identifiers
    return read_identifiers()


def check(directory: Optional[Path] = None, now: Optional[datetime] = None,
          ids: Optional[Mapping[str, str]] = None,
          public_key: Optional[Tuple[int, int]] = None,
          write_state: bool = True) -> Decision:
    """The one decision. Never raises for a licence problem; never prints.

    `ids` and `public_key` are injected by the tests so none of them needs
    Windows. `write_state=False` verifies without starting or moving the trial
    clock: that is what the diagnostic self-test uses, so checking a machine
    does not spend the pharmacy's three days.
    """
    now = now or lic.utc_now()
    folder = Path(directory) if directory else st.data_dir()
    n, e = public_key if public_key else (None, None)

    try:
        licence = lic.load(st.licence_path(folder), n=n, e=e)
    except lic.LicenceError as exc:
        return _refuse(exc.reason)

    mark: Optional[fp.Fingerprint] = None
    if licence.bound:
        identifiers = ids if ids is not None else _identifiers()
        current = fp.fingerprint(identifiers)
        if current.weak:
            return _refuse(WEAK, licence, fingerprint=current)
        if not fp.matches(licence.machine, identifiers):
            return _refuse(OTHER_MACHINE, licence, fingerprint=current)
        mark = current

    if not licence.expires:
        # owner, or full with no expiry: no date to defend, no state to read
        return Decision(OK, "", licence, None, None, mark)

    store = st.StateStore(folder)
    stored = store.read()
    if stored.last_seen_utc is not None and now < stored.last_seen_utc - CLOCK_TOLERANCE:
        return _refuse(CLOCK_BACK, licence, store, licence.expiry_utc, mark)

    first_run = stored.first_run_utc or now
    expiry = (lic.trial_expiry(first_run, licence.trial_hours or 0)
              if licence.kind == "trial" else licence.expiry_utc)
    if expiry is not None and now > expiry:
        return _refuse(EXPIRED, licence, store, expiry, mark)

    decision = Decision(OK, "", licence, store, expiry, mark)
    if write_state:
        store.write(st.State(first_run_utc=first_run,
                             last_seen_utc=max(now, stored.last_seen_utc or now)))
    return decision


def touch(decision: Decision, now: Optional[datetime] = None,
          ids: Optional[Mapping[str, str]] = None) -> Optional[Decision]:
    """Heartbeat: refresh `last_seen` every five minutes while the program runs.

    Returns a refusal when the clock moved backwards or the date ran out while
    the program was open, and None when all is well.
    """
    if decision.store is None:
        return None
    now = now or lic.utc_now()
    stored = decision.store.read()
    if stored.last_seen_utc is not None and now < stored.last_seen_utc - CLOCK_TOLERANCE:
        return _refuse(CLOCK_BACK, decision.licence, decision.store,
                       decision.expiry_utc, decision.fingerprint)
    if decision.expiry_utc is not None and now > decision.expiry_utc:
        return _refuse(EXPIRED, decision.licence, decision.store,
                       decision.expiry_utc, decision.fingerprint)
    if stored.last_seen_utc is None or now - stored.last_seen_utc >= HEARTBEAT:
        decision.store.write(st.State(
            first_run_utc=stored.first_run_utc or now,
            last_seen_utc=max(now, stored.last_seen_utc or now)))
    return None


def require(directory: Optional[Path] = None, now: Optional[datetime] = None,
            ids: Optional[Mapping[str, str]] = None,
            write_state: bool = True) -> Optional[str]:
    """None when the program may run, otherwise the one Arabic sentence."""
    decision = check(directory=directory, now=now, ids=ids,
                     write_state=write_state)
    return None if decision.ok else decision.message_ar
