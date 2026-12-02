"""Match measured height and silhouette width to same-colour object sizes.

Enumerate stable resting orientations. One dimension is vertical; the other
two define horizontal width bounds under arbitrary yaw. Depth extent is not
used for matching because it is unreliable from a level viewpoint.
"""
import math


def orientations(spec):
    """Return (vertical size, min/max silhouette width, orientation) in mm."""
    if spec.get('shape') == 'cylinder':
        length = float(spec['length_mm'])
        d = 2 * float(spec['radius_mm'])
        return [(d, d, math.hypot(length, d), 'lying'), (length, d, d, 'standing')]
    s = [float(v) for v in spec['size_mm']]
    out, seen = [], set()
    for i, v in enumerate(s):
        if v in seen:
            continue
        seen.add(v)
        a, b = [x for j, x in enumerate(s) if j != i]
        out.append((v, min(a, b), math.hypot(a, b), f'vertical={v:g}'))
    return out


def class_fit(height, cross, spec, tol_mm, tol_pct):
    """Find the best orientation fit; score <= 1 means within tolerance."""
    best = None
    for v, lo, hi, note in orientations(spec):
        eh = abs(height - v)
        ec = 0.0 if lo <= cross <= hi else min(abs(cross - lo), abs(cross - hi))
        score = max(eh / (tol_mm + tol_pct * v), ec / (tol_mm + tol_pct * cross))
        if best is None or score < best['score']:
            best = dict(score=round(score, 2), orientation=note,
                        height_err_mm=round(eh, 1), cross_err_mm=round(ec, 1))
    return best


def judge(color, height, cross, sizes, tol_mm=6., tol_pct=.08):
    """Return accepted (one match), ambiguous (multiple), or rejected (none)."""
    fits = []
    for name, spec in sizes.items():
        if name.split('_')[0] != color:
            continue
        f = class_fit(height, cross, spec, tol_mm, tol_pct)
        fits.append(dict(name=name, consistent=f['score'] <= 1., **f))
    fits.sort(key=lambda f: f['score'])
    ok = [f['name'] for f in fits if f['consistent']]
    if not ok:
        return dict(verdict='rejected', label=None, possible=[], fits=fits)
    if len(ok) == 1:
        return dict(verdict='accepted', label=ok[0], possible=ok, fits=fits)
    return dict(verdict='ambiguous', label=None, possible=ok, fits=fits)
