# 期权观测系统 · 迭代日志

> 最后更新：2026-11-11
> 当前版本：v0.9.3（工程化四期）+ 06_report.py v0.4.10
> 数据状态：3 个交易日（2026-11-06 / 11-09 / 11-10），22 标的 × 3 天 = 66 行

## 项目结构

```text
scripts/
  一键运行.bat / 查看数据.bat / 打开日报.bat / check_env.bat
  code/
    00_validate.py            # 校验原始数据 → validated parquet
    (01 预留，未实现)
    02_compute_indicators.py  # GEX / surface / skew / term / walls
    03_spot_features.py       # A区聚合 + 背离 + B区代理 + history
    04_percentile.py          # 分位 + 5变化率 + 4持续性
    05_validate_leadlag.py    # 4种统计验证
    06_report.py              # A区6层天气 + B区代理传导
    07_scorecard.py           # 4维度命中率追踪
    common/                   # 公共包（一期新增）
    check_env.py              # 环境自检（辅助）
    peek.py                   # parquet 查看器（辅助）
    run_all.py                # 一键启动器
    update_map.py             # SYSTEM_MAP 自动区刷新
  config/                     # 配置目录（一期新增）
    settings.json
  tests/                      # 回归测试（一期新增）
  docs/                       # 工程文档（一期新增）
    UPGRADE_PLAN.md
  data/raw|validated|indicators|features|validation|scorecard
  reports/ logs/ backups/
版本总览（系统版本）
版本	日期	核心变化	数据依赖
v0.1	2026-11-08	00/02/03/04 链路跑通	1 天
v0.2	2026-11-08	加 05 验证框架	需 60 天
v0.3	2026-11-08	加 06 日报 + 天气解读	1 天
v0.4	2026-11-08	加 04 变化率 5 字段	需 6 天
v0.5	2026-11-08	加 07 评分表	需 6 天
v0.6	2026-11-09	上帝视角 Phase 1（近忧/远虑/伏笔）+ B区代理传导力	1 天
v0.7	2026-11-09	SYSTEM_MAP 闭环 + update_map 自动更新	无
v0.7.1	2026-11-09	修复 00 spot_price/underlying_code KeyError	无
v0.7.2	2026-11-09	run_all.py v1.1：extract_date 取最大日期 + --all-pending	无
v0.8.0	2026-11-09	02/03/06 fallback 去除 + history 溯源 + 最新日报守卫	无
v0.8.1	2026-11-09	03 find_spot_file 按日期过滤现货池，修复 11-09 日报用 11-06 现货价	无
v0.9.0	2026-11-10	工程化一期：common 包 + 回归测试 + 配置外置骨架，主链路零改动	无
v0.9.1	2026-11-10	工程化二期：00/02/03 迁移 common，wrapper 保持行为；04/05/07 版本号引用	无
v0.9.2	2026-11-10	工程化三期：direction_score_v2 / gex_share_v2 / gex_std_v2 / 04 跨度诊断+派生库 / 05 干净对照 / 07 派生合并	无
v0.9.3	2026-11-10	工程化四期：配置接入 00/02/03/04/05/06/07；06/07 切换默认关闭；04 交易日历重采样不做	无
详细记录（系统版本，倒序）
v0.9.3（2026-11-10）— 工程化四期：配置接入 + 06/07 切换开关
背景：三期已把口径修正版本化，但业务参数仍散落在代码里。四期把阈值/标的映射/代理权重/市场基准真正接入 config/settings.json，同时给 06 展示和 07 评分加切换开关。默认配置下行为与三期完全一致，只有手动改 display.use_direction_v2 或 scorecard.use_gex_std_v2 才切换。

配置：

config/settings.json 追加 display.use_direction_v2=false、scorecard.use_gex_std_v2=false；

thresholds 追加 gex_share_min_denom=1.0、gex_std_min_notional=1.0、direction_missing_max=2；

新增 paths.derived_history。

common/config.py：

load_settings 加 try/except，配置损坏时回默认值并打印 [警告]；保证 update_map.py exec 脚本顶层不崩。

00_validate.py v0.2.4 → v0.2.5：

EXPECTED_EXCLUDE / PREFIX_MAP / IV_MIN/IV_MAX / STRIKE_MIN / MULTIPLIER_MIN / MAX_NULL_RATE / MAX_DUP_RATE / MIN_ROWS 从配置读，缺失回退模块常量；

manifest 新增 config_loaded 字段。

02_compute_indicators.py v0.3.3 → v0.3.4：

MIN_HV_WINDOW / MIN_CONTRACTS_FOR_SKEW / IV_MIN/IV_MAX / GEX_HALFLIFE_DAYS 从配置读。

03_spot_features.py v0.3.5 → v0.3.6：

PROXY_WEIGHTS / DEFAULT_PROXY / NO_PROXY_CODES / GEX_SHARE_MIN_DENOM / GEX_STD_MIN_NOTIONAL / DIRECTION_MISSING_MAX 从配置读。

04_percentile.py v0.3.0 → v0.3.1：

WINDOWS / MAIN_WINDOW / MIN_SAMPLE 从配置读；

交易日历重采样不做，只保留三期诊断列。

05_validate_leadlag.py v0.2.0 → v0.2.1：

MIN_DAYS_FOR_GROUP / MIN_DAYS_FOR_REGRESSION / MIN_DAYS_FOR_WALKFORWARD / HORIZONS / MARKET_CODE 从配置读。

06_report.py v0.4.3 → v0.4.4：

新增 _get_direction_tag(row)：根据 display.use_direction_v2 选旧列或 v2 列；

weather_commentary tag 匹配改 startswith，兼容 v2 的 (缺N) 后缀；

build_a_section / build_b_section 方向展示改用 _get_direction_tag；

日报头新增“方向展示”行。

07_scorecard.py v0.2.0 → v0.2.1：

新增 _get_gex_std_col(df)：根据 scorecard.use_gex_std_v2 选 gex_std 或 gex_std_v2；

score_gex 用该函数取列；

detail_gex 新增 gex_col 列；摘要 md 新增“GEX 列”行。

测试：

tests/test_four_phase.py 新增 12 个用例：配置默认/覆盖/坏 JSON fallback、06 _get_direction_tag 默认/v2/missing fallback、06 weather_commentary v2 后缀、07 _get_gex_std_col 默认/v2/missing fallback、04/05 配置映射。

验证命令：

bash
cd scripts
python -m pytest -q
python code/00_validate.py --date 20261109
python code/02_compute_indicators.py --date 20261109
python code/03_spot_features.py --date 20261109
python code/04_percentile.py --date 20261109
python code/05_validate_leadlag.py --date 20261109
python code/06_report.py --date 20261109
python code/07_scorecard.py --date 20261109
预期：

默认配置下，七个脚本输出与三期一致；

00 manifest 新增 config_loaded=true；

06 日报头显示“方向展示：旧口径（缺失记偏弱）”；

07 摘要 md 显示“GEX 列：gex_std”；

手动改 display.use_direction_v2=true 后，06 日报头显示“方向展示：v2（缺失/0 记中性）”，A/B 区方向标签用 v2；

手动改 scorecard.use_gex_std_v2=true 后，07 摘要 md 显示“GEX 列：gex_std_v2”，detail_gex 的 gex_col 列为 gex_std_v2。

回滚：

七个脚本回滚到三期版本即可；

config/settings.json 的 display / scorecard 两区块可保留（旧脚本不读）；

common/config.py 的 try/except 可保留；

06_report.py 的展示层（v0.4.6–v0.4.10）回滚见各局部版本小节，不影响 00–05、07。

v0.9.2（2026-11-10）— 工程化三期：口径修正，版本化
背景：评估报告指出 direction_score 缺失当看空、gex_share/gex_std 分母保护不足、04 变化率假设连续交易日、05 事件研究对照不干净、07 momentum_decay 字段来源缺失。三期统一采用“新增列/新增库，不覆盖旧列”的方式修正，保证 06 日报格式不变、新旧 history 可按 script_version 区分。

03_spot_features.py v0.3.4 → v0.3.5：

新增 direction_score_v2(row)：缺失/0 记 0 分，missing_n 计数；缺失组件数 >2 标"数据不足"；

merge_features 新增三列：direction_tag_v2、direction_score_v2、direction_missing_n；

aggregate_option_features 新增三列：near_gex_share_v2、far_gex_share_v2（分母 abs(gex_raw).sum()，阈值 GEX_SHARE_MIN_DENOM=1.0）、gex_std_v2（notional 阈值 GEX_STD_MIN_NOTIONAL=1.0）；

旧列 direction_tag/direction_score/near_gex_share/far_gex_share/gex_std 原样保留，06 日报继续读旧列。

04_percentile.py v0.2.0 → v0.3.0：

compute_derived 新增 span_5d_days、span_20d_days：dates.diff(5).dt.days / dates.diff(20).dt.days，缺日时 >5/>20；

新增 _write_derived_history：全量覆盖写 features_derived_history.parquet，列含 date/code/momentum_decay/volratio_trend/.../span_5d_days/span_20d_days；

diff(5)/rolling(5) 主计算未改，保证与旧分位/变化率可比。

05_validate_leadlag.py v0.1.0 → v0.2.0：

event_study(df, target, clean_control=True)：干净对照 wall_state ∈ EVENT_STATES 且 != ev，排除缺失/未知；

传 clean_control=False 回退旧行为；

输出新增 clean_control 列；run() 调用处显式传 clean_control=True。

07_scorecard.py v0.1.0 → v0.2.0：

新增 _load_history_with_derived(feat_path)：主表读 features_history.parquet，派生字段从 features_derived_history.parquet 按 (date, code) merge；

派生库不存在时回退 history 并打印 [提示]；

score_momentum 不再长期空跑；d_mom.empty 时打印检查提示。

配置：

config/settings.json 追加 thresholds.gex_share_min_denom=1.0、thresholds.gex_std_min_notional=1.0、thresholds.direction_missing_max=2、paths.derived_history；

主脚本本期仍用模块常量，配置为四期接入预留。

测试：

tests/test_three_phase.py 新增 13 个用例：v2 缺失/0/正负/部分缺失、旧口径保留、gex_share_v2 有界、gex_std_v2 阈值、04 连续/缺日跨度、05 干净对照、07 派生库有/无合并。

验证命令：

bash
cd scripts
python -m pytest -q
python code/03_spot_features.py --date 20261109
python code/04_percentile.py --date 20261109
python code/05_validate_leadlag.py --date 20261109
python code/07_scorecard.py --date 20261109
预期：

pytest 全通过；

features_history.parquet 新增 v2 列，旧列不变；同日重跑按 (date, code) 覆盖；

features_derived_history.parquet 生成，07 的 momentum_decay 维度不再空跑；

06 日报输出不变（仍读旧列）；

05 事件研究样本量可能变小，报告中 clean_control=True。

回滚：

03/04/05/07 回滚到 v0.3.4/v0.2.0/v0.1.0/v0.1.0 即可；

common/、features_derived_history.parquet 保留不影响旧脚本；

若 history 已写入 v2 列，回滚后旧脚本忽略新列；重跑同日会覆盖为新版本值。

v0.9.1（2026-11-10）— 工程化二期：00/02/03 迁移 common
背景：一期已新增 common/ 与回归测试，主链路未改。二期按“逐脚本整文件替换、wrapper 保持签名、测试锁行为”的方式，把 00/02/03 的重复函数迁移到 common。

00_validate.py v0.2.3 → v0.2.4：

_clean_code → common.codes.clean_code_00（\d{6,} + strip fallback）；

_find_col → common.columns.find_col；

_parse_date_maybe → common.dates.parse_date_maybe；

IV 校验 → common.iv.normalize_iv_validate（逐值 iv<=IV_MAX 才保留，否则 /100）；

函数名与签名不变，_adapt_option_df/_read_spot_map/_validate_contracts 调用点零改动。

02_compute_indicators.py v0.3.2 → v0.3.3：

_parse_date_maybe → common.dates.parse_date_maybe；

_normalize_iv → common.iv.normalize_iv_compute（median>1.0 整体 /100，再 clip）；

_classify_expiry_bucket → common.buckets.classify_expiry_bucket(date_col="expire_date")；

_classify_moneyness_bucket → common.buckets.classify_moneyness_df；

_locate_input → common.locate.locate_input（指定日期缺失返回 None，禁止 fallback）；

_compute_surface_matrix 调用点不变。

03_spot_features.py v0.3.3 → v0.3.4：

_clean_code → common.codes.clean_code_03（\d{6} + 空串 fallback）；

_find_col → common.columns.find_col；

_read_spot_raw → common.io_utils.read_spot_raw（编码顺序 gbk/gb18030/utf-8-sig/utf-8 不变）；

_safe_float → common.io_utils.safe_float_single；

_classify_expiry_bucket → common.buckets.classify_expiry_bucket(date_col="_expire_date")；

_classify_moneyness_bucket → common.buckets.classify_moneyness_row；

find_spot_file → common.locate.find_spot_file（按 data_date 过滤，显式文件日期不匹配返回 None）；

locate_indicators → common.locate.locate_indicators。

04/05/07：

MODULE_INFO["version"] 改为引用 SCRIPT_VERSION；当前值一致，输出不变。

测试：

test_script_regressions.py 新增 test_00_wrappers_match_common、test_02_wrappers_match_common、test_03_wrappers_match_common；

保留 02 _locate_input 禁止 fallback、03 find_spot_file 按日期过滤、03 direction_score({}) 当前偏弱等历史坑回归。

验证命令：

bash
cd scripts
python -m pytest -q
python code/00_validate.py --date 20261109
python code/02_compute_indicators.py --date 20261109
python code/03_spot_features.py --date 20261109
v0.9.0（2026-11-10）— 工程化一期：common 包 + 回归测试 + 配置外置骨架
背景：代码质量评估报告指出重复代码、无自动化测试、业务参数硬编码是“修了 A 漏了 B”的根因。直接大重构会与现有 00-07 功能冲突，因此先做零行为变更的一期：新增公共包、测试、配置骨架，主脚本不改。

新增目录与文件：

scripts/config/settings.json：阈值、标的映射、代理权重、市场基准外置骨架；

scripts/docs/UPGRADE_PLAN.md：四期整改方案与回滚说明；

scripts/tests/：conftest.py、test_common_contracts.py、test_config.py、test_script_regressions.py；

scripts/code/common/：paths.py、config.py、logging_utils.py、codes.py、columns.py、io_utils.py、dates.py、iv.py、buckets.py、locate.py；

scripts/requirements.txt、scripts/requirements-dev.txt、scripts/pytest.ini。

关键设计：

common.codes.clean_code_00 保留 \d{6,} + strip fallback；clean_code_03 保留 \d{6} + 空串 fallback，禁止默认统一；

common.iv.normalize_iv_validate 保留 00 逐值 /100；normalize_iv_compute 保留 02 median 整体 /100，禁止混用；

common.locate.find_spot_file 保留 v0.3.3 按日期过滤语义；

common.locate.locate_input / locate_indicators 保留“指定日期不存在返回 None，禁止 fallback 最新文件”；

common.buckets.classify_expiry_bucket 参数化 date_col，兼容 02 的 expire_date 与 03 的 _expire_date。

测试锁定：

00/03 代码清洗差异；

00/02 IV 归一口径差异；

02 _locate_input 指定日期不存在返回 None；

03 find_spot_file 按日期过滤、显式文件日期不匹配返回 None；

03 direction_score({}) 当前返回 ("偏弱", -4)，锁定“缺失当看空”的现状，三期改口径时版本化。

验证命令：

bash
cd scripts
python -m pip install -r requirements-dev.txt
python -m pytest -q
v0.8.1（2026-11-09）— 03_spot_features.py v0.3.3：现货池按日期过滤
问题：11-09 日报标题是 20261109，但所有“现价”都是 11-06 的。例：半导体设备ETF国泰 (159516) 日报显示 现价 0.5220，通达信软件 11-09 收盘价是 0.5140；11-06 现货池里 159516 恰好是 0.5220。

根因：03_spot_features.find_spot_file() 用 raw_dir.iterdir() 找含“现货”或“观察”的文件，返回第一个匹配项，完全不看日期。iterdir() 按名字排序，现货观察池20261106.xls 排在 20261109.xls 前面 → 11-09 跑 03 时读到 11-06 的现货池。

影响范围：不是只错 B 区。A 区 close 也来自 merged（现货池），所以 11-09 日报里 A 区 5 个 + B 区 17 个标的的“现价”、“涨幅%”、“5日涨幅%”、“20日涨幅%”、“量比”、“主力净比%”、“距5日线%”全部来自 11-06 现货池。

修复（03_spot_features.py v0.3.2 → v0.3.3）：

find_spot_file(raw_dir, explicit, data_date=None) 增加 data_date 参数；

按 date_str in f.name 过滤现货池候选；

显式 --spot-file 也校验日期，文件名不含 data_date 时报错；

找不到匹配文件 → 返回 None，run() 报错退出，不静默读错日期；

run() 调用改为 find_spot_file(raw_path, spot_file, data_date)。

验证：

python code\03_spot_features.py --date 20261109 输出 [输入] 现货池: 现货观察池20261109.xls；

日报 159516 现价为 0.5140；

features_history 中 date=20261109, code=159516 的 close=0.514、chg=-1.53、script_version=0.3.3。

为什么之前没发现：find_spot_file 是 v0.3.0 就有的逻辑，当时只有 1 天数据（11-06），iterdir() 只找到一个现货文件，碰巧对了；11-09 文件进来后返回两个，第一个是 11-06，从此每天读错。与 v0.7.2 的 run_all.extract_date 取第一个是同一类 bug，当时只修了 run_all，漏了 03。

v0.8.0（2026-11-09）— 02/03/06 静默 fallback 去除 + 溯源 + 最新日报守卫
背景：数据即将从 2 天增长到 60+ 天，02/03/06 的静默 fallback 会在"某天 00 失败"时静默跑错日期，导致后续 04–07 全部污染；06 的无条件覆盖会让 最新日报.md 在补跑旧日期时倒退；history 无版本记录，出错后无法溯源。

02_compute_indicators.py → v0.3.2：

_locate_input：指定 --date 但三种命名都找不到 → 返回 None，不再 fallback 到 candidates[-1] 最新文件；

run_compute：区分"指定日期缺失"与"目录为空"，报错信息带 --date 和补救命令；

MODULE_INFO.known_pitfalls 补一条。

03_spot_features.py → v0.3.2：

SCRIPT_VERSION 与 MODULE_INFO["version"] 统一为 0.3.2；

locate_indicators：去掉 globs[-1] fallback，指定日期但文件不存在 → 返回 None；

run()：indicators 缺失时报清晰错误，不再静默；

run()：merged 新增 script_version / run_time 两列。

06_report.py → v0.4.3：

run()：today.empty 时报错，不再 today = df.copy() 全量兜底；

新增 _read_latest_report_date()：解析 最新日报.md 首行的 YYYYMMDD；

新增 _write_latest_with_guard()：只有 data_date >= existing_date 时才覆盖 最新日报.md；

import re。

验证：手动跑 11-06 → 11-09 → 再跑 11-06，最新日报.md 应停在 11-09（不回退到 11-06）。

v0.7.2（2026-11-09）— run_all.py v1.1
问题：extract_date(files) 取第一个匹配日期的文件名，sorted() 保证 20261106 排在 20261109 前面 → 一键脚本永远跑 raw 里最早的一天。

修复：

extract_date：改为 dates[-1]（取最大日期）；

新增 extract_all_dates(files)：返回 raw 中所有日期（升序去重），启动时打印；

新增 --all-pending 参数：扫 features_history.parquet 已处理日期，自动补齐 raw 中未处理的天；

run_one_date(data_date, scripts, log_file) 抽出，支持多日期循环。

验证：raw 中同时有 20261106 和 20261109 时，启动头显示 [OK] 数据日期: 20261109。

v0.7.1（2026-11-09）— 00_validate.py v0.2.3
问题：一键运行到 [1/7] 即崩，两次 KeyError：

KeyError: 'spot_price' — _adapt_option_df 中 spot_price 列仅在 underlying_code 存在时才创建；

KeyError: 'underlying_code' — underlying_code 推断失败时返回的 df 缺该列。

根因：data/raw 中混放 20261106 与 20261109 两套文件，run_validation 未按日期过滤。

修复（00_validate.py v0.2.1 → v0.2.3）：

_adapt_option_df 开头无条件保证 underlying_code（None）和 spot_price（NaN）两列存在；

推断失败时打印实际列名 + 文件名 + 名称样例；

run_validation 按 data_date 过滤 all_files；

run_validation 排除所有现货池文件（不只第一个）；

_read_spot_map 扩充现货池列名候选。

验证：00 从崩溃到 校验通过，history 从 22 行涨到 44 行。

v0.7（2026-11-09）— SYSTEM_MAP 闭环
新增：

MODULE_INFO 协议：每个脚本顶部声明 name / version / inputs / outputs / key_functions / known_pitfalls / preserved_features（06 特有 anchors_a / anchors_b）；

update_map.py：exec 安全执行（types.ModuleType + 临时 sys.modules 注册）；MANUAL_START/AUTO_START 两区隔离；extract_manual 防御嵌套；

run_all.py 主流程末尾自动调 update_map.sync()。

已知坑：见 SYSTEM_MAP.md 人工区。

v0.6（2026-11-09）— 上帝视角 Phase 1 + B区代理传导力
06_report.py：

A 区新增三节：**近忧（近月）**、**远虑（远月）**、**伏笔（背离）**；

A 区天气解读扩展为 6 层：当前天气 / 近忧 / 远虑 / 伏笔 / 中期 / 持续性；

B 区天气解读：当前天气 + 持续性 + 代理传导（带"未验证"标记）。

03_spot_features.py：

compute_b_proxy_features：B 区 17 个标的，硬编码 PROXY_WEIGHTS，加权 Gamma/Wall/Skew/PCR 四维；

compute_proxy_conduction：输出 proxy_n / proxy_weights / proxy_gamma_env / proxy_wall_state / proxy_skew / proxy_pcr / proxy_strength / proxy_direction / proxy_confidence；

NO_PROXY_CODES = {"518880"}：黄金不适用权益代理。

v0.5（2026-11-08）— 07 评分表
07_scorecard.py：4 个独立评分维度，每个做 T+5 验证 + cumulative 累计。

维度	判断	验证
score_direction	direction_tag（偏强/偏弱/中性）	未来 5 日收益方向
score_wall	wall_state（钉区间/破PutWall/破CallWall）	未来 5 日是否测试/跌破/维持
score_gex	gex_std 符号	未来 5 日已实现波动 vs 过去 20 日中位数
score_momentum	momentum_decay 符号	未来 5 日收益是否与 T 日 5 日动量同向
前提：至少 6 天数据（T+1 到 T+5），不足输出 status 占位；样本 < 20 时命中率不可信。

v0.4（2026-11-08）— 04 变化率 5 字段
04_percentile.py 新增 5 个变化率 + 4 个持续性字段：

变化率：

dist_put_chg_5d / dist_call_chg_5d：距 Put/Call Wall 变化（5 日 diff）

gex_std_chg_5d：GEX_std 变化（5 日 diff）

volratio_trend：今日量比 / 5 日均量比

momentum_decay：5 日涨幅 - 20 日涨幅/4

持续性：

dist_nearest_wall_pct：距最近墙百分比

near_wall_flag：距墙 <1% 且 钉区间 时为 1

wall_test_count_5d / wall_test_count_20d：5 日 / 20 日贴墙次数

分位：PCT_FEATURES 18 个特征 × 3 窗口（60/120/252），MAIN_WINDOW=252，MIN_SAMPLE=60 标 cold_start。

v0.3（2026-11-08）— 06 日报 + 天气解读
06_report.py：

A 区：按标的展示"当前天气 / 近忧 / 远虑 / 伏笔 / 中期 / 持续性"；

weather_commentary 把量比映射为"风"（风明显增大 / 风略增 / 风很小 / 风偏小 / 风力正常），把 direction_tag 映射为"天"（晴 / 晴但不够扎实 / 多云 / 阴但雨不大 / 阴）；

输出双写：reports/daily_report_{date}.md + 最新日报.md；

使用绝对路径 PROJECT_ROOT/reports。

v0.2（2026-11-08）— 05 验证框架
05_validate_leadlag.py 4 种检验：

方法	函数	样本门槛
分组 t 检验 + Spearman	group_test	60 天
OLS + 市场控制变量	regression_test	120 天
Wall 事件研究	event_study	60 天
滚动 IC（Walk-forward）	walk_forward	200 天
build_targets：T+1 到 T+h 收盘价，不含 T 日，避免未来函数；

MARKET_CODE = "510500"：回归控制变量市场基准（硬编码）；

HORIZONS = [5, 20]：5 日 / 20 日验证窗口；

样本不足友好跳过（退出码 0）。

v0.1（2026-11-08）— 00/02/03/04 链路跑通
00_validate.py（v0.2.1 起点）：

读通达信 .xls（xlrd + 制表符文本 fallback）/ .xlsx / .csv；

中文列名映射（COLUMN_ALIASES）；

代码清洗（="10011425" → 10011425）；

类型映射（认购/认沽 → CALL/PUT）；

标的推断（PREFIX_MAP 长前缀优先）；

现货价补充（_read_spot_map）；

校验：schema / 空值率 / 重复合约（去重不阻断）/ 行权价 / IV / OI / 合约单位 / 未来函数 / 快照时间；

主动剔除 EXPECTED_EXCLUDE = {"588080", "159919", "159922", "159901"}。

02_compute_indicators.py（v0.3.1 起点）：

_compute_gex：Black-Scholes Gamma + OI + 合约乘数 + spot²，Put 取负；半衰期 10 天加权；保留 gex_raw 和 gex 两列；

_compute_surface_matrix：4 维聚合；

_compute_iv_skew：OTM Put IV - OTM Call IV；

_compute_iv_term_structure：ATM IV vs DTE；

_aggregate_walls：Call/Put Wall 按 gex_abs 排名；

_classify_expiry_bucket / _classify_moneyness_bucket；

DTE 用日历日/365。

03_spot_features.py（v0.3.0 起点）：

aggregate_option_features：按标的聚合 near/mid/far 三档 ATM IV / Skew / PCR / GEX / Wall / OI 占比；

compute_divergence：term_slope_iv / term_slope_skew / term_slope_pcr / term_slope_gex + 4 种背离模式 + 判定 + 远月质量；

direction_score：5 维（ret20 / ret5 / mainnet / ma5dist / updays）加权，范围 -5 到 +5；

merge_features：现货 + 期权特征合并；

append_history：按 (date, code) 去重追加。

04_percentile.py（v0.2.0 起点）：见 v0.4。

详细记录（06_report.py 局部版本，v0.4.6 → v0.4.10）
这五个版本是 06 的局部版本，不是系统版本。对应系统 v0.9.3 之后的展示层调整，全部在 2026-11-10 完成。

06 v0.4.10（2026-11-10）— 最新日报改完整版，一句话结论移到末尾
问题：v0.4.8 把 最新日报.md 改成速览版，只看一句话看不到细节；完整版又没有一句话总结，读完 20 行数字不知道“所以呢”。

根因：速览版和完整版分离过度，用户要的是“打开就是完整版，但每个标的末尾有一句话总结”。

修复（06_report.py v0.4.9 → v0.4.10）：

最新日报.md 直接写完整版，不再写速览版；

一句话结论从每个标的标题下移到末尾（天气解读之后）；

build_brief_section 不再调用（函数保留）；

run() 只写一次 content，reports/ 和 最新日报.md 内容完全一致；

日报头新增一行“每个标的末尾的‘一句话’是整段解读；有事的再往上翻数字”。

不改：天气解读六层结构、术语速查附录、interpret_row 措辞；00–05、07 不动。

验证：

bash
cd scripts
python code/06_report.py --date 20261110
打开 最新日报.md，A 区第一个标的末尾应看到 > **一句话**：短期中性（方向不明）；近月贴着Put墙（下沿支撑位，守住=继续震荡，跌破=加速下跌）；...。

回退：替换回 v0.4.9 即可；数据无影响。

06 v0.4.9（2026-11-10）— interpret_row 状态词加“含义/该关注”
问题：用户反馈“知道 Put 墙是啥，但‘价格贴近 Put 墙’对标的意味着什么？上涨？下跌？震荡？长期摸底？”——v0.4.8 的 interpret_row 只写了“近月贴着Put墙，Put侧有压力”，没说“这意味着什么”。

根因：术语翻译只翻译了“定义”，没翻译“含义/该关注什么”。用户要的是后者。

修复（06_report.py v0.4.8 → v0.4.9）：

interpret_row 的每个状态词后加括号，写“这意味着什么/该关注什么”；

钉区间贴 Put 墙 → “下沿支撑位，守住=继续震荡，跌破=加速下跌”；

钉区间贴 Call 墙 → “上沿阻力位，突破=加速上涨，不破=回落”；

钉区间不贴墙 → “箱体中间，等突破”；

破 Put 墙 → “下跌可能加速，不是抄底信号”；

破 Call 墙 → “上涨可能加速，注意波动放大”；

正 GEX → “箱体震荡概率高，趋势延续性差”；

负 GEX → “放大波动，趋势延续性强”；

方向标签 → “短期偏强（方向偏多）”“短期中性（方向不明）”等；

B区代理 → “大盘做市商正Gamma（压波动，行业走自身逻辑）”等；

术语速查表新增“这意味着什么/该关注什么”列。

不改：只改 interpret_row 一个函数；其他函数、其他脚本不动；天气解读六层结构不变。

验证：

bash
cd scripts
python code/06_report.py --date 20261110
打开 最新日报.md，A 区第一个标的末尾一句话应包含“下沿支撑位，守住=继续震荡，跌破=加速下跌”这类含义。

回退：替换回 v0.4.8 即可；数据无影响。

06 v0.4.8（2026-11-10）— 速览版 + 完整版分离
问题：用户反馈“22 个标的、每个 20+ 行数字，看完不知道先看哪、哪些可以忽略”。术语翻译只治标，真正问题是“信息太多，没有结论”。

根因：日报是“原始观察数据 + 术语括号”，不是“先给结论、再给细节”。

修复（06_report.py v0.4.7 → v0.4.8）：

新增 interpret_row(r, is_a_zone)：把一行关键字段翻译成 2-5 句人话；

新增 build_brief_section(df, lines)：速览版只列每个标的一句话结论；

最新日报.md 改为速览版；reports/daily_report_{date}.md 保留完整版；

完整版每个标的一开头也加一句话结论（> **一句话**：...）；

完整版开头也放一份速览，方便一屏扫完。

不改：天气解读六层结构、术语括号、术语速查附录；00–05、07 不动。

验证：

bash
cd scripts
python code/06_report.py --date 20261110
终端输出：

text
[OK] 完整版 -> ...\reports\daily_report_20261110.md
[OK] 速览版 -> ...\最新日报.md
回退：替换回 v0.4.7 即可；数据无影响。

06 v0.4.7（2026-11-10）— 正文术语加短括号解释
问题：用户反馈“ATM IV、Skew、PCR、GEX、Wall 这些术语还是看不懂”。v0.4.6 只把“晴/多云/阴”换成大白话，但正文里的金融术语一个都没动。

根因：v0.4.6 只改了 weather_commentary 的天气词，没改 build_a_section / build_b_section 里的术语行。

修复（06_report.py v0.4.6 → v0.4.7）：

build_a_section / build_b_section 在最关键术语后加短括号解释；

近月/远月 ATM IV 后加“（平值预期波动）”；

Skew 后加“（防跌险贵多少）”；

PCR 后加“（看跌÷看涨）”；

GEX 后加“（对冲盘，正=压波动）”；

量比后加“（今天比平时热闹多少）”；

主力净比后加“（大资金进还是出）”；

方向分后加“（5个现货指标打分）”；

OI 占比后加“（持仓占比）”；

质量 low 后加“（low=远月持仓少，仅参考）”；

日报末尾新增“术语速查”附录，16 行表格；

天气解读那节不加括号（本身已是解释）。

不改：天气解读六层结构、term_style 逻辑；00–05、07 不动。

验证：

bash
cd scripts
python code/06_report.py --date 20261110
打开 最新日报.md，A 区第一个标的的“近忧（近月）”行应变成：

text
- 近月ATM IV 0.3837（平值预期波动） | Skew 0.06（防跌险贵多少） | PCR 0.57（看跌÷看涨）
末尾应有“术语速查”表。

回退：替换回 v0.4.6 即可；数据无影响。

06 v0.4.6（2026-11-10）— 术语展示可配置
问题：日报里“晴/多云/阴/风很大”对不熟悉天气比喻的读者不直观。

根因：weather_commentary 硬编码天气词，没有“大白话”选项。

修复（06_report.py v0.4.5 → v0.4.6）：

config/settings.json 的 display 加 "term_style": "weather"；

新增 _map_sky(tag)：返回 (天气词, 大白话词)，大白话直接用 tag 原值；

新增 _map_wind(vol)：返回 (天气词, 大白话词)，如 ("风很小", "明显缩量")；

新增 _compose_term(weather_word, plain_word)：按 _TERM_STYLE 组合；

weather_commentary 的 current 构造改用这三个；

日报头新增“术语风格”行；

term_style 非法值回退 weather。

不改：“天气解读”“当前天气”标题保留，anchors_a / anchors_b 不破；near / far / diver / mid / persist 内容不变；00–05、07 不动。

验证：

bash
cd scripts
python -m pytest -q
python code/06_report.py --date 20261109
默认 weather 下日报与 v0.4.5 一致；改 plain 后“当前天气”变“偏强，量比0.47，明显缩量”。

回退：term_style 改回 "weather" 或删掉该行，重跑 06。

2026-11-11 排障记录（今日实际踩坑）
以下四条是 2026-11-10 落地四期后，11-11 实际跑系统时遇到的报错，均已修复。记入 CHANGELOG 防止未来重踩。

排障 1：peek.py relative_to 崩溃
现象：运行 查看数据.bat，找到 26 个 parquet 文件后崩：

text
ValueError: 'D:\...\scripts\data\features\features_derived_history.parquet' is not in the subpath of 'D:\...\scripts\code'
根因：peek.py 的 BASE = Path(__file__).resolve().parent（即 scripts/code/），但 DATA_DIR = BASE.parent / "data"（即 scripts/data/），展示时 f.relative_to(BASE) 拿 scripts/data/... 去相对 scripts/code/，不在子路径里。以前 data/ 下只有少量 parquet，没触发；三期新增 features_derived_history.parquet 后第一次走到这行。

修复（peek.py v1.0.1）：

新增 SCRIPT_DIR / PROJECT_ROOT / DATA_DIR，BASE = PROJECT_ROOT 兼容旧名；

展示改用 _display_path(p)，内部 relative_to(PROJECT_ROOT)，失败回退绝对路径；

main() 相对路径解析改为先 PROJECT_ROOT / f，再 SCRIPT_DIR / f 兜底。

验证：

powershell
cd scripts
python code\peek.py
正常列出 26 个文件，路径形如 data/features/features_derived_history.parquet，不再崩。

排障 2：common/paths.py 缺 DEFAULT_CONFIG_FILE
现象：

text
ImportError: cannot import name 'DEFAULT_CONFIG_FILE' from 'common.paths'
根因：code/common/paths.py 是旧版/半成品，只有 COMMON_DIR / CODE_DIR / PROJECT_ROOT，没有 CONFIG_DIR / DEFAULT_CONFIG_FILE。

修复（common/paths.py 完整替换）：

python
from pathlib import Path
COMMON_DIR = Path(__file__).resolve().parent
CODE_DIR = COMMON_DIR.parent
PROJECT_ROOT = CODE_DIR.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_CONFIG_FILE = CONFIG_DIR / "settings.json"
验证：

powershell
python -c "import sys; sys.path.insert(0,'code'); import common.paths as p; print(p.DEFAULT_CONFIG_FILE)"
输出 ...\scripts\config\settings.json。

排障 3：common/config.py 缺 load_settings
现象：

text
ImportError: cannot import name 'load_settings' from 'common.config'
根因：code/common/config.py 是旧版/半成品，没有 load_settings 函数。

修复（common/config.py 完整替换）：

补 DEFAULT_SETTINGS（完整四期版，含 display.term_style、scorecard.use_gex_std_v2、paths.derived_history）；

补 _deep_update；

补 load_settings(path=None)：带 try/except，配置损坏时回默认值并打印 [警告]。

验证：

powershell
python -c "import sys; sys.path.insert(0,'code'); from common.config import load_settings; print(load_settings()['display'])"
输出 {'use_direction_v2': False, 'term_style': 'weather'}。

排障 4：config/settings.json JSON 语法错
现象：

text
[警告] 读配置失败，使用默认值: ...\config\settings.json (Expecting ',' delimiter: line 29 column 5 (char 668))
{'use_direction_v2': False, 'term_style': 'weather'}
配置读失败，回退默认值，term_style 改 plain 不生效。

根因：手动编辑 settings.json 时漏了逗号（第 29 行附近），JSON 解析失败，load_settings 整份回退 DEFAULT_SETTINGS。

修复：

settings.json 整文件替换为四期完整版（已校验语法）；

建议改 JSON 后复制全文到 json.cn 校验，绿色通过再保存。

验证：

powershell
python -c "import sys; sys.path.insert(0,'code'); from common.config import load_settings; print(load_settings()['display'])"
没有 [警告]，直接输出 {'use_direction_v2': False, 'term_style': 'weather'}。

决策记录：五期 / 六期不做
背景：五期（04 交易日历重采样 / 06 双方向标签对比 / 07 双 GEX 评分 / config_schema）和六期（06 展示 *_cal、07 用 momentum_decay_cal 评分、04 改用交易所官方日历、07 双 GEX 显著性检验）代码已设计，但决定不做。

理由：

数据只有 3 天，*_cal 列与旧列数值完全相同，对比无信息量；

07 双 GEX 评分需要 6 天才能出，现在两个 sheet 都是占位；

06 双方向对比在旧 history 行 v2 列为 NaN 时满屏 v2 —；

04 改用交易所官方日历需要接 AKShare 或第三方库，引入网络依赖，反而降低稳定性；当前并集日历与真实日历在 3 天数据下完全一致；

五期/六期解决的是“数据积累到 60+ 天后才暴露的问题”，现在提前做等于为不存在的需求写代码。

触发条件（满足再回来做）：

数据 6+ 天：可做 07 双 GEX 对比（五期第 3 项）；

数据 20+ 天：可做 04 *_cal 列（五期第 1 项），先看 span_5d_days 分布再决定；

发现某天某 code 缺日导致 06/07 判断出错：优先做 04 *_cal 列，并考虑接 AKShare；

配置项多到 3 区块以上、10 开关以上：做 config_schema（五期第 4 项）；

数据 60+ 天、05 能出统计结论：可做 06/07 新旧口径对比分析。

结论：四期落地即止。五期/六期代码不写，等触发条件满足再写，避免现在写了以后又要改。

数据积累进度
日期	交易日	备注
2026-11-06	1	通达信导出，文件名 20261109 实为 11-06 数据，已改名
2026-11-09	2	通达信导出，深圳文件重复率 35.75%（原始文件本身重复，去重后正常）
2026-11-10	3	通达信导出，06 已跑至 v0.4.10（完整版 + 末尾一句话）
目标：第 6 天 07 出评分，第 60 天 05 出验证，第 252 天分位可信。

待办清单
P0：数据积累
□ 每天收盘后跑一键运行（run_all.py v1.1 已支持 --all-pending 补漏）
□ 下载后确认文件名是真实交易日
□ 周末不跑
□ 累积到第 6 天看 07 评分
□ 累积到第 60 天看 05 验证
□ 累积到第 252 天看分位
P1：Phase 2（第6天可做）
□ 04 加近远月分开的变化率（near_dist_put_chg_5d / far_dist_put_chg_5d 等）
□ 06 远虑/伏笔用上这些变化率
P1.5：B区代理传导力验证（先证存在，再证前瞻，再证准确）
背景：B区 proxy_gamma_env / proxy_wall_state / proxy_skew / proxy_pcr 已在 03 计算、06 展示，但均为旁证，未进 direction_score。PROXY_WEIGHTS 为硬编码主观权重，未验证。在验证通过前，代理字段只展示、不参与方向分计算。

验证顺序（不可跳步）：

存在性：代理字段与 B区自身未来收益/波动是否相关；

前瞻性：相关是否领先于收益，而非同期；

准确性：方向/阈值是否稳定，是否可跨窗口复现。

待验证假设：

□ H1（存在性·方向）：proxy_gamma_score 符号与 B区 fwd_ret_5d 方向相关
检验：按 proxy_gamma_score > 0 / < 0 分组，比较 B区 fwd_ret_5d 均值差，Welch t 检验

门槛：每组 n≥20（约 40+ 交易日）；p<0.05 且均值差方向符合预期（正 Gamma 组收益不低于负 Gamma 组）

依赖：05 需新增 B区检验路径（当前 run() 仅 has_option==1）

状态：未开始，样本不足

□ H2（存在性·波动）：proxy_wall_state 与 B区 fwd_vol_5d 相关
检验：按 proxy_wall_state（钉区间 / 偏上方破位 / 偏下方破位）分组，比较 B区 fwd_vol_5d 均值

门槛：每组 n≥20；p<0.05；破位组波动高于钉区间组

依赖：同 H1

状态：未开始，样本不足

□ H3（前瞻性·单调）：proxy_skew / proxy_pcr 与 B区 fwd_ret_5d 单调相关
检验：05 group_test 5 分组，Spearman 秩相关

门槛：n≥60 交易日；|Spearman|≥0.8 且 p<0.05

依赖：05 group_test 需支持 B区子集

状态：未开始，样本不足

□ H4（准确性·稳定性）：H1–H3 显著项在 walk-forward 下 IC 稳定
检验：05 walk_forward，窗口 W=120 / V=20 / step=20

门槛：n≥200 交易日；ic_valid_mean 与 ic_train_mean 同号，且 ic_valid_std<0.15

依赖：H1–H3 至少一项通过

状态：未开始，样本不足

验证通过后的融合方案（暂不实施）：

若 H1 通过：direction_score 增加一项 proxy_gamma_score 符号，权重待定（建议 0.5，需敏感性测试）；

若 H2 通过：direction_tag 增加波动维度标签，不改变方向分；

若 H3 通过：proxy_skew / proxy_pcr 进 04 分位池，作为独立特征；

若 H4 未通过：不融合，代理保持旁证，PROXY_WEIGHTS 标注“未验证·不可用于信号”。

当前状态（2026-11-11）：

数据：3 个交易日（2026-11-06 / 11-09 / 11-10），22 标的；

H1–H4 均未开始，样本量不足；

05 当前不验 B区，需先补 B区检验路径；

proxy_* 字段已落盘 features_history.parquet，可直接用于验证，无需重跑 03。

风险与约束：

A区链（自身期权→自身现货）显著不代表 B区链（代理期权→行业现货）显著，两条链必须独立验证，禁止外推；

PROXY_WEIGHTS 为主观硬编码，验证通过前不得写入 direction_score，避免污染可解释性；

融合后新旧 direction_score 不可比，需按 script_version 过滤或新增列，禁止覆盖旧列；

代理仅取 near_*（近月），未取 far_*；时间尺度匹配是假设，需在 H1–H3 中一并检验，不通过则考虑换 far_* 或加权。

触发条件：

40 天：H1/H2 粗看（不要求显著，只记录均值差方向）；

60 天：H1/H2 做 t 检验，H3 进 05 group_test；

120 天：H4 walk-forward；

任一阶段不通过，暂停后续，记录原因，不强行融合。

P2：Phase 3（第60天可做）
□ 04 加近远月分开的分位
□ 02 加 25D/10D delta 分档
□ 背离阈值分位化
□ 价值衡量体系（赔率/期望/仓位）
P3：Phase 4（第252天可做）
□ 08_analog.py 类比层
□ 远月质量历史验证
P4：更远（500天+）
□ 回测框架、组合层、执行层、监控层
数据增长风险改进（v0.8.0 已完成 3/4）
☑ 修 02/03 的静默 fallback（指定 date 但文件缺失时抛错，不用 candidates[-1]）→ v0.8.0 完成
☑ 修 06 的 最新日报.md 倒退（加日期守卫，只有 data_date >= 当前最新 才覆盖）→ v0.8.0 完成
☑ 给 features_history.parquet 加溯源列（script_version / run_time）→ v0.8.0 完成
□ 每年归档 data/archive/{year}/，主目录保留最近 60 天


## 本版修复清单

| 项 | 状态 |
|---|---|
| 删除「已知未做」6 条（与 P1–P4 重复） | ✅ |
| 补回「维护方式」整节 | ✅ |
| P1.5 背景自引用 `见 CHANGELOG「P1.5」` → 删掉（下文即 H1–H4） | ✅ |
| v0.9.3「回滚」补 06 局部版本说明 | ✅ |
| 全文件 `#` / `##` / `###` 标题恢复 | ✅ |
| 所有代码块 ` ```bash ` / ` ```text ` / ` ```python ` 正确闭合 | ✅ |
| 表格 `\|` 语法恢复 | ✅ |
| 列表 `-` / `- [ ]` / `- [x]` 恢复 | ✅ |
| 加粗 `** **` 恢复 | ✅ |
| 项目结构改用 ` ```text ` 代码块，避免缩进被吃 | ✅ |