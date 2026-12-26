"""Image preparation (module 2 of the brief).

The order matters: orient -> upscale -> denoise -> deskew -> contrast.
Nothing here changes the original file; the original is kept untouched.
"""
from __future__ import annotations

import logging

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from .quality import QualityReport, assess


@dataclass
class PreprocessedImage:
    gray: np.ndarray
    original_shape: Tuple[int, int]
    rotation: int = 0                 # degrees applied (0/90/180/270)
    skew: float = 0.0                 # degrees corrected
    scale: float = 1.0
    steps: List[str] = field(default_factory=list)
    quality: Optional[QualityReport] = None
    orientation_scores: dict = field(default_factory=dict)
    source_path: str = ""

    @property
    def shape(self) -> Tuple[int, int]:
        return self.gray.shape[:2]


def load_pages(path: str | Path, dpi: int = 200,
               info: Optional[dict] = None) -> List[np.ndarray]:
    """Load an image, or every page of a PDF, as a BGR array.

    `info`, when given, is filled with what the file itself declared - notably
    its EXIF orientation, which is the camera's own answer to "which way up is
    this page" and is more trustworthy than any score we can compute.
    """
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        import fitz  # PyMuPDF
        pages = []
        with fitz.open(p) as doc:
            for page in doc:
                pix = page.get_pixmap(dpi=dpi)
                arr = np.frombuffer(pix.samples, dtype=np.uint8)
                arr = arr.reshape(pix.height, pix.width, pix.n)
                if pix.n == 4:
                    arr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
                elif pix.n == 3:
                    arr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
                pages.append(arr)
        return pages
    img = _read_image(p, info)
    return [img]


def _read_image(p: Path, info: Optional[dict] = None) -> np.ndarray:
    """One photo as BGR, on Windows paths with Arabic names, upright.

    Two Windows-only traps live here, and both looked like "the photo is bad":

    * `cv2.imread` takes the path through the ANSI API, so a folder named in
      Arabic - a WhatsApp folder, a user name, the desktop - comes back as None
      and the read fails with no hint why. Python's own file APIs are Unicode,
      so the bytes are read here and decoded in memory.
    * a phone photo stores its pixels sideways and records the rotation in EXIF.
      `cv2.imread` ignores EXIF, so a portrait invoice reached the reader lying
      on its side. Pillow applies the rotation before anything looks at it.

    Pillow is tried first for both reasons, and OpenCV's decoder stays as the
    fallback for a format Pillow will not open.
    """
    data = p.read_bytes()          # Unicode-safe on Windows, unlike cv2.imread
    log = logging.getLogger("pharmafly_assistant.imaging")
    try:
        import io

        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(data)) as im:
            stored = im.size
            exif = im.getexif()
            declared = 0x0112 in exif
            orientation = int(exif.get(0x0112, 1) or 1)
            if info is not None:
                # None, not 1, when the file carries no tag at all: "the camera
                # said upright" and "nobody said anything" are different facts
                info["exif_orientation"] = orientation if declared else None
            im = ImageOps.exif_transpose(im)
            arr = np.array(im.convert("RGB"))
        log.info("photo %s: %s bytes, stored %sx%s, exif orientation %s, read %sx%s",
                 p.name, len(data), stored[0], stored[1], orientation,
                 arr.shape[1], arr.shape[0])
        return arr[:, :, ::-1].copy()          # RGB -> BGR for the rest of the code
    except Exception as pil_error:              # noqa: BLE001
        arr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if arr is None:
            log.error("photo %s: unreadable (%s bytes): %s", p.name, len(data),
                      pil_error)
            raise ValueError(f"cannot read image: {p} ({pil_error})")
        log.info("photo %s: read by the OpenCV fallback, %sx%s",
                 p.name, arr.shape[1], arr.shape[0])
        return arr


def flatten_illumination(gray: np.ndarray) -> np.ndarray:
    """Divide out the lighting, so the paper is white and the print is not.

    The background is the page as it would look with nothing printed on it: a
    heavy blur wider than any glyph. Dividing by it removes the dim corner and
    the shadow of the hand without touching the strokes, which is the difference
    between a rule the threshold can see and one it cannot.

    The blur radius is a fraction of the page, not a fixed number of pixels, so
    the same code works on a 4000 px phone photo and on a 2480 px scan.
    """
    if gray.ndim != 2 or min(gray.shape) < 40:
        return gray
    radius = max(15, int(max(gray.shape) / 30) | 1)
    background = cv2.GaussianBlur(gray, (radius, radius), 0)
    # a flat patch would divide by zero: floor the background at mid grey
    background = np.maximum(background, 60)
    return cv2.divide(gray, background, scale=255)


def estimate_skew(gray: np.ndarray, max_angle: float = 12.0) -> float:
    """Estimate page skew in degrees using the dominant angle of dark pixels."""
    small = gray
    h, w = small.shape[:2]
    if max(h, w) > 1200:
        f = 1200.0 / max(h, w)
        small = cv2.resize(small, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(small, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=120,
                            minLineLength=int(small.shape[1] * 0.35), maxLineGap=12)
    if lines is None:
        return 0.0
    # HoughLinesP returns (N, 1, 4) on some OpenCV builds and (N, 4) on others;
    # the old code assumed the first and crashed on a real photo
    angles = []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        if abs(ang) <= max_angle:
            angles.append(ang)
        elif abs(abs(ang) - 90) <= max_angle:
            angles.append(ang - 90 if ang > 0 else ang + 90)
    if not angles:
        return 0.0
    return float(np.median(angles))


def rotate(img: np.ndarray, degrees: int) -> np.ndarray:
    degrees = degrees % 360
    if degrees == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if degrees == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if degrees == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def rotate_fine(img: np.ndarray, angle: float) -> np.ndarray:
    if abs(angle) < 0.1:
        return img
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    border = 255 if img.ndim == 2 else (255, 255, 255)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=border)


class OrientationUncertain(RuntimeError):
    """No rotation is clearly better. The page must not be guessed at."""

    def __init__(self, choice: "OrientationChoice") -> None:
        super().__init__(choice.reason)
        self.choice = choice


@dataclass
class OrientationChoice:
    angle: int
    scores: dict
    confident: bool
    reason: str


def orientation_score(gray: np.ndarray, lang: str = "ara+eng",
                      max_px: int = 1400, min_conf: float = 45.0,
                      psm: int = 11) -> int:
    """How much readable text one orientation yields.

    Counting words alone is noisy: tesseract still emits short fragments for
    sideways lines, so a rotated page can score as well as an upright one.
    Weighting by the characters of confident words separates a real text row
    from noise, which is what tells the four rotations apart.
    """
    try:
        import pytesseract
    except Exception:
        return 0
    probe = gray
    h, w = probe.shape[:2]
    if max(h, w) > max_px:
        f = max_px / float(max(h, w))
        probe = cv2.resize(probe, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    langs = [lang] if lang else []
    if lang != "eng":
        # a machine without the Arabic pack must still be able to score a page
        langs.append("eng")
    for language in langs:
        try:
            data = pytesseract.image_to_data(probe, lang=language,
                                             config=f"--oem 1 --psm {psm}",
                                             output_type=pytesseract.Output.DICT)
        except Exception:
            continue
        score = 0
        for text, conf in zip(data.get("text", []), data.get("conf", [])):
            text = (text or "").strip()
            if len(text) < 2:
                continue
            try:
                c = float(conf)
            except (TypeError, ValueError):
                continue
            if c >= min_conf:
                score += len(text)
        return score
    return 0


def _osd_orientation(img: np.ndarray) -> int:
    """Tesseract's own orientation answer, or 0 when it cannot give one."""
    try:
        import pytesseract
    except Exception:
        return 0
    for candidate in (0, 90, 180, 270):
        probe = rotate(img, candidate)
        try:
            osd = pytesseract.image_to_osd(probe)
        except Exception:
            continue
        rotate_by, script_conf = 0, 0.0
        for line in osd.splitlines():
            low = line.lower()
            if low.startswith("rotate:"):
                rotate_by = int(line.split(":")[1].strip()) % 360
            elif low.startswith("script confidence"):
                try:
                    script_conf = float(line.split(":")[1].strip())
                except ValueError:
                    script_conf = 0.0
        if rotate_by == 0 and script_conf >= 2.0:
            return candidate
    return 0


def detect_orientation(img: np.ndarray, lang: str = "ara+eng",
                       min_gain: float = 0.15) -> int:
    """Degrees to rotate so the text is upright.

    Score all four rotations and take the winner. Trusting OSD alone answered
    180 on a sideways phone photo of an Ibn Sina statement, which left the page
    rotated and lost the whole item table, so the text score decides and OSD
    only breaks a tie or covers a page with no readable text at all.
    """
    scores = {}
    for candidate in (0, 90, 180, 270):
        scores[candidate] = orientation_score(rotate(img, candidate), lang=lang)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, best_score = ranked[0]
    if best_score <= 0:
        return _osd_orientation(img)
    runner_up = ranked[1][1]
    if best_score < runner_up * (1.0 + min_gain):
        osd = _osd_orientation(img)
        if osd in scores and scores[osd] >= runner_up:
            return osd
    return best


def choose_orientation(img: np.ndarray, lang: str = "ara+eng",
                       min_gain: float = 0.5, min_score: int = 40) -> OrientationChoice:
    """Pick the rotation, or say that the page cannot be decided.

    The score is characters of confident words per rotation, read as sparse text
    so a table is not lost to page segmentation. A perfect 300 dpi invoice was
    rotated 90 degrees by the old score because the upright table read as almost
    no text at all, so the winner is only accepted when it beats the runner-up by
    `min_gain` and clears `min_score`. Otherwise the answer is "not decided", and
    the caller refuses the page instead of guessing.
    """
    scores = {c: orientation_score(rotate(img, c), lang=lang)
              for c in (0, 90, 180, 270)}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, best_score = ranked[0]
    runner_up = ranked[1][1]
    if best_score < min_score:
        return OrientationChoice(best, scores, False,
                                 f"no rotation carries readable text "
                                 f"(best {best}deg score {best_score})")
    if runner_up and best_score < runner_up * (1.0 + min_gain):
        osd = _osd_orientation(img)
        if osd in scores and scores[osd] > best_score:
            return OrientationChoice(osd, scores, True, "osd broke a close call")
        return OrientationChoice(best, scores, False,
                                 f"rotation undecided: {best}deg {best_score} vs "
                                 f"{ranked[1][0]}deg {runner_up}")
    return OrientationChoice(best, scores, True, "clear winner")


def prepare(path: str | Path, *, auto_orient: bool = True, deskew: bool = True,
            denoise: bool = True, upscale_target_px: int = 2400,
            page: int = 0, orientation_override: Optional[int] = None,
            skew_override: Optional[float] = None,
            sharpen: bool = False, illuminate: bool = True,
            strict_orientation: bool = False) -> PreprocessedImage:
    info: dict = {}
    pages = load_pages(path, info=info)
    if page >= len(pages):
        page = 0
    bgr = pages[page]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    out = PreprocessedImage(gray=gray, original_shape=gray.shape, source_path=str(path))
    out.quality = assess(gray)

    if orientation_override is not None:
        out.rotation = orientation_override % 360
        out.gray = rotate(out.gray, out.rotation)
        out.steps.append(f"rotate:{out.rotation}(manual)")
    elif auto_orient:
        # OSD wants a decent size; run it on an upscaled copy
        probe = out.gray
        if max(probe.shape) < 1600:
            f = 1600.0 / max(probe.shape)
            probe = cv2.resize(probe, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        choice = choose_orientation(probe)
        if strict_orientation and not choice.confident:
            # A phone photo carries the camera's own answer in EXIF, and
            # exif_transpose has already applied it: the pixels are upright
            # whatever a marginal text score says. One supplier's invoice is a
            # landscape photo of a ruled table, and the score's margin there is
            # thin enough to flip between runs - refusing it left him with a
            # perfectly readable page and one sentence saying it could not be
            # read. A file with no tag at all keeps the strict refusal.
            declared = info.get("exif_orientation")
            if declared in (1, 3, 6, 8):
                out.steps.append(f"exif:{declared}")
                out.orientation_scores = choice.scores
            else:
                raise OrientationUncertain(choice)
        out.orientation_scores = choice.scores
        deg = choice.angle
        if deg:
            out.rotation = deg
            out.gray = rotate(out.gray, deg)
            out.steps.append(f"rotate:{deg}")

    h, w = out.gray.shape[:2]
    if upscale_target_px and max(h, w) < upscale_target_px:
        f = upscale_target_px / max(h, w)
        out.scale = round(f, 2)
        out.gray = cv2.resize(out.gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        out.steps.append(f"upscale:{out.scale}x")

    if denoise:
        out.gray = cv2.bilateralFilter(out.gray, 5, 45, 45)
        out.steps.append("bilateral_denoise")

    if illuminate:
        # A phone photo of a sheet is lit unevenly: measured on his seven photos,
        # the paper sits at grey 194 and a third of the page falls under the ink
        # threshold, so a printed rule 40 grey levels darker than the paper is
        # invisible in the dim corners and the whole sheet reads as ink. Dividing
        # out the illumination flattens the paper to white and leaves the print,
        # which is what every later step assumes.
        out.gray = flatten_illumination(out.gray)
        out.steps.append("illumination")

    if skew_override is not None:
        out.skew = float(skew_override)
    elif deskew:
        out.skew = estimate_skew(out.gray)
    if abs(out.skew) >= 0.2:
        out.gray = rotate_fine(out.gray, out.skew)
        out.steps.append(f"deskew:{out.skew:.2f}")

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    out.gray = clahe.apply(out.gray)
    out.steps.append("clahe")
    if sharpen:
        blur = cv2.GaussianBlur(out.gray, (0, 0), 3)
        out.gray = cv2.addWeighted(out.gray, 1.6, blur, -0.6, 0)
        out.steps.append("unsharp")
    return out

