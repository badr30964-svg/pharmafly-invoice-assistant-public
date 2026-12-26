# Pharma Fly Invoice Assistant

Reads a phone photo of a paper purchase invoice from a pharmacy supplier, turns
it into invoice lines, matches every line against a product catalogue, and shows
the result in a review window that a person checks before anything is typed into
Pharma Fly.

It never saves the invoice and never presses Finish in Pharma Fly. Entry stops
at the review screen; the person confirms each line.

## What it does

1. Reads the image (orientation, deskew, illumination, denoise) and runs Tesseract
   OCR in Arabic and English on the page and on the table region.
2. Cuts the item table out of the page: from a supplier layout profile when one
   matches, otherwise from the printed rules, the code column, or the shape of the
   values themselves.
3. Reads each line's item name, quantity, expiry and prices, reading the important
   numbers more than once and using a value only when the readings agree. A value
   it cannot settle is left empty and flagged, never guessed.
4. Matches each line to a catalogue row (Arabic or Latin name, barcode, strength
   and form), and reports a match band: high, medium or none.
5. Shows a review window: one row per printed line, the reason a row is blocked,
   and the catalogue candidates for it.
6. On request, types the confirmed rows into Pharma Fly through its Windows
   controls, reading every cell back after typing it.

## Prerequisites

- **Python 3.8 or newer.** On Windows 7 the ceiling is 3.8.
- **Tesseract OCR 4 or newer.** The Arabic and English language data
  (`ara.traineddata`, `eng.traineddata`) ships in
  `src/pharmafly_assistant/ocr/tessdata/` under the Apache-2.0 licence in that
  folder, so a clone reads Arabic and English out of the box; a system-wide
  Tesseract install with its own `tessdata` works too.
- **Windows** for the Pharma Fly automation part: it drives Pharma Fly's own
  controls through `pywinauto`. Reading invoices and the review window work on
  Linux and macOS too.
- The review window uses PyQt5 on Windows / Python 3.8 and PySide6 elsewhere;
  `requirements.txt` selects the right one for the platform.

## Install

```bash
git clone <this repository>
cd pharmafly-invoice-assistant
python -m pip install -r requirements.txt
```

If Tesseract's language data is somewhere unusual, copy `config/config.example.json`
to `config/config.json` and set `ocr.tessdata_dir` to the folder holding
`ara.traineddata` and `eng.traineddata`.

## Run

Every command checks the licence first and refuses without one, so install the
licence file (below) before the first run.

```bash
python run_assistant.py engines              # which OCR engine and languages run here
python run_assistant.py process invoice.jpg  # read one photo, write a review job
python run_assistant.py app                  # the window: drop a photo, or watch a folder
python run_assistant.py review <job.json>    # open a review job
python run_assistant.py import-catalog catalogue.csv
python run_assistant.py probe                # Windows: inspect Pharma Fly's controls
```

`data/catalog_sample.csv` is a small synthetic catalogue, enough to see the
program work end to end. It is not a real catalogue: load your own with
`import-catalog`.

## The licence file

The program checks for a licence before it does anything, and refuses to start
without one, in Arabic and in one sentence.

Put the licence file here:

- Windows: `%PROGRAMDATA%\PharmaFlyAssistant\licence.json`
  (usually `C:\ProgramData\PharmaFlyAssistant\licence.json`)
- Linux and macOS: `~/.pharmafly-assistant/licence.json`

Set the environment variable `PF_LICENCE_DIR` to use a different folder. The
program verifies the licence against the public key compiled into
`src/pharmafly_assistant/licensing/public_key.py`; that key is public, the
signing key is not part of this repository.

## Build the Windows executable

On Windows, with Python 3.8:

```bat
python -m pip install --upgrade "pip<22" wheel
python -m pip install -r requirements-build.txt
python packaging\check_public_key.py
python -m PyInstaller --noconfirm --clean packaging\pharmafly.spec
python packaging\check_refusal.py .\PharmaFlyAssistant.exe
```

`dist\PharmaFlyAssistant.exe` is the program. `check_refusal.py` starts it with no
licence and asserts that it refuses cleanly: non-zero exit, the Arabic sentence,
no traceback, and no state file left behind. The same steps run in
`.github/workflows/build-windows.yml` on a Windows runner.

There is also `packaging\fingerprint_reader.spec`, a small executable that only
prints this machine's fingerprint, so a licence can be requested for it.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover the readers on synthetic pages, the matching gates, the review
window's rules and the licence guard. No real invoice, supplier or catalogue data
is in this repository.

## What this program does not do

- It does not save the purchase invoice in Pharma Fly and does not press Finish.
- It does not create catalogue items. A line that matches nothing is left for a
  person to handle on Pharma Fly's own item screen.
- It does not type a value it did not read: an unread quantity or expiry stays
  empty, the row is blocked, and the review window says why.
- It does not write to Pharma Fly without being asked to; reading and reviewing
  are separate from entry.
