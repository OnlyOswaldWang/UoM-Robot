"""ROS-independent pipeline: colour candidates, depth, then size checks."""
from hsv_segment import find_candidates
from depth_measure import measure
from size_check import judge


# The irregular green block needs a lower fill threshold; other colours use
# min_fill (0.5 by default).
MIN_FILL_BY_COLOR = {'green': .40}


def analyse(frame, meters, info, up, sizes, cv2, min_area=250, tol_mm=6., tol_pct=.08, roi=None, min_fill=.5, min_area_mm2=220.):
    h, w = frame.shape[:2]
    out = []
    colors = {name.split('_')[0] for name in sizes}   # Only search target colours.
    for c in find_candidates(frame, min_area=min_area, roi=roi):
        if c['color'] not in colors:
            continue
        m = measure(c['mask'], meters, info, up, cv2)
        x1, y1, x2, y2 = c['bbox_xyxy']
        cropped = x1 <= 1 or y1 <= 1 or x2 >= w - 1 or y2 >= h - 1
        if m['status'] != 'ok':
            v = dict(verdict='no_measurement', label=None, possible=[], fits=[])
        elif cropped:
            v = dict(verdict='cropped', label=None, possible=[], fits=[])
        else:
            v = judge(c['color'], m['height_mm'], m['cross_mm'], sizes, tol_mm, tol_pct)
            if v['verdict'] in ('accepted', 'ambiguous') and (m['area_mm2'] or 0) < min_area_mm2:
                v = dict(verdict='rejected', label=None, possible=[], fits=v['fits'], reason='too_small')
            elif v['verdict'] in ('accepted', 'ambiguous') and (m['fill_ratio'] or 0) < MIN_FILL_BY_COLOR.get(c['color'], min_fill):
                v = dict(verdict='rejected', label=None, possible=[], fits=v['fits'], reason='sparse_fill')
        out.append(dict(color=c['color'], bbox_xyxy=c['bbox_xyxy'], area_px=c['area'],
                        solidity=c['solidity'], measured=m, camera_xyz_m=m.get('xyz_m'), **v))
    return out
