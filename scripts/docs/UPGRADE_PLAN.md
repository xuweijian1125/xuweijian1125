# 期权观测系统 · 工程化整改落实方案

## 一期：零行为变更（本期）
- 新增 code/common/ 公共包，只提供参数化纯函数；
- 新增 tests/，用 pytest 锁定现有行为；
- 新增 config/settings.json 配置骨架，主脚本暂不读取；
- 新增 requirements.txt / requirements-dev.txt；
- 不改 00-07 主脚本，现有功能零冲突。

## 二期：common 迁移（需整文件替换）
1. 00_validate.py：_clean_code -> common.codes.clean_code_00；
   _find_col -> common.columns.find_col；_parse_date_maybe -> common.dates；
   IV 校验 -> common.iv.normalize_iv_validate。
2. 02_compute_indicators.py：_parse_date_maybe、_normalize_iv、分桶、_locate_input。
3. 03_spot_features.py：_clean_code_03、_find_col、_read_spot_raw、
   _safe_float、_classify_*、find_spot_file、locate_indicators。
4. 每迁一个脚本，跑全量 pytest；禁止一次全换。

## 三期：口径修正（版本化）
- direction_score 区分缺失与 0：新增 direction_score_v2，旧列保留；
- gex_share/gex_std 加最小分母阈值：新增列，不覆盖旧列；
- 04 变化率按交易日历：先加窗口实际跨度诊断列，再改主计算；
- 05 event_study 干净对照：仅影响报告，不影响主链路。

## 四期：配置接入
- 主脚本从 common.config.load_settings 读取，保留模块常量 fallback；
- 每接一个参数，跑一次 00-07 全链路对比 manifest；
- 配置读取必须用 __file__ 定位，禁止依赖 cwd。

## 回滚
- 一期回滚：删除新增文件即可，主链路未改；
- 二期回滚：保留旧函数 wrapper，按 script_version 过滤重跑受影响日期；
- 三期回滚：新列保留，旧列继续供 06/07 使用。