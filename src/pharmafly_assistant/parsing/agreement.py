"""One value out of several readings of the same printed figure.

Every field the program fills from a small printed number is read more than once:
the page pass, a crop of the cell on its own, the same crop at another size. A
single reading is not evidence - on his paper the reader turned a printed
0020/2011 into 0020/2014 and was *more* confident about the wrong reading. So a
value is used only when every reading that found one found the same one, and a
split comes back as no value with everything that was read, for a person to
settle on screen.
"""
from __future__ import annotations

from typing import Iterable, List, Tuple


def agree(readings: Iterable[str]) -> Tuple[str, List[str]]:
    """The value every reading shares, and the distinct readings seen.

    Returns ("", seen) when the readings disagree, so the caller can block the
    field and show what it read instead of guessing.
    """
    seen: List[str] = []
    for reading in readings:
        text = (reading or "").strip()
        if text and text not in seen:
            seen.append(text)
    return (seen[0] if len(seen) == 1 else ""), seen
