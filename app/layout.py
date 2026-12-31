"""Finds the text on a page and puts it back into rows, the way a person sees it.

The reader is RapidOCR (Apache licence, runs on this computer, needs no internet). It returns pieces of text with their
four corners. Pieces that stand side by side are joined into rows by following the slope of the print, so a crumpled or
slightly turned receipt still gives 'Milk ... 2.50' on one row.
"""
import math, re, threading

import cv2
import numpy as np

_engine, _lock, _busy = None, threading.Lock(), threading.Lock()


def available():
    try:
        import rapidocr  # noqa: F401
        return True
    except Exception:
        return False


def engine():
    global _engine
    with _lock:
        if _engine is None:
            import logging, os
            from rapidocr import RapidOCR
            logging.getLogger("RapidOCR").setLevel(logging.ERROR)
            threads = int(os.environ.get("RECEIPTFLOW_THREADS") or max(2, min(6, (os.cpu_count() or 4) // 2)))          # several programs with 2 each read more than one with 6
            _engine = RapidOCR(params={"Global.text_score": 0.3, "Global.max_side_len": 4000, "Global.log_level": "error", "Det.limit_side_len": 960, "Det.limit_type": "min",
                                       "EngineConfig.onnxruntime.intra_op_num_threads": threads, "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    return _engine


PART = 3000          # a longer picture is read in parts of about this height


def size_for_reading(img):
    """Small pictures are enlarged and very large ones reduced: print should be about 20 to 40 pixels high."""
    a = np.asarray(img.convert("RGB"))[:, :, ::-1]
    h, w = a.shape[:2]
    k = 1.0
    if w < 700:
        k = min(2.5, 800 / w)
    elif w > 1700:
        k = 1700 / w
    if h * k > 4000 and h < 2.6 * w:
        k = 4000 / h
    if abs(k - 1) > 0.05:
        a = cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
    return np.ascontiguousarray(a)


def parts(arr):
    """Where to cut a very long picture: between two lines of print, at the quietest place near the end of every part."""
    h = arr.shape[0]
    if h <= 4000:
        return [(0, h)]
    ink = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    ink = np.abs(np.diff(ink.astype(np.int16), axis=1)).mean(axis=1)
    ink = np.convolve(ink, np.ones(9) / 9, mode="same")
    out, top = [], 0
    while h - top > 1.25 * PART:
        a, b = top + int(0.75 * PART), top + int(1.15 * PART)
        cut = a + int(np.argmin(ink[a:b]))
        out.append((top, cut))
        top = cut
    return out + [(top, h)]


def pieces(arr):
    """Everything printed on the picture. A very long one is read part by part."""
    found = []
    for a, b in parts(arr):
        for p in pieces_of_part(np.ascontiguousarray(arr[a:b])):
            for k in ("l", "r", "q"):
                p[k] = p[k] + np.array([0.0, a])
            found.append(p)
    return found


def pieces_of_part(arr):
    """[dict(t, c, l, r, h)]: text, certainty, middle of the left edge, middle of the right edge, height."""
    reader = engine()
    with _busy:                                   # one picture at a time: the reader keeps its settings in itself
        out = reader(arr, use_det=True, use_cls=False, use_rec=True)
    found = []
    if out is None or out.boxes is None:
        return found
    for b, t, c in zip(out.boxes, out.txts, out.scores):
        t = (t or "").strip()
        if not t:
            continue
        p = np.asarray(b, float)
        left, right = (p[0] + p[3]) / 2, (p[1] + p[2]) / 2
        h = (np.linalg.norm(p[3] - p[0]) + np.linalg.norm(p[2] - p[1])) / 2
        found.append(dict(t=t, c=float(c), l=left, r=right, h=float(h), q=p))
    return found


def straighten(found):
    """Turns the coordinates so that the print runs level. Returns the angle in degrees."""
    long = [p for p in found if np.linalg.norm(p["r"] - p["l"]) > 3 * p["h"]] or found
    if not long:
        return 0.0
    a = float(np.median([math.atan2(*(p["r"] - p["l"])[::-1]) for p in long]))
    m = np.array([[math.cos(-a), -math.sin(-a)], [math.sin(-a), math.cos(-a)]])
    for p in found:
        p["l"], p["r"] = m @ p["l"], m @ p["r"]
    return math.degrees(a)


def rows(found):
    """Joins pieces standing side by side. Every piece looks for the nearest one to its right on the same line of print."""
    order = sorted(range(len(found)), key=lambda i: found[i]["l"][0])
    nxt, prev = {}, {}
    links = []
    ys = np.array([p["l"][1] for p in found])
    reach = 0.13 * (max(p["r"][0] for p in found) - min(p["l"][0] for p in found)) if found else 0          # no piece further up or down can be on the same line
    for i in order:
        a = found[i]
        slope_a = (a["r"][1] - a["l"][1]) / max(1.0, a["r"][0] - a["l"][0]) if a["r"][0] - a["l"][0] > 3 * a["h"] else 0.0
        for j in order if len(found) < 150 else [j for j in order if abs(ys[j] - a["r"][1]) <= reach + a["h"]]:
            b = found[j]
            gap = b["l"][0] - a["r"][0]
            if i == j or gap < -0.6 * min(a["h"], b["h"]):
                continue
            slope_b = (b["r"][1] - b["l"][1]) / max(1.0, b["r"][0] - b["l"][0]) if b["r"][0] - b["l"][0] > 3 * b["h"] else slope_a
            s = max(-0.12, min(0.12, (slope_a + slope_b) / 2))
            off = abs(a["r"][1] + s * gap - b["l"][1])
            if off < 0.55 * min(a["h"], b["h"]) + 0.004 * max(gap, 0):
                links.append((max(gap, 0) + 6 * off, i, j))
    for _, i, j in sorted(links):
        if i not in nxt and j not in prev:
            nxt[i], prev[j] = j, i
    out = []
    for i in range(len(found)):
        if i in prev:
            continue
        chain, seen = [], set()
        while i is not None and i not in seen:
            seen.add(i)
            chain.append(found[i])
            i = nxt.get(i)
        out.append(Row(chain))
    out.sort(key=lambda r: r.y)
    return out


class Row:
    def __init__(self, cells):
        self.cells = cells
        self.h = float(np.median([c["h"] for c in cells]))
        w = [max(1.0, c["r"][0] - c["l"][0]) for c in cells]
        self.y = float(sum((c["l"][1] + c["r"][1]) / 2 * k for c, k in zip(cells, w)) / sum(w))
        self.x0, self.x1 = float(cells[0]["l"][0]), float(cells[-1]["r"][0])
        self.c = float(sum(c["c"] * len(c["t"]) for c in cells) / sum(len(c["t"]) for c in cells))
        self.text = re.sub(r"\s+", " ", "  ".join(c["t"] for c in cells)).strip()

    def __repr__(self):
        return f"{self.y:6.0f} {self.c:.2f} " + " | ".join(c["t"] for c in self.cells)


def quality(found):
    """How much of what was read looks like real words and figures."""
    return sum(p["c"] ** 2 * len(p["t"]) for p in found if p["c"] > 0.6 and re.search(r"[A-Za-z]{3}|\d[.,:/-]\d\d", p["t"]))


SMALL = 24           # print lower than this many pixels is read again from an enlarged picture


def print_height(found):
    return float(np.median([p["h"] for p in found if len(p["t"]) > 2] or [99]))


def enlarge(arr, height):
    """The picture brought to a print height of about 32 pixels, within what the computer can read in reasonable time."""
    h, w = arr.shape[:2]
    k = min(32 / height, 2.5, 2600 / w, 3700 / h) if h < 2.6 * w else min(32 / height, 2.5, 2000 / w)
    return cv2.resize(arr, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC) if k >= 1.15 else None


def read_page(img):
    """Returns (rows, quarter turns needed, picture size). A page lying on its side or upside down is turned first."""
    arr = size_for_reading(img)
    found = pieces(arr)
    tall = sum(1 for p in found if len(p["t"]) >= 3 and p["h"] > 1.5 * np.linalg.norm(p["r"] - p["l"]) or abs(p["r"][1] - p["l"][1]) > abs(p["r"][0] - p["l"][0]))
    sure = float(np.mean([p["c"] for p in found])) if found else 0
    turns = 0
    if len(found) >= 3 and (tall > len(found) / 2 or sure < 0.84):
        best = quality(found) * (0.5 if tall > len(found) / 2 else 1.0)
        for k in ((1, 3) if tall > len(found) / 2 else (2,)):
            other = pieces(np.ascontiguousarray(np.rot90(arr, k)))
            if quality(other) > 1.15 * best:
                best, found, turns = quality(other), other, k
    if turns:
        arr = np.ascontiguousarray(np.rot90(arr, turns))
        if turns != 2 and len(upright := size_for_reading(img.rotate(90 * turns, expand=True))) > 1.15 * len(arr):          # lying on its side it had been made smaller than needed
            arr, found = upright, pieces(upright)
    if len(found) >= 3 and (height := print_height(found)) < SMALL and (big := enlarge(arr, height)) is not None:
        other = pieces(big)
        if quality(other) >= 0.97 * quality(found):
            found, arr = other, big
    straighten(found)
    return rows(found), turns, arr.shape[:2]


def upright_picture(img, turns):
    """The whole picture at its full size, turned the way the page was read."""
    a = np.asarray(img.convert("RGB"))[:, :, ::-1]
    return np.ascontiguousarray(np.rot90(a, turns)) if turns else a


def cut(big, quad, k, pad):
    """One piece of print cut out of the full-size picture, levelled and brought to the height the reader likes."""
    b = np.asarray(quad, np.float32) * k
    w, h = max(2.0, float(np.linalg.norm(b[1] - b[0]))), max(2.0, float(np.linalg.norm(b[3] - b[0])))
    u, v, p = (b[1] - b[0]) / w, (b[3] - b[0]) / h, pad * h
    src = np.float32([b[0] - u * p - v * p, b[1] + u * p - v * p, b[2] + u * p + v * p, b[3] - u * p + v * p])
    s = 64 / (h + 2 * p)
    W = max(16, min(3000, int((w + 2 * p) * s)))
    m = cv2.getPerspectiveTransform(src, np.float32([[0, 0], [W, 0], [W, 64], [0, 64]]))
    return cv2.warpPerspective(big, m, (W, 64), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def read_again(big, quad, k):
    """The same piece of print read from two other pictures of it: full size, and with the contrast raised. Returns ([text, text], grey picture)."""
    grey = cv2.createCLAHE(2.0, (4, 4)).apply(cv2.cvtColor(cut(big, quad, k, 0.2), cv2.COLOR_BGR2GRAY))
    out = []
    for im in (cut(big, quad, k, 0.35), cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)):
        reader = engine()
        with _busy:
            o = reader(im, use_det=False, use_cls=False, use_rec=True)
        out.append((o.txts[0] if o is not None and o.txts else "") or "")
    return out, grey


def read_name(big, quad, k):
    """The same piece of print read from six other pictures of it: wide, narrow, more contrast, smoothed, black and white, half the size."""
    grey = cv2.cvtColor(cut(big, quad, k, 0.2), cv2.COLOR_BGR2GRAY)
    _, two = cv2.threshold(cv2.GaussianBlur(grey, (0, 0), 1.0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    others = [cv2.createCLAHE(2.0, (4, 4)).apply(grey), cv2.GaussianBlur(grey, (0, 0), 1.6), two, cv2.resize(grey, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)]
    out = []
    for im in [cut(big, quad, k, 0.35), cut(big, quad, k, 0.15)] + [cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) for g in others]:
        reader = engine()
        with _busy:
            o = reader(im, use_det=False, use_cls=False, use_rec=True)
        out.append((o.txts[0] if o is not None and o.txts else "") or "")
    return out


def read_rows(img):
    return read_page(img)[0]
