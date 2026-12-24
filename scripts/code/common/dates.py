"""dates.py — 交易日历与日期格式工具（空占位，尚未实现）。

状态：**空占位模块**。import 本模块得不到任何功能，不参与任何计算。

预期职责：集中处理 YYYYMMDD / YYYY-MM-DD 双格式互转，
         以及"最近N个交易日"推算、是否交易日判断。
         现状是这些逻辑分散在 run_all / run_backfill / fetch_margin /
         fetch_rates / backfill_rates 各自的 _recent_trading_days 与
         _parse_date_maybe 里，口径需保持一致（都只按周末粗判，
         法定节假日由交易所空表兜底）。

启用条件：当需要统一日历口径（如引入真实节假日表）时，在此实现并迁移，
         迁移前保持各脚本现有行为不变。
"""