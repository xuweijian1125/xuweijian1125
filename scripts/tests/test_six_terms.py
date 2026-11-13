from __future__ import annotations

import pytest


def test_map_sky_old_tags(script_loader):
    mod = script_loader("06_report.py")
    assert mod._map_sky("偏强") == ("晴", "偏强")
    assert mod._map_sky("偏强(弱)") == ("晴但不够扎实", "偏强(弱)")
    assert mod._map_sky("偏弱") == ("阴", "偏弱")
    assert mod._map_sky("偏弱(弱)") == ("阴但雨不大", "偏弱(弱)")
    assert mod._map_sky("中性") == ("多云", "中性")
    assert mod._map_sky("数据不足") == ("多云", "数据不足")


def test_map_sky_v2_suffix(script_loader):
    mod = script_loader("06_report.py")
    # v2 带 (缺N) 后缀，startswith 匹配，plain 保留后缀
    w, p = mod._map_sky("偏强(缺1)")
    assert w == "晴但不够扎实"
    assert p == "偏强(缺1)"


def test_map_wind_levels(script_loader):
    mod = script_loader("06_report.py")
    assert mod._map_wind(1.5) == ("风明显增大", "明显放量")
    assert mod._map_wind(1.1) == ("风略增", "小幅放量")
    assert mod._map_wind(0.5) == ("风很小", "明显缩量")
    assert mod._map_wind(0.9) == ("风偏小", "小幅缩量")
    assert mod._map_wind(1.0) == ("风力正常", "量能正常")


def test_compose_term_weather(script_loader, monkeypatch):
    mod = script_loader("06_report.py")
    monkeypatch.setattr(mod, "_TERM_STYLE", "weather")
    assert mod._compose_term("晴", "偏强") == "晴"


def test_compose_term_plain(script_loader, monkeypatch):
    mod = script_loader("06_report.py")
    monkeypatch.setattr(mod, "_TERM_STYLE", "plain")
    assert mod._compose_term("晴", "偏强") == "偏强"


def test_compose_term_both(script_loader, monkeypatch):
    mod = script_loader("06_report.py")
    monkeypatch.setattr(mod, "_TERM_STYLE", "both")
    assert mod._compose_term("晴", "偏强") == "晴(偏强)"


def test_weather_commentary_current_plain(script_loader, monkeypatch):
    mod = script_loader("06_report.py")
    monkeypatch.setattr(mod, "_TERM_STYLE", "plain")
    row = {
        "direction_tag": "偏强",
        "direction_score": 4,
        "volratio": 0.5,
        "chg": -0.32,
    }
    wc = mod.weather_commentary(row)
    assert wc["current"].startswith("偏强")
    assert "明显缩量" in wc["current"]
    assert "晴" not in wc["current"]
    assert "风很小" not in wc["current"]


def test_weather_commentary_current_both(script_loader, monkeypatch):
    mod = script_loader("06_report.py")
    monkeypatch.setattr(mod, "_TERM_STYLE", "both")
    row = {
        "direction_tag": "偏弱",
        "direction_score": -4,
        "volratio": 1.3,
        "chg": 0.5,
    }
    wc = mod.weather_commentary(row)
    assert "阴(偏弱)" in wc["current"]
    assert "风明显增大(明显放量)" in wc["current"]


def test_term_style_invalid_falls_back(script_loader):
    mod = script_loader("06_report.py")
    # 模块加载时非法值已回退 weather；这里只确认取值在合法集合内
    assert mod._TERM_STYLE in ("weather", "plain", "both")