"""固定尺寸卡片渲染测试：异动榜卡片 800×320 像素规格。"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PIL")


def test_card_exact_800x320(tmp_path):
    from common.image_export import export_image_fixed
    md = "# 今日异动榜｜2026-11-23\n\n| 标的 | 指标 | 数值 | 状态 |\n|---|---|---|---|\n"
    md += "| 上证50ETF华夏 | 份额5日变化 | +49.0% | 份额异动 |\n" * 8
    md += "\n> 仅客观记录，不构成建议。"
    out = tmp_path / "card.png"
    assert export_image_fixed(md, out, width=800, height=320)
    from PIL import Image
    with Image.open(out) as im:
        assert im.size == (800, 320)


def test_card_long_content_scales_not_overflow(tmp_path):
    """内容超画布时等比缩小，尺寸仍固定。"""
    from common.image_export import export_image_fixed
    md = "# 标题\n" + "\n".join(f"- 第{i}行很长很长的内容测试折行与缩放行为" * 2 for i in range(30))
    out = tmp_path / "card2.png"
    assert export_image_fixed(md, out, width=800, height=320)
    from PIL import Image
    with Image.open(out) as im:
        assert im.size == (800, 320)


def test_real_movers_card_size(tmp_path):
    """真实数据生成的卡片须为800×320。"""
    import pandas as pd
    from common.article_gen import build_movers_card
    from common.image_export import export_image_fixed
    today = pd.DataFrame([
        {"code": "510050", "name": "上证50ETF华夏", "near_atm_iv": 0.19,
         "share_chg_5d": 0.49, "near_wall_state": "钉区间", "far_wall_state": "钉区间"},
        {"code": "510500", "name": "中证500ETF南方", "near_atm_iv": 0.25,
         "share_chg_5d": 0.357, "near_wall_state": "钉区间", "far_wall_state": "破PutWall"},
    ])
    card = build_movers_card(today, {}, "20261123")
    out = tmp_path / "real.png"
    assert export_image_fixed(card, out, width=800, height=320)
    from PIL import Image
    with Image.open(out) as im:
        assert im.size == (800, 320)