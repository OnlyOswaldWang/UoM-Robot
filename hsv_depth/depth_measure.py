"""Stage 2 (depth): measure candidate extents using the D435i gravity vector.

This does not fit a table plane, so it can work with a level camera.
Coordinates use the colour optical frame: x right, y down, z forward.
"up" is a unit vector pointing upward, derived from a stationary accelerometer.
Output extents in mm: height_mm (visible vertical extent), cross_mm (horizontal
silhouette width), and range_mm (view-direction extent; less reliable at eye level).
"""
import numpy as np


def _backproject(us, vs, z, info):
    fx, fy, cx, cy = float(info.k[0]), float(info.k[4]), float(info.k[2]), float(info.k[5])
    return np.column_stack(((us - cx) * z / fx, (vs - cy) * z / fy, z))


def _extent(a, lo=1.0, hi=99.0):
    return float(np.percentile(a, hi) - np.percentile(a, lo))


def measure(mask, meters, info, up, cv2, min_pixels=80):
    out = dict(status='no_depth', height_mm=None, cross_mm=None, range_mm=None,
               distance_m=None, xyz_m=None, fill_ratio=None, area_mm2=None, object_pixels=0)
    try:
        u = np.asarray(up, float)
        if u.shape != (3,) or not np.isfinite(u).all() or np.linalg.norm(u) < 1e-6:
            out['status'] = 'bad_up_vector'
            return out
        u = u / np.linalg.norm(u)
        m = np.uint8(mask > 0) * 255
        core = cv2.erode(m, np.ones((3, 3), np.uint8), iterations=1)
        ok = (core > 0) & np.isfinite(meters) & (meters >= .1) & (meters <= 5.)
        out['object_pixels'] = int(ok.sum())
        if out['object_pixels'] < min_pixels:
            out['status'] = 'few_depth_pixels'
            return out
        ys, xs = np.nonzero(ok)
        z = meters[ys, xs].astype(float)
        # Keep the nearest depth layer to exclude background pixels in the mask.
        near = z <= np.percentile(z, 50) + 0.10
        xs, ys, z = xs[near], ys[near], z[near]
        pts = _backproject(xs.astype(float), ys.astype(float), z, info)
        c = np.median(pts, axis=0)
        hv = c - (c @ u) * u                      # Horizontal viewing direction.
        if np.linalg.norm(hv) < 1e-3:
            out['status'] = 'looking_straight_down'   # No stable horizontal view direction.
            hv = np.array([0., 0., 1.]) - u[2] * u
        hv = hv / np.linalg.norm(hv)
        hr = np.cross(u, hv)
        hr /= np.linalg.norm(hr)
        pad = 2. * float(np.median(z)) / float(info.k[0]) * 1000.   # Compensate for mask erosion.
        out.update(height_mm=round(_extent(pts @ u * 1000.) + pad, 1),
                   cross_mm=round(_extent(pts @ hr * 1000.) + pad, 1),
                   range_mm=round(_extent(pts @ hv * 1000.), 1),
                   distance_m=round(float(np.median(z)), 3),
                   xyz_m=[round(float(v), 4) for v in c])
        # Estimate physical mask area and divide by height x width. Sparse
        # fragments and fabric folds tend to have a lower fill ratio.
        area_mm2 = out['object_pixels'] * (out['distance_m'] / float(info.k[0])) ** 2 * 1e6
        out['area_mm2'] = round(area_mm2)
        if out['height_mm'] > 0 and out['cross_mm'] > 0:
            out['fill_ratio'] = round(area_mm2 / (out['height_mm'] * out['cross_mm']), 2)
        if out['status'] == 'no_depth':
            out['status'] = 'ok'
        return out
    except (ValueError, TypeError, cv2.error, np.linalg.LinAlgError, FloatingPointError):
        out['status'] = 'error'
        return out
