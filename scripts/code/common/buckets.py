"""buckets.py — 到期/虚实值分桶规则工具（空占位，尚未实现）。

状态：**空占位模块**。import 本模块得不到任何功能，不参与任何计算。

预期职责：集中定义 expiry_bucket（近月/次月/末月）与 moneyness_bucket
         （平值/虚值/实值）的分桶边界与命名，供 02/03/05b 共用。
         现状是这些规则散落在 02_compute_indicators 的
         _classify_expiry_bucket / _classify_moneyness_bucket 内。

启用条件：当需要多脚本共用同一套分桶口径、或要调整分桶边界时，
         在此实现并迁移调用方；迁移前请保持现有行为不变。
"""