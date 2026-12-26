"""No value from his sample invoices may live inside the program.

He has other invoices and will send more, so anything that only works because
it was tuned to the three receipts and the stills we happen to have is a bug.
This guard fails when a sample's own strings appear in `src/`: item codes,
supplier names, invoice numbers and the product names printed on them.

The same rule covers figures: a 25% discount, a 0.717 tax and a 58.80 line
total are data read off one paper, never a default and never an expectation.
Those are not grepped because a two-digit number appears legitimately; the
distinctive strings below are the ones that only arrive by copying a sample.
"""
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "pharmafly_assistant"

# distinctive strings taken from the samples we were given
SAMPLE_TOKENS = (
    "32731", "28378", "12050", "31214",          # item codes seen on screen
    "MIDODRINE", "CONGESTAL", "VISCERA", "ACETYLCYSTEIN",
    "AL-IBIN",
    "12222200222222", "1232234546656665",        # invoice numbers typed as tests
    "01111230017",
)


def offenders(root: pathlib.Path, tokens=SAMPLE_TOKENS):
    """Every (file, token, line number) where a sample value appears."""
    found = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        upper = text.upper()
        for token in tokens:
            index = upper.find(token.upper())
            if index < 0:
                continue
            line_no = upper[:index].count("\n") + 1
            # posix form: the same path reads the same on Windows and here
            found.append((path.relative_to(root).as_posix(), token, line_no))
    return found


def test_no_sample_value_from_his_invoices_is_in_the_program():
    leaked = offenders(SRC)
    assert not leaked, "sample values leaked into src/: " + repr(leaked)


def test_the_guard_sees_a_leak(tmp_path):
    """Guard the guard: a copied sample value must be reported."""
    (tmp_path / "pkg").mkdir()
    leak = tmp_path / "pkg" / "tuned.py"
    leak.write_text('SUPPLIER = "AL-IBIN SINA"\n', encoding="utf-8")
    found = offenders(tmp_path)
    assert found == [("pkg/tuned.py", "AL-IBIN", 1)]
