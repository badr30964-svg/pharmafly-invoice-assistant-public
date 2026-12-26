"""Flatten a photographed page before anything reads it.

A phone photo of a printed table has no long unbroken rules, and not because the
rules are faint: the page is at an angle, so a rule that is one row of pixels in
the document is a slanted line in the photo, and the horizontal opening in
`grid_read.find_rules` finds nothing. Morphological tuning cannot fix that.

So the page is found, its four corners are taken, and it is warped to a
rectangle. After that the same rule finder and the same grid reader run on it
unchanged, which is the point: the control page already proves that path works.

Nothing here guesses. No quad with four corners and a real area means no warp,
and the caller carries on with the original image.
"""
from __future__ import annotations

from typing import Optional, Tuple

import cv2
import numpy as np

Quad = np.ndarray          # 4x2 float32, ordered tl, tr, br, bl


def _order(points: np.ndarray) -> Quad:
    """Corners in tl, tr, br, bl order, whatever order they arrived in."""
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).reshape(-1)
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(d)]
    bl = pts[np.argmax(d)]
    return np.array([tl, tr, br, bl], dtype=np.float32)


def find_page_quad(gray: np.ndarray, min_area_ratio: float = 0.20,
                   eps_ratio: float = 0.02) -> Optional[Quad]:
    """The four corners of the page, or None when no page shape is found."""
    h, w = gray.shape[:2]
    if h < 120 or w < 120:
        return None
    small = gray
    scale = 1.0
    if max(h, w) > 1400:
        scale = 1400.0 / max(h, w)
        small = cv2.resize(gray, None, fx=scale, fy=scale,
                           interpolation=cv2.INTER_AREA)
    blur = cv2.GaussianBlur(small, (5, 5), 0)
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    area_img = float(small.shape[0] * small.shape[1])
    best: Optional[Quad] = None
    best_area = 0.0
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:12]:
        area = cv2.contourArea(contour)
        if area < area_img * min_area_ratio:
            break
        approx = cv2.approxPolyDP(contour, eps_ratio * cv2.arcLength(contour, True),
                                  True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            if area > best_area:
                best, best_area = _order(approx), area
    if best is None:
        # a page that fills the frame has no visible border; the min-area
        # rectangle of the largest contour is the honest fallback
        contour = max(contours, key=cv2.contourArea)
        if cv2.contourArea(contour) >= area_img * 0.5:
            box = cv2.boxPoints(cv2.minAreaRect(contour))
            best = _order(box)
    if best is None:
        return None
    return best / scale if scale != 1.0 else best


def warp_page(gray: np.ndarray, quad: Quad,
              out_width: Optional[int] = None) -> Tuple[np.ndarray, float]:
    """Warp the quad to a rectangle. Returns the image and the scale applied."""
    tl, tr, br, bl = quad
    width = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    height = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    if width < 40 or height < 40:
        return gray, 1.0
    scale = 1.0
    if out_width and width < out_width:
        scale = out_width / float(width)
    W = int(round(width * scale))
    H = int(round(height * scale))
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    warped = cv2.warpPerspective(gray, matrix, (W, H), flags=cv2.INTER_CUBIC,
                                 borderValue=255)
    return warped, scale


def flatten(gray: np.ndarray, out_width: int = 2400) -> Tuple[np.ndarray, Optional[Quad]]:
    """Page-warp if a page is found, else return the image unchanged."""
    quad = find_page_quad(gray)
    if quad is None:
        return gray, None
    warped, _ = warp_page(gray, quad, out_width=out_width)
    return warped, quad
