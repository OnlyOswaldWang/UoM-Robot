"""Stage 1 (RGB): find candidate blocks using HSV colour segmentation.

No trained model is used. Each candidate contains its colour, full-frame mask,
bounding box, pixel area and solidity.
"""
import cv2
import numpy as np

# OpenCV hue ranges from 0 to 179. Thresholds were widened from the 2nd-98th
# percentiles of labelled D435i mask pixels; retune them for new lighting.
COLORS = {
    'red':    dict(h=[(0, 4), (170, 179)], s_min=90, v_min=55),
    'orange': dict(h=[(5, 12)],            s_min=80, v_min=80),
    'yellow': dict(h=[(17, 28)],           s_min=90, v_min=80),
    'green':  dict(h=[(36, 70)],           s_min=40, v_min=40),
    'blue':   dict(h=[(90, 108)],          s_min=60, v_min=45),
}


def color_mask(bgr, name):
    p = COLORS[name]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    hue = np.zeros(h.shape, bool)
    for lo, hi in p['h']:
        hue |= (h >= lo) & (h <= hi)
    return np.uint8(hue & (s >= p['s_min']) & (v >= p['v_min'])) * 255


def find_candidates(bgr, min_area=250, min_solidity=0.6, roi=None):
    """Return candidate regions; roi=(x1, y1, x2, y2) limits the search area."""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    out = []
    for name in COLORS:
        m = color_mask(bgr, name)
        if roi is not None:
            x1, y1, x2, y2 = roi
            keep = np.zeros_like(m)
            keep[y1:y2, x1:x2] = 255
            m = cv2.bitwise_and(m, keep)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        for i in range(1, n):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if area < min_area:
                continue
            mask = np.uint8(lab == i) * 255
            cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not cnts:
                continue
            c = max(cnts, key=cv2.contourArea)
            solidity = area / max(cv2.contourArea(cv2.convexHull(c)), 1.0)
            if solidity < min_solidity:
                continue
            x, y, w, h = cv2.boundingRect(c)
            out.append(dict(color=name, mask=mask, bbox_xyxy=[x, y, x + w, y + h],
                            area=area, solidity=round(float(solidity), 3)))
    return out
