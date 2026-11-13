# 基线报告（开始改动前）

> 生成时间：2026-11-11 23:11:47
> 当前版本：v0.2.4

## 脚本清单

| 脚本 | 版本 | 函数数 |
|---|---|---|
| `00_validate.py` | 0.2.3 | 22 |
| `02_compute_indicators.py` | 0.3.2 | 20 |
| `03_spot_features.py` | 0.3.3 | 27 |
| `04_percentile.py` | 0.2.0 | 6 |
| `05_validate_leadlag.py` | 0.1.0 | 11 |
| `06_report.py` | 0.4.11 | 16 |
| `07_scorecard.py` | 0.1.0 | 10 |
| `run_all.py` |  | 10 |
| `update_map.py` |  | 8 |

## 关键函数（按脚本）

### `00_validate.py`

- `_file_hash`  
- `_clean_code`  
- `_infer_underlying`  
- `_parse_date_maybe`  
- `_extract_date_from_name`  
- `_parse_datetime_maybe`  
- `_safe_float`  
- `_safe_float_single`  
- `_null_rate`  
- `_detect_encoding`  
- `_load_raw`  
- `_find_col`  
- `_read_spot_map`  读现货观察池，返回 {6位代码: 现价}。
- `_adapt_option_df`  
- `_validate_schema`  
- `_validate_contracts`  
- `_validate_future_leakage`  
- `run_validation`  
- `main`  
- `add_error`  
- `add_warning`  
- `add_info`  

### `02_compute_indicators.py`

- `_safe_float`  
- `_parse_date_maybe`  
- `_normalize_iv`  
- `_compute_hv`  
- `_compute_dte`  
- `_build_basic_fields`  
- `_compute_gex`  
- `_aggregate_walls`  
- `_compute_iv_skew`  
- `_compute_iv_term_structure`  
- `_classify_expiry_bucket`  
- `_classify_moneyness_bucket`  
- `_compute_surface_matrix`  
- `_locate_input`  v0.3.2：指定日期但文件不存在时返回 None，不再 fallback 到最新文件。
- `_locate_validation_json`  
- `run_compute`  
- `main`  
- `add_error`  
- `add_warning`  
- `_classify`  

### `03_spot_features.py`

- `_clean_code`  
- `_find_col`  
- `_read_spot_raw`  
- `_safe_float`  
- `load_spot_pool`  
- `load_indicators`  
- `load_optional_parquet`  
- `_nearest_atm_iv`  
- `_wall_oi`  
- `_wall_state`  
- `_max_pain`  
- `_classify_expiry_bucket`  
- `_classify_moneyness_bucket`  
- `aggregate_option_features`  
- `compute_divergence`  
- `compute_proxy_conduction`  
- `compute_b_proxy_features`  
- `direction_score`  
- `merge_features`  
- `append_history`  
- `find_spot_file`  v0.3.3：按 data_date 过滤现货池，不再永远返回第一个匹配"现货"的文件。
- `locate_indicators`  v0.3.2：指定 date 但文件不存在时返回 None，不再 fallback 到最新文件。
- `run`  
- `main`  
- `_pattern`  
- `_verdict`  
- `_quality`  

### `04_percentile.py`

- `_pct_of`  
- `_num`  
- `compute_derived`  变化率/持续性字段。需要按 date 升序。
- `compute_for_code`  
- `run`  
- `main`  

### `05_validate_leadlag.py`

- `_safe_num`  
- `build_targets`  按 code 分组，计算未来收益/波动/最大回撤。
- `sample_size_check`  
- `group_test`  
- `_ols`  普通最小二乘，返回 β, t值, R², n。不引入 statsmodels。
- `regression_test`  
- `event_study`  
- `walk_forward`  滚动窗口：用过去W天训练，未来V天验证，输出IC时间序列。
- `run`  
- `_write_placeholder`  
- `main`  

### `06_report.py`

- `fmt`  
- `pct`  
- `_g`  
- `_get_direction_tag`  
- `_map_sky`  
- `_map_wind`  
- `_compose_term`  
- `interpret_row`  把一行关键字段翻译成 2-5 句人话。
- `cold_tag`  
- `weather_commentary`  
- `build_a_section`  
- `build_b_section`  
- `_read_latest_report_date`  
- `_write_latest_with_guard`  
- `run`  
- `main`  

### `07_scorecard.py`

- `_num`  
- `prepare`  
- `score_direction`  
- `score_wall`  
- `score_gex`  
- `score_momentum`  
- `summarize`  
- `run`  
- `_write_placeholder`  
- `main`  

### `run_all.py`

- `check_dependencies`  
- `find_raw_files`  
- `extract_all_dates`  返回 raw 中出现的所有 20YYYYMMDD，升序去重。
- `extract_date`  v1.1：取最大日期（最新交易日），而不是第一个。
- `load_history_dates`  读 features_history.parquet 里已有的 date 集合（字符串 YYYYMMDD）。
- `discover_scripts`  
- `run_script`  
- `pause_if_interactive`  
- `run_one_date`  跑一天：00→07，返回 (ok, results)。
- `main`  

### `update_map.py`

- `load_module_info`  执行脚本但只取 MODULE_INFO。
- `load_all_module_info`  
- `collect_env_info`  
- `render_auto_section`  
- `extract_manual`  只取【第一对】MANUAL_START..MANUAL_END。
- `build_map`  
- `sync`  
- `main`  

## 日报锚点

当前日报包含 10 个锚点：
- ## A区：有自身期权的标的
- ## B区：无自身期权的行业/主题ETF
- **近忧（近月）**
- **远虑（远月）**
- **伏笔（背离）**
- **分位（未验证）**
- **天气解读**
- **代理传导（未验证）**
- ## 附录：背离模式说明
- ## 附录：术语速查

## 数据文件

| 文件 | 行数 | 列数 |
|---|---|---|
| `data\features\features_history.parquet` | 88 | 98 |
| `data\features\features_pct_20261106.parquet` | 44 | 181 |
| `data\features\features_pct_20261109.parquet` | 44 | 181 |
| `data\features\features_pct_20261110.parquet` | 66 | 181 |
| `data\features\features_pct_20261111.parquet` | 88 | 181 |
| `data\features\features_today_20261106.parquet` | 22 | 98 |
| `data\features\features_today_20261109.parquet` | 22 | 98 |
| `data\features\features_today_20261110.parquet` | 22 | 98 |
| `data\features\features_today_20261111.parquet` | 22 | 98 |
| `data\indicators\indicators_2026-11-06.parquet` | 690 | 82 |
| `data\indicators\indicators_2026-11-09.parquet` | 708 | 82 |
| `data\indicators\indicators_2026-11-10.parquet` | 744 | 82 |
| `data\indicators\indicators_2026-11-11.parquet` | 744 | 82 |
| `data\indicators\iv_skew_2026-11-06.parquet` | 0 | 5 |
| `data\indicators\iv_skew_2026-11-09.parquet` | 19 | 5 |
| `data\indicators\iv_skew_2026-11-10.parquet` | 20 | 5 |
| `data\indicators\iv_skew_2026-11-11.parquet` | 20 | 5 |
| `data\indicators\iv_term_structure_2026-11-06.parquet` | 0 | 4 |
| `data\indicators\iv_term_structure_2026-11-09.parquet` | 10 | 4 |
| `data\indicators\iv_term_structure_2026-11-10.parquet` | 10 | 4 |
| `data\indicators\iv_term_structure_2026-11-11.parquet` | 10 | 4 |
| `data\indicators\surface_2026-11-06.parquet` | 120 | 13 |
| `data\indicators\surface_2026-11-09.parquet` | 130 | 13 |
| `data\indicators\surface_2026-11-10.parquet` | 135 | 13 |
| `data\indicators\surface_2026-11-11.parquet` | 136 | 13 |
| `data\indicators\walls_2026-11-06.parquet` | 354 | 8 |
| `data\indicators\walls_2026-11-09.parquet` | 354 | 8 |
| `data\indicators\walls_2026-11-10.parquet` | 372 | 8 |
| `data\indicators\walls_2026-11-11.parquet` | 372 | 8 |
| `data\validated\validated_2026-11-06.parquet` | 690 | 72 |
| `data\validated\validated_2026-11-09.parquet` | 708 | 72 |
| `data\validated\validated_2026-11-10.parquet` | 744 | 72 |
| `data\validated\validated_2026-11-11.parquet` | 744 | 72 |