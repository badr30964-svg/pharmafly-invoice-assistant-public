"""Trace local printed rules on a curved RTL receipt.

Two independently printed count cells must agree. Missing geometry, extra
ink and ambiguous readings are review cases, not permission to fill values.
"""
from __future__ import annotations

import re
from statistics import median

import cv2
import numpy as np

from ..models import InvoiceItem
from .normalize import clean_text, normalize_arabic
from .receipt_spans import join_crop_name
from .table_detect import Column, Row, TableLayout


def _rules(edge, fraction=.51):
    width = edge.shape[1]
    segments = cv2.HoughLinesP(edge, 1, np.pi / 720, 28,
                               minLineLength=int(width * fraction), maxLineGap=23)
    centres = []
    for x0, y0, x1, y1 in ([] if segments is None else segments.reshape(-1, 4)):
        if x0 != x1 and abs((y1-y0)/(x1-x0)) < .18:
            centres.append(round(y0 + (y1-y0)*(width*.5-x0)/(x1-x0)))
    groups = []
    for centre in sorted(centres):
        if groups and centre-groups[-1][-1] < 10:
            groups[-1].append(centre)
        else:
            groups.append([centre])
    return [int(median(group)) for group in groups]


def _trace_horizontal(xs, candidates, seed, start):
    path = {seed: start}
    for direction in (1, -1):
        prev, slope = seed, 0
        for j in range(seed+direction, len(xs) if direction > 0 else -1, direction):
            dx = xs[j]-xs[prev]
            target = path[prev]+slope*dx
            near = [v for v in candidates[j] if abs(v-target) <= max(12, abs(dx)*.14)]
            if near:
                path[j] = min(near, key=lambda v: abs(v-target))
                slope, prev = (path[j]-path[prev])/dx, j
    return path


def _alternate_candidates(edge, xs, width):
    candidates = []
    for x in xs:
        windows = [int(width*k)//2 for k in (.55, .73, 1.04)]
        hits = sorted({y for d in windows for y in _rules(edge[:, x-d:x+d].copy())})
        groups = []
        for y in hits:
            if groups and y-groups[-1][-1] < 9:
                groups[-1].append(y)
            else:
                groups.append([y])
        candidates.append([int(median(group)) for group in groups])
    return candidates


def _alternate_paths(edge, xs, seed, heading, width):
    candidates = _alternate_candidates(edge, xs, width)
    hits = []
    for index, values in enumerate(candidates):
        for y in values:
            if y <= heading:
                continue
            path = _trace_horizontal(xs, candidates, index, y)
            if len(path) < len(xs)-3 or min(path) > 2 or max(path) < len(xs)-2:
                continue
            curve = np.interp(xs, xs[sorted(path)], [path[j] for j in sorted(path)])
            hits.append((curve[seed], len(path), curve))
    groups = []
    for hit in sorted(hits, key=lambda t: t[:2]):
        if groups and hit[0]-groups[-1][-1][0] < edge.shape[0]*.007:
            groups[-1].append(hit)
        else:
            groups.append([hit])
    return [max(group, key=lambda t: t[1])[2] for group in groups]


def _warp(gray, xs, top, bottom, edges, index, inset, margin):
    left, right = edges[index:index+2]
    dx = (right-left)*inset
    xx = np.arange(left+dx, right-dx, dtype=np.float32)
    if len(xx) < 20:
        return None
    y0, y1 = np.interp(xx, xs, top), np.interp(xx, xs, bottom)
    step = (y1-y0)*margin
    y0, y1 = y0+step, y1-step
    ymap = y0 + np.linspace(0, 1, int(median(y1-y0)))[:, None]*(y1-y0)
    crop = cv2.remap(gray, np.broadcast_to(xx, ymap.shape).copy(),
                     ymap.astype(np.float32), cv2.INTER_CUBIC, borderValue=255)
    return cv2.copyMakeBorder(crop, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)


def _centred_digits(crop):
    """Exclude marks outside the centre and components unlike printed glyphs."""
    h, w = crop.shape
    ink = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)[1]
    _, labels, stats, centres = cv2.connectedComponentsWithStats(ink)
    ids = [i for i, (_, _, ww, hh, area) in enumerate(stats[1:], 1)
           if hh < .64*h and ww < .4*w and area > max(15, h*w*.0004)
           and abs(centres[i, 0]-w/2) < .13*w and abs(centres[i, 1]-h/2) < .22*h]
    extra = any(.18*h < hh < .64*h and ww < .4*w and area > max(15, h*w*.0004)
                and .13*w <= abs(centres[i, 0]-w/2) < .30*w
                and abs(centres[i, 1]-h/2) < .22*h
                for i, (_, _, ww, hh, area) in enumerate(stats[1:], 1))
    if extra:
        return None
    # A fragmented glyph has no trustworthy reading in this pass. Require
    # full-height components, rather than OCRing a short, isolated stroke.
    if any(stats[i, cv2.CC_STAT_HEIGHT] <= .18*h for i in ids):
        return None
    if not 1 <= len(ids) <= 3:
        return None
    cleaned = np.where(np.isin(labels, ids), 0, 255).astype(np.uint8)
    x, y, ww, hh = cv2.boundingRect(cv2.findNonZero(255-cleaned))
    return cleaned[y:y+hh, x:x+ww]


def _count(reader, crop):
    digits = _centred_digits(crop)
    if digits is None:
        return None
    readings = []
    for shear in (0., -.09):
        height, width = digits.shape
        raster = 255-digits
        matrix = np.float32([[1, shear, max(0, -shear*height)], [0, 1, 0]])
        raster = cv2.warpAffine(raster, matrix, (width+int(abs(shear)*height)+1, height))
        x, y, w, h = cv2.boundingRect(cv2.findNonZero(raster))
        img = cv2.resize(255-raster[y:y+h, x:x+w], None, fx=.83*55/h, fy=55/h)
        img = cv2.copyMakeBorder(img, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        words = reader(img, psm=7, languages="eng")
        if len(words) != 1:
            return None
        text, conf = words[0]
        if not re.fullmatch(r"[1-9][0-9]{0,2}", text) or conf < .72:
            return None
        readings.append(int(text))
    return readings[0] if readings[0] == readings[1] else None


def _verified_count(reader, qty_crop, total_crop):
    quantity = _count(reader, qty_crop)
    if quantity is not None and quantity == _count(reader, total_crop):
        return quantity
    return None


def _name(reader, crop):
    name = join_crop_name(reader(crop, psm=6))
    measures = re.compile(r"(?:مجم|مل|جرام|ميكرو|كريم|\d+\s+ق\b)")
    if measures.search(name):
        return name
    enlarged = join_crop_name(reader(cv2.resize(crop, None, fx=1.5, fy=1.5), psm=6))
    if measures.search(enlarged):
        return enlarged
    sparse = join_crop_name(reader(crop, psm=11, languages="ara"))
    return sparse if measures.search(sparse) else name


def read(gray, tokens, engine, *, numeric=True, alternate=False):
    """Return (layout, items) only when the printed region is supported."""
    text, words = getattr(engine, 'read_text', None), getattr(engine, 'read_words', None)
    if text is None or (words is None and numeric):
        return None
    h, w = gray.shape
    headers = [(t, normalize_arabic(clean_text(t.text))) for t in tokens if t.cy < h*.35]
    total_keys = ('اجمالي', 'احمالي') if alternate else ('اجمالي',)
    code_keys = ('كود', 'كاد') if alternate else ('كود',)
    pairs = [(total, code) for total, label in headers if label in total_keys
             for code, key in headers if key in code_keys and code.cx > total.cx
             and abs(code.cy-total.cy) < h*.024]
    if len(pairs) != 1:
        return None
    total, code = pairs[0]
    edge = cv2.Canny(gray, 35, 110)
    start = max(0, int(min(total.cy, code.cy)-.013*h))
    stop = min(h, int(max(total.cy, code.cy)+.016*h))
    vertical = _rules(edge[start:stop].T.copy(), .55)
    ti = next((i for i,x in enumerate(vertical) if x > total.cx), -1)
    ci = next((i for i,x in enumerate(vertical) if x > code.cx), -1)
    if ti < 2 or ci != ti+2:
        return None
    bounds = vertical[ti-2:ci+1]
    if not (.035*w < min(np.diff(bounds)) and bounds[3]-bounds[2] > .20*w):
        return None
    width = round(w*.114)
    x_anchor = int(total.cx)
    xs = np.array(sorted(set([x_anchor, *np.linspace(
        (bounds[0]+bounds[1])/2, bounds[3]-width/3, 10).astype(int)])))
    if xs[0] < width//2 or xs[-1]+width//2 > w:
        return None
    seed = list(xs).index(x_anchor)
    if alternate:
        paths = _alternate_paths(edge, xs, seed, max(total.cy, code.cy), width)
    else:
        candidates = [_rules(edge[:,x-width//2:x+width//2].copy()) for x in xs]
        paths = []
        for y in candidates[seed]:
            if y <= max(total.cy, code.cy):
                continue
            path = _trace_horizontal(xs, candidates, seed, y)
            if len(path) < len(xs)-3 or max(path) < len(xs)-2 or min(path) > 1:
                continue
            if paths and y-paths[-1][seed] < h*.008:
                if len(path) > len(paths[-1]):
                    paths[-1] = path
            else:
                paths.append(path)
        paths = [np.interp(xs, xs[sorted(path)], [path[j] for j in sorted(path)]) for path in paths]
    if len(paths) < 4 or paths[0][seed]-max(total.cy, code.cy) > h*.042:
        return None
    if alternate:
        # The summary uses a different horizontal pitch. Locate the transition,
        # then verify a footer word in the ink immediately beneath that rule.
        steps = np.diff([p[seed] for p in paths])
        body_pitch = median(steps[:min(8,len(steps))])
        ends = [i for i, step in enumerate(steps) if i >= 3 and step > 1.4*body_pitch
                and paths[i][seed] > h*.5]
        if len(ends) != 1:
            return None
        paths = paths[:ends[0]+1]
    gaps = np.diff(paths, axis=0)
    pitch = median(gaps[:,seed])
    if np.min(gaps) < .66*pitch or np.max(gaps) > 1.40*pitch:
        return None
    if alternate:
        fy = paths[-1][seed]
        footer = gray[int(fy):int(fy+1.2*pitch), int(bounds[0]-w*.16):int(bounds[0])]
        if not re.search(r'\b(?:صافي|الخصم)\b', normalize_arabic(text(footer, psm=11))):
            return None
    elif not any(normalize_arabic(clean_text(t.text)) in ('صافي', 'قيمه') and t.cx < bounds[0]
                 and abs(t.cy-paths[-1][seed]) < pitch*.55 for t in tokens):
        return None
    levels = np.linspace(code.cy, paths[-1][seed], int((paths[-1][seed]-code.cy)/(pitch*.55))).astype(int)
    if alternate:
        measured = []
        for y in levels:
            hits = set()
            for factor in (.28, .39, .58):
                d = int(pitch*factor)
                hits.update(_rules(edge[max(0,y-d):min(h,y+d)].T.copy(), .55))
            measured.append(sorted(hits))
    else:
        measured = [_rules(edge[max(0,int(y-pitch*.39)):min(h,int(y+pitch*.39))].T.copy(), .55)
                    for y in levels]
    tracks = []
    for x in (bounds[:4] if alternate else bounds):
        track = [(code.cy, x)]
        for y, values in zip(levels[1:], measured[1:]):
            py, px = track[-1]
            near = [v for v in values if abs(v-px) < max(19, (.27 if alternate else .19)*(y-py))]
            if near:
                target = px
                if alternate and len(track) >= 2 and y-py <= pitch*.9:
                    qy, qx = track[-2]
                    target += np.clip((px-qx)/(py-qy), -.25, .25)*(y-py)
                track.append((y, min(near, key=lambda v: abs(v-target))))
        if len(track) < .78*len(levels) or max(np.diff([y for y, _ in track])) > pitch*(2.4 if alternate else 1.24):
            return None
        tracks.append(track)
    columns = [Column(k, k, a, b, i, keys=[k]) for i,(k,a,b) in enumerate(
        zip(('qty','qty_total','name','code'),bounds,bounds[1:]))]
    # The adjacent left cell must actually say "quantity". The left cell
    # being physically next to the total is not, by itself, evidence of its role.
    heading = gray[start:stop, bounds[0]+10:bounds[1]-10]
    if alternate:
        upper = max(0, int(min(total.cy, code.cy)-.14*pitch))
        lower = int(paths[0][seed]-.06*pitch)
        def label(left, right):
            crop = gray[upper:lower, left+8:right-8]
            padded = cv2.copyMakeBorder(crop, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
            return normalize_arabic(text(padded, psm=6, languages='ara'))
        if not re.search(r'\bكميه\b', label(*bounds[:2])) or label(*bounds[-2:]) != 'كود':
            return None
    elif not re.search(r'\bكميه\b', normalize_arabic(text(heading, psm=6))):
        return None
    rows, items = [], []
    for i, (top, bot) in enumerate(zip(paths, paths[1:]), 1):
        mid = (top[seed]+bot[seed])/2
        if any(mid > path[-1][0]+pitch*(.65 if alternate else .27) for path in tracks):
            return None
        edges = [np.interp(mid, *zip(*path)) for path in tracks]
        if np.min(np.diff(edges)) < w*.035 or edges[2] < xs[0] or edges[3] > xs[-1]+width*(.64 if alternate else .5):
            return None
        name = _name(text, _warp(gray, xs, top, bot, edges, 2, .011, .075))
        if sum(c.isalpha() for c in name) < 3:
            name = ''
        item = InvoiceItem(line_no=i, raw_name=name)
        if numeric and name:
            item.quantity = _verified_count(
                words, _warp(gray, xs, top, bot, edges, 0, .15, .17),
                _warp(gray, xs, top, bot, edges, 1, .18, .18))
            if item.quantity is None:
                item.notes.append('كمية غير مؤكدة في عمود الكمية - لم تُسجَّل')
        rows.append(Row([], top[seed], bot[seed]))
        items.append(item)
    header = Row([total, code], start, paths[0][seed])
    return TableLayout(columns=columns, rows=rows, header_rows=[header], row_source='printed_rules'), items
