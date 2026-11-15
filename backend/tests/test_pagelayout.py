# -*- coding: utf-8 -*-
"""backend/render/pagelayout.py 的几何性质测试。

斜切分页配方的参考实现（SKILL.md §13）。测试覆盖的核心不变量：
- split_h/split_v 的公共边保持等宽中缝（gap）
- corners() 是 bbox 相对百分比，往返（quad -> corners -> 重构）一致
- build_page 的 rtl 排序与行/列计数
"""
import pytest

from backend.render.pagelayout import (
    bbox, build_page, corners, quad, split_h, split_v, y_at,
)


FULL = quad((2.0, 2.0), (98.0, 2.0), (98.0, 98.0), (2.0, 98.0))


def _poly_area(q):
    xs = [p[0] for p in q]
    ys = [p[1] for p in q]
    # shoelace（顶点按顺时针或逆时针排列均可取绝对值）
    s = 0.0
    n = len(q)
    for i in range(n):
        j = (i + 1) % n
        s += xs[i] * ys[j] - xs[j] * ys[i]
    return abs(s) / 2.0


def _shared_edge_gap(upper, lower):
    """上块底边与下块顶边在两端点处的垂直距离（应恒等于 gap）。"""
    # upper 顶点顺序: tl, tr, b2, b1 -> 底边是 [2] 与 [3]
    # lower 顶点顺序: t2, t1, br, bl -> 顶边是 [0] 与 [1]
    gaps = []
    for ua, la in ((upper[3], lower[0]), (upper[2], lower[1])):
        gaps.append(abs(la[1] - ua[1]))
    return gaps


class TestSplitH:
    def test_horizontal_split_gap_is_constant(self):
        upper, lower = split_h(FULL, 50.0, 0.0, gap=2.6)
        gaps = _shared_edge_gap(upper, lower)
        assert gaps[0] == pytest.approx(2.6)
        assert gaps[1] == pytest.approx(2.6)

    def test_diagonal_split_gap_is_constant(self):
        # 斜切线：y = 50 + slope*(x-50)。中缝在两端 x 处仍等宽。
        upper, lower = split_h(FULL, 50.0, 0.8, gap=2.6)
        gaps = _shared_edge_gap(upper, lower)
        assert gaps[0] == pytest.approx(2.6)
        assert gaps[1] == pytest.approx(2.6)

    def test_pieces_tile_the_parent(self):
        # 两块面积之和 = 原四边形面积（中缝 gap 在页面 0-100 坐标系里
        # 按垂直距离计入，宽度 ~100，所以缺口面积 = gap*~96）。
        upper, lower = split_h(FULL, 50.0, 0.5, gap=2.6)
        total = _poly_area(upper) + _poly_area(lower)
        assert total <= _poly_area(FULL)
        assert total == pytest.approx(_poly_area(FULL) - 2.6 * 96.0, rel=0.01)

    def test_y_at_is_line(self):
        assert y_at(50.0, 0.0, 10.0) == pytest.approx(50.0)
        assert y_at(50.0, 0.5, 10.0) == pytest.approx(30.0)


class TestSplitV:
    def test_vertical_split_x_positions(self):
        right, left = split_v(FULL, 50.0, gap=2.6)
        # right 的左边缘 x = 50 + gap/2
        assert right[0][0] == pytest.approx(51.3)
        assert right[3][0] == pytest.approx(51.3)
        # left 的右边缘 x = 50 - gap/2
        assert left[1][0] == pytest.approx(48.7)
        assert left[2][0] == pytest.approx(48.7)

    def test_pieces_tile_the_parent(self):
        right, left = split_v(FULL, 60.0, gap=2.6)
        total = _poly_area(right) + _poly_area(left)
        # 中缝宽 2.6，跨越高度 ~96
        assert total == pytest.approx(_poly_area(FULL) - 2.6 * 96.0, rel=0.01)


class TestBboxCorners:
    def test_bbox_rect(self):
        x, y, w, h = bbox(FULL)
        assert (x, y, w, h) == pytest.approx((2.0, 2.0, 96.0, 96.0))

    def test_corners_of_rectangle_are_default(self):
        c = corners(FULL)
        assert c == {
            "tl": {"x": 0.0, "y": 0.0},
            "tr": {"x": 100.0, "y": 0.0},
            "br": {"x": 100.0, "y": 100.0},
            "bl": {"x": 0.0, "y": 100.0},
        }

    def test_trapezoid_corners_in_bbox_range(self):
        upper, _ = split_h(FULL, 40.0, 0.6, gap=2.6)
        c = corners(upper)
        x, y, w, h = bbox(upper)
        for name, p in zip(("tl", "tr", "br", "bl"), upper):
            assert c[name]["x"] == pytest.approx((p[0] - x) / w * 100.0, abs=0.01)
            assert c[name]["y"] == pytest.approx((p[1] - y) / h * 100.0, abs=0.01)
            assert 0.0 <= c[name]["x"] <= 100.0
            assert 0.0 <= c[name]["y"] <= 100.0


class TestBuildPage:
    def test_row_and_column_counts(self):
        # 3 条横切线 → 4 行；第 2 行切 2 列 → 3 格；第 0 行切 1 列 → 2 格
        cuts = [(25.0, 0.0), (50.0, 0.4), (75.0, 0.0)]
        cols = {0: [50.0], 1: [40.0, 60.0]}
        pieces = build_page(cuts, cols=cols)
        assert len(pieces) == 2 + 3 + 1 + 1

    def test_order_is_rtl_within_row(self):
        cuts = [(50.0, 0.0)]
        cols = {0: [50.0]}
        pieces = build_page(cuts, cols=cols)
        # 第一行（上部）两格：先右后左（rtl）
        top_right, top_left = pieces[0], pieces[1]
        assert bbox(top_right)[0] > bbox(top_left)[0]

    def test_pieces_stay_in_margin(self):
        # 斜率取实战范围（SKILL §13 配方实测用 0.04–0.26）：
        # 过陡的切线会先撞到页面顶/底边，超出本模块的适用域。
        cuts = [(35.0, 0.2), (65.0, -0.15)]
        cols = {1: [45.0]}
        for p in build_page(cuts, cols=cols):
            x, y, w, h = bbox(p)
            assert x >= 1.0 and y >= 1.0
            assert x + w <= 99.0 and y + h <= 99.0

    def test_multi_column_row_yields_exact_pieces(self):
        # 一行两条竖切线 → 该行 3 格（+ 底行 1 格）；只跨越其中一条的块不受影响。
        cuts = [(50.0, 0.1)]
        cols = {0: [35.0, 65.0]}
        pieces = build_page(cuts, cols=cols)
        assert len(pieces) == 4  # 顶行 3 + 底行 1
        # rtl：先右后左（同一行内）
        row_x = [bbox(p)[0] for p in pieces[:3]]
        assert row_x == sorted(row_x, reverse=True)
        # 每块都是页宽方向的真子集（无退化四边形）
        for p in pieces:
            _, _, w, h = bbox(p)
            assert w > 5.0 and h > 5.0

    def test_two_bands_share_slanted_gutter_direction(self):
        # 相邻两条带的斜边方向一致（slope 同号时切线平行 → 中缝平行）
        cuts = [(40.0, 0.5), (70.0, 0.5)]
        pieces = build_page(cuts)
        assert len(pieces) == 3
        # 中带顶边与底边的斜率相同（共享 gutter 平行）
        mid = pieces[1]
        slope_top = (mid[1][1] - mid[0][1]) / (mid[1][0] - mid[0][0])
        slope_bot = (mid[2][1] - mid[3][1]) / (mid[2][0] - mid[3][0])
        assert slope_top == pytest.approx(slope_bot)
