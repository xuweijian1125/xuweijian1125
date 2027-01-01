# 系统功能目录

> 人工区：硬件、坑、设计说明（AI 写，你确认）
> 自动区：模块清单、锚点、关键函数（update_map.py 自动生成）

<!-- MANUAL_START：以下由人工维护，update_map.py 不覆盖 -->

### 硬件配置与设计约束（人工区）

#### 硬件清单
- 内存：DDR5 64 GB
- 硬盘：M.2 固态 5.59 TB
- CPU：AMD Ryzen 7 7800X3D 8-Core (4.20 GHz)
- GPU：NVIDIA GeForce RTX 5070 Ti (16 GB)
- Python：3.14.3
- 关键包版本：pandas 3.0.3 / numpy 2.4.6 / scipy 1.18.1 / pyarrow 26.0.1 / openpyxl 3.1.5 / xlrd 1.2.0
- 操作系统：Windows 11 64位

#### 当前负载评估
- 当前数据量：3 天，66 标的
- 单次一键运行：内存峰值约 400MB，耗时约 6 秒
- 余量判断：极充足（内存余量 160 倍，CPU 利用率 <10%）

#### 设计约束红线
- ✅ 可以做：252—500 天批量跑、多参数网格回测 1000 组、浅层 XGBoost、LSTM 小模型、蒙特卡洛 10 万次
- ⚠️ 需提醒：Transformer 大模型需降 batch；tick 级数据用 polars/duckdb
- ❌ 不需要升级：内存/硬盘/CPU/GPU 未来 2—3 年都不用动
- 🔧 Python 3.14 + pandas 3.0 风险：遇到 statsmodels/arch/lightgbm/xgboost 装不上时，装 Python 3.11 虚拟环境共存，不卸载 3.14

---

### 工程化一期：支撑模块（2026-11-10，人工区）

#### 目录上下级
- `scripts/config/`：配置目录
  - `scripts/config/settings.json`：业务参数外置骨架（阈值/标的映射/代理权重/市场基准）
- `scripts/docs/`：工程文档目录
  - `scripts/docs/UPGRADE_PLAN.md`：工程化整改落实方案
- `scripts/tests/`：回归测试目录
  - `scripts/tests/conftest.py`：数字脚本 importlib 加载器
  - `scripts/tests/test_common_contracts.py`：common 行为契约测试
  - `scripts/tests/test_config.py`：配置读取测试
  - `scripts/tests/test_script_regressions.py`：02/03 历史坑回归测试
  - `scripts/tests/test_four_phase.py`：四期配置/切换测试
- `scripts/code/common/`：公共包
  - `scripts/code/common/__init__.py`
  - `scripts/code/common/paths.py`：PROJECT_ROOT / CONFIG_DIR / DEFAULT_CONFIG_FILE 定位
  - `scripts/code/common/config.py`：JSON 配置读取 + 默认值 + 坏配置兜底
  - `scripts/code/common/logging_utils.py`：统一 logger（二期接入）
  - `scripts/code/common/codes.py`：clean_code_00 / clean_code_03
  - `scripts/code/common/columns.py`：find_col
  - `scripts/code/common/io_utils.py`：safe_float / read_spot_raw / detect_encoding
  - `scripts/code/common/dates.py`：parse_date_maybe / extract_date_from_name
  - `scripts/code/common/iv.py`：normalize_iv_validate / normalize_iv_compute
  - `scripts/code/common/buckets.py`：到期/虚实值分桶
  - `scripts/code/common/locate.py`：locate_input / locate_indicators / find_spot_file
- `scripts/requirements.txt`：运行时依赖锁定
- `scripts/requirements-dev.txt`：测试依赖
- `scripts/pytest.ini`：pytest 配置

#### 一期约束
- 一期只新增，不改 00-07 主脚本，现有功能零冲突。
- `common.codes.clean_code_00` 与 `clean_code_03` 语义不同，禁止默认统一：
  - 00：`\d{6,}`，失败回退 `str(v).strip()`；
  - 03：`\d{6}`，失败回退 `""`。
- `common.iv.normalize_iv_validate` 与 `normalize_iv_compute` 语义不同，禁止混用：
  - 00：逐值 `iv<=IV_MAX` 才保留，否则 `/100`；
  - 02：`median>1.0` 整体 `/100`，再 clip。
- 测试只锁现有行为，不在测试里修口径；口径修正必须版本化。
- 数字脚本不能用普通 `import 00_validate`，测试统一用 `conftest.load_script` + importlib。

#### 一期已知坑追加
- [2026-12-30][发布链] ★改动声明里**不要**写 `SCRIPT_VERSION`：`auto_version.sync_changed_scripts` 对任何有内容改动的业务脚本必然 `+1`，而 `MODULE_INFO.version` 写成 `"version": SCRIPT_VERSION` 引用形式时它读不到旧值、判不出「已手动递增」⇒ 声明改 0.1.8 会被推成 0.1.9。留旧值让发布链自动递增才是正确用法；写错要作废整个待发布副本目录重生成。
- [2026-12-30][发布链] 预检与发布链曾互相矛盾：`delete_function` 是 `apply_staging` 自身提供的合法操作，预检却对基线中任何函数消失一律判错（且用 `ast.walk` 把宿主函数的嵌套函数也整排报成删除/新增）。⇒ 比对函数清单两侧必须同口径（只提顶层 `tree.body`），且基线侧从基线版本副本源码重新提取、不能用含嵌套函数的快照 JSON；预检靠版本副本里的 `.applied_operations.json` 区分「声明内删除＝警告」与「未声明消失＝错误」。
- [2026-12-30][tests] 被测模块若有**模块级缓存**（如 06c 的 `_follow_history_cache`），换 `PROJECT_ROOT` 的用例必须 `monkeypatch.setattr(mod, "_follow_history_cache", {})`；否则上一个用例的缓存会被下一个用例读到，形成跨用例假通过。
- [2026-12-30][06c] 卡片内统计「跟随/相关」类指标，判据必须复用主表同一套阈值函数（`tri_state`／`prem_change_state`／`price_state`），禁另写第三套阈值——同一张卡上下口径不一致＝同一件事给出两种说法。
- [2026-12-30][06c] `position:sticky` 会被祖先元素 `.group{overflow:hidden}` 静默废掉；sticky 容器任一祖先的 overflow 非 visible 即失效，必须用 `EXTRA_CSS` 覆盖成 `overflow:visible` 才生效（不报错，只是不吸附，极易漏检）。
- [2026-12-30][发布链] `update_constant` 只支持单行赋值，多行常量（如整段 CSS）改不动；新增样式须经新函数块落位的 `EXTRA_CSS` 常量＋`render` 内 `{CSS}{EXTRA_CSS}` 拼接生效，别指望改常量能带出新样式。
- [2026-12-30][06c] 卡片内自读全历史 parquet 做统计（相关/n）时，必须先按 `data_date` 截断（`h[h["date"] <= str(data_date)]`）；漏截断＝用未来数据算今日指标＝数据泄漏，且不会报错只会让数字变好看。
- [2026-12-30][tests] 展示层改版会让锁版式的既有断言变红（列数、列序、被删脚注文案），这是断言在保护旧版式而非代码缺陷；须逐条判定后改锁新结构，禁一看到红就回退代码。
- [2026-11-10][tests] 数字开头的脚本不能普通 import，必须 `importlib.util.spec_from_file_location`；否则 `import 00_validate` 语法错误。
- [2026-11-10][common] `clean_code` 00/03 语义已分叉，抽公共函数必须参数化；直接统一会改变代码清洗结果。
- [2026-11-10][common] IV 归一两套逻辑必须分开命名；直接统一会让 00 校验或 02 指标其中一方行为改变。
- [2026-11-10][config] 配置读取必须用 `__file__` 定位 `PROJECT_ROOT`，不能依赖 cwd；`update_map.py` exec 脚本顶层时尤其敏感。
- [2026-11-10][update_map] `common/`、`tests/`、`config/` 不在 `[0-9][0-9]_*.py` 扫描范围，功能目录必须人工区登记。
- [2026-11-10][07] `07_scorecard.score_momentum` 读 `features_history.parquet` 的 `momentum_decay`，但该字段当前由 04 写入 `features_pct_{date}.parquet`，不在 history；二期需决定落盘位置，否则 momentum 维度可能长期空跑。
- [2026-11-10][03/05] B区代理传导（proxy_*）未验证，未进 direction_score。验证假设 H1–H4 见 CHANGELOG「P1.5」。05 当前仅验 A区（has_option==1），B区验证需先补检验路径。禁止用 A区显著外推 B区。

---

### 工程化二期：00/02/03 迁移 common（2026-11-10，人工区）

#### 迁移范围
- `00_validate.py` v0.2.4：
  - `_clean_code` → `common.codes.clean_code_00`
  - `_find_col` → `common.columns.find_col`
  - `_parse_date_maybe` → `common.dates.parse_date_maybe`
  - IV 校验 → `common.iv.normalize_iv_validate`
- `02_compute_indicators.py` v0.3.3：
  - `_parse_date_maybe` → `common.dates.parse_date_maybe`
  - `_normalize_iv` → `common.iv.normalize_iv_compute`
  - `_classify_expiry_bucket` → `common.buckets.classify_expiry_bucket(date_col="expire_date")`
  - `_classify_moneyness_bucket` → `common.buckets.classify_moneyness_df`
  - `_locate_input` → `common.locate.locate_input`
- `03_spot_features.py` v0.3.4：
  - `_clean_code` → `common.codes.clean_code_03`
  - `_find_col` → `common.columns.find_col`
  - `_read_spot_raw` → `common.io_utils.read_spot_raw`
  - `_safe_float` → `common.io_utils.safe_float_single`
  - `_classify_expiry_bucket` → `common.buckets.classify_expiry_bucket(date_col="_expire_date")`
  - `_classify_moneyness_bucket` → `common.buckets.classify_moneyness_row`
  - `find_spot_file` → `common.locate.find_spot_file`
  - `locate_indicators` → `common.locate.locate_indicators`

#### 二期约束
- 所有迁移函数保留原名 wrapper/别名，调用点零改动。
- `00` 的 `_clean_code` 仍是 `\d{6,}` + strip fallback；`03` 的仍是 `\d{6}` + 空串 fallback，禁止统一。
- `00` 的 IV 校验仍是逐值 `/100`；`02` 的仍是 median 整体 `/100`，禁止混用。
- `02` 分桶使用 `expire_date`；`03` 分桶使用 `_expire_date`，wrapper 已参数化。
- 二期未改 `direction_score`、`gex_share/gex_std` 分母、04 交易日窗口；这些留到三期版本化。
- 04/05/07 仅把 `MODULE_INFO["version"]` 改为引用 `SCRIPT_VERSION`，输出值不变。

#### 二期已知坑追加
- [2026-11-10][02] `common.buckets.classify_expiry_bucket` 默认 `date_col="expire_date"`，03 必须显式传 `_expire_date`，否则分桶全空。
- [2026-11-10][03] `common.locate.find_spot_file` 内部会 `Path(raw_dir)`，调用方传 Path 或 str 均可；不要传 None。
- [2026-11-10][tests] 迁移一致性测试 `test_00_wrappers_match_common` / `test_02_wrappers_match_common` / `test_03_wrappers_match_common` 锁定 wrapper 与 common 同值；改 common 语义必须同步改测试并升版本。

---

### 工程化三期：口径修正，版本化（2026-11-10，人工区）

#### 迁移范围
- `03_spot_features.py` v0.3.5：
  - 新增 `direction_score_v2`：缺失/0 记 0 分，缺失组件数 >2 标"数据不足"；
  - 新增列 `direction_tag_v2` / `direction_score_v2` / `direction_missing_n` 写入 history；
  - 新增 `near_gex_share_v2` / `far_gex_share_v2`：分母 `abs(gex_raw).sum()`，阈值 `GEX_SHARE_MIN_DENOM=1.0`；
  - 新增 `gex_std_v2`：notional 阈值 `GEX_STD_MIN_NOTIONAL=1.0`；
  - 旧列 `direction_tag/direction_score/near_gex_share/far_gex_share/gex_std` 原样保留。
- `04_percentile.py` v0.3.0：
  - 新增 `span_5d_days` / `span_20d_days`：diff(5)/diff(20) 实际自然日跨度；
  - 新增 `features_derived_history.parquet`：全量派生字段历史库（覆盖写入）；
  - `diff(5)/rolling(5)` 主计算未改。
- `05_validate_leadlag.py` v0.2.0：
  - `event_study` 增加 `clean_control=True`：对照组只含其它事件态，排除缺失/未知；
  - 传 `clean_control=False` 回退 v0.1.0 旧行为；
  - 输出新增 `clean_control` 列。
- `07_scorecard.py` v0.2.0：
  - 新增 `_load_history_with_derived`：主表读 history，派生字段从 `features_derived_history.parquet` 合并；
  - 派生库不存在时回退 history 并打印提示；
  - 修复 `momentum_decay` 长期空跑。

#### 三期约束
- 口径修正一律新增列/新增库，不覆盖旧列；06 日报继续读旧列，格式不变。
- 新旧 history 混存：按 `script_version` 区分，`0.3.5` 起含 v2 列；旧行 v2 列为 NaN 属正常。
- `features_derived_history.parquet` 每次 04 跑全量覆盖，不做增量追加；07 按 `(date, code)` merge。
- `05 event_study` 默认干净对照；历史报告不可比，需在报告中标注 `clean_control`。
- 04 的 `span_5d_days/span_20d_days` 是诊断列，不改主计算；后续若要按交易日历重采样，先看诊断列分布再决定。

#### 三期已知坑追加
- [2026-11-10][03] `direction_score_v2` 缺失组件数 >2 时标"数据不足"，06 日报不读该列；若未来 06 切换，需先确认冷启动期展示。
- [2026-11-10][04] `features_derived_history.parquet` 是全量覆盖，不是追加；若 history 被手工删行，派生库也会同步缩小。
- [2026-11-10][05] `clean_control=True` 后事件研究样本量会变小；样本 <5 的事件自动跳过，报告可能少几行。
- [2026-11-10][07] 派生库不存在时 07 仍可跑，但 `momentum_decay` 维度为空；先跑 04 再跑 07。

---

### 工程化四期：配置接入 + 06/07 切换开关（2026-11-10，人工区）

#### 迁移范围
- `config/settings.json` 追加 `display` / `scorecard` 两个区块；新增 `thresholds.gex_share_min_denom` / `gex_std_min_notional` / `direction_missing_max`；新增 `paths.derived_history`。
- `common/config.py`：`load_settings` 加 try/except，配置损坏时回默认值并打印 `[警告]`，保证 `update_map.py` exec 脚本顶层不崩。
- `00_validate.py` v0.2.5：`EXPECTED_EXCLUDE` / `PREFIX_MAP` / `IV_MIN/IV_MAX` / `STRIKE_MIN` / `MULTIPLIER_MIN` / `MAX_NULL_RATE` / `MAX_DUP_RATE` / `MIN_ROWS` 从配置读。 ★勘误（2026-12-25 批6-2 实测）：此表述不成立——`00_validate.py` 从不 `import config`、无 `load_settings`/`get_threshold` 调用，上述阈值全部是模块级硬编码常量，改 `settings.json` 对 00 的校验无效。其中 `MAX_NULL_RATE` 现为 `0.0`（v0.2.8，批6-1 收紧为零容忍）；`settings.json`/`config.DEFAULT_SETTINGS` 里的 `max_null_rate` 是死配置，仅为口径一致同步为 `0.0`。
- `02_compute_indicators.py` v0.3.4：`MIN_HV_WINDOW` / `MIN_CONTRACTS_FOR_SKEW` / `IV_MIN/IV_MAX` / `GEX_HALFLIFE_DAYS` 从配置读。
- `03_spot_features.py` v0.3.6：`PROXY_WEIGHTS` / `DEFAULT_PROXY` / `NO_PROXY_CODES` / `GEX_SHARE_MIN_DENOM` / `GEX_STD_MIN_NOTIONAL` / `DIRECTION_MISSING_MAX` 从配置读。
- `04_percentile.py` v0.3.1：`WINDOWS` / `MAIN_WINDOW` / `MIN_SAMPLE` 从配置读；交易日历重采样本期不做。
- `05_validate_leadlag.py` v0.2.1：`MIN_DAYS_FOR_GROUP` / `MIN_DAYS_FOR_REGRESSION` / `MIN_DAYS_FOR_WALKFORWARD` / `HORIZONS` / `MARKET_CODE` 从配置读。
- `06_report.py` v0.4.4：新增 `_get_direction_tag`；`display.use_direction_v2=false` 时用旧列，与 v0.4.3 一致；`weather_commentary` tag 匹配改 `startswith` 兼容 v2 的 `(缺N)` 后缀。
- `07_scorecard.py` v0.2.1：新增 `_get_gex_std_col`；`scorecard.use_gex_std_v2=false` 时用旧列，与 v0.2.0 一致。

#### 四期约束
- 所有配置读取都在模块顶层，且 `load_settings()` 内部用 `__file__` 定位 `PROJECT_ROOT`，不依赖 cwd；`update_map.py` exec 脚本顶层可正常读配置。
- 配置缺失/损坏时回退模块常量，行为与三期一致，不阻断。
- 06/07 切换默认关闭；只有手动把 `display.use_direction_v2` 或 `scorecard.use_gex_std_v2` 改为 `true` 才切换展示/评分列。
- 04 交易日历重采样**本期不做**，只保留 `span_5d_days/span_20d_days` 诊断列；后续若要改，先看诊断列分布再决定。
- `00_validate.py` 的 `manifest` 新增 `config_loaded` 字段，便于确认配置是否读到。 ★勘误（2026-12-25 批6-2 实测）：该字段**从未实现**——全项目 grep `config_loaded` 零命中，00_validate 的 manifest 里没有这个键。此条为四期计划的未落地项，勿据此排查「配置有没有读到」。
- 07 的 `detail_gex` sheet 新增 `gex_col` 列，标明本次用 `gex_std` 还是 `gex_std_v2`。

#### 四期已知坑追加
- [2026-11-10][config] `load_settings` 在模块顶层调用，`update_map.py` exec 时会触发；坏配置必须有 try/except，否则 `MODULE_INFO` 读不到。
- [2026-11-10][06] `_get_direction_tag` 在 v2 列全为 NaN（旧 history 行）时回退旧列；切换 `display.use_direction_v2=true` 后旧日期仍展示旧口径，属预期。
- [2026-11-10][07] `scorecard.use_gex_std_v2=true` 时旧 history 行 `gex_std_v2` 为 NaN，gex 维度样本会减少；如需可比，建议先重跑 03 覆盖历史行。
- [2026-11-10][04] 交易日历重采样未做；`span_5d_days/span_20d_days` 只诊断，不改主计算。

---

### 工程化 06 展示层局部版本（2026-11-10，人工区）

> 06_report.py 从 v0.4.6 到 v0.4.10 的展示层调整，详细记录见 CHANGELOG「详细记录（06_report.py 局部版本）」。

- `06 v0.4.6`：`display.term_style` 可选 weather（默认）/ plain / both；新增 `_map_sky` / `_map_wind` / `_compose_term`。
- `06 v0.4.7`：正文术语后加短括号解释，末尾加术语速查；天气解读那节不加括号。
- `06 v0.4.8`：新增 `interpret_row` / `build_brief_section`；最新日报改速览版，reports 保留完整版。
- `06 v0.4.9`：`interpret_row` 每个状态词后加“含义/该关注”，不是定义。
- `06 v0.4.10`：最新日报直接写完整版；一句话结论移到每个标的末尾（天气解读之后）。

**锚点不破**：`anchors_a`（近忧（近月）/远虑（远月）/伏笔（背离）/天气解读/当前天气/近忧/远虑/伏笔）、`anchors_b`（当前天气/持续性/代理传导）、`anchors_global`（免责声明/背离模式说明）全部保留。

**只影响 06**：00–05、07 不动；重跑 06 即可生效。

---

### 已知坑（人工维护，按时间倒序）

格式：`[日期][脚本] 坑描述 → 预防措施`

- [2026-12-25][MODULE_INFO/postflight_check] ★**改 `outputs` 声明会直接影响发布验证判定**（批次3 引入的新耦合）：`_artifact_template()` 要求含 `{date}` 的归档产物**恰好 1 种**，多写或少写都会 raise／误判。06b 的 pdf、png、盘友圈文章、异动榜卡片四类产物**不能塞进 `outputs`**——既会从 1 种变 5 种炸掉抽取，又因依赖本机 Word/Pillow 而在没装的机器上必然误报失败。→ 用新键 `optional_outputs` 承载条件产物，由 `update_map.py` 渲染进「输出」列；★渲染刻意**不新开 `### ` 小节**，因为 SYSTEM_MAP 的 `^### ` 计数（23）是人工区完好性校验锚。四模板名（`daily_report_{date}.md`／`b2b_report_{date}.md`／`期权押注解读卡_{date}.html`／`interpret_{date}.md`）必须逐字不动。
- [2026-12-25][apply_staging/patch_apply] ★**手抄 MODULE_INFO 声明抄漏在役字段不会被任何环节拦下**：`patch_apply._verify_unchanged:315-361` **只校验函数 hash，完全不校验 MODULE_INFO 内容** ⇒ 上百行声明漏掉 `anchors_a`/`anchors_b`/`preserved_features` 会**静默上线**。→ 声明一律机械抽取生成（AST 定位块边界，与 `patch_apply` 的 `_func_start_line`/`_func_end_line`/`_find_module_info_range` 同口径；每处定点替换断言 `count == 1`），并用**生产解析器回读验证**（`load_module_info_static` + `_artifact_template`），把「改声明会不会弄坏发布验证」提前到生成阶段暴露。
- [2026-12-25][工具脚本发布旁路] ★**工具脚本改完只同步 current 版本副本会被反向覆盖**：发布流程末尾有 `cp -p releases/<新版本>/code/*.py code/`，若 `export_structure.py`/`update_map.py` 只 `cp -p` 到 v0.3.47，`switch_version` 到 v0.3.48 后会被副本里的旧内容**覆盖回去**。→ 改动落在 pending 发布期间时，工具脚本必须**同时** `cp -p` 到「current 版本」与「pending 新版本」两份副本，并逐一 md5 三方对账。★另：全仓带 BOM（`efbbbf`）的**只有** `capture_baseline.py` 与 `export_structure.py`，`update_map.py` **不带 BOM**（首 3 字节 `222222` = docstring 引号），读它不必 `utf-8-sig` 但读了也无害。
- [2026-12-25][06c/产物校验] ★**磁盘字节与渲染字节在 Windows 上天然不等**：文本模式写盘 LF→CRLF，实测账本 61154 vs 磁盘 61641、差 **487 = CRLF 个数** ⇒ 06c 补「写盘成功不等于有内容」校验时判据**必须用 `>=` 不能用 `==`**（`disk[t] >= max(nbytes, MIN_HTML_BYTES)`），用等于会天天误报失败。`bytes` 字段语义保持「渲染字节」`len(html.encode("utf-8"))` 未改；★原 `landed` 只判 `exists()`，文件在但被写空/写截断也算成功。本批实质是把体检层 `verify_card_status.py:166` 已有的 `st_size >= min_bytes` 判据**下沉到生产脚本自身**。
- [2026-12-25][postflight_check] ★**发布验证只跑 `06_report.py` 一个脚本 ⇒ 06b/06c/06r 改坏了照样报「通过 - 锚点齐全，建议替换」**；更糟的是 `06c.run()` 的 docstring 明写非零退出会让 `run_one_date` break 整条日链 ⇒ **恒 `return 0`，失败根本无法靠返回码传递**。→ 扩围为动态覆盖：`_report_scripts(baseline, code_dir)` ＝ 基线 `scripts` 键中 `06` 前缀 ∧ 副本在场（写死链集合已踩坑 **5 次**）；判定改看「产物在不在 + 够不够大 + stdout 三态」。★产物名只能从被验脚本自己的 `MODULE_INFO.outputs` 抽取（`_artifact_template`），**抽不到就 raise ValueError**——返回空串会让产物路径退化成目录本身、`exists()` 恒真 ＝ 把 fail-soft 请回来；★字节下限用 AST 静态读被验脚本的 `MIN_HTML_BYTES`（**绝不 exec**），md 类无此常量才回落模块级默认。
- [2026-12-25][postflight_check] ★**校验器的默认值不得偏向「通过」**：`_classify` 原把「产物缺失且有 `[跳过]`」排在「有 `[失败]`」之前 ⇒ 两标记同时出现时判 `skipped`（属放行集合），**等于把脚本报的失败洗成通过**。→ `[失败]` 必须先于 `[跳过]` 判定；同理「基线里一个 06 脚本都没有」要报**失败**而非「无脚本可验，通过」、「无 pending release」要 RC=2（**「无需验证」≠「验证通过」**）。★顺序敏感的另半边：06c 的 `size_check` 失败时产物**已写盘但字节不足**，若不先查 `[失败]` 会误判 `empty` 丢掉真因。
- [2026-12-25][postflight_check] ★**给了 `--output-dir` 仍会写穿真实交付目录**：实测 `06b:530 _write_latest_with_guard` → `LATEST_B2B_REPORT`（内含无条件 `write_text`）、`06r:1591 LATEST_FILE.write_text`（其条件只提 `cur`/`data_date`，**不看 `output_dir`**），PDF/PNG/文章稿的 latest 副本还走 `LATEST_B2B_REPORT.parent` ⇒ **`OPTION_PROJECT_ROOT` + `OPTION_LATEST_REPORTS_DIR` + `OPTION_REPORTS_DIR` 三个 env 缺一不可，漏设即不可逆写穿**。验证手段：跑前跑后对真实「最新」目录逐文件 md5（实测 11 个文件零变化）。★另：06c 隔离态**刻意不写状态账本**（`isolated = bool(output_dir)`），验证期读不到三态账本、只能解析 stdout。
- [2026-12-25][preflight/capture_baseline/run_checks] ★**「产出证据」的脚本用 `SCRIPT_DIR.parent` 当项目根 ＝ 发布链在版本副本里自洽跑绿**：`capture_baseline.py` 把基线 JSON + 基线报告写进副本 ⇒ 预检**拿副本基线比副本代码**，真实基线永不更新；`run_checks.py` 把体检报告写进副本 ⇒「体检通过」有**两个互不相通的版本**。这份分叉**永远不会被体检发现**（双目录一致性只比 `.py`、不比 `.md`/`.json`）。→ 凡「产出会被当作证据/基线的文件」的脚本一律委托 `common.paths.get_project_root()`；★**刻意不动**其余 12 个（`apply_staging`/`switch_version`/`rollback`/`init_releases`/`run_active`/`git_menu`/`pick_date`/`fetch_rates`/`backfill_rates`/`margin_readiness`/`export_full_source`/`make_copyright_doc`）——`run_active` 本就该以自身所在目录为作用域（跑的就是副本代码），扩大范围属新决策须另批。
- [2026-12-25][export_structure/update_map] ★**工具脚本用 `SCRIPT_DIR.parent` 当项目根，从 `releases/<版本>/code/` 运行会在版本副本里生成第二份 SYSTEM_MAP.md 与 工作区/，而分叉那份永远不会被体检发现**（双目录一致性只比 `.py`、不比 `.md`）。实证残留 `releases/v0.3.47/SYSTEM_MAP.md`（77447 bytes、与真实根差 40 行）。→ 一律委托 `common.paths.get_project_root()`：env `OPTION_PROJECT_ROOT` 且过判据才采信、否则沿 parents 向上探测、兜底 `PROJECT_ROOT`。★**判据必须双条件** `(p/"code").is_dir() and (p/"releases"/"current.txt").is_file()`——`releases/<版本>/` 下同样有 `code/`，单看 `code/` 会把副本根误判为项目根。
- [2026-12-25][auto_version] ★**静态提取器只捕获标量，MODULE_INFO 的列表值被整体丢弃**——`key_functions`/`outputs`/`anchors_*`/`preserved_features`/`known_pitfalls` 全部拿不到。把消费方从 `exec` 改为委托静态提取时，若不同步修提取器，等于**用一个静默降级换另一个**（`03_关键函数.md` 会从 3300 行/71 小节渲染成空文件）。→ 新增 `_UNRESOLVED` 哨兵 + `_resolve_literal(node, consts)`（Constant 直取／Name 回溯顶层常量／List·Tuple 全元素可解析才逐项解析／含函数调用与推导式判 `_UNRESOLVED`），**preflight/postflight/capture_baseline/export_structure/update_map 五方同时受益**。★委托前必须逐项比对无损：实测 13 业务脚本 × 10 字段 `scripts_with_diff=0`；★既有断言可能锁的正是旧缺陷（`test_report_anchors.py:281` 原写 `assert "outputs" not in info`）。
- [2026-12-25][export_structure] ★**同一个缺陷只修了一半**：批次1-P0 把 `capture_baseline.py` 的硬编码 `BUSINESS_SCRIPTS` 改成动态发现，`export_structure.py:26-30` 的**同名同内容列表一个字没动** ⇒ 预检覆盖 06c 了，导出的结构/关键函数文档仍漏掉 `04b`/`04c`/`06b`/`06c`/`06r`。→ 判定逻辑只允许存在一处，外部消费方委托而非复制常量/正则；守护测试须**同时禁止任一消费方自己复制 `\d\d[a-z]?` 正则**。改后纳入 10→15、`02_项目结构.md` 983→1460 行、`03_关键函数.md` 3300→5707 行（函数小节 71→126）。
- [2026-12-25][tests] ★**断言「声明的函数在源码中存在」时，helper 漏收 import 别名会把合法声明误判为缺陷**。`06_report.py:49-53` 用 `from common.option_direction import get_direction_tag as _get_direction_tag` 等重命名后写进 `key_functions`，只收 `def`/`Assign`/`ClassDef` 的 helper 会报「源码中不存在」。→ `_bound_names()` 必须补 `ast.Import`/`ast.ImportFrom` 分支（取 `asname or name.split(".")[0]`）；★声明还可能带人类注释（`weather_commentary(已废弃,不再调用)`，源码 `:607` 真实存在）⇒ 比对前用 `_strip_annotation()` 剥离括号（`re.split` 的 `maxsplit` 须关键字传参，位置传参有 DeprecationWarning）。★真漂移（`06b_b2b_report.py:77` 的 `_build_a_table`/`_build_b_table`，源码无 def 无调用）不要静默放宽断言，用 **strict 对账**显式登记 `KNOWN_MISSING_DECLARATIONS` 并断言「实测缺失 == 已登记」，修好后用例会失败提醒删条目，防止登记集合沦为永久豁免名单。
- [2026-12-25][tests] ★**夹具用直接赋值钉时间（`rf.datetime = _FakeDT`）会永久污染共享模块并泄漏到后续测试，制造出「代码缺陷」的假象**。`test_rate_window_gate.py` 的 `_freeze()` 没经 monkeypatch 注册 ⇒ 还原缺失，`test_get_rate_state_reuses_estimated_cache_before_publish` 把 `risk_free.datetime` 冻在 `2026-11-20 06:00` 并泄漏到后面的 `test_vrc_publish_expected_uses_rule_layer`，该测试调真实 `_publish_expected("20261120")` 拿到泄漏的清晨时刻 → 06:00 < 17:00 → 断言 `is True` 失败。→ **凡改共享模块属性（datetime/路径/环境变量）一律走 `monkeypatch.setattr`**，测试结束自动还原；★排查顺序仍是「先分清是代码缺陷还是断言/夹具缺陷」：本例失败信息指向生产函数返回值不对，真因却在三个测试之前的夹具泄漏。
- [2026-12-25][common/risk_free] ★**缓存「存在即复用」不看状态，导致估算态一整天不自愈**——这才是「每日窗口期误报」的真根因，比「体检判据太严」深一层。原 `get_rate_state()` 只要当天 json 存在就直接返回：09:30 定时任务抓到 `estimated`（中债 17:00 才发布），18:09 用户跑一键运行时 02 读到的**仍是早晨那份 0.0**。实证：12-23/12-24/12-25 三个 json 的 `fetched_at` 全是 `2026-12-25 09:30:1x` 而 indicators mtime 是 18:09；历史日之所以 `verified`，只因它们的 json 是次日早晨**首次**生成（那时中债早已发布）⇒ **同一天里「当天」永远吃亏、「历史日」永远正常**。→ v0.2.0 新增 `_cache_reusable(data_date, st)`：`verified` 无条件复用、两源都到但 mismatch 复用（重取结果相同不白打接口）、单源缺则按 `_rate_publish_expected` 判过期。★**发布时点判据只写在 `risk_free` 一处**，新增公开出口 `rate_publish_expected()` 供 `run_all` 与体检委托，禁止外部复制 17:00/11:00 常量。
- [2026-12-25][verify_rate_consistency] ★**用兜底值自证一致＝假通过**：`estimated` 日 json 的 `rate_used_pct` 也是 `0.0`，与产物 `rf_used=0.0` 比对必然「一致」，体检于是天天绿灯放行一个假利率。→ `status != "verified"` 时跳过数值比对。★另需注意**第四种场景**：F1 自愈生效后仍可能「用户傍晚没重跑日链、只跑体检」，此时 json 还是早晨的 `not_published`、indicators 仍 `rf=0`，只读 json 会误判窗口期正常放过 ⇒ 体检必须**交叉** json 的 `fetch_class` 与当前是否已过发布时点（已过点则提示重跑可自愈，属「用户没重跑」而非「系统故障」，不判失败）。
- [2026-12-25][run_all] ★**只提醒不阻断的门禁等于没有门禁**。原 `_warn_rate()` 吞异常返回 None，违反「原始数据须 100% 完整、缺损即补、过时不可复得」红线。→ 新增独立 `_rate_gate(data_date)->bool`（v1.4）：`LABEL_REAL`→放行、`fetch_class=="fail"`→`[停止]`+补取指引+`return 1`、`not_published`/无法判定→提示放行、**except→False**（沿用原始数据门禁「自身异常不能静默放行」）。★**设计要点：`_warn_rate` 一个字都没改**——提醒与门禁职责分离，既有 4 项断言零改动全绿；不必为了阻断去重写一个「永不崩溃」的提醒函数。★只判最新 `data_date`、不遍历 `date_queue`，避免 `--all-pending` 因某历史日接口抖动整轮卡死。

- [2026-12-25][postflight_check] ★**校验器自己不可信：`_find_target_version()` 用 `max(≠current)`，current 已是最高版时会选中一个更旧版本去校验并报绿灯**。实证：current=v0.3.47 时 postflight 输出「所有锚点都在 RC=0」，但它校验的是 **v0.3.46**，不是在役版本。→ 根因不是笔误，而是**同一段版本选择逻辑在 preflight（正确写法：只收 `key > cur_key` 再取 min）与 postflight 各写一份后漂移**。已把版本选择收敛到单一真相源 `auto_version.find_pending_release()`（严格大于 current 取最小、无则返回 `""` 绝不回落旧版），两个校验器都改为委托。★**看到校验器「通过」而与自己掌握的事实矛盾时，第一反应必须是怀疑校验器本身失效，而不是相信绿灯**。
- [2026-12-25][preflight_check] ★**「只读预检」用 `exec(compile(source,...))` 加载 MODULE_INFO，真实触发导入期副作用**（`06_report.py:66` 顶层 `get_latest_reports_dir()` → `paths._ensure_dir` → mkdir）。★同文件 `_load_script_version` 的 docstring 明写「刻意不用 exec：执行整个模块会触发副作用」⇒ **同一份代码自相矛盾**。→ 改用 `auto_version.load_module_info_static()` 静态 AST 提取，绝不 exec。守护测试 `test_checker_never_execs_target_module`（AST 扫三脚本零 exec）+ `test_static_module_info_has_no_import_side_effect`（顶层写盘标记文件必须不存在）。
- [2026-12-25][capture_baseline] ★**`_extract_anchors()` 用列表推导 `[a for a in ANCHORS if a in text]` 静默丢弃缺失项，锚点腐烂数月无人察觉**。清单 10 条实测基线只收录 **8 条**（`**天气解读**` 在 06 v0.5.0 已删该层、B区标题已扩写），而 `tests/` 对 `REPORT_ANCHORS`/`_extract_anchors` **零引用** = 腐烂的机制性原因。→ ①缺失锚点改为**打印告警**逐条列出；②清单收紧为「只收录无条件渲染的骨架锚点」，剔除条件性锚点（`**代理传导（未验证）**` 在 `if proxy_n>0` 内、`## 结构标签汇总` 在 `if df.empty: return` 那一支不 append），它们会在某天数据缺失时永久误报；③加 22 项守护测试锁每条锚点都能在源码找到字面量。★**带 BOM 的 .py（本仓 `capture_baseline.py`/`export_structure.py`）用 `utf-8` 读会把 BOM 留首字符致 `ast.parse` 抛 `U+FEFF` 被 except 吞成「无 MODULE_INFO」——解析仓库源码一律 `utf-8-sig`**。
- [2026-12-25][capture_baseline] ★**基线白名单写死 10 项，预检对未收录脚本报假绿灯（比报错更危险）**。`BUSINESS_SCRIPTS` 是硬编码列表，`06c`/`06r`/`06b`/`04b`/`04c` 全不在内 ⇒ 预检的「函数清单」与「MODULE_INFO 完整性」两项校验**直接跳过**这些脚本。实证：06c 新增两个函数后跑预检得到 `[通过] 无问题 RC=0`，**连一条新增函数警告都没有**。→ 已改为**动态发现**，判据复用 `auto_version.is_business_script`（`^\d\d[a-z]?_.*\.py$`）+ 例外表 `_VERSIONED_EXTRA_SCRIPTS`，与版本号递增共用同一真相源；纳入脚本 10 → 15。★**看到预检「无问题」但自己明明加了函数，第一反应必须是怀疑基线没覆盖到，而不是相信绿灯**。`_load_module_info` 同时从 `exec` 改为静态 AST 提取——扫描面扩大后 exec 会在导入期触发各脚本顶层副作用（`preflight_check` 早已因同一理由放弃 exec）。
- [2026-12-25][tests] ★**`ast.walk(函数节点)` 会连嵌套函数一起扫，把正确代码判成失败**（136 号「锁实现细节」教训重演）。守护测试要锁「`run()` 只 return 0」，用 `ast.walk(run_node)` 抓到嵌套 `_rec` 里的裸 `return`（返回 `None`、无人使用、完全正确）⇒ AssertionError。→ 遍历须停在函数边界：`_walk_excluding_nested()` 遇 `FunctionDef`/`AsyncFunctionDef`/`Lambda` 即不深入。★同类风险遍布 AST 守护测试——凡断言「某函数内不得出现 X」，先想清楚嵌套函数算不算。
- [2026-12-25][verify_*] **判定分支打印「总体: 通过」后忘记 `return`，会掉进后续校验被改判失败**。`verify_card_status.py` 的 `skipped` 分支缺 return，继续走产物核验因 `bytes=0` 返回 1 ⇒ 每月到期日、历史不足 2 日等设计内跳过让**体检天天报红**；且 `run_checks` 取首个「总体:」行会显示「通过」却 RC≠0，自相矛盾。→ 每个判定分支写完立即确认是否 return；守护测试须覆盖「通过态返回码确为 0」而不只看打印文本。
- [2026-12-25][06c] **产物字节数账本值 ≠ 磁盘值，差额是 CRLF 个数（不是缺陷）**。Windows 文本模式把 LF 写成 CRLF，账本 `bytes` 记的是**渲染内容在内存中的 UTF-8 长度**（61154），磁盘文件每行多 1 字节（61641，差 487 = CRLF 个数）。→ 核对产物大小时**不要拿账本值与 `stat` 直接比等**；不变量应为「磁盘字节 ≥ 账本字节 且 ≥ MIN_HTML_BYTES」（CRLF 转译只会让磁盘更大）。
- [2026-12-24][tests] **夹具绕过生产链路，两处恒空 bug 被掩盖 33 天**。`test_p3_data_chain.py` 的 E4 用手工 `_ts_df()`（每类型 2 个 dte 点、无 `expire_date` 列）直接喂 `aggregate_option_features`，**从不调用 02 的 `_compute_iv_term_structure`**，所以 `len(t) >= 2` 在测试里永远成立，而生产路径因 groupby 缺 `expire_date` 只吐 1 个期限点 → `term_near_far` 恒空；`_agg_ind()` 又把 `expire_date` 与 `_expire_date` 设成同一紧凑串、skew 一律传空 DataFrame，从未复现「短横线 vs 紧凑串」失配 → `skew_near` 恒空。→ 凡断言下游消费列非空的测试，夹具必须走**上游脚本的真实输出**，不得手工构造上游产物；构造前先核对落盘格式（本例 02 line 592-595 把 `_expire_date` 转成 isoformat，与 skew 的紧凑串不同源）。守护测试：`tests/test_emotion_chain_fix.py`（5 项，含 02→03 端到端）。
- [2026-12-24][apply_staging] ~~**一次只处理单个 target**~~ **[2026-12-25 批8-A 已修，作废]** 旧版 `_apply_incremental` 只对单 target 声明生效，多脚本改动被迫分次发布（02 走 v0.3.39、03 走 v0.3.40）。→ 现已支持一次声明跨多文件：`06_改动声明.json` 改用 `{"mode":"incremental","files":[{"target":...,"operations":[...]}, ...]}`，整批只吃一个版本号；旧版单文件 `{target, operations}` 格式仍自动兼容消费。生成方 `export_structure._render_template()` 已同步出新格式模板。守护测试 `tests/test_multi_file_declaration.py`（22 项）。★两版混用（顶层 target 与 files 共存）直接报错，声明格式非法返回 `[]`（区别于「无改动」的 `None`），不会被静默跳过。
- [2026-12-24][capture_baseline] **发布后漏跑基线捕获，下次预检必炸**。基线 `snapshots/baseline_LATEST.json` 停在旧版本时，`preflight_check` 会把上一版的正常函数增删当成本次违规（本次报 3 个假错误：06 删除 `_causal_glossary_lines`/`_load_causal_stats`、05 版本号未递增）。→ 每次 switch 之后立即重跑 `capture_baseline.py`；改基线前先备份旧基线（本次 `baseline_v0.3.37_备份_20261224.json`）。
- [2026-12-24][auto_version] **只回写版本号，不回写函数体**。`sync_changed_scripts` 把工作区 `code/` 的 `SCRIPT_VERSION` 改成新版，但函数体仍是旧的，形成「版本号已升、代码未改」的不一致中间态（本次 `code/02` 显示 v0.3.9 而 groupby 仍是旧实现）。→ 发布收尾必须从 `releases/<新版>/code/` **手动回拷**改过的脚本到工作区 `code/`，并核对 sha256；回拷后清 `__pycache__` 再跑 `tests/verify_dual_dir_consistency.py`。
- [2026-12-24][switch_version/rollback] **两个脚本都只改 `releases/current.txt`，无任何文件同步**。切版本不会把工作区 `code/` 变成该版本内容，回滚同理。→ 切换/回滚后都要自己决定是否需要回拷 `code/`，不能假设工作区已跟随。
- [2026-12-24][apply_staging] **版本号由 `current.txt` 推导，不能跳号**。`_next_version()` 取当前版本的下一号，目标版本已存在时直接报「目标版本已存在」（本次想发 v0.3.40 但 current 还在 v0.3.38，须先 switch 到 v0.3.39 并重捕基线）。→ 发布顺序固定为：声明 → apply_staging → preflight → postflight → switch → 回拷 code/ → capture_baseline，不可省略任一步。
- [2026-12-24][03] **参数名是 `--features-dir` / `--indicators-dir`，没有 `--output-dir`**。误传 `--output-dir` 报 `unrecognized arguments`。→ 跑脚本前先 `--help` 或读 argparse 段确认参数名；`patch_apply.py` 也无 `--check-only`，dry-run 要用 `--output` 写临时文件再做 AST 校验与 diff。
- [2026-12-24][postflight] 报告目录隔离已生效：`postflight_check` 跑 `06_report.py --output-dir verify_tmp` 并设 `OPTION_LATEST_REPORTS_DIR`/`OPTION_REPORTS_DIR`，不会写穿真实日报目录（与历史 F21 记录的旧行为不同，本版无需先备份日报）。

- [2026-11-30][apply_staging/patch_apply] **`common/` 子目录下的文件改不了增量发布**。`apply_staging._apply_incremental` 的注释写着「支持 common/config.py 这种子路径」，但 `patch_apply.apply_changes_file` 的 target 校验只认纯文件名，两处口径不一致。实测写入 `"target": "common/option_direction.py"` 会报 `target 与源文件 option_direction.py 不一致`；写成 `"target": "option_direction.py"` 则报 `目标文件不存在: code\option_direction.py`（它只在 code/ 根下找）。**这是既有机制的限制，不要为此改 patch_apply**（改坏会导致所有发布失效）。→ 正确做法：需要发布 `common/` 下文件时，先 `Copy-Item` 到发布副本对应路径，再 switch_version；同步前后必须核对**语法可通过**、**函数清单与副本一致**（`ast` 比对新增/删除函数）、**无函数被删** 三项。已知影响文件：`common/option_direction.py`。
- [2026-11-30][features] **raw 删了某天数据，features 及下游产物不会自动清**，形成源与产物不一致。实测 raw 已删 `20261106`，但 features/rates/scorecard/validation 共残留 11 个 `*20261106*` 文件；其中 `features_pct_20261106.parquet` 的 `near_skew`/`near_atm_iv` 全空（仅 close 完整），被 `glob("features_pct_*.parquet")` 读进统计后**把 15 天虚报成 16 天**。更严重的是分位门槛按 `len(past)` 计数，残日不贡献有效观测，等于**用空数据提前放行 PCT_MIN_HISTORY**，会产出假信号。→ 已双层修复：① 删除全部 11 个 1106 残留产物；② `build_signal_history` 增加残日剔除——按标的取 `near_skew`（A区）/`proxy_skew`（B区）`notna()` 过滤，空值日直接剔除而非 NaN 占位（占位会让"第N个观测"与"第N行"错位，分母仍失真）。回归测试：`tests/test_signal_tracking.py::test_gap_day_not_counted_toward_threshold`、`test_real_data_day_count_matches_raw`（后者要求统计天数不得超出 raw 实际日期）。副作用：518880（黄金ETF，proxy_skew 常年全空）被正确识别为无有效数据而移出统计，标的数 22→21。
- [2026-11-11][peek] `BASE = Path(__file__).parent` 指向 `scripts/code/`，但 `DATA_DIR = scripts/data/`，`f.relative_to(BASE)` 崩 → BASE 改为 `PROJECT_ROOT`（`scripts/`），展示用 `_display_path` 包一层，失败回退绝对路径。v1.0.1 修复。
- [2026-11-11][common/paths] `DEFAULT_CONFIG_FILE` 缺失，`from common.config import load_settings` 报 ImportError → 补 `CONFIG_DIR` / `DEFAULT_CONFIG_FILE = CONFIG_DIR / "settings.json"`。
- [2026-11-11][common/config] `load_settings` 缺失，06/00/02/03 等 import 报 ImportError → 补 `DEFAULT_SETTINGS` / `_deep_update` / `load_settings`，带 try/except 回默认值。
- [2026-11-11][config] `settings.json` 手动编辑漏逗号，JSON 解析失败，`load_settings` 整份回退默认，`term_style` 改 `plain` 不生效 → 改 JSON 后复制全文到 json.cn 校验，绿色通过再保存；报错时看 `[警告] 读配置失败` 后面的 `line N column M` 定位。
- [2026-11-09][03] find_spot_file 永远返回第一个"现货"文件，不按日期过滤 → 11-09 日报用了 11-06 的现货价（159516 显示 0.522 而非 0.514），A区/B区所有"现价、涨幅、量比、主力净比、距5日线"全部错位 → find_spot_file 增加 data_date 参数，按文件名日期过滤；显式 --spot-file 也校验日期；找不到报错退出。v0.3.3 修复。
- [2026-11-09][run_all] extract_date 取第一个匹配日期 → 固定跑 raw 里最早那天 → 改为取最大日期；新增 --all-pending 扫 features_history 补漏；启动时打印 raw 中所有日期。
- [2026-11-09][00] underlying_code KeyError：raw 无 underlying_code 列且 '名称' 列未被 COLUMN_ALIASES 捕获 → _adapt_option_df 开头无条件建列；推断失败打印实际列名；run_validation 按 data_date 过滤 all_files（多日文件混放时只处理匹配日）；排除所有现货池文件（不只第一个）。
- [2026-11-09] 脚本含 @dataclass + from __future__ import annotations：exec 时必须用 types.ModuleType 并临时注册 sys.modules，不能用裸 dict。
- [2026-11-09] 脚本含 if __name__ == "__main__": main()：exec 的 __name__ 不能是 "__main__"，否则会真的触发 main。
- [2026-11-09] 脚本含 Path(__file__)：exec 的 __file__ 必须设成真实路径。
- [2026-11-09][update_map] load_all_module_info 的 for 多缩进 4 格 → 已修复；exec 注入 __name__/__file__ 防 NameError。
- [2026-11-09][SYSTEM_MAP] 人工区曾两层人工维护起始标记嵌套 → extract_manual 加防御，已清理。**注意**：本条描述刻意不写出标记原文，因为 extract_manual 的 while 循环会把人工区内出现的「人工维护起始标记」字样当作嵌套残留，剥掉该字样之前的全部人工区内容（2026-12-24 重生成前发现并规避）。
- [2026-11-09][06] B区 build_b_section 被砍成 3 行，丢失天气解读 → 替换时必须保留 anchors_b 全部锚点。
- [2026-11-09][02] run_compute 被误删 → 整份替换时不能只选函数，要整文件。
- [2026-11-09][00] float.upper() 崩溃 → option_type 映射用 str(x).strip().upper()。
- [2026-11-09][02] surface 的 delta_raw 是 str，mean 报错 → _compute_surface_matrix 开头强制 7 列转数值。
- [2026-11-09][03] 背离阈值 sk_s>1.0 与小数口径不符 → 改为 0.01，term_slope_skew/near_skew 均为小数。
- [2026-11-08][00] 重复合约阻断 → 改为去重不阻断，_validate_contracts 必须有 return df。
- [2026-11-08][00] 快照时间凌晨误报 → 改为 warning 不阻断。
- [2026-11-08][00] 缺现货价标的阻断 → 过滤；EXPECTED_EXCLUDE 主动剔除走 info，其余走 warning。

---

### 设计说明（人工维护）

**数据链路**：00 校验 → 02 指标 → 03 特征 → 04 分位 → 05 验证 → 06 报告 → 07 评分

**核心设计原则**：
1. 传导是环境，不是方向。GEX/Wall/IV 只做 regime filter
2. 先验证最短链（标的自身期权→现货），不显著不扩展
3. 代理只做旁证。B区硬编码权重，标"未验证"
4. 冷启动显式降级。分位<60天只观察
5. 每个结论可证伪。信号必须写机制假设、样本数、失效条件

**分阶段**：
- Phase 1（现在）：数据+特征+验证框架+报告+评分+上帝视角Phase1+B区代理
- Phase 2（第6天）：近远月变化率
- Phase 3（第60天）：近远月分位、Delta分档、条件期望
- Phase 4（第252天）：类比层

**数据状态**：
- 交易日：3（2026-11-06 / 11-09 / 11-10）
- A区：5 标的（510050/510300/510500/588000/159915）
- B区：17 标的
- 主动剔除：588080/159919/159922/159901（流动性不足）→ 00 的 EXPECTED_EXCLUDE

---

## 工具脚本（不参与主链路）

- **check_env.py**：环境自检
  - 打印 Python 版本 / 解释器路径 / 系统 / 架构
  - 检查 6 个依赖包（pandas / numpy / scipy / pyarrow / openpyxl / xlrd）版本
  - 测 parquet 读写、`scipy.stats.norm.pdf`、`pandas.groupby().mean()`、`pd.to_numeric` 四个关键能力
  - 任一失败打印 `pip install` 命令
- **peek.py**：parquet 查看器
  - 菜单式选择 data 目录下所有 parquet 文件
  - 直接指定文件查看（`--rows` 控制行数）
  - 转 csv（`--csv`，`utf-8-sig`，Excel 可打开）
  - v1.0.1：`BASE = PROJECT_ROOT`，展示用 `_display_path`，修 `relative_to` 崩溃
- **一键运行.bat**：`cd` 到 scripts、设 `PYTHONIOENCODING/PYTHONUTF8`、`python code\run_all.py --open-dir %*`
- **查看数据.bat**：调 `code\peek.py`
- **打开日报.bat**：`start "" "最新日报.md"`

## 当前模块版本矩阵

> ⚠ **本表为 2026-11-10 历史快照，已停止维护**，与真实版本严重脱节（如 02 实为 v0.3.9、03 实为 v0.4.16、06 实为 v0.6.20）。最新模块版本、输入输出与关键函数一律以下方**自动区「模块清单」**为准（由 `update_map.py` 扫描各脚本 MODULE_INFO 自动生成，每次发布后重生成）。本表仅留作历史参考。

| 脚本 | 版本 | 主要函数 |
|---|---|---|
| 00_validate.py | **0.2.5** | _adapt_option_df, _validate_contracts, _validate_schema, _validate_future_leakage, _read_spot_map, _infer_underlying |
| 02_compute_indicators.py | **0.3.4** | _compute_gex, _compute_surface_matrix, _compute_iv_skew, _compute_iv_term_structure, _aggregate_walls, _classify_expiry_bucket, _classify_moneyness_bucket |
| 03_spot_features.py | **0.3.6** | aggregate_option_features, compute_divergence, compute_b_proxy_features, compute_proxy_conduction, merge_features, append_history |
| 04_percentile.py | **0.3.1** | compute_for_code, compute_derived, _pct_of, _write_derived_history |
| 05_validate_leadlag.py | **0.2.1** | build_targets, group_test, regression_test, event_study, walk_forward, sample_size_check |
| 06_report.py | **0.4.10** | weather_commentary, build_a_section, build_b_section, run, _get_direction_tag, _map_sky, _map_wind, _compose_term, interpret_row |
| 07_scorecard.py | **0.2.1** | prepare, score_direction, score_wall, score_gex, score_momentum, summarize, _get_gex_std_col |
| run_all.py | **1.1** | main, run_one_date, extract_date, extract_all_dates, load_history_dates |
| update_map.py | 0.7 | load_module_info, load_all_module_info, render_auto_section, extract_manual, build_map, sync |
| check_env.py | — | 环境自检 |
| peek.py | **1.0.1** | list_parquet, _display_path, show, interactive, main |

> **01_**：暂无此脚本，00→02 跳号。若后续加数据质量分析或中间层拆分，占用 01 号。

---

## 数据积累进度

> ⚠ **本表为 2026-11-10 历史快照，已停止维护**。实际数据积累进度以 `CHANGELOG.md` 头部「数据状态」行与每日日报为准（2026-12-24 已重建至 34 个交易日，2026-11-09 → 2026-12-24）。

| 日期 | 交易日 | 备注 |
|---|---|---|
| 2026-11-06 | 1 | 通达信导出，文件名 20261109 实为 11-06 数据，已改名 |
| 2026-11-09 | 2 | 通达信导出，原始文件名即 20261109 |
| 2026-11-10 | 3 | 通达信导出，06 已跑至 v0.4.10（完整版 + 末尾一句话） |

**目标**：第 6 天 07 出评分，第 60 天 05 出验证，第 252 天分位可信。

**当前状态**：
- 分位：`cold_start = True`（sample_days=3 < 60），全部 NaN
- 05 验证：`status = 样本不足`，只输出 sample_size
- 07 评分：`status = 样本不足`，只输出 status 占位
- 06 报告：A 区三节可出，B 区代理可出，分位驱动部分仍“数据积累中”；每个标的末尾有“一句话”总结

---

## 待办清单

> 详细版（H1–H4 检验/门槛/依赖/状态、融合方案、风险约束、触发条件）见 `CHANGELOG.md` 的「P1.5」。此处只列索引。

### P0：数据积累
- [ ] 每天收盘后跑一键运行（`run_all.py` 已取最大日期，不会再固定跑最早一天）
- [ ] 下载后确认文件名是真实交易日
- [ ] 周末不跑
- [ ] 累积到第 6 天看 07 评分
- [ ] 累积到第 60 天看 05 验证

### P1：Phase 2（第6天可做）
- [ ] 04 加近远月分开的变化率（`near_dist_put_chg_5d` / `far_dist_put_chg_5d` 等）
- [ ] 06 远虑/伏笔用上这些变化率

### P1.5：B区代理传导力验证（详见 CHANGELOG）
- [ ] H1 存在性·方向：`proxy_gamma_score` 符号 vs B区 `fwd_ret_5d`
- [ ] H2 存在性·波动：`proxy_wall_state` vs B区 `fwd_vol_5d`
- [ ] H3 前瞻性·单调：`proxy_skew` / `proxy_pcr` vs B区 `fwd_ret_5d`
- [ ] H4 准确性·稳定性：H1–H3 显著项 walk-forward IC 稳定

### P2：Phase 3（第60天可做）
- [ ] 04 加近远月分开的分位
- [ ] 02 加 25D/10D delta 分档
- [ ] 背离阈值分位化
- [ ] 价值衡量体系（赔率/期望/仓位）

### P3：Phase 4（第252天可做）
- [ ] 08_analog.py 类比层
- [ ] 远月质量历史验证

### P4：更远（500天+）
- [ ] 回测框架、组合层、执行层、监控层

### 数据增长风险改进
- [x] 修 02/03 的静默 fallback → v0.8.0 完成
- [x] 修 06 的 `最新日报.md` 倒退 → v0.8.0 完成
- [x] 给 `features_history.parquet` 加溯源列 → v0.8.0 完成
- [ ] 每年归档 `data/archive/{year}/`，主目录保留最近 60 天

### 已知未做
- 近远月分开的变化率（Phase 2）
- 近远月分开的分位（Phase 3）
- Delta 分档（Phase 3）
- 类比层（Phase 4）
- 价值衡量体系（赔率/期望/仓位）
- 回测/组合/执行/监控

## 维护方式

**每次改动**：顶部「版本总览」加一行 + 「详细记录」加 `### vX.Y.Z` 小节（含问题、根因、修复颗粒、验证），颗粒细到函数/字段/文件。

**每次跑完**：「数据积累进度」加一行，更新「当前状态」三项（分位/05/07）。

**每次发版**：更新「当前模块版本矩阵」对应脚本的版本号。

**每次遇到报错**：在 CHANGELOG「排障记录」加一条，同步人工区「已知坑」。

**每周末**：花 2 分钟核对「已知限制」是否需要转为「待办」。

### B2B 精简版日报（2026-11-22，人工区，v0.4.0）

- **模块**：`06b_b2b_report.py` v0.4.0，独立于完整版 06，复用其 `_load_structure_map` 与 features 数据，同源不重复实现。
- **盘友圈文章稿（v0.4.0）**：`common/article_gen.py` 同源取数生成≥300字纯客观文章（方法/IV/墙位置/两融份额/数据质量/边界声明+风险声明），输出 `reports/盘友圈文章_{date}.md` + `最新盘友圈文章稿.md`，每日随日报更新、复制粘贴即发布；墙态中文原始值转客观表述；空数据兜底≥300字；失败降级不阻断。
- **对外名称（v0.3.0）**：报告标题/PDF页眉为「市场结构数据日报 {date}」，不含 B2B/精简版字样；文件名仍为内部标识。
- **微信长图（v0.3.0）**：`common/image_export.py` PIL渲染1080px宽PNG（微软雅黑/黑体/宋体回退，两遍排版测高），输出 `reports/b2b_report_{date}.png` + `最新B2B日报.png`；缺PIL/字体降级不阻断。
- **排版（v0.2.0）**：逐标的分节（### 标题 + 现货/期权结构/数据质量/两融 分组短句），不堆大表格；字段口径为短句列表。
- **PDF（v0.2.0）**：`common/pdf_export.py` 经本机 Word 导出（MD→HTML→PDF），输出 `reports/b2b_report_{date}.pdf` + `最新B2B日报.pdf`；无 Word/失败时降级保留 MD 不阻断。中文全走 UTF-8 文件防 COM 乱码，中间文件在纯 ASCII 临时目录。
- **定位**：面向机构客户（量化私募/数据商/券商IT）的客观市场结构数据摘要，规避证券投资咨询合规风险。
- **合规边界**：只呈现客观指标（IV/Skew/PCR/GEX/墙态/OI占比/流动性/两融客观变化/样本状态），剔除方向判断、看多风险信号、崩溃价、买卖建议、机制方向性解读。报告含「合规边界声明」。
- **输出**：`reports/b2b_report_{date}.md` + `最新B2B日报.md`（日期守卫）。完整版 `最新日报.md` 不受影响。
- **入口**：`生成B2B日报.bat`（双击/--date/--silent），经 pick_python 选解释器，pick_date 取默认日期。
- **量纲坑**：chg/ret5/ret20/mainnet 已是百分数用 `_fmt_pct_direct`（不乘100）；share_chg_5d/两融/IV/OI 是0~1小数用 ×100。与 06 的 pct()/pct_ratio() 同口径。
- **测试**：`tests/test_b2b_report.py` 21 项，含合规禁用词扫描（数据行严禁方向/操作词）、量纲回归、缺失降级。

<!-- MANUAL_END -->

---

<!-- AUTO_START：以下由 update_map.py 自动生成，勿手动修改 -->


_自动生成时间：2027-01-01 13:06:22_

### 模块清单

| 脚本 | 版本 | 输入 | 输出 |
|---|---|---|---|
| 00_validate.py | 0.2.8 | data/raw/*.xls（上海期权/深圳期权/现货观察池） | data/validated/validated_{date}.parquet, data/validated/validation_{date}.json |
| 02_compute_indicators.py | 0.3.9 | data/validated/validated_{date}.parquet | data/indicators/indicators_{date}.parquet, data/indicators/surface_{date}.parquet, data/indicators/walls_{date}.parquet, data/indicators/iv_skew_{date}.parquet, data/indicators/iv_term_structure_{date}.parquet |
| 03_spot_features.py | 0.4.16 | data/indicators/indicators_{date}.parquet, data/indicators/iv_skew_{date}.parquet, data/indicators/iv_term_structure_{date}.parquet, data/raw/现货观察池*.xls | data/features/features_today_{date}.parquet, data/features/features_history.parquet |
| 04_percentile.py | 0.2.9 | data/features/features_history.parquet | data/features/features_pct_{date}.parquet |
| 04b_long_history_percentile.py | 0.1.0 | data/long_history/features/iv_term_long_by_code.parquet, data/long_history/config/iv_history_rules.json | data/features/long_history_pct.parquet, data/features/long_history_pct_current.parquet, data/features/long_history_pct_state.json |
| 04c_long_history_pcr.py | 0.1.0 | data/long_history/external/qqday/sh/shqq_history.parquet, data/long_history/external/qqday/sz/szqq_history.parquet, data/long_history/external/history/contract_map_sh.parquet, data/long_history/external/history/contract_map_sz.parquet, data/long_history/config/iv_history_rules.json | data/features/pcr_long_history_levels.parquet, data/features/pcr_long_history_pct.parquet, data/features/pcr_long_history_current.parquet, data/features/pcr_long_history_state.json |
| 05_validate_leadlag.py | 0.2.3 | data/features/features_history.parquet | data/validation/leadlag_report_{date}.xlsx |
| 05b_structure_validation.py | 0.1.13 | data/features/features_history.parquet, data/indicators/indicators_{date}.parquet（可选） | data/validation/structure_{date}.parquet, data/validation/structure_events_history.parquet, data/validation/structure_report_{date}.xlsx, data/validation/structure_summary_{date}.md |
| 06_report.py | 0.6.21 | data/features/features_pct_{date}.parquet, data/features/features_today_{date}.parquet | 日报/期权观测系统/归档/daily_report_{date}.md（完整版归档，按日留存）, 日报/期权观测系统/最新/最新日报.md（完整版，每次覆盖，有日期守卫） |
| 06b_b2b_report.py | 0.4.14 | data/features/features_pct_{date}.parquet, data/features/features_today_{date}.parquet, data/validation/structure_{date}.parquet（经 06_report._load_structure_map） | 日报/期权观测系统/归档/b2b_report_{date}.md（B2B 版归档，按日留存）, 日报/期权观测系统/最新/最新B2B日报.md（B2B 版，每次覆盖，有日期守卫）；条件产物（依赖本机 Word/Pillow，缺库只提醒不阻断）：日报/期权观测系统/归档/b2b_report_{date}.pdf（需本机 Word，缺则跳过）, 日报/期权观测系统/归档/b2b_report_{date}.png（微信长图，需 Pillow）, 日报/期权观测系统/归档/盘友圈文章_{date}.md, 日报/期权观测系统/归档/异动榜卡片_{date}.png（需 Pillow）, 日报/期权观测系统/最新/最新B2B日报.pdf（Word 在场时复制）, 日报/期权观测系统/最新/最新B2B日报.png（Pillow 在场时复制）, 日报/期权观测系统/最新/最新盘友圈文章稿.md, 日报/期权观测系统/最新/最新异动榜卡片.png（Pillow 在场时复制） |
| 06c_betting_card.py | 0.1.12 | data/features/features_history.parquet（03 产出，标的级日度）, data/index_weights/宽基行业重叠_实测.json（实测成分股重叠覆盖率）, data/index_weights/industry/_fetch_meta.json（行业指数权威中文名） | 日报/期权观测系统/最新/期权押注解读卡_{date}.html（阅读件，每次覆盖）, 日报/期权观测系统/归档/期权押注解读卡_{date}.html（按日留存）, data/card_status.json（运行状态账本：ok/skipped/failed + 字节数 + 落盘目标 + 时间戳） |
| 06r_interpret_report.py | 0.6.2 | data/features/features_pct_{date}.parquet, data/validation/structure_{date}.parquet（经 06._load_structure_map）, data/features/long_history_pct_current.parquet（04b 产出，缺失则观测节降级跳过）, data/features/pcr_long_history_current.parquet（04c 产出，缺失则观测节降级跳过）, data/features/pcr_long_history_state.json（04c 记账，跨源偏差/截断等披露字段来源） | 日报/期权观测系统/归档/interpret_{date}.md（内部归档，按日留存）, 日报/期权观测系统/最新/最新解读报告.md（每次覆盖） |
| 07_scorecard.py | 0.1.16 | data/features/features_history.parquet | data/scorecard/scorecard_{date}.xlsx, data/scorecard/scorecard_summary_{date}.md |

### 锚点清单（替换时逐条对照）

**06_report.py**
- A区：资金, 近忧（近月）, 远虑（远月）, 伏笔（背离）, 分位（未验证）, 持续性, 本标的信号
- B区：持续性, 资金, 代理传导, 本标的信号
- 全局：免责声明, 背离模式说明, AI 阅读协议

**06b_b2b_report.py**
- 全局：合规边界声明, 数据质量与样本说明, 字段口径

### 保留功能清单

**03_spot_features.py**
- [ ] A区近远月聚合(near_*/far_*)
- [ ] A区背离(term_slope_*/divergence_pattern/verdict/far_data_quality)
- [ ] B区代理传导(proxy_*/PROXY_WEIGHTS配置单源settings.json)
- [ ] NO_PROXY_CODES含518880(黄金不适用)
- [ ] v0.3.4: 现货池新增 share 列（份额），缺失时 NaN，不阻断
- [ ] v0.3.6: 新增 last_*/all_*/mid_oi_share/near_far_oi_coverage/n_expiries，旧列一个不删

**06_report.py**
- [ ] A区近忧/远虑/伏笔三节
- [ ] B区代理传导（未验证标记）
- [ ] 持续性单行（动量+量比趋势，原天气层唯一增量）
- [ ] 日报归档到 reports/，根目录保留最新日报.md
- [ ] v0.5.0: 天气解读层已删除（纯复述），一句话瘦身为纯结论
- [ ] v0.5.2: 信号汇总按标的，置于各标的标题下第一行（_signal_line）；全局汇总节已移除
- [ ] v0.6.0: 一句话=方向+机制+信号清单全部看多/风险+样本提示，与清单完全同源；机制按归属取数(A自身/B代理)
- [ ] v0.6.0: 同源风险合并(破墙+墙失守否决计1条)；B区自身资金面否决独立成条，不混入代理机制
- [ ] v0.6.0: 结构汇总加统计范围+逐类明细；主代理标签不参与计数；方向格式统一为带符号分数
- [ ] v0.6.1: F/H/G归类规则写明(F=四类且|chg|>5%双门槛,H=显著但未达F,G=无期权无显著份额)；明细附份额依据
- [ ] v0.6.1: B区结构行加自身标签+主代理否决触发说明；A区一句话加近远月GEX矛盾提示；看多旁证/反向措辞
- [ ] v0.6.2: 开头表述明确反向旁证不计信号；自身标签带代码+归类原因(_fmt_own_label)；术语补F_share_divergence
- [ ] v0.6.3: AI可读性修复——未去杠杆改未触发否决、次要代理破墙旁证、全到期GEX负明示、AI阅读协议、冷启动硬标记
- [ ] v0.6.4: 次要代理破墙旁证进信号栏/一句话单列(不计信号)；518880补自身标签G；资金面否决口径区分A/B区

**06b_b2b_report.py**
- [ ] 只呈现客观市场结构指标，不含方向判断/买卖建议/价格预测
- [ ] A区自身期权结构表（IV/Skew/PCR/GEX/墙态/OI占比/流动性）
- [ ] B区现货与份额客观数据表（无代理方向解读）
- [ ] 两融客观变化（余额5日/偿还买入比），标注数据可用性
- [ ] 冷启动与样本量显式标注，数据质量元信息
- [ ] 复用 06_report._load_structure_map，与完整版同源
- [ ] 日报归档 reports/，根目录保留最新B2B日报.md，日期守卫不回退

**06c_betting_card.py**
- [ ] 只呈现风险定价痕迹，不含方向判断/买卖建议/价格预测
- [ ] 组主＝有期权映射的宽基指数基金、成员＝行业指数基金，按实测覆盖率归组
- [ ] 下跌恐慌押注＝近月虚值认沽 IV（绿系）、上涨押注＝近月虚值认购 IV（红系）
- [ ] 三态箭头（变贵↑/变便宜↓/死区内白字无箭头），现货与份额 A股红涨绿跌
- [ ] 当日缺数据一律显示破折号，绝不用 0 占位
- [ ] 当日有值而对照日缺＝「无对照」白字水平读数，不判涨跌也不上色（不伪造方向）
- [ ] 全链 fail-soft：任何异常都 return 0 不中断日链，但失败落 data/card_status.json（status=failed）供体检报警；设计内跳过记 skipped、代码异常记 failed，两者语义分开
- [ ] 脚注披露分组口径、数据来源与缺口、各组规模、宽基互相关说明、「无对照」与「—」的区别、不适用声明
- [ ] v0.1.4 折叠区估值展示：已实现波动率（年化）源列直显、认沽/认购溢价（虚值−平值，pp）、IV/RV 三档估值标签（RATIO_DEAD=0.02 含边界）、平值IV与比值日变化箭头（折叠区白字纪律不变）
- [ ] v0.1.5 主表「保费贵贱」列：IV/RV 比值＋日变化箭头＋三档估值标签，仅有自身期权的组主评估、一律白字；折叠区去除重复比值项，hv/溢价/平值IV 读数仍留折叠区
- [ ] v0.1.6 五指标估值列：「保费贵贱」改名「整体保费贵贱」并移至全表首列（口径不变＝平值IV÷RV）；新增下跌/上涨方向保费（虚值IV÷RV，复用cell_valuation 三档标签与相对变化1%死区）与下跌/上涨方向溢价率（(虚值−平值)÷RV，占RV百分比一位小数、状态三档±PREM_LABEL_DEAD=0.02含边界、日变化用绝对差死区PREM_DEAD=0.01）；五列一律白字、仅有自身期权的组主评估、缺值「—」不反推、前日缺「无对照」；主表共11列
- [ ] v0.1.7 排版改版＋统计模块：五项估值从主表列移入每组组头汇总条（premium_band，sticky 锁定组顶；__other__ 兜底组无组主不出条）；主表 7 列新序：标的→现货现价（价格涨跌）→份额变化→主力净比→下跌恐慌押注→上涨押注→其它信息；主力净比＝mainnet 源列直显（cell_mainnet，正红负绿零白、当日快照无箭头）；卡片底部新增follow_stats_table 统计模块：六组主×五项指标 Δ保费（绝对差）与价格涨跌的同日/次日 Pearson 相关＋配对数，n<FOLLOW_MIN_N=5 显「—」，池化行合并六组主；只读观测、相关≠因果、不构成买卖建议（v0.1.7 发布记录，该底部模块已被 v0.1.8 组内表替代）
- [ ] v0.1.8 组内路径统计表（v0.1.9 改名「历史路径背景」）＝事实计数统计（非相关性）：表头＝组主五项保费当日读数＋档位，行＝组内全部标的（含无期权成员，不受有没有期权对应影响，价格端取标的自身涨跌幅）；事件＝组主保费发生贵贱变化（判据复用 tri_state/prem_change_state，持平不计入），同向＝方向符合且趋势没有起来（变贵登记为下行保护需求抬升为登记约定）；格＝同向天数÷变化天数百分比＋档位分布小字；行按整体保费列降序＋前三标记；一律白字；变化天数<5 与兜底组不出数；实测依据写入脚注；不构成因果与买卖建议
- [ ] v0.1.9 防御预判警报器改版：默认视图只给结论——顶部四卡（防御预判温度／定价高峰与预判拥挤／资金配合／证据质量）＋每组一张警报卡＋每只标的标签串，原主表七列读数（现货现价／份额变化／主力净比／下跌恐慌押注／上涨押注／其它信息）与公式全部折叠进「证据详情」，点开才看；结论层与折叠区调用同一套函数与阈值（cell_px／cell_mainnet／cell_bet／premium_band 原样复用），不另写第二套。新增判据：proxy_strength（覆盖率＞30%强／15–30%中／＜15%弱）、fund_class（份额日变化相对死区0.1%×主力净比绝对死区0.05pp→配合／背离／无信号／缺值，按标的去重计数）、peak_state（近20日滚动分位，80%／90%／95%三档＋高峰停留／高峰回落，窗口内有效观测＜5日或不足满窗即「样本不足」显「—」）、crowd_state（高位停留＋边际钝化＋推进受阻＋退出缓慢四维，叫「预判拥挤」不是仓位拥挤）、alert_level（证据不足＞显著拥挤＞预判拥挤＞防御升温＞观察＞拥挤松动＞静默七级）＋同类型警报24小时冷却降级为观察；持平一律叫「预判未更新／防御定价暂停」，不叫跟随；历史共现表改名「历史路径背景（折叠·仅记录）」，格内改叫「同向占比」，不作确认／因果／警报主依据
- [ ] v0.1.10 可读性改版（仅界面/文案层，判据与数据零触碰）：顶部四卡人话化（①今天要不要升级警报②有没有高峰或拥挤——主标题禁写「样本不足」、窗口不足单独交代「暂不判定」③资金配合计数＋覆盖④自身/代理/无读数覆盖＋代理三档＋混合格数）；组卡改五行模板（状态标题｜今天＝变化／现在＝水平／为什么＝升级条件／证据＋下一步），走贵/走便宜后必带（当前档位），档位取 prof[lbl]['pct']与折叠区同源；成员方向标签冠「组主：」并带（代理），只给侧别升温摘要不逐项重复；图例缩到三条＋观察定义（观察＝有变化但未达到升级条件）；统计口径移「口径说明」折叠块（mix格数/分位窗口/死区/代理阈值全动态或引用同源常量）；路径表 summary 缩短一句话、展开后首行「看占比，不看因果」，其余口径文本逐字保留；冷却文案「同类型警报 24 小时内冷却」→「同类型24小时内不升级」（apply_cooldown 判据体逐字未动）
- [ ] v0.1.11 人话解读卡 v1.3（纯解读层，判据与数据零触碰）：每个组主 alert 卡后、成员表格前新增默认展开的「人话解读」块（details.plain open，浅底色＋左侧色条与 alert 区分），固定五段式＝①时间地点主角②今天发生了什么（现货/份额/主力/普通保险/看跌保险/更远端看跌保险，只带关键数字）③这些现象代表什么④可能是什么动机（只写「可能是…只是推测，不是事实」）⑤不能误读成什么＋接下来看什么（2–4 个观察条件）；只消费 build_group_data 算好的 prof/states/verdict/fund，PCR/偏度/平值IV 状态复用 tri_state 本体（与证据详情同源），不另设阈值、不重算警报等级；「看跌保险/看涨端/追着买看跌」是产品名词，裸「看跌/看涨」当方向结论禁止；否定式免责句允许；数字全动态（份额亿份/主力百分点/现货百分比），缺值如实「今天没有读到」、solo 标「无对照」不反推；__other__ 兜底组不生成；fail-soft 任何异常返回「未能生成」披露块绝不抛出；样式三段→四段（新增 EXTRA_CSS_PLAIN 随 insert_function_after 落位）
- [ ] v0.1.12 两融杠杆资金人话节（P1 纯展示，判据与数据零触碰）：人话解读块「接下来看」段后新增第六段「两融杠杆资金」，只读当日行 margin_balance/margin_deleverage_5d/margin_repay_buy_ratio（features_history 现有列，inputs 不变）；判据沿用 06 日报 _margin_suffix：d5≤−10% 快速去杠杆、<0 去杠杆、≥0 加杠杆或未去杠杆，无持平死区；rb≥1.005 标（净偿还）；余额单位元显示亿元；全缺写「今天没有读到两融，不推断」、部分缺写「无读数」不反推、d5 缺不判三态；只陈述余额变化事实，不写因果（去杠杆压制价格已实测证伪）不写方向，动机只写「可能是…只是推测」；模块级常量 ENABLE_06C_MARGIN_NARRATIVE=True 开关（翻转走发布链，不承诺配置热切换）；新函数自带 try/except 异常只输出「本节暂不可用」绝不抛出；不参与 verdict/温度/升级/冷却/代理强度

**06r_interpret_report.py**
- [ ] 判定逻辑全部复用规则层，本脚本零复制判定代码
- [ ] 仅内部自用，不对外发布（合规红线）
- [ ] 做多视角：结论落到能不能买/该不该加/要不要减
- [ ] A区（自身期权观测）与B区（代理推算）严格分层，不合并计数
- [ ] 每条判断标注证据强度（历史样本量）

### 关键函数清单

- **00_validate.py**：_adapt_option_df, _validate_contracts, _validate_schema, _validate_future_leakage, _read_spot_map, _infer_underlying, _null_rate
- **02_compute_indicators.py**：_compute_gex, _compute_surface_matrix, _compute_iv_skew, _compute_iv_term_structure, _aggregate_walls, _classify_expiry_bucket, _classify_moneyness_bucket
- **03_spot_features.py**：aggregate_option_features, compute_divergence, compute_b_proxy_features, compute_proxy_conduction, merge_features, compute_box_features, append_history
- **04_percentile.py**：compute_for_code, compute_derived, _pct_of, share_signal_of
- **04b_long_history_percentile.py**：compute_for_code, _rolling_pct, _pct_of, build_current, resolve_asof, run
- **04c_long_history_pcr.py**：build_join, aggregate_levels, compute_for_code, _rolling_pct, _pct_of, build_current, resolve_asof, run
- **05_validate_leadlag.py**：build_targets, group_test, regression_test, event_study, walk_forward, sample_size_check, lag_scan, strict_lag_verdict, _bh_fdr
- **05b_structure_validation.py**：compute_structure_labels, define_events, compute_lead_time, stratified_event_study, conditional_hit_rate, baseline_compare, _share_signal_shared
- **06_report.py**：build_a_section, build_b_section, run, _get_direction_tag, interpret_row, _persist_text, _wall_gloss, _capital_divergence_note, _collect_signals_for, _signal_line, _proxy_mech_for, _fmt_direction, _fmt_wall_dist, _fmt_own_label, _minor_proxy_notes, _fmt_shape_line, _rebalance_note, _data_dictionary, _dict_lookup, weather_commentary(已废弃,不再调用)
- **06b_b2b_report.py**：run, build_b2b_report, _load_today, _build_a_section, _build_b_section, _build_quality_section, _fmt_iv, _fmt_skew, _fmt_pcr, _fmt_gex, _fmt_ratio, _wall_state_cn, _margin_cell, _sample_cell, _write_latest_with_guard, _read_latest_report_date, _shape_line
- **06c_betting_card.py**：run, _write_card_status, _resolve_overlap_json, load_pair, load_overlap, load_index_names, idx_label, _as_float, tri_state, price_state, build_groups, cell_bet, cell_px, render, _other_info, _cls, _footnote, ratio_val_label, cell_valuation, dir_premium_ratio, dir_prem_rate, prem_state_label, prem_change_state, cell_prem_rate, premium_band, cell_mainnet, _owner_metrics, _owner_tiers, _owner_reading, _follow_history, _follow_events, _follow_rate, _tier_text, group_follow_table, proxy_strength, fund_class, _owner_states, _owner_series, _pct_rank, _roll_pctiles, _stay_len, _recent_had_high, _exit_lag, _crowd_flags, _window_ok, peak_state, crowd_state, pred_type, alert_level, owner_alert_profile, _ordered, evidence_grade, member_tags, _ev_cells, evidence_details, _prem_line, _dim_line, peak_crowd_line, group_alert_card, summary_cards, build_group_data, g_member_basis, mix_pair, apply_cooldown, _chg_phrase, _today_line, _now_line, _why_line, _caliber_details, plain_interpret, build_06c_margin_narrative
- **06r_interpret_report.py**：run, build_verdict_block, build_stock_section, build_appendix, _verdict_a, build_long_history_section, build_long_history_pcr_section
- **07_scorecard.py**：prepare, score_direction, score_wall, score_gex, score_momentum, score_share, score_margin, score_box_amp, score_box_life, summarize

### 坑清单（镜像，真坑在人工区）

**00_validate.py**
- v0.2.8: _null_rate 必须显式判字符串占位符，不能只用 isna()。期权链列是 str 类型，交易所未算完时填 '--'/纯空白，isna() 数不到（2026-11-06 实测 714 行占位符报 0.0000 空值率被放行）。占位符集合内联在 _null_rate 内，与 common/raw_integrity.py 同向；改判空口径两处一起改
- v0.2.8: MAX_NULL_RATE = 0.0（原 0.30）。原始数据是唯一不可补回的资源，任一必填列出现任何缺失即阻断并提示当日重新下载。回溯已双路径实测：34 个交易日 × 11 必填列全部 0.000000%（重跑适配层 + 读 validated 产物），收到 0% 不会卡死任何历史日期
- v0.2.8: IV 超范围（如到期日当天 dte->0 反解发散到 300%+）不得改成 error 阻断——那是完整数据不是缺失，历史日期无法重下，阻断会让每月到期日永久卡死。占位符已由 _null_rate 在校验层拦住，无需再动 _validate_contracts
- option_type映射必须用str(x).strip().upper()，x.upper()会因float崩溃
- v0.2.7: 读文件与备注行剔除统一走 common/io_utils.load_table()，本文件不再自带一份解析逻辑；改解析规则只改 io_utils 一处，否则 raw_integrity 与 00_validate 会再次口径漂移
- _validate_contracts必须有return df，否则去重不生效
- 重复合约去重不阻断，快照时间晚于当前只warning
- 缺现货价标的：EXPECTED_EXCLUDE主动剔除走info，其余走warning
- PREFIX_MAP需含短前缀'科创50'/'科创板50'兜底
- v0.2.6: _validate_value_plausibility 校验项清单（覆盖到字段在但数值荒谬）：① IV 取值种类≤2 种 或 IV 最大值<1%（疑似未计算/字段错位）；② 某标的全部合约行权价相同（疑似列错位）；③ 持仓量整列同值且≥20行（疑似填充/占位）；④ 到期月数量>12 或 <2（常规3~6）；⑤ 快照时间>3种取值（疑似混入不同时点）。只报 warning 不修数值、不阻断——修数值等于伪造事实。未覆盖：现价与期权隐含价背离、跨日行数突变、行权价间距异常，如需可后续追加
- v0.2.3: _adapt_option_df 无条件保证 underlying_code/spot_price 两列存在，推断失败打印实际列名
- v0.2.3: run_validation 按 data_date 过滤 all_files，排除所有现货池文件（不只第一个）
- v0.2.2: _read_spot_map 扩充现货池列名候选，失败时打印实际列名

**02_compute_indicators.py**
- DTE用日历日/365，不是交易日/252
- GEX加半衰期10天加权，保留gex_raw和gex两列
- _compute_surface_matrix开头必须强制7列转数值(iv/oi/volume/gex/gex_raw/days_to_expiry/delta_raw)，否则str dtype报mean错误
- _compute_iv_term_structure必须处理空moneyness，idxmin对空序列崩溃
- pandas 3.0的groupby().agg()对str dtype更严格，聚合前列转数值
- v0.3.2: _locate_input 指定 --date 但文件不存在时返回 None，禁止 fallback 到最新文件
- v0.3.3: 补全 BS d1 的 (r-q)T 漂移项与 gamma 的 e^{-qT} 因子；旧版等价于强制 r=q=0，对远月/深实值合约有系统性偏差。默认 r=q=0 数值向后兼容，真实口径在 settings.json 的 pricing 段设置
- v0.3.3: 年化口径澄清——HV 用交易日√252、BS 的 T 用日历日/365，两者各自正确且产出均为年化波动率，03 的 iv_hv_ratio 相除同量纲，非缺陷
- v0.3.3: 定价参数经 _load_pricing_params() 从配置读取；该函数刻意吞异常，因 update_map.py 会 exec 本模块顶层
- v0.3.6: 分桶优先级口径（AI/新人常问）——_classify_expiry_bucket 按每个标的实际存在的到期月排序：1个月→该月记 near；2个月→[0]=near,[1]=far；≥3个月→[0]=near,[-1]=far,中间记 mid（mid 不参与近月/远月的任何展示）。**不做跨桶回退兜底**：某桶缺失即为空，不用其它桶补位，也不改标 near；故近月缺失时 near_* 为 NaN，报告渲染「—」，这是刻意设计（缺失不冒充）。_aggregate_walls 只按 (underlying, expire, strike) 汇总 gex 并按 |gex| 排名，不产出 last_* 系列字段，也不为墙做兜底锚——墙缺失即无墙。
- v0.3.6: OI/IV 缺失不再 fillna(0)、无效合约 gamma 不再置 0（均保留 NaN），聚合全缺失时 gex 为 NaN 而非 0——避免 GEX 伪零被当成「无 Gamma 敞口」
- v0.3.8(E3): HV 主路径改接采集簿 hv_raw（单位%，÷100 转年化小数）；hv_raw 全 0 视为采集端未算完，HV 置缺失并告警；--hist-close CSV 只补 hv_raw 缺失的标的，不覆盖采集簿值
- v0.3.8(E16): contract_multiplier 缺失或非正直接报错阻断——真实乘数=10000，fillna(1) 会让 GEX 低估约万倍，禁止用 1 顶替

**03_spot_features.py**
- v0.4.0 口径变更: _quality 移除 GEX占比条件，只看 far_oi/far_oi_share；GEX占比分母是净额非绝对值之和，不适合做质量判据(510500实测181.5%)
- v0.4.0 版本号说明: 分桶改动原编为0.3.6，与历史工程化四期的0.3.6撞号(同指两事)，故升次版号到0.4.0区分；语义变更属破坏性改动
- v0.3.6(本系列) 口径变更: far 由末月改为次月，末月另存 last_*；far_*/term_slope_* 历史值不可直接跨版本比较，须重跑历史
- 文档与代码不一致(已核实): CHANGELOG 称 v0.3.5 新增 far_gex_share_v2(绝对值分母)，但 v0.2.19~v0.2.22 代码中均无此字段，勿据文档以为已实现
- v0.3.6: direction_score 持平/缺失记0（原记-1），方向分会变，_vote 为唯一投票入口
- v0.3.6: proxy_gamma_score 只取GEX符号不看量级，各代理同号时恒为±1.00，是设计取舍不是bug
- PROXY_WEIGHTS是主观权重（settings.json配置单源），报告必须标'未验证'
- append_history必须按(date, code)去重，同日重跑不重复
- _classify_expiry_bucket按标的分别分near/mid/far，不能全局分
- B区代理依赖A区先算完
- term_slope_skew与near_skew均为小数口径，阈值0.01=1个IV点，不是1.0（2026-11-09修复）
- v0.3.3: find_spot_file 按 data_date 过滤现货池，不一致报错
- v0.3.2: locate_indicators 指定date但文件不存在时返回None，禁止fallback最新文件
- v0.3.4: 现货池份额列走 load_spot_pool 的 else 分支自动 _safe_float，无需改函数；share 原始值写进 features_history，变化率在 04 算
- v0.4.2: proxy_wall_state 三段分档——|score|<0.05整体钉区间、0.05~0.2略偏X(多数仍钉区间)、>=0.2偏X破位；原<0.2一律钉区间会把515880的-0.10标成钉区间与负分数打架；只改文案不改墙分数值
- v0.4.8(E12): proxy_skew/proxy_pcr 按有效观测数判缺失——有观测就输出(含真0)，全部缺失才记None；原 `if sum != 0 else None` 把加权恰好为0的真实中性观测误记缺失，下游分位/方向链路因此弃权
- v0.4.9(E2): max_pain 认购/认沽损失公式对调修正——call 损失=max(k−Ki,0)、put 损失=max(Ki−k,0)，旧版两式相反导致最大痛点选错；历史 max_pain 值须重算
- v0.4.9(E4): term_near_far 只在同 option_type 内比较近远月 IV（优先 CALL，不足 2 档用 PUT）；旧版跨 CALL/PUT 首尾相减把类型间天然 IV 差混进期限差；旧格式无类型列时退回旧行为
- v0.4.9(E16): gex_std 名义金额的 contract_multiplier 缺失或非正直接报错——fillna(1) 会让名义金额低估约万倍、gex_std 虚高万倍
- v0.4.10(P4): PROXY_WEIGHTS/DEFAULT_PROXY/NO_PROXY_CODES 改从 settings.json 严格加载（配置单源），不再硬编码；坏配置在导入期即抛 ConfigError 阻断，权重数值与原硬编码完全一致，仅来源归一
- v0.4.11(P5/N1): 新增 compute_box_features 箱体识别（仅close,W=20）——band≤8%且|20日净涨幅|≤0.4×band且上下沿各≥2次贴沿判箱体；box_days连续天数；幅度预测=band，寿命预测仅历史完结箱体≥3段取中位数否则None；<20天全None标样本不足、20-59天置信低(冷启动)、≥60天正常；用截至前一日历史算箱体避免当日自我参照；只增box_*列失败不阻断
- v0.4.12(P6/N5): compute_proxy_conduction 新增 proxy_weight_coverage（有数据代理权重和÷配置权重总和）；覆盖率<1时 proxy_confidence 追加「降置信:权重覆盖X%」标注；无可用代理记0.0、商品类无权益代理记None；黄金 NO_PROXY_CODES 明示维持不变
- v0.4.13(接线1): 新增成交量PCR观测列 {near/mid/far}_pcr_vol/last_pcr_vol/all_pcr_vol/pcr_vol/proxy_pcr_vol（put成交量÷call成交量，call量≤0→NaN）；volume 列缺失（旧产物/测试fixture）时全部置NaN不阻断；仅观测+分位+报告展示，不进方向投票/信号判定/回归控制变量/机制标签；proxy_pcr_vol 沿用 E12 口径：有有效观测就输出(含真0)，全缺失才None
- v0.4.16(F-B): skew_near 恒空修复——02 落盘 _expire_date 是短横线 isoformat('2026-12-23')，iv_skew.expire_date 是紧凑串('20261223')，aggregate_option_features 里直接 == 比对永不命中→skew_near 恒 NaN；现两侧 replace('-','') 归一后 join。连带 term_near_far(F-A, 见 02 v0.3.9)两列本是分位特征 04 PCT_FEATURES 成员，恒空＝两个情绪分位维度长期无输入

**04_percentile.py**
- v0.2.5: volratio_trend 分母改为 shift(1).rolling(5)（前5日不含今日）；历史值口径变更须重跑，原含今日会低估放量约10%
- v0.2.4: share_signal_of 是唯一判定入口，05b 与 07 必须 import 复用，不得再复制（曾三处各存一份）
- v0.2.4: 价格持平(ret5==0)且份额显著变动时判横盘吸筹/横盘派发，不再落空成无显著信号
- 首日所有变化率全NaN是正常，第2天volratio_trend有值，第6天diff(5)有值
- 分位窗口252，另有60/120辅助，MIN_SAMPLE=60标cold_start
- _pct_of要求至少10个有效值才返回，否则NaN；current 本身为 NaN 时同样返回 NaN（不返回 0 分位）；有效值里 NaN 先剔除再比较，故分位样本量=非空历史值数，不等于历史天数（冷启动期两者差异大，勿混用）
- v0.2.1: share_chg_5d 进 PCT_FEATURES；share_signal 四象限阈值 |share_chg_5d|<3% 记噪声
- v0.2.1: share 原始值来自 03，04 只算变化率和信号，不回写 features_history
- v0.2.9(接线1): PCT_FEATURES 追加 near_pcr_vol/far_pcr_vol/pcr_vol/proxy_pcr_vol（03 v0.4.13 产出的成交量PCR）；仅观测分位，不进信号判定；历史无此列自动置NaN；分位样本量同样受 _pct_of 至少10个有效值约束

**04b_long_history_percentile.py**
- 长历史是**冻结快照**：末日 20261223 落后于日链 data_date，且无重建脚本在位。current 快照按 (code, feature) 各自回退到最近非 NaN 日，不同特征的 asof_date 可能不同，不可当成同一天读
- near 桶在到期日附近会缺失/失真（临期 IV 飙升，510050 实测 0.191→0.473），故 asof 回退是必需步骤而非可选优化
- 分位列后缀 _lpct_* 与短历史 04 的 _pct_* 严格区分：两者口径已实测证伪不可互换（iv_term_spread vs term_near_far 相关仅 -0.4679、iv_near_atm vs atm_iv 系统偏 +0.02095），禁止互相替代或混用
- 本产物**不进** common/option_direction 投票链、**不写入** run_backfill.SCRIPT_ORDER；rules gate=enabled:false 期间只作观测层
- by_code 表已无哨兵污染（IV 列 ≥2.999 计数 0、非有限值 0），故按原值读入不裁剪；iv_hv_ratio_near 有 69 个 ≥2.999 但它是比值列（max 7.1721、p99 2.9355），属合法取值，哨兵阈值不适用。README §二 的哨兵警告针对的是 iv_history_contracts.parquet 的 iv_bs
- 恒 exit 0：输入缺失或异常都只披露不阻断日链，异常摘要写入 state 的 last_error 供事后审计
- 幂等签名含 SCRIPT_VERSION + 窗口常量 + data_date + 两个输入文件的 SHA256，任一变化即重算；未变则跳过写盘，保证二跑零漂移
- lvalid_* 列是该窗口内**非空值个数**，不等于窗口长度（长历史里 near 桶有 4.9~5.6% 的天然 NaN）；判读分位可信度须看它而非 lh_sample_days

**04c_long_history_pcr.py**
- 长历史是**冻结快照**：末日 20261223 落后于日链 data_date（实测滞后 1 天、无同日重叠），current 快照按 (code, feature) 各自回退到最近非 NaN 日，不同特征的 asof_date 可能不同，不可当成同一天读
- ★**跨源偏差**：本脚本输入源（外部 qqday）与生产源（通达信 xls）的 oi 平均绝对相对偏差 1.12%（vol 100% 一致，偏差仅集中 6 个交易日、归因下载快照时点不同）。把生产当前值喂进本脚本的长历史分布，30/70 投票有 2.6%(4/154) 概率翻转（far_pcr 仅 0.6%）。本脚本不做跨源混算，该代价须在消费端（06r）如实披露
- near 桶必须施加到期日闸（median dte<0.005 → 整桶 NaN），否则与短历史 near_pcr 口径不可比：短历史有 22 行 near_pcr=NaN 而 pcr_oi 有值，纯由此闸造成；重建侧闸触发率 12.1%
- option_type 在 contract_map 里是 'C'/'P'，与生产侧 indicators 的 option_type_norm（'CALL'/'PUT'）**字面不同**，join 后直接用 C/P，不要按生产侧字面过滤（否则全表零命中）
- qqday 的 date 是 int64、contract_map 的 expire_date 是 8 位字符串，两列类型不同；输出统一 astype(str) 后再比较，避免 int/str 混比恒 False
- 分位列后缀 _lpct_* 与短历史 04 的 _pct_* 严格区分：长窗(252/504/全) 与短窗(20) 口径已实测证伪不可互换（同一当前值最大相差 -84.2pp），禁止互相替代或混用
- common/option_direction.compute_percentile_by_code 内有 hist.iloc[-window:]（ROLL_WINDOW=20）截断，把 11 年原始值喂进去算出的仍是『最近 20 天位置』。消费端必须直接读本脚本产出的 _lpct_* 列
- 本产物**不进** common/option_direction 投票链、**不写入** run_backfill.SCRIPT_ORDER；接入判定层须用户另行批准
- 恒 exit 0：输入缺失或异常都只披露不阻断日链，异常摘要写入 state 的 last_error 供事后审计
- 幂等签名含 SCRIPT_VERSION + 口径常量 + data_date + 五个输入文件的 SHA256（qqday 两表合计约 21MB、contract_map 两表约 2MB，签名耗时 亚秒级），任一变化即重算；未变则跳过写盘，保证二跑零漂移
- lvalid_* 列是该窗口内**非空值个数**，不等于窗口长度（near_pcr 因到期日闸与 call_oi=0 有天然 NaN）；判读分位可信度须看它而非 lh_sample_days
- GEX 无法用同法重建：contract_map_sh.unit 在 2015-2025 年 100% 缺失、仅 2026 年有 67.2% 缺失且有值 [10000,10179,10180]（证明乘数非常数），唯一可补源 hybg_contracts 与沪市 contract_code 交集为 0；02::_compute_gex 的 E16 硬阻断禁止 fillna(1)。故本脚本只重建 PCR，不含 GEX

**05_validate_leadlag.py**
- 样本<60天友好跳过，退出码0，不阻断
- 样本不足只输出sample_size+status两个sheet
- build_targets用T+1到T+h收盘价，不含T日，避免未来函数
- 分组60天，回归120天，walkforward200天
- v0.2.3(E5): 提前量扫描配对数原跨标的求和当n（5标的×60日虚增成300日），既骗过样本门槛又压低Bonferroni临界值；现lag_scan聚合与strict_lag_verdict统一取跨标的最大值（单标的有效配对日数口径）
- v0.2.3(E5): 严格判定新增「峰值滞后」条件——峰值必须落在lag>0，lag=0同期相关不构成领先证据；此前峰值在lag0也可能判「支持领先」
- v0.2.3(N4): 全部feature×target×lag档是一个检验家族，显著性判定改用BH-FDR校正后p（_bh_fdr，Benjamini-Hochberg 标准实现），Bonferroni临界值保留为对照列rho_critical，新增p_adj_peak列；无p_median列时退回Bonferroni口径。判定由四条变五条，个别原「支持领先」结论可能收紧

**05b_structure_validation.py**
- v0.1.4: share_signal 改为 import 04 的 share_signal_of，本地不再复制判定；04 缺失或版本不匹配直接抛错，不静默降级
- v0.1.6: C_noise 拆为三个标签——G_no_option(无自身期权)/H_out_of_scope(信号在验证范围外)/C_noise(真无信号或流动性差)；实测原16个C_noise全是无期权，其中6个有显著份额变化
- v0.1.6: 顺势类仍不进F(保持背离语义)，但07 v0.1.4起纳入评分——direction_tag只看现货指标不含份额，原不评理由不成立
- v0.1.5: F白名单纳入横盘吸筹/横盘派发（经用户确认）；5%阈值不动
- v0.1.5: 0事件的真因是双门槛错开(变化大的属顺势/横盘被白名单拦，进白名单的又不足5%)，不是near_iv顺序——F判断早在v0.1.2就已前置
- v0.1.4: 04 新增横盘吸筹/横盘派发两类，方向按份额增减定bullish/bearish
- 08 完全独立，00-07 零改动；只读 features_history 和 indicators
- indicators parquet 缺失时降级为粗粒度标签（无 liquid/mechanical）
- 结构标签阈值写死；看到 60 天结果前不得修改；修改必须打时间戳
- date 字段在 features_history 里是字符串，08 内部统一字符串比较
- far_oi_chg_1d 用 groupby diff 计算，features_history 里没有现成字段
- 分位缺失时用绝对值兜底，但报告里必须标 cold_start_fallback=True
- A_forward 方向由 skew_chg 符号决定；B_event 方向由 near_skew_chg 符号决定
- 条件胜率只对 A_forward 事件计算；样本<3 不下结论
- 事件历史按 (date, code, structure_label) 去重，同日重跑不重复
- 08 不写回任何原表；只追加 structure_events_history
- v0.1.1: SCRIPT_VERSION 常量仍是 0.1.0，与 MODULE_INFO.version 不一致（工具对顶层 str value 不加引号的 bug，未修；待 full_file 时同步）
- v0.1.1: F_share_divergence 从 history 的 share 自己算 share_chg_5d，不依赖 04 的 pct 文件；share 列缺失时降级为“无份额数据”
- v0.1.1: F_share_divergence 不走 IV 阈值检查，直接用 |share_chg_5d|>5% 作为事件触发
- v0.1.2: F_share_divergence 判断提到 near_iv 缺失返回之前——否则 B 区 17 个行业 ETF 全部被 C_noise 拦截，F 永远不会触发
- v0.1.2: F 优先级高于 D_hedge——份额背离是主动信号，机械对冲是被动状态；A 区宽基 ETF 份额背离时判 F 而非 D_hedge
- v0.1.2: share_chg_5d 需要同一 code 至少 6 天 history，冷启动期为 NaN，F 不会触发
- v0.1.7: 两融数据并入(margin_*列)，数据源在项目外的两融数据目录(由 common.paths.get_margin_dir 定位)，由 fetch_margin.py 下载；目录缺失时全 NaN 不阻断
- v0.1.7: 两融5日变化率按全局交易日历对齐后位移，不能对该标的已有行 shift(5)——深市晚一天披露会让窗口静默错位；窗口内6个观测缺一即 NaN
- v0.1.7: 深市无偿还额列，一律 NaN；不得用买入减余额差分反推(实测误差0.53亿)
- v0.1.7: 杠杆水位比分母 share(亿份)×1e8×close 是估算流通市值，份额单位由比值区间反推确认(5只标的1.7%~4.2%)，非交易所口径
- v0.1.7: _mech_state_of 入参可能是 dict(并入两融字段后)或 Series，直接调 .to_dict() 会对 dict 报错

**06_report.py**
- B区build_b_section曾被砍成3行，丢失天气解读——替换时必须保留anchors_b全部锚点
- A区三节（近忧/远虑/伏笔）曾被误删——替换build_a_section时必须保留
- 输出目录用绝对路径（PROJECT_ROOT/reports），不依赖 cwd
- v0.4.3: today.empty 时报错，不再 fallback 到全量 df
- v0.4.3: 最新日报.md 加日期守卫，只有 data_date >= 当前日期才覆盖，不回退
- v0.4.4: display.use_direction_v2 控制用旧列还是 v2 列；默认 false
- v0.4.6: display.term_style 控制天气词/大白话/两者；默认 weather，标题和锚点不动
- v0.4.7: 正文术语后加短括号解释，末尾加术语速查；天气解读那节不加括号
- v0.4.8: interpret_row 负责组合含义
- v0.4.9: interpret_row 每个状态词后加“含义/该关注”，不是定义
- v0.4.10: 最新日报.md 直接写完整版；一句话结论移到每个标的末尾（天气解读之后）；build_brief_section 不再调用
- v0.4.14: share_signal/share_chg_5d 来自 04 的 pct 文件；fallback 读 features_today 时两列为空，份额行显示无份额数据，不阻断
- v0.4.15: pct() 只用于已乘100的分位列；oi_share 等 0~1 小数必须用 pct_ratio()，混用会印成 0%
- v0.4.15: 动量措辞走 _momentum_phrase，按 ret20 涨跌分语境；不得再一律写雨在加速
- v0.4.15: 量比(今日量比)与量比趋势(除近5日均值)是两个指标，文案必须区分名称
- v0.4.15: 已跌破PutWall时 _buffer_text 输出已破PutWall，不再谎报安全垫
- v0.4.15: B区崩溃价整组数字均属代理标的，归属前置并同时给出本标的现价
- v0.4.15: 远月=次月；A区新增口径行/末月行/全到期合计行，依赖 03 v0.3.6 的 last_*/all_* 列
- v0.4.16: 量比趋势分母改前5日(不含今日)，措辞由较近5日改为较前5日；依赖 04 v0.2.5
- v0.4.16: 份额新增横盘吸筹/横盘派发两类文案，与 04/05b/07 四处同口径
- v0.4.19: 两融信息并入结构标签行(_margin_suffix)，无数据时不显示；措辞用去杠杆不用强平——偿还额含主动还款无法分离被动强平
- v0.4.19: B区两融是本标的自身真实数据，必须标(本标的)与代理加权值分开，不得混进 _weighted 代理计算
- v0.4.19: contested 标签(牵制存疑)——期权结构偏牵制但杠杆资金在撤，由 mech_state_status=buffer_vetoed_by_deleverage 触发
- v0.4.19: _load_structure_map 是白名单，新增 margin_*/mech_deleverage_* 必须显式透传否则日报读不到
- v0.4.20: 一句话资金分歧——份额是滞后5日指标，今日主力净流出或两融去杠杆时必须点出分歧，不得无条件称趋势有资金背书；interpret_row 新增可选 st 参数取结构行两融
- v0.5.0: 解读逻辑重构——天气解读层删除(对数据区纯复述)，持续性保留为单行；一句话只给方向+机制+至多一个异常，不复述数字
- v0.5.0: 资金分歧降级为显著份额信号的注脚，复用04的±3%噪声阈值，按ret5分反弹/下跌/横盘语境；主力净流出须≥0.3%、两融去杠杆须≥5%才触发，修复对噪声份额误报分歧
- v0.5.0: 墙态括号解释走_wall_gloss随状态变化，不再写死钉区间；破墙文案补动词(已跌破/已涨破)，修复已PutWall残缺
- v0.5.0: 方向行标注多日综合口径非当日快照；B区原现货动量标签实为方向分，已改名方向
- v0.5.0: 机制新增墙失守否决(buffer_vetoed_by_wall_break)，近月破Put墙时牵制降级存疑，与崩溃价口径对齐
- v0.5.0: 删除天气层属有意重构，snapshots/baseline_LATEST.json 锚点已同步更新；weather_commentary 保留函数体但不再调用
- v0.5.1: 信号汇总只计明确判定(偏强/偏弱/显著份额/破墙/机制放大/存疑)，中性钉区间牵制不计；B区代理机制未验证不计入本标的信号，只计自身方向与份额；同一标的不同维度各计一条
- v0.5.2: 信号汇总改为按标的(_signal_line)，置于各标的标题下第一行；全局今日信号汇总节已移除，基线锚点同步去掉该节、A/B区锚点加入本标的信号；计数口径与v0.5.1完全一致
- v0.6.0: 尊重事实原则——矛盾可存在但须是真实市场分歧，不得技术制造。同源事件(破墙+墙失守否决)合并计1条；B区一句话机制走_proxy_mech_for(代理加权)与结构标签行同源，自身资金面否决只进信号清单/两融警示
- v0.6.0: 结构汇总统计自身标签(含B区G/H)，主代理标签不参与计数；明细表逐类列代码可复核
- v0.6.0: 两融余额5日=存量差、偿还/买入=当日流量，窗口不同，加杠杆+净偿还并存非矛盾；已加窗口说明
- v0.6.0: 破墙距离用_fmt_wall_dist明示已失守，不用正号距离；方向用_fmt_direction剥离(弱)后缀
- v0.6.1: F归类是双门槛(四类白名单 且 |share_chg_5d|>5%)，5%阈值经用户确认不可动；外部意见曾误判"F应为4"要把159859(+4.92%)/159611(-3.80%)移入F，实为≤5%应归H，已核实拒绝误改
- v0.6.1: 汇总明细的份额依据从features_pct_{date}读(share_signal/share_chg_5d在04产出，不在features_today)
- v0.6.1: B区自身标签取structure_map[code].label；主代理否决只看主代理状态，次要代理破墙不触发
- v0.6.2: 反向旁证(主力净流出/未达否决阈值的两融去杠杆)是注脚不计信号，开头表述须明示以免与"完全同源"字面冲突
- v0.6.2: 自身标签用_fmt_own_label带代码+原因(F/H/G)，H区分"四类但≤5%"与"顺势类非背离"，与汇总表逐字对应
- v0.6.3: "未去杠杆"是事实错误(主代理可能去杠杆只是未达9%阈值)，改"未触发否决"；未触发否决≠无风险
- v0.6.3: 术语表F行绝对值符号|5日变化|的竖线会截断Markdown表格，改"5日变化绝对值>5%"
- v0.6.3: 方向口径标签"缺失记偏弱"已过时(03 v0.3.6起_vote缺失记0)，头部改准确描述
- v0.6.3: 全到期GEX为负时一句话明示放大风险未计入机制层，不笼统"净额待观察"；999999标"无份额数据"非"信号弱"
- v0.6.4: 次要代理破墙旁证须进信号栏/一句话单列(不计信号)——外部意见曾建议改协议抹掉该信息，违背尊重事实原则被否；真实市场旁证要呈现，只是不计风险计数(_minor_proxy_notes)
- v0.6.4: 518880结构行须补自身标签G(商品类)使汇总表可复核；资金面否决口径A区可改判自身机制/B区只进信号清单
- v0.6.15(接线1/2/3): A/B区现货行后加形态透传行(_fmt_shape_line，不参与判定)；A区近/远月行与分位行、B区代理加权行加成交量口径PCR(_vol列，依赖03 v0.4.13/04 v0.2.9)；资金行后加指数调样窗口标注(_rebalance_note，纯weekday日历推算，6/12月第二个周五后下一交易日起5交易日，节假日误差可容忍——仅提示份额解读需谨慎，不改判定不计信号)；术语表加PCR_vol/指数调样窗口/形态三条
- v0.6.16(接线3修正): 实测现货池原始表(通达信导出)短/中/长期形态是1~14数字编码而非文字描述，项目内无编码对照表——形态行与术语表改为"形态编码"原样透传，含义以采集源为准，本系统不猜编码含义不解读(不编造原则)；_fmt_shape_line输出文案同步改
- v0.6.17(字典内置化): 机读数据字典_data_dictionary()内置本模块(发布机制不支持新文件，故不建common模块)；06b经importlib复用_fmt_shape_line自动生效。形态编码官方对照已由用户提供SHAPE_SHORT官方说明定案(2026-12-01，1倒V型反转…14其它形态)，status=confirmed；两版第三方解读在7/11/12号冲突已被官方表否定，不得再引用。人读源=项目根数据字典\两份md，与机读字典有同步义务，官方口径更新须两处同改。字典只供展示释义，不参与判定；文案须避开06b禁用词锁(test_b2b_report)
- v0.6.18(官方口径核实): 官方文档库(help.tdx.com.cn/book.html)8份文档入库核实——主力净比旧文案"大单净流入÷成交额"实为主力占比口径，已改官方"主力净额÷自由流通市值×100"(红宝书20：主力=超大单≥3000手或90万元+大单≥1000手或30万元，按逐笔委托单大小)；量比改官方"开市后每分钟均量÷过去5日每分钟均量"(红宝书13，原文在期货行情字段表、属通用定义)；换手补×100与基金场内份额口径注；贝塔补官方函数BETA(N)、N取值官方未说明仍标透传；形态14名称经官方公式函数文档逐字复核一致、周期见红宝书30。份额/连涨天/距5日线/总金额单位官方文档未覆盖，维持透传不编造。同步改AI阅读协议第5条与术语表量比/主力净比两行；人读源新增行情与资金字段官方口径.md

**06b_b2b_report.py**
- 严禁加入方向/看多/看空/崩溃价/安全垫/买卖/抄底等含投资建议语义的词
- 墙态只描述客观位置（区间内/跌破下沿/突破上沿），不写加速涨跌等操作暗示
- 两融措辞用去杠杆/加杠杆（客观资金变化），不用强平（无法分离被动强平）
- GEX 只给原始数值与正负，不解读为压波动/放大波动的操作结论
- B区不呈现代理机制方向，只给本标的现货与份额客观数据
- _load_today 与 06_report.run 同逻辑：pct 缺失时 fallback today 并标冷启动
- 输出目录用绝对路径（PROJECT_ROOT/reports），不依赖 cwd
- v0.4.12(接线3): _spot_lines 收盘价行后加形态透传行，同源复用 06_report._fmt_shape_line（_shape_line 惰性加载缓存，避免第二份实现）；形态是采集源描述，文案含不参与判定声明，无方向/建议词；B区仍不呈现代理解读

**06c_betting_card.py**
- 严禁加入方向/看多/看空/崩溃价/安全垫/买卖/抄底等含投资建议语义的词
- 严禁重新引入因果检验编号、样本需求、效应值口径（能力线已整体移除）
- 项目根必须 env 优先：__file__.parents[1] 在 releases/<版本>/code/ 下指错根
- 必须吃下 --date：run_all 对每个脚本都传，不接则 argparse 报错断整条链
- 异常必须 return 0：run_one_date 见非零退出即 break，日报都出不来
- --output-dir 指定时只写该目录，不得同时写日报目录（验证隔离，防写穿）
- v0.1.0(批5): 由工作区原型正式化；脚注样本天数与行业指数只数改为动态实测，原写死的「33 个交易日」「14 只行业指数」在数据刷新后即为事实漂移
- 刻意不进 run_backfill.SCRIPT_ORDER：三处测试锁死该清单（10 项/06 家族三项）
- v0.1.1(批7): tri_state 新增 solo 态。★给 tri_state 加任何新状态，必须同步四处消费者 ARROW / cell_bet / cell_px / _cls——后两处是字典下标取值，漏一个即 KeyError，而 run() 是 fail-soft，结果是整张卡静默不生成
- solo 一律白字、禁止上 put-*/call-*/px-* 涨跌色：颜色在本卡编码的是「比昨日贵／便宜」，无对照时上色＝凭空造方向，与「不伪造」原则冲突
- solo 与 na 的分界只看**当日**有没有值：当日缺即 na（哪怕对照日有值），绝不能因为对照日有值就反推出一个当日读数
- v0.1.2(批8-C前置): run() 末尾的组主摘要打印必须留在 try 内——此前它在所有 try 之外，build_groups 抛异常会穿透到 sys.exit 非零，run_one_date 见非零即 break，整条日链断、主日报都出不来
- 状态账本只在非隔离模式写：--output-dir 验证跑必须跳过 _write_card_status，否则生产状态被验证态覆盖，体检读到假结果
- _write_card_status 自身异常只 print 警告、绝不抛：记账不该有能力弄坏产物
- 产物非空下限 MIN_HTML_BYTES=1024：写盘成功不等于有内容，空壳 HTML 会骗过只看退出码或文件存在性的检查；不达标只记 failed，绝不生成占位内容凑数
- v0.1.4(估值展示): 溢价源列是小数须×100 再显示 pp，否则 +0.03pp 假读数；tri_state 返回文本固定 {:.4f}，IV 展示只取状态位自配 {:.2%} 格式；估值标签纯文本禁上 put-*/call-* 涨跌色（颜色只编码比昨日贵/便宜）
- v0.1.5(主表列): 主表加列必须同步 thead 与行内两分支（有/无自身期权各出一个 td），漏一个即整表列错位；cell_valuation 是 tri_state 的又一消费者，新增状态须同步它（ARROW 下标取值，漏即 KeyError 而 fail-soft 静默丢卡）
- v0.1.6(五指标估值列): 主表11列，加列/移列必须同步 thead 与行内两分支（有/无自身期权各出五个 td），漏一个即整表列错位；溢价率可正可负可过零，日变化必须用绝对差（prem_change_state），禁套相对变化（分母过零爆炸/变号），也禁套 0.98/1.02 贵贱标签；整体保费分子是平值IV、方向保费分子是虚值IV，脚注必须披露口径差异不可互替；prem_change_state 沿用五态词汇复用 ARROW，新增状态须同步全部消费者（漏即 KeyError 而 fail-soft 静默丢卡）
- v0.1.7(组头条＋统计): CSS .group 的 overflow:hidden 会废掉 sticky，EXTRA_CSS 必须覆盖为 visible（CSS 是多行常量，update_constant 只支持单行赋值，故新样式走 EXTRA_CSS 常量随新函数块落位＋render 拼接）；主表 7 列，移列/删列必须同步 thead 与行内各分支出齐 td；组头条复用 cell_valuation/cell_prem_rate，缺值与无对照语义同主表；统计模块自读全历史且必须按 data_date 截断（防未来数据泄漏），异常只如实披露不伪造，措辞只用相关性/跟随观测，禁因果检验术语与方向结论
- v0.1.8(组内路径统计表，v0.1.9 改名「历史路径背景」): 表结构写死 6 列（表头 1+5、行内 1+5 个 td），漏一个即整表错位；同向占比禁上涨跌色（颜色只编码比昨日贵/便宜）、禁写高低好坏；「变贵登记为下行保护需求抬升」是登记约定，脚注必须写明不是方向判断；贵贱变化判据必须复用主表的 tri_state（比值三项相对变化）与prem_change_state（溢价率两项绝对差），禁止另写第三套阈值——同一张卡上下口径不一致＝同一件事给出两种说法；排序 key 要同时携带 code，sorted 元组比到 list 会 TypeError；无率行必须沉底（rank 返回 -1）不得被当成最高值；历史读取只能走 _follow_history的 data_date 截断＋缓存（漏截断＝未来数据泄漏，逐组重读＝白烧 IO）；兜底组（无组主）不渲染该表，但历史读取失败必须如实披露不得静默消失；两端相减的合成量噪声主导（实测），禁止在表内加「净倾斜」列；★v0.1.9 起该表展示层改名，判据体（tri_state／prem_change_state 复用）逐字未动
- v0.1.9(预判警报器): 顶部温度卡与组卡必须共用 build_group_data 算好的同一份结论（verdict 五元组，含冷却后等级）。组卡若在 group_alert_card 内重算 alert_level，得到的是未冷却等级，于是顶部显示「观察」、组卡显示「防御升温」——同一组两种说法，正是本卡反复禁止的「同一件事两种口径」
- v0.1.9: 无归属兜底组（__other__，无组主保费）不是组主，不参与「温度」也不进高峰／拥挤分布——它 alert 恒为「证据不足」、peak／crowd 恒为「样本不足」，混进去会把全表温度压成「证据不足」并虚增样本不足计数；第四卡单独披露只数
- v0.1.9: 资金分类覆盖数必须按标的去重（遍历 cur.index 算一次）。逐组逐行累加会把挂多组的同一只行业基金算成两三只，覆盖数虚高到超过标的总数，与脚注「覆盖 22/23」对不上
- v0.1.9: 高峰／拥挤判据自读全历史仍必须走 _follow_history(date) 的 data_date 截断（防未来数据泄漏）；冷却里算前一交易日等级用 hist[hist.date<=d1] 再截一次，禁直接喂未截断的全量历史。跨组复用的组主序列按 (owner, 项) 缓存，逐行重算＝每行 5 次全表扫描白烧 IO
- v0.1.9: 分位判据与 60 日冷启动并存——本卡高峰用近 20 日滚动分位，脚注必须同时写明「60 日分位全线冷启动」与「高峰改用 20 日滚动分位」，两处口径不一致＝脚注与实际算法互相打脸（旧版此处写「不用历史分位」即此类矛盾）
- v0.1.9: 合规扫描必须区分结论性使用与否定式免责句——「不是仓位拥挤」「未兑现」「不是波动幅度」「不作确认」是方案第五／七节要求卡面写明的声明，无条件字符串匹配会把它们全判成违规从而逼出错误改写；扫描器须按词前窗口（不／非／未／只／而非）分档，只报结论性使用
- v0.1.9: 新样式走新常量 EXTRA_CSS_V11 并在 render 里三段拼接 CSS＋EXTRA_CSS＋EXTRA_CSS_V11（CSS 是多行常量，update_constant 只支持单行赋值）；折叠块 details.path 的 summary 须清 list-style 与 webkit 标记，否则原生三角与自定义箭头同时出现
- v0.1.9: summary_cards 用了 Counter，06c 顶部原无该导入——发布声明必须带 add_import（from collections import Counter），漏则在隔离渲染时才 NameError，而 render 外层 fail-soft 会把整页降级成兜底壳，只从产物变小不容易发现
- v0.1.9: 结论标签一律不上涨跌色（警报卡边框只用 lv-alert／lv-warn／lv-calm 区分「需要留意／静默」，不编码方向）；颜色仍只编码「比昨日贵／便宜」
- v0.1.10(可读性): 组卡「今天」行的当前档位必须取 prof[lbl]['pct']（ratio_val_label/prem_state_label 同源），禁另写一套比较；变化方向与当前档位相反时用「当前仍X」，档位缺值写（当前缺值），括号不得省略——「走贵」不等于已经很贵，漏档位即制造方向歧义
- v0.1.10: 卡②主标题禁写「样本不足」（方案明令），窗口不足组单独交代「窗口不足，暂不判定」；可判定计数＝组主数减窗口不足组数；__other__ 兜底组不得混入温度/高峰/拥挤/可判定任何统计（沿用 v0.1.9 红线）
- v0.1.10: group_alert_card 新增可选参 proxy_tags=None（向后兼容，render 传入用于证据行代理三档计数）；verdict 五元组仍必须由 build_group_data 传入（含冷却后等级），禁卡内重算——重算得未冷却等级，顶部与组卡两种说法
- v0.1.10: 「口径说明」折叠块复用 details.path 样式（无新 CSS 常量、无新 add_import，Counter 已在 v0.1.9 导入）；mix_n/mix_d 由 render 动态传入、阈值引用 PEAK_*/FUND_*/PROXY_* 同源常量，禁写死数字——数据刷新后写死即事实漂移（旧笔记 76/184 是 v1.1 规划期口径，现行 mix_pair 判据实测 15/92）
- v0.1.10: member_tags 方向只给侧别摘要（下跌侧升温/上涨侧升温/双向升温/双侧保费回落/预判未更新/缺值／无对照），代理行冠「组主：」带（代理），禁逐项重复组卡走贵/走便宜；自身读数行（组主本人）不带代理；标签白字不上涨跌色
- v0.1.11(人话解读): plain_interpret 是纯解读层，verdict 五元组必须由 build_group_data 传入（含冷却后等级），禁卡内重算 owner_alert_profile/apply_cooldown——重算得未冷却等级，与组卡两种说法；五项状态/档位取 prof[lbl]['state'/'pct']，states 仅作 prof 缺项时同源兜底
- v0.1.11: PCR/偏度/平值IV 状态必须复用 tri_state(gv,pv) 本体（与证据详情同一套判据函数），禁另写阈值；defense_warm＝dp_st=='up' and dp_tier=='正溢价'（下跌溢价走贵且正溢价才判防御升温），solo/flat/na 一律不判升温
- v0.1.11: 动机句固定「可能是…这些只是推测，不是事实」，禁写「这说明大资金在…」；不输出方向结论、不作买卖信号；否定式免责句（不是…/不能读成…）允许；「看跌保险/看涨端/追着买看跌/加看跌保护」是产品名词允许，裸「看跌/看涨」当方向判断禁止（合规扫描按名词短语豁免＋否定式窗口豁免）
- v0.1.11: 数字全动态禁写死（含用户示例 1.40%/4.11亿份/+0.17%/2.0到2.4）；缺值如实「今天没有读到」、solo 标「无对照」不反推；墙位三态（钉区间/破CallWall/破PutWall）数字取 near_put_wall/near_call_wall 经 _as_float 格式化 {:.2f}，只陈述挂单结构事实必带「不是方向结论」
- v0.1.11: EXTRA_CSS_PLAIN 是模块级常量，发布工具无新增常量 op，随 plain_interpret 经 insert_function_after(anchor=group_alert_card) 一起落位（同 v0.1.7 EXTRA_CSS 做法）；render 样式拼接三段→四段 {CSS}{EXTRA_CSS}{EXTRA_CSS_V11}{EXTRA_CSS_PLAIN}，旧三段是其前缀子串，既有守护测试 test_betting_card_readability_v12 的三段锁仍命中无需改
- v0.1.11: fail-soft——plain_interpret 任何异常返回「未能生成」披露块绝不抛出（run 是 fail-soft，抛异常＝整张卡静默不生成日链照常绿）；__other__ 兜底组无组主保费可解释不生成解读块；解读块插入点＝alert 卡 L.append('</div>') 之后、<table> 之前，仅 gcode!='__other__' 且 gcode in cur.index 时调用
- v0.1.12(两融节): 判据必须沿用 06 日报 _margin_suffix 口径（d5<=-0.10 快速去杠杆/<0 去杠杆/>=0 加杠杆或未去杠杆，rb>=1.005 净偿还），禁另造死区或「基本持平」态（P0 拍板）；margin_balance 单位是元，显示须 /1e8 转亿元，直接当亿元显示＝读数放大一亿倍
- v0.1.12: ENABLE_06C_MARGIN_NARRATIVE 是模块级常量，发布工具无新增常量 op，随 build_06c_margin_narrative 经 insert_function_after(anchor=plain_interpret) 落位（同 EXTRA_CSS_PLAIN 做法）；回滚＝版本回退或发布常量=False 新版本，不承诺配置热切换；新节自带 try/except 异常只输出「本节暂不可用」，禁抛到外层（run fail-soft 抛出＝整卡静默降级）；缺值不反推不补齐，159915/159901 无逐标的两融如实写「今天没有读到两融」

**06r_interpret_report.py**
- 本报告含判断性结论（看多/风险计数、机制判定），**禁止对外发布**
- 判定口径改动必须改规则层，绝不能在本脚本另写一套
- B区14个标的代理权重高度重合，其'破位'是同一大盘信号的重复，禁止当独立证据计数
- 系统上线初期样本少，绝大多数规则未验证，不得写成已验证结论
- v0.5.0(2026-12-24): 因果检验能力线整体移除，系统以解读市场情绪为方向。凡涉及机制驱动力的措辞一律标注「未经实证验证的机制假设」，禁止重新引入检验编号、样本需求、效应值等因果口径
- v0.6.0(2026-12-25): 新增长历史 IV 分位观测节（批3 接线）。**只读** 04b 的 long_history_pct_current.parquet，到期日回退已由 04b 单点应用，本脚本禁止重算分位或重做回退（曾有多处各存一份口径导致漂移的教训）；长历史分位后缀 _lpct_* 与短历史 _pct_* **口径已实测证伪不可互换**（iv_term_spread vs term_near_far 相关仅 −0.4679），禁止混读或相互替代；rules gate=enabled:false，本节纯观测不进任何判定/投票；产物缺失（补跑链不含 04b）时优雅降级跳过，不得让整份报告崩
- v0.6.1(2026-12-25): 新增长历史 PCR 分位观测节（批4-C 收口）。**只读** 04c 的 pcr_long_history_current.parquet + 同名 state.json，跨源偏差/join 覆盖度/contract_map 截断三项披露字段**必须原样转述**（04c 的 cross_source_note 末句明写「披露责任在消费端 06r」）；★长窗分位**只接观测层、不接判定层**，实测依据存于 工作区/批4C_复核补录_G5至G10_20261225.md：①PCR 侧口径兼容（重叠期相关 +0.990001、投票语义两轨一致率 100%）；②SKEW 侧不兼容（短表投票列 near_skew 与长表 iv_near_skew 相关仅 +0.1547、到期桶错位一档、长窗分位永久贴地 4/6 标的=0.0，接入即命中 common/option_direction.py:26-28 防范的「永久单边」）；③option_direction_score 要求两票同窗才给 A/B 级，单升 PCR 会让 grade 恒为 C（consistency=部分），判定层净收益为负；④gate 无机械阻断分支（只控本节披露文案），翻它不产生接入效果，且 rules.json 位于 data/long_history/config/ 下、改它触发只读红线，故 gate 维持 false。**禁止在未修复 skew 桶错位前把长窗分位接进投票链。**

**07_scorecard.py**
- v0.1.16(P5/N2+E7+E8): prepare 自算 momentum_decay（ret5−ret20/4，与 04 compute_derived 同公式）——04 只把该列写进 features_pct，features_history 无此列，score_momentum 原恒空跑；新增 score_box_amp/score_box_life 两维（幅度 hit=|实际振幅−band|/band≤0.3；时长无预测时 T+5 仍箱体、有预测时|实际剩余−预测|≤max(3,0.3×预测)），缺 box 列返回空表自动跳过；E8：cumulative 改复用 _dims（原硬编码五维漏 margin），detail 补 detail_margin/detail_box_amp/detail_box_life 三个 sheet
- v0.1.15(E9): score_gex/score_margin 的基线 vol20 原用 rolling.std() 默认 ddof=1，与待判量 fwd_vol 的 np.nanstd(ddof=0) 自由度不一致，基线被放大 √(20/19)≈2.6%，令「低于基线」偏易命中、「高于基线」偏难命中；现统一 std(ddof=0)，两维命中率数值会轻微变化
- 需要至少6天数据(T+1到T+5验证)，不足只输出status占位
- 样本不足时「占位」与「出数」的区分（AI/新人常问）：各 score_* 只累计 fwd_ret 可算且标签有效的行——样本不足时返回空表或极少行，汇总命中率随之空/不可用，**不填默认值、不伪造 0%**；同时以 n<20 标「不可信」、n<MIN_EVENTS_PER_LABEL 标 insufficient，即「有数字但明示不可下结论」，而非用占位数字冒充结果
- 命中率高≠能赚钱，只看方向不看赔率
- 样本<20时命中率不可信
- HORIZON=5固定，VOL_LOOKBACK=20
- v0.1.2: 修复 score_gex 量纲错配——旧版用「从固定T日起算的累计收益路径」std 对比「日收益率」std，两者与基准的错配幅度不同（实测旧/新≈0.86），命中判定被扭曲；现统一为 T+1…T+H 日收益率 std，与 prepare() 的 fwd_vol_{h}d 完全同口径（实测差 0）。expected 标签由 vol_below/above_median 改为 vol_below/above_baseline（比较对象是 20 日滚动标准差本身，不是中位数）
- v0.1.2: SCRIPT_VERSION 与 MODULE_INFO.version 已统一为 0.1.2
- v0.1.3: share_signal 改为 import 04 的 share_signal_of；此处原是第三份复制实现，同样有 ret5==0 落空缺陷
- v0.1.4: score_share 扩至全六类(加顺势加仓/减仓)；原'与direction_tag重叠'理由不成立——direction_tag只看5个现货指标不含份额
- v0.1.4: 本白名单是 05b F白名单的超集(6 vs 4)，两者不再要求相等；F保持背离语义，评分覆盖全部份额信号
- v0.1.3: score_share 白名单纳入横盘吸筹/横盘派发，与 05b 的 F 事件定义同步，否则出了事件却不验证
- v0.1.1: score_share 顺势加仓/减仓与 direction_tag 重叠，不重复评
- v0.1.1: share_chg_5d 从 history 的 share 自己算，不依赖 04 的 pct 文件；share 列缺失时降级为“无份额数据”
- v0.1.1: share_chg_5d 需要同一 code 至少 6 天 history，冷启动期为 NaN，score_share 输出 0 条

### 运行环境（自动采集）

- python: 3.14.3
- os: Windows 11
- machine: AMD64
- mem_total_gb: 需 pip install psutil


<!-- AUTO_END -->
