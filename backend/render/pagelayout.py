# -*- coding: utf-8 -*-
"""页面几何：在页面坐标系（0-100）里用四边形切分格子。

所有切分线都是直线（y = yc + slope*(x-50) 或垂直线 x = xc），
因此相邻格子的公共边可以保持等宽的中缝，做出斜向分割的漫画格。
"""


def quad(tl, tr, br, bl):
    return [tl, tr, br, bl]


def y_at(yc, slope, x):
    return yc + slope * (x - 50.0)


def _interp_y(p, q, target_y):
    """在线段 p->q 上找 y == target_y 的点（按键 y 方向）。"""
    dy = q[1] - p[1]
    if abs(dy) < 1e-9:
        return (p[0], target_y)
    t = (target_y - p[1]) / dy
    return (p[0] + t * (q[0] - p[0]), target_y)


def _interp_x(p, q, target_x):
    dx = q[0] - p[0]
    if abs(dx) < 1e-9:
        return (target_x, p[1])
    t = (target_x - p[0]) / dx
    return (target_x, p[1] + t * (q[1] - p[1]))


def split_h(q, yc, slope, gap=2.6):
    """用一条斜线把四边形切成上下两块，中缝 gap。"""
    tl, tr, br, bl = q
    off = gap / 2.0
    # 上块：底边 = 切线上移 off
    a = _interp_y(tl, bl, y_at(yc, slope, tl[0]) - off)
    b = _interp_y(tr, br, y_at(yc, slope, tr[0]) - off)
    upper = [tl, tr, b, a]
    # 下块：顶边 = 切线下移 off
    c = _interp_y(tl, bl, y_at(yc, slope, tl[0]) + off)
    d = _interp_y(tr, br, y_at(yc, slope, tr[0]) + off)
    lower = [c, d, br, bl]
    return upper, lower


def split_v(q, xc, gap=2.6):
    tl, tr, br, bl = q
    off = gap / 2.0
    # 右块
    a = _interp_x(tl, tr, xc + off)
    b = _interp_x(bl, br, xc + off)
    right = [a, tr, br, b]
    c = _interp_x(tl, tr, xc - off)
    d = _interp_x(bl, br, xc - off)
    left = [tl, c, d, bl]
    return right, left


def bbox(q):
    xs = [p[0] for p in q]
    ys = [p[1] for p in q]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def corners(q):
    x, y, w, h = bbox(q)
    out = {}
    for name, p in zip(("tl", "tr", "br", "bl"), q):
        out[name] = {"x": round((p[0] - x) / w * 100.0, 2),
                     "y": round((p[1] - y) / h * 100.0, 2)}
    return out


def centroid(q):
    return (sum(p[0] for p in q) / 4.0, sum(p[1] for p in q) / 4.0)


def build_page(cuts, cols=None, margin=2.0, gap=2.6, rows_hint=None):
    """cuts: [(yc, slope), ...] 自上而下的横切；cols: {row_idx: [xc, ...]}。"""
    cols = cols or {}
    full = quad((margin, margin), (100 - margin, margin),
                (100 - margin, 100 - margin), (margin, 100 - margin))
    rows = []
    rest = full
    for yc, slope in cuts:  # 切线用绝对页面坐标，自上而下
        upper, rest = split_h(rest, yc, slope, gap)
        rows.append(upper)
    rows.append(rest)

    out = []
    for ri, r in enumerate(rows):
        xs = cols.get(ri) or []
        pieces = [r]
        for xc in xs:
            new = []
            for p in pieces:
                # 只切真正跨越切线的块；否则插值点会落到多边形外，
                # 产生退化四边形（一行多列时的必修判断）。
                px = [pt[0] for pt in p]
                if min(px) + gap < xc < max(px) - gap:
                    right, left = split_v(p, xc, gap)
                    new.extend([left, right])
                else:
                    new.append(p)
            pieces = new
        pieces.sort(key=lambda p: -centroid(p)[0])  # rtl：先右后左
        out.extend(pieces)
    return out


def page_element_payload(q, src, z=1, border=1.5, locked=False):
    x, y, w, h = bbox(q)
    return {
        "type": "image",
        "src": src,
        "x": round(x, 3), "y": round(y, 3),
        "width": round(w, 3), "height": round(h, 3),
        "rotation": 0, "zIndex": z, "locked": locked, "visible": True,
        "corners": corners(q),
        "frameBorderWidth": border,
    }
