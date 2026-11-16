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
- `00_validate.py` v0.2.5：`EXPECTED_EXCLUDE` / `PREFIX_MAP` / `IV_MIN/IV_MAX` / `STRIKE_MIN` / `MULTIPLIER_MIN` / `MAX_NULL_RATE` / `MAX_DUP_RATE` / `MIN_ROWS` 从配置读。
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
- `00_validate.py` 的 `manifest` 新增 `config_loaded` 字段，便于确认配置是否读到。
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
- [2026-11-09][SYSTEM_MAP] 人工区曾两层 MANUAL_START 嵌套 → extract_manual 加防御，已清理。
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

<!-- MANUAL_END -->

---

<!-- AUTO_START：以下由 update_map.py 自动生成，勿手动修改 -->


_自动生成时间：2026-11-16 09:22:52_

### 模块清单

| 脚本 | 版本 | 输入 | 输出 |
|---|---|---|---|
| 00_validate.py | 0.2.4 | data/raw/*.xls（上海期权/深圳期权/现货观察池） | data/validated/validated_{date}.parquet, data/validated/validation_{date}.json |
| 02_compute_indicators.py | 0.3.4 | data/validated/validated_{date}.parquet | data/indicators/indicators_{date}.parquet, data/indicators/surface_{date}.parquet, data/indicators/walls_{date}.parquet, data/indicators/iv_skew_{date}.parquet, data/indicators/iv_term_structure_{date}.parquet |
| 03_spot_features.py | 0.4.1 | data/indicators/indicators_{date}.parquet, data/indicators/iv_skew_{date}.parquet, data/indicators/iv_term_structure_{date}.parquet, data/raw/现货观察池*.xls | data/features/features_today_{date}.parquet, data/features/features_history.parquet |
| 04_percentile.py | 0.2.5 | data/features/features_history.parquet | data/features/features_pct_{date}.parquet |
| 05_validate_leadlag.py | 0.1.1 | data/features/features_history.parquet | data/validation/leadlag_report_{date}.xlsx |
| 05b_structure_validation.py | 0.1.7 | data/features/features_history.parquet, data/indicators/indicators_{date}.parquet（可选） | data/validation/structure_{date}.parquet, data/validation/structure_events_history.parquet, data/validation/structure_report_{date}.xlsx, data/validation/structure_summary_{date}.md |
| 06_report.py | 0.4.20 | data/features/features_pct_{date}.parquet, data/features/features_today_{date}.parquet | reports/daily_report_{date}.md（完整版归档）, 最新日报.md（完整版，根目录，每次覆盖，有日期守卫） |
| 07_scorecard.py | 0.1.4 | data/features/features_history.parquet | data/scorecard/scorecard_{date}.xlsx, data/scorecard/scorecard_summary_{date}.md |

### 锚点清单（替换时逐条对照）

**06_report.py**
- A区：资金, 近忧（近月）, 远虑（远月）, 伏笔（背离）, 天气解读, 当前天气, 近忧, 远虑, 伏笔, 资金
- B区：当前天气, 持续性, 资金, 代理传导
- 全局：免责声明, 背离模式说明

### 保留功能清单

**03_spot_features.py**
- [ ] A区近远月聚合(near_*/far_*)
- [ ] A区背离(term_slope_*/divergence_pattern/verdict/far_data_quality)
- [ ] B区代理传导(proxy_*/PROXY_WEIGHTS硬编码)
- [ ] NO_PROXY_CODES含518880(黄金不适用)
- [ ] v0.3.4: 现货池新增 share 列（份额），缺失时 NaN，不阻断
- [ ] v0.3.6: 新增 last_*/all_*/mid_oi_share/near_far_oi_coverage/n_expiries，旧列一个不删

**06_report.py**
- [ ] A区近忧/远虑/伏笔三节
- [ ] B区天气解读（当前天气+持续性+资金）
- [ ] B区代理传导（未验证标记）
- [ ] A区六层天气解读
- [ ] 日报归档到 reports/，根目录保留最新日报.md
- [ ] v0.4.14: A/B 区各加“资金”行，天气解读加“资金”键

### 关键函数清单

- **00_validate.py**：_adapt_option_df, _validate_contracts, _validate_schema, _validate_future_leakage, _read_spot_map, _infer_underlying
- **02_compute_indicators.py**：_compute_gex, _compute_surface_matrix, _compute_iv_skew, _compute_iv_term_structure, _aggregate_walls, _classify_expiry_bucket, _classify_moneyness_bucket
- **03_spot_features.py**：aggregate_option_features, compute_divergence, compute_b_proxy_features, compute_proxy_conduction, merge_features, append_history
- **04_percentile.py**：compute_for_code, compute_derived, _pct_of, share_signal_of
- **05_validate_leadlag.py**：build_targets, group_test, regression_test, event_study, walk_forward, sample_size_check
- **05b_structure_validation.py**：compute_structure_labels, define_events, compute_lead_time, stratified_event_study, conditional_hit_rate, baseline_compare, _share_signal_shared
- **06_report.py**：weather_commentary, build_a_section, build_b_section, run, _get_direction_tag, _map_sky, _map_wind, _compose_term, interpret_row
- **07_scorecard.py**：prepare, score_direction, score_wall, score_gex, score_momentum, score_share, summarize

### 坑清单（镜像，真坑在人工区）

**00_validate.py**
- option_type映射必须用str(x).strip().upper()，x.upper()会因float崩溃
- _validate_contracts必须有return df，否则去重不生效
- 重复合约去重不阻断，快照时间晚于当前只warning
- 缺现货价标的：EXPECTED_EXCLUDE主动剔除走info，其余走warning
- PREFIX_MAP需含短前缀'科创50'/'科创板50'兜底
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

**03_spot_features.py**
- v0.4.0 口径变更: _quality 移除 GEX占比条件，只看 far_oi/far_oi_share；GEX占比分母是净额非绝对值之和，不适合做质量判据(510500实测181.5%)
- v0.4.0 版本号说明: 分桶改动原编为0.3.6，与历史工程化四期的0.3.6撞号(同指两事)，故升次版号到0.4.0区分；语义变更属破坏性改动
- v0.3.6(本系列) 口径变更: far 由末月改为次月，末月另存 last_*；far_*/term_slope_* 历史值不可直接跨版本比较，须重跑历史
- 文档与代码不一致(已核实): CHANGELOG 称 v0.3.5 新增 far_gex_share_v2(绝对值分母)，但 v0.2.19~v0.2.22 代码中均无此字段，勿据文档以为已实现
- v0.3.6: direction_score 持平/缺失记0（原记-1），方向分会变，_vote 为唯一投票入口
- v0.3.6: proxy_gamma_score 只取GEX符号不看量级，各代理同号时恒为±1.00，是设计取舍不是bug
- PROXY_WEIGHTS是硬编码主观权重，报告必须标'未验证'
- append_history必须按(date, code)去重，同日重跑不重复
- _classify_expiry_bucket按标的分别分near/mid/far，不能全局分
- B区代理依赖A区先算完
- term_slope_skew与near_skew均为小数口径，阈值0.01=1个IV点，不是1.0（2026-11-09修复）
- v0.3.3: find_spot_file 按 data_date 过滤现货池，不一致报错
- v0.3.2: locate_indicators 指定date但文件不存在时返回None，禁止fallback最新文件
- v0.3.4: 现货池份额列走 load_spot_pool 的 else 分支自动 _safe_float，无需改函数；share 原始值写进 features_history，变化率在 04 算

**04_percentile.py**
- v0.2.5: volratio_trend 分母改为 shift(1).rolling(5)（前5日不含今日）；历史值口径变更须重跑，原含今日会低估放量约10%
- v0.2.4: share_signal_of 是唯一判定入口，05b 与 07 必须 import 复用，不得再复制（曾三处各存一份）
- v0.2.4: 价格持平(ret5==0)且份额显著变动时判横盘吸筹/横盘派发，不再落空成无显著信号
- 首日所有变化率全NaN是正常，第2天volratio_trend有值，第6天diff(5)有值
- 分位窗口252，另有60/120辅助，MIN_SAMPLE=60标cold_start
- _pct_of要求至少10个有效值才返回，否则NaN
- v0.2.1: share_chg_5d 进 PCT_FEATURES；share_signal 四象限阈值 |share_chg_5d|<3% 记噪声
- v0.2.1: share 原始值来自 03，04 只算变化率和信号，不回写 features_history

**05_validate_leadlag.py**
- 样本<60天友好跳过，退出码0，不阻断
- 样本不足只输出sample_size+status两个sheet
- build_targets用T+1到T+h收盘价，不含T日，避免未来函数
- 分组60天，回归120天，walkforward200天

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

**07_scorecard.py**
- 需要至少6天数据(T+1到T+5验证)，不足只输出status占位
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
