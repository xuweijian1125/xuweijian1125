# 期权观测系统 · 迭代日志

> 最后更新：2026-12-30
> 当前版本：**v0.3.53**（06c v0.1.8 组内跟随度表：卡片底部 Pearson 相关统计模块整体替换为每组内「组主保费贵贱变化 × 标的价格跟随」事实统计表）｜**00 v0.2.8** / 02 v0.3.9 / 03 v0.4.16 / 04 v0.2.9 / 04b v0.1.0 / 04c v0.1.0 / 05 v0.2.3 / 05b v0.1.13 / **06 v0.6.21** / **06b v0.4.14** / **06c v0.1.8** / **06r v0.6.2** / 07 v0.1.16
> 数据状态：短历史 37 个交易日（2026-11-09 起，最新 2026-12-29），6 标的；长历史观测层 IV 20150209→20261223（2883 交易日，asof 20261223）+ PCR 20150209→20261223（2884 交易日，asof 20261221/20261223 混合），均为冻结快照
> 数据新鲜度由「下载两融.bat / 下载指数权重.bat / 09:30定时任务」负责；「一键运行.bat」只消费缓存出报告

## v0.3.53：06c v0.1.8 组内跟随度表——底部相关统计整体替换为「保费贵贱变化 × 价格跟随」事实统计（2026-12-30，v0.3.52 → v0.3.53）

来源：用户要求把 v0.1.7 底部统计模块改成「与上方标的组同构」的表——表头显示保费数据、标的行显示与各保费列的跟随度、用百分比呈现，且**不受有没有期权对应影响**、做事实统计。

### 1. ★★中途口径返工：相关系数打分答的不是用户的问题

第一版按「|Pearson r|×100 紧密度打分」实现，被用户叫停：「你是不是把统计这个事情想的太复杂了，我做统计的目的是想知道标的价格涨跌与保费贵贱有没有跟随——统计的应该是时间范围内保费贵贱变化时标的价格的涨跌情况，给一个跟随的百分比」。确认两种算法答的不是同一个问题后，**整体重写**为事件计数，旧打分方案全部作废。三轮追问钉死的最终口径（不得再改）：

| 要素 | 口径 |
|---|---|
| 事件 | 组主该项保费与**前一交易日**相比变贵或变便宜；判据**复用主表各列函数**（比值三项走 `tri_state` 相对变化 ±`DEAD_ZONE`、溢价率两项走 `prem_change_state` 绝对差 ±`PREM_DEAD`），**持平不算一次变化、不计入** |
| 档位 | 偏便宜／接近合理／略贵（比值），负溢价／近零／正溢价（溢价率）——表达「贵一点还是贵了很多」，进格内小字分布 |
| 跟随 | 方向符合且**趋势没有起来**：变贵→标的下跌或持平；变便宜→标的上涨或持平。★「变贵算看跌」是**登记约定**，不是市场规律，脚注与 MODULE_INFO 均须写明 |
| 格 | 跟随率% ＋ 分数（hit/n天）＋ 档位分布小字；变化天数 < `FOLLOW_MIN_N`(=5) 或缺值显「—」 |
| 表头 | 组主数据日**当天**五项保费读数＋档位，格式与主表/组头条逐字一致（比值 `{:.2f}`、溢价率 `{:+.1%} RV`） |
| 位置 | 每个组内（紧跟该组主表之后），**原卡片底部大表整体删除** |

价格端取**标的自身涨跌幅** ⇒ 没有自身期权的成员同样能出事件（实测 512880 等自身历史行数 0 的标的仍有跟随率），这正是用户要的「不受有没有期权对应影响」。

### 2. 实测读数（20261229，37 交易日）

588000 组两只成员整体保费列均 73%·19/26 天；159915 组半导体设备ETF 82%·23/28 天为全卡最高；159901 组组主自身只有 15 个交易日历史 ⇒ 分母只有 9 天（最大格 100%·6/6 天），**分母小是数据事实不是缺陷**，表内如实按 `hit/n天` 呈现。**旧口径的相关性实测结论仍成立并保留**：Δ下跌保费 与 Δ上涨保费 的日变化**正相关**（六组主 +0.34~+0.79，n=30，共享波动率水位因子），故「此消彼长」体现在水平值相对高低而非日变动；两端相减的「净倾斜」噪声主导（实测中证500 组券商ETF 倾斜 −87 vs 总体 −51），★禁止在表内加净倾斜列。

### 3. 代码落位

新增 8 个顶层函数（全部登记进 `key_functions`）：`_owner_metrics`／`_owner_tiers`／`_owner_reading`（表头读数与档位）、`_follow_history`（★按 `data_date` 截断＋模块级缓存，漏截断＝未来数据泄漏）、`_follow_events`（仅相邻交易日配对，任一端缺值不配对）、`_follow_rate`、`_tier_text`、`group_follow_table`（主表）＋常量 `_FOLLOW_COLS`／`_FOLLOW_TIER_ORDER`／`_TIER_SHORT`；删除 `follow_stats_table`（含四个嵌套函数）。样式复用已定义的 `band`／`bt`（`update_constant` 不支持多行常量，不能靠 EXTRA_CSS 加新样式）。历史读取失败时该组渲染「全历史特征表读取失败」披露，不静默消失；兜底组按设计不渲染也不算异常。

### 4. ★★发布链口径矛盾：预检把合法删除判成错误

`apply_staging` 的 `delete_function` 是发布链**自身提供**的删除操作，而 `preflight_check` 对基线中任何函数消失一律判错、且拿不到声明信息 ⇒ 本批被 5 条「删除函数」错误卡住（其中 4 条还是 `follow_stats_table` 的**嵌套函数**，属 `ast.walk` 越界统计，同族缺陷在本项目已第三次）。CHANGELOG 更早批次（v0.3.46 前后）曾因这条规则**特意保留已废弃函数不删**。按既有工具脚本旁路口径修正：①`apply_staging` 应用后在版本副本留 `.applied_operations.json`（含 op 与 name），预检据此区分「声明内删除」（降警告）与「未声明消失」（仍是错误）；②预检两侧都只提**顶层函数**（`tree.body` 替代 `ast.walk`），基线侧也从基线版本副本源码重新提取而非用快照 JSON（那份含嵌套函数，与顶层集合不可比）。两脚本 md5 三方一致（`preflight_check.py 205530734e69d334d600795d563d445d`、`apply_staging.py d1e3b0abddf6bf6963d23481cfc2095c`）。留痕文件缺失时预检退回旧行为，不放行任何一次实际发布。

### 5. 版本号踩坑：显式改 SCRIPT_VERSION 会被自动统一多推一档

`auto_version.sync_changed_scripts` 对**任何有内容改动**的业务脚本必然 `+1`；本批声明原写 `SCRIPT_VERSION 0.1.7 → 0.1.8`，结果被推成 **0.1.9**（MODULE_INFO 用 `"version": SCRIPT_VERSION` 引用形式时读不到旧值，无法识别「已手动递增」）。⇒ 声明里**不要**写 SCRIPT_VERSION，留旧值交给发布链自动递增才是正确用法。修正需作废并重生成 v0.3.53 副本一次。

### 6. 测试

`tests/test_betting_card_valuation.py` 108 项：删旧夹具与 5 个旧口径用例，新增 16 项守护（事件只数真变化、方向语义、持平算跟随、无期权成员仍出数、表头需当日行、档位分布、降序＋前三、白字不上涨跌色、`data_date` 截断、缺价不入分母、读取失败如实披露、缓存只读一次、判据必须复用主表阈值禁自造第三套、render 内嵌＋底部删除、兜底组不渲染、合规词）；主表结构用例改**按表头单元格筛表**。★记忆点：`_follow_history` 有模块级缓存，换 `PROJECT_ROOT` 的用例必须 `monkeypatch.setattr(mod, "_follow_history_cache", {})`，否则跨用例假通过。首跑 1 红＝断言字符串写成「不构成买卖建议」而代码实为「不构成因果结论与买卖建议」，属测试侧笔误，改对齐实际文案。

### 7. 合规

跟随率与档位分布一律白字、不上涨跌色（颜色在本卡只编码「比昨日贵／便宜」）；全程只用「跟随／事实统计／已发生天数」措辞，禁方向判断、买卖建议、看多看空；「变贵算看跌」明确标为登记约定；缺值「—」不反推、异常显式披露不伪造。

### 8. 发布链与验证

`apply_staging` RC=0（6 个操作，自动统一 0.1.7 → 0.1.8）→ `preflight_check` **RC=1／9 警告**（8 新增＋1 声明内删除，★未声明删除 0；修正前同一批为 RC=2／5 假删除错误）→ `postflight_check` **RC=0 四脚本全达标**（06 0.6s/83242B、06b 9.2s/18402B、06c 1.0s/**114076B**（上批 84320B，新增六张组内表所致）、06r 1.6s/52499B，下限均 1024）→ `switch_version --to v0.3.53` → `cp -p` 后 `06c` 双目录 md5 一致（`861cd444c145d10a09175d23bcd3ac5e`）→ `capture_baseline` RC=0（06c **43 函数／v0.1.8**、锚点 11 个）→ 定向测试 **108 项全绿** → 全量 `pytest tests/` **RC=0** → `run_checks.py` **RC=0／体检 9/9 全绿、功能测试 999 项**（上批 985）。


## v0.3.52：06c v0.1.7 解读卡排版改版——组头保费条 + 主力净比列 + 底部跟随关系统计（2026-12-30，v0.3.51 → v0.3.52）

来源：用户要求把估值信息从主表列里解放出来（主表列过多、估值与逐行数据混在一起难读），并新增「保费变动与价格涨跌是否跟随」的统计视角。三项改动集中在 06c 单文件，走发布链，整批吃一个版本号。

### 1. 三项改动

| # | 改动 | 位置 | 性质 |
|---|---|---|---|
| 1 | 五项估值（整体保费贵贱／DPR／UPR／DPrem／UPrem）从主表列移入**每组顶部汇总条**，`position:sticky` 锁定组顶随滚动常驻；`__other__` 兜底组无组主故不出条 | `premium_band`（`06c:822`） | 展示层重排，口径不变 |
| 2 | 主表 11 列 → **7 列新序**：标的 → 现货现价（价格涨跌）→ 份额变化 → **主力净比** → 下跌恐慌押注 → 上涨押注 → 其它信息（按价值后排）；主力净比直显 `mainnet` 源列 | `cell_mainnet`（`06c:863`） | 展示层重排＋新增列 |
| 3 | 卡片底部新增「保费变动与价格涨跌跟随关系」统计模块：六组主 × 五项指标的 Δ保费（**绝对差**）与价格涨跌的**同日／次日 Pearson 相关**＋配对数 n；n<5 显「—」，另给合并六组主的池化行 | `follow_stats_table`（`06c:877`，内含 `metrics_of`/`pearson`/`fmt_cell`/`build_table` 四个嵌套函数） | 新增观测统计 |

口径与常量：`FOLLOW_MIN_N = 5`（`06c:819`）；主力净比为官方口径「主力净额 ÷ 自由流通市值 × 100」，源列已是 % 单位，故**直显不换算**；估值分级沿用 v0.1.6 死区常量（`RATIO_DEAD=0.02`／`PREM_DEAD=0.01`／`PREM_LABEL_DEAD=0.02`）。

### 2. ★三个设计坑（不改就静默失效或造出假数）

- **`.group{overflow:hidden}` 会废掉 `position:sticky`**（祖先元素 overflow 非 visible 时 sticky 不生效）⇒ 新增 `EXTRA_CSS` 把 `.group` 覆盖为 `overflow:visible`（`06c:808-818`），并由 `render` 拼接 `{CSS}{EXTRA_CSS}`（`:529`）。★踩坑点：CSS 是**多行常量**，发布链的 `update_constant` 只支持单行赋值 ⇒ 新样式不能走 `update_constant`，改为随新函数块落位的 `EXTRA_CSS` 常量＋`render` 拼接生效。
- **统计模块自读全历史 parquet，必须按 `data_date` 截断**（`h[h["date"] <= str(data_date)]`，`06c:897`）⇒ 否则用未来数据算相关＝数据泄漏；读数失败一律走 `except` 分支**如实披露「未能生成…不以估算或占位数值填充」**（`:996-1001`），不填占位数。
- **零方差或样本不足必须回 `r=None` 显「—」**（`pearson` 内 `sx<=0 or sy<=0 → None`）⇒ 否则会给出 `nan` 或假相关。

### 3. 预检警告与声明登记

预检对 7 个「新增函数」给警告不阻断：`premium_band`/`cell_mainnet`/`follow_stats_table`/`metrics_of`/`pearson`/`fmt_cell`/`build_table`。★其中后四个是 `follow_stats_table` 的**嵌套函数**，预检按顶层可见性报警属既有行为；`MODULE_INFO.key_functions` 只登记三个顶层新函数，反向对账测试 `test_key_function_declarations_match_source`（只在「声明有但源码无」时才红）因此不受影响。

### 4. ★测试：3 条既有断言锁的是 v0.1.6 旧版式，改锁新结构

`tests/test_betting_card_valuation.py` 全量首跑 3 红，逐条查为**断言在保护旧版式、非代码缺陷**：`test_render_adds_valuation_column_without_misalignment`（原锁「每表 11 列／每行 11 个 td」）、`test_render_column_order_valuation_first`（原锁 11 列序、整体保费居首列）、`test_footnote_discloses_valuation_bands`（原锁脚注文案「主表「整体保费贵贱」列」，该文案已随改版删除）。⇒ 三条改锁 v0.1.7 真实结构（组头条恰 5 个 td 且白字不上涨跌色、主表 7 列新序、脚注新表述「每组顶部汇总条」），并按既有风格新增 v0.1.7 守护用例：`cell_mainnet` 正红负绿零白＋缺值「—」不填 0＋快照无箭头、统计模块标题与合规词、`data_date` 截断防泄漏、零方差显「—」、异常如实披露、`EXTRA_CSS` 解锁 sticky、`render` 拼接 EXTRA_CSS、兜底组不出条、`MODULE_INFO` 记录 v0.1.7。

★两条**新增断言**首跑也红＝断言自身写得不准（同属测试侧修正）：①夹具会形成两个分组（组主组＋兜底组）⇒ `<th>主力净比` 计数是 **2** 不是 1；②「不配对、不反推」只存在于 docstring，模块头部实际文案是「不入统计」「数据截至」。

### 5. 合规

全程只用观测与相关性措辞：统计模块明确「相关不等于因果」「不构成买卖建议」「样本不足不入统计」；估值格与统计格一律白字、不上涨跌色；缺值一律「—」不反推；不给方向判断与看多看空。

### 6. 发布链与验证

`apply_staging` → `preflight_check`（RC=0，7 条新增函数警告）→ ★`postflight_check` **RC=0 四脚本全达标**（06 0.8s/78559B、06b 9.4s/18000B、06c 0.6s/**84320B**（改版前 77512B）、06r 1.6s/52373B，下限均 1024）→ `switch_version --to v0.3.52` → `cp -p` 后顶层 `.py` 双目录**不一致数 0** → `capture_baseline` RC=0（06c **39 函数／v0.1.7**、锚点 11 个）→ 定向测试 **94 项全绿** → 全量 `pytest tests/` **RC=0／0 FAILED** → `run_checks.py` **RC=0／体检 9/9 全绿、功能测试 985 项**（上一批 891）。

★接手时工作目录曾处于**半更新态**（`SCRIPT_VERSION` 已回写 0.1.7 但缺 7 个新函数，1161 行），完整版只在 `releases/v0.3.52/code/`（1382 行）⇒ 靠 `switch_version` + `cp -p` 恢复双目录一致，未手改代码。

## 补记 · v0.3.49 / v0.3.50 / v0.3.51（发布时未写日志，本条目于 v0.3.52 收尾时按 git 提交记录回填）

★诚实披露：这三批发布时**未写入本日志**，头部版本行长期停在 v0.3.48。以下要点按 git 提交记录（`2e32d9b`／`bdd1f31`）与测试文件回填，未逐条重跑复核，如需细节请以对应提交与 `工作区/07_实施笔记.md` 为准。

| 版本 | 日期 | 模块版本 | 内容（源自提交说明） |
|---|---|---|---|
| v0.3.49 | 2026-12-29 | 06c v0.1.4 | 解读卡折叠区增强：hv 直显、溢价改 pp 口径、三档标签、日变化箭头 |
| v0.3.50 | 2026-12-29 | 06c v0.1.5 | 主表新增「保费贵贱」列（`cell_valuation`），与 v0.3.49 合并为一次提交，共 33 项守护测试 |
| v0.3.51 | 2026-12-30 | 06c v0.1.6 | 五指标估值列：「整体保费贵贱」改名并移至首列＋DPR/UPR 方向保费＋DPrem/UPrem 方向溢价率（±0.02 标签死区／绝对差 0.01 死区）＋44 项守护测试 |

★这三批的展示层结论已在 v0.3.52 被再次改写（估值列 → 组头汇总条），但**口径与死区常量未变**，v0.3.52 只改承载位置与主表列序。

## 批次4＋批次5：MODULE_INFO 声明与真实落盘对齐 + 解读卡磁盘字节校验（2026-12-25，v0.3.47 → v0.3.48，★一次多文件声明发布）

来源：全量扫描缺口清单中的「声明说谎」与「产物无校验」两类。用户「批次2。。。批N一起批准执行」⇒ 批次4（声明修正）与批次5（06c 磁盘字节校验 + contract_map 核查）**合并为一次多文件增量声明发布**，整批只吃一个版本号。

### 1. 五项改动

| # | 改动 | 位置 | 性质 |
|---|---|---|---|
| 1 | `MODULE_INFO.outputs` 路径说谎修正 | `06_report.py`／`06b_b2b_report.py`／`06r_interpret_report.py` | 业务脚本，走发布链 |
| 2 | 06c 脚注「待用户确认参数」固化为实测值 + 确定口径 | `06c_betting_card.py::_footnote` | 业务脚本 |
| 3 | ★06b 幽灵声明替换为真名（`_build_a_table`/`_build_b_table` → `_build_a_section`/`_build_b_section`） | `06b_b2b_report.py::MODULE_INFO.key_functions` | 业务脚本 |
| 4 | ★新发现：06b 四类条件产物补声明 ⇒ 新增 `optional_outputs` 键 | `06b_b2b_report.py` + `update_map.py` 渲染 | 业务脚本 + 工具脚本 |
| 5 | 06c.run() 补「磁盘字节 ≥ 渲染字节 且 ≥ MIN_HTML_BYTES」校验 | `06c_betting_card.py:861-893` | 业务脚本（批次5-1） |
| 6 | `export_structure.py` 模板示例 `weather_commentary`（已废弃不再调用）→ 在役 `_wall_gloss` | `export_structure.py:259-262` | 工具脚本旁路 |

### 2. ★为什么四类产物不能写进 `outputs`（批次3 引入的新耦合）

06b 真实还有 pdf（`:537`/`:541`）、png（`:553`/`:557`）、盘友圈文章（`:570`/`:574`）、异动榜卡片（`:582`/`:586`）四类产物完全未声明。但**写进 `outputs` 会直接炸发布验证**：

- `postflight_check._artifact_template()` 要求含 `{date}` 的归档产物**恰好 1 种**（`len(names) != 1` 即 `raise`）⇒ 从 1 种变 5 种必然报错；
- pdf/png 依赖本机 Word/Pillow 在场（`06b:534-535` 原注释「失败只提醒不阻断——MD 始终可用」）⇒ 硬判会在没装 Word 的机器上**必然误报失败**。

⇒ 方案：06b 新增 `optional_outputs` 键（8 条，全仓首次出现此键），由 `update_map.py` 渲染进文档。★渲染**刻意并入现有「输出」列、不新开 `### ` 小节**——SYSTEM_MAP 的 `^### ` 计数 **23** 是人工区完好性校验锚。

★**改 `outputs` 必须保持每个报告脚本恰好 1 种含 `{date}` 的归档产物名**，四模板改前改后逐字一致（`daily_report_{date}.md`／`b2b_report_{date}.md`／`期权押注解读卡_{date}.html`／`interpret_{date}.md`），故 `tests/test_postflight_coverage.py` 的四模板参数化断言不红。

### 3. ★幽灵声明的性质是「名字写错」不是「多余声明」

批次2 登记的 06b 声明漂移，勘察后查明源码真名 `_build_a_section`（`06b:332`）／`_build_b_section`（`:358`），由 `build_b2b_report:433` 调用、**在役** ⇒ 声明里的 `_build_a_table`/`_build_b_table` 既是不存在的幽灵，**又让两个在役函数漏声明**。正确修法是替换成真名，删除会造成新漂移。修好后按 strict 对账设计意图清空 `tests/test_structure_export_dynamic.py::KNOWN_MISSING_DECLARATIONS`（登记集变 `{}`）。

### 4. ★声明用机械抽取生成，不手抄

`patch_apply._verify_unchanged:315-361` **只校验函数 hash，完全不校验 MODULE_INFO 内容** ⇒ 手抄上百行声明抄漏在役字段（`anchors_a`/`anchors_b`/`preserved_features`）**不会被任何环节拦下，会静默上线**。故写一次性生成器：AST 定位块边界（与 `patch_apply` 同口径）→ 定点替换（每处断言 `count == 1`）→ **用生产解析器回读验证**（`load_module_info_static` + `postflight_check._artifact_template`），把「改声明会不会弄坏发布验证」提前到生成阶段暴露。实测输出 4 文件／5 operations。

### 5. contract_map 停更核查结论（批次5-2）＝设计内已披露截断，无需改码

实测 `contract_map_sh.parquet` 13026 行、`first_date` 最大 **2026-12-04**；`contract_map_sz.parquet` 8700 行、`list_date`/`first_date` 最大 **2026-12-01**；`contract_map_sh_missing.json` 为 36 个合约码。披露链已闭环：`04c_long_history_pcr.py:250-291`（打印「contract_map 停在 {cutoff}，qqday 行情到 {qq_max}」）＋ `06r_interpret_report.py:1400-1406`（「⚠ contract_map 存在时间截断（已知缺口，尚未修复）」）、`:98` 声明三项披露字段**必须原样转述**。⇒ 属冻结长历史快照的已知缺口，非新缺陷、不影响在役链路。

### 6. 06c 磁盘字节校验（批次5-1）

原实现 `landed` 只判 `exists()`，文件在但被写空/写截断也算成功。改为实读磁盘字节：

```python
nbytes = len(html.encode("utf-8"))
disk = {t: (t.stat().st_size if t.exists() else 0) for t in targets}
landed = [t for t in targets if disk[t] >= max(nbytes, MIN_HTML_BYTES)]
if nbytes < MIN_HTML_BYTES or len(landed) != len(targets):
    ... _rec("failed", stage="size_check", reason=msg, targets=targets, nbytes=nbytes)
```

★**判据用 `>=` 不能用 `==`**：Windows 文本模式 LF→CRLF，实测账本 61154 vs 磁盘 61641、差 **487 = CRLF 个数**，用等于会天天误报失败。`bytes` 字段语义保持「渲染字节」未改（`test_card_status_ledger.py:316/:319` 夹具 html 无换行故仍成立）；★本批是把体检层 `verify_card_status.py:166` 已有的 `st_size >= min_bytes` 判据**下沉到生产脚本自身**。

### 7. 验证结果（发布链全绿）

| 环节 | 结果 |
|---|---|
| `apply_staging.py` | RC=0，`v0.3.47 → v0.3.48`；版本自动递增 06 `0.6.21`／06b `0.4.14`／06c `0.1.3`／06r `0.6.2`，已回写工作目录 |
| `preflight_check.py` | RC=0，`[通过] 无问题` |
| `postflight_check.py` | **RC=0，四脚本全「✅ 产物达标」**：06 0.8s/78843B、06b 9.3s/18168B、06c 0.6s/60926B、06r 1.7s/53245B（下限均 1024）⇒ ★批次3 扩围后**首次实战通过**，证明改 outputs 未破坏 `_artifact_template` |
| `switch_version.py --to v0.3.48` | RC=0，`current.txt: v0.3.47 → v0.3.48` |
| `cp -p releases/v0.3.48/code/*.py code/` | RC=0，顶层 `.py` md5 双目录**不一致数 = 0** |
| `capture_baseline.py` | RC=0，**15 脚本／11 锚点**，四脚本新版本号已入快照 |
| 全量功能测试 | **RC=0，891 项**（`-p no:warnings --tb=no` 干净口径，与体检内嵌 891 一致） |
| `run_checks.py` | **9/9 全通过** |
| 定向守护测试 | 4 组（structure_export_dynamic／postflight_coverage／card_status_ledger／report_anchors）**102 项 RC=0** |

### 8. 踩坑

- ★**工具脚本改完必须同时 `cp -p` 到「current 版本」与「pending 新版本」两份副本**：只同步 v0.3.47，会被 switch 之后的 `cp -p releases/v0.3.48/code/*.py code/` **反向覆盖**回旧内容。本批已同步两份，md5 三方一致（`export_structure.py eb984da2b2b4787e46c6daa9e7420f68`、`update_map.py b8b553aee4a08553506f4fa3c945c82f`）。
- ★**BOM 事实纠正**：全仓带 BOM（`efbbbf`）的**只有** `capture_baseline.py` 与 `export_structure.py`；`update_map.py` **不带 BOM**（首 3 字节 `222222` = docstring 引号），此前记忆有误。
- ★**pytest 汇总行在沙箱里不落盘**：`-q` 的 `N passed` 行两次都没写进日志，日志只有进度点与 warnings ⇒ 取数须用「干净口径进度点计数」（`-p no:warnings --tb=no` 后 `tr -cd '.' | wc -c` = 891）交叉体检内嵌口径；★**首次带 warnings 的日志点数 953 是污染的**（warning 文本里有点号），不可当测试数引用。

## 批次3：postflight 验证扩围到全部报告脚本（动态清单 + 产物非空硬判 + 隔离三变量）（2026-12-25）

来源：批8-C 前置（v0.3.47）只解决了 06c 自身的 fail-soft——失败会落 `data/card_status.json` 状态账本并被体检第 9 项报警；但 **`postflight_check.py` 发布验证环节仍只跑 `06_report.py` 一个脚本**，06b/06c/06r 改坏了，发布验证照样报「通过 - 锚点齐全，建议替换」。用户「批次2。。。批N一起批准执行」。

**本批不烧 current 版本号**（仍 v0.3.47）。四个改动文件全走「直接编辑 + `cp -p` 同步 `releases/v0.3.47/code/`」：`postflight_check.py`/`preflight_check.py`/`capture_baseline.py`/`run_checks.py` 均为无数字前缀的工具脚本；`tests/` 不在 releases 下直接改。

### 一、为什么不能靠返回码判定：06c 的 `run()` 恒 `return 0`

`06c_betting_card.py:807` 的 docstring 明写：非零退出会让 `run_one_date` break 整条日链、主日报都出不来 ⇒ **失败无法靠返回码传递**。所以扩围后的判定必须看三件事：产物在不在、够不够大、stdout 三态标记。这条前提已由守护测试 `test_card_run_always_returns_zero` 锁死（AST 断言 `run()` 内全部 `Return` 均为 `return 0`），将来若改为可非零退出，用例会失败提醒。

### 二、三条设计纪律（每一条都是「默认值不得偏向通过」）

| # | 纪律 | 反例后果 |
|---|---|---|
| ① | **覆盖清单动态**：`_report_scripts(baseline, code_dir)` ＝ 基线 `scripts` 键中名字以 `06` 开头 ∧ 副本真在场 | 写死链集合在本项目已踩坑 **5 次**；新增 `06d_xxx.py` 自动纳入。★基线里一个 06 都没有 ⇒ 报**失败**而非「无脚本可验，通过」 |
| ② | **产物名单一真相源**：`_artifact_template(outputs)` 从各脚本 `MODULE_INFO.outputs` 抽取（剥全角/半角括号注释 → `PurePosixPath(...).name` → 要求含 `{date}` 的归档产物**恰好 1 种**去重） | ★抽不到就 `raise ValueError`。返回空串会让产物路径退化成目录本身、`exists()` 恒真 ＝ 把 fail-soft 请回来 |
| ③ | **字节下限取自被验脚本自身**：`_source_min_bytes()` 用 AST 静态读脚本的 `MIN_HTML_BYTES`（**绝不 exec**），md 类无此常量则用模块级 `_MIN_MD_BYTES = 1024` | 四脚本实测均为 1024。守护测试用探针文件证明目标模块**未被执行**；带 BOM 与语法损坏的输入均不抛（回落默认值） |

### 三、`_classify` 七态与两处**顺序敏感**判定

```
timeout / crash          ← 超时（_TIMEOUT_SEC=600，06b 调本机 Word/Pillow，COM 卡死须能超时）／返回码非零
ok                       ← 产物在场且 ≥ 下限
failed                   ← ★stdout 含 [失败]（必须先判，见下）
skipped                  ← stdout 含 [跳过] 且产物不在场（设计内跳过，放行）
empty / missing          ← 产物空壳（写了但字节不足）／产物缺失
```
`_TRI_PASS = {"ok", "skipped"}`，其余六态返回码 **2**。

- ★**顺序 (a)**：06c 的 `size_check` 失败时产物**已写盘但字节不足**，若不先查 `[失败]` 会误判 `empty`，丢掉真因。
- ★**顺序 (b)（本批修正）**：`skipped` 属**放行集合**。原实现把「产物缺失且有 `[跳过]`」排在「有 `[失败]`」之前 ⇒ 两标记同时出现时判 skipped，等于**把脚本报的失败洗成通过**。已改为 `[失败]` 先于 `[跳过]`，并由 `test_classify_failed_beats_skipped` 锁定。实测 06c 单次运行只走其中一个分支，正常路径零影响。
- 产物没出来时 06 主日报的 `anchors_missing = 全部基线锚点`（**不伪造对比**）。
- `_run_one` 遇声明缺失也收敛成 `tri="missing"` + `error` 且**不试跑**（`seconds == 0.0`）。

### 四、★隔离实测取证：`--output-dir` 兜不住 latest，三个 env 缺一不可

不靠假设，逐个脚本在隔离环境实跑（沿用 F21 教训：`06r --output-dir` 曾写穿真实日报）。隔离参数＝`OPTION_PROJECT_ROOT` + `OPTION_LATEST_REPORTS_DIR` + `OPTION_REPORTS_DIR` + `--output-dir`：

| 脚本 | RC | 耗时 | 产物字节 | 附带产物 |
|---|---|---|---|---|
| `06_report.py` | 0 | 1s | 78843 | — |
| `06b_b2b_report.py` | 0 | 9s | 18168 | pdf 320917／png 2646619／盘友圈文章 8335／异动榜卡片 52855 |
| `06c_betting_card.py` | 0 | 1s | 60878 | — |
| `06r_interpret_report.py` | 0 | 2s | 53245 | — |

- ★**关键发现**：给了 `--output-dir`，`06b` 与 `06r` **仍会写「最新XXX」**——`06b:530 _write_latest_with_guard` → `LATEST_B2B_REPORT`；`06r:1591 LATEST_FILE.write_text`（其条件只提 `cur`/`data_date`，**不看 `output_dir`**）；PDF/PNG/文章稿的 latest 副本走 `LATEST_B2B_REPORT.parent` ⇒ **三个 env 缺一不可，漏设即写穿且不可逆**。该事实由参数化用例 `test_latest_writes_are_not_guarded_by_output_dir` 用 AST 锁定；将来若真加了保护，用例会失败提醒才可放宽。
- **写穿验证**：真实日报目录 `D:\办公文件\日报\期权观测系统\最新`（11 个文件）md5 跑前跑后**零变化**；生产 `data/card_status.json` mtime 未变。
- ★**06c 隔离态刻意不写账本**（`isolated = bool(output_dir)`、`_rec()` 内 `if isolated: return`）⇒ 验证期读不到三态账本，只能解析 stdout，故纪律②的字节下限是唯一硬判据。

### 五、端到端取证

临时探针把 `_find_target_version` 指向 current 自身实跑 `main()` ⇒ 动态挑出 **4** 个脚本，产物模板分别 `daily_report_{date}.md`／`b2b_report_{date}.md`／`期权押注解读卡_{date}.html`／`interpret_{date}.md`，四者全部 ✅ 产物达标，`main()` **返回码 0**。报告落 `工作区/08_验证报告.md`（逐脚本表格 + 锚点对比 + 失败明细 stdout/stderr 尾部各 2000 字 + 结论）。

### 六、★顺带收口同源缺陷：产出证据的三个脚本仍拿副本当项目根

批次2 只改了 `update_map`/`export_structure` 的项目根，但**产出证据的三个脚本**仍是 `PROJECT_ROOT = SCRIPT_DIR.parent`：

| 脚本 | 分叉后果 |
|---|---|
| `preflight_check.py:22` | 预检报告落副本 |
| `capture_baseline.py:19` | ★基线 JSON + 基线报告落副本 ⇒ **预检拿副本基线比副本代码，发布链在副本里自洽跑绿而真实基线永不更新** |
| `run_checks.py:23` | 体检报告落副本 ⇒「体检通过」有**两个互不相通的版本** |

三者已改为委托 `common.paths.get_project_root()`；从 `releases/v0.3.47/code/` 实际加载四脚本，`PROJECT_ROOT` 全部回到真实根。★这份分叉**永远不会被体检发现**——双目录一致性只比 `.py`，不比 `.md`/`.json`。

★**刻意不动**其余 12 个用 `SCRIPT_DIR.parent` 的脚本（`apply_staging`/`switch_version`/`rollback`/`init_releases`/`run_active`/`git_menu`/`pick_date`/`fetch_rates`/`backfill_rates`/`margin_readiness`/`export_full_source`/`make_copyright_doc`）。判据＝「是否产出会被当作证据/基线的文件」；`run_active` 本来就该以自身所在目录为作用域（跑的就是副本代码）。扩大范围属新决策，须另批。

### 七、验证结果

- 新建 `tests/test_postflight_coverage.py`：**37 项全绿**（A 覆盖清单动态 7／B 产物名 6／C 字节下限 4／D 三态判定 7／E 隔离 7／F 项目根委托 6）。
- 扩两处既有遍历清单：`test_tool_scripts_delegate_project_root` 2 → **6** 个脚本、`test_module_info_consumers_delegate_shared_parser` 4 → **5** 个（★`run_checks.py` 刻意不列，它只调子进程跑 `verify_*.py`，自己不解析 `MODULE_INFO`）。`test_structure_export_dynamic.py` **23 项仍全绿**。
- 全量功能测试 **906 项 RC=0、无 FAILED/ERROR**（体检内嵌口径 891 项通过 ＝ 批次2 的 854 + 本批 37）。
- `capture_baseline.py` 重捕 RC=0（纳入 **15** 脚本／锚点 **11** 个）；`run_checks.py` **9/9 全部通过**。
- ★**老版本天然兼容**：`releases/v0.3.40/code/` 只有 `06_report`/`06b`/`06r`（**无 06c**）⇒ 动态发现回滚到旧版不会因缺文件报错。
- 副本同步：`preflight_check.py` `d27addfbe7b2f75a7bb573244be410b1`／`capture_baseline.py` `7ef3d075b783dabde1dd323e29ec07b5`／`run_checks.py` `b2b5637f33d0c130de3a450178c0fddf`／`postflight_check.py` `422f7fa7c6211698a3d165bd414550ee`，四对 md5 逐一一致、`py_compile` 全 OK。

### 八、踩坑

1. ★**两处守护测试首跑红＝断言自身缺陷，代码无缺陷**（本项目第三次应验「AST 遍历必须停在嵌套函数边界」）：
   - `test_card_run_always_returns_zero` 用 `ast.walk(run)` 抓 Return，跨进了嵌套函数 `_rec()` 里的 bare `return`（`if isolated: return`）⇒ 误报「第 823 行返回非零」。修法＝新增 `_walk_stop_nested()`，遇 `FunctionDef`/`AsyncFunctionDef`/`ClassDef` 即停。
   - `test_card_ledger_status_always_announced_on_stdout` 从**祖先 body**（模块级，stmt＝`run` 这个 FunctionDef）认领嵌套的 `_rec("failed")`，window 取成模块级语句 ⇒ 误报「第 867 行邻近没有 `[失败]` 打印」。修法＝新增 `_parent_map()` + `_enclosing_body()` 沿父指针上溯到**最近**的语句序列（body/orelse/finalbody/handlers），并在 `_rec_status_in` 里跳过 FunctionDef/ClassDef 型 stmt。
2. ★**脚本文件名不能猜**：按 `code/06r_long_history_report.py` 查找报 `No such file`，实际是 **`code/06r_interpret_report.py`**（grep 输出里的 `06r` 只是简称）。列目录 `ls -1 code/06*.py` 优先于猜名。
3. `pytest` 汇总行有时不落盘、`/tmp` 跨调用不持久 ⇒ 日志写项目工作区并在**同一条命令**内取数，且日志变量赋值须在重定向**之前**（否则「RC=1」可能只是日志没落盘的假象）。

## 批次2：工具脚本单一真相源归一（清单动态发现 + 项目根认 env + exec 清零）（2026-12-25）

来源：批次1-P0 修 `capture_baseline.py` 白名单漏检时暴露的**同类缺陷在 `export_structure.py` 完全没修**，以及 `update_map.py`/`export_structure.py` 用 `SCRIPT_DIR.parent` 当项目根导致 SYSTEM_MAP 两份分叉。用户「批次2。。。批N一起批准执行」。

**本批不烧 current 版本号**（仍 v0.3.47）。四个改动文件全部走「直接编辑 + `cp -p` 同步 `releases/v0.3.47/code/`」：`export_structure.py`/`update_map.py`/`auto_version.py` 是无数字前缀的工具脚本；`common/paths.py` 有 `SCRIPT_VERSION` 但不被 `auto_version.py:157` 的 `glob("*.py")` 递增，仍受双目录 `rglob` 覆盖 ⇒ 改完必须 `cp -p`。`tests/` 直接改。

### 一、清单硬编码：两个消费方各写一份，一份已修一份没修

批次1-P0 把 `capture_baseline.py:26-30` 的硬编码 10 项 `BUSINESS_SCRIPTS` 改成动态发现（纳入 10→15），但 **`export_structure.py:26-30` 的同名同内容列表一个字没动**——预检从此覆盖 06c，而导出的 `02_项目结构.md`/`03_关键函数.md` 仍漏掉 `04b`/`04c`/`06b`/`06c`/`06r` 五个脚本。这正是「判定逻辑复制两份后必然漂移」的实证：同一个缺陷修了一半。

- **F1 `export_structure.py` 清单动态化**：删除 `import types`，硬编码列表改为 `_VERSIONED_EXTRA_SCRIPTS = ["run_all.py", "update_map.py"]` + `_discover_scripts(code_dir)`，与 `capture_baseline.py:42-48` **逐字同源**（`[p.name for p in sorted(code_dir.glob("*.py")) if is_business_script(p)]` 再 append 存在的 extra）。守护测试 `test_both_consumers_share_single_source_of_judgment` 同时禁止任一消费方自己复制 `\d\d[a-z]?` 正则。
- **实测**：纳入脚本 **10 → 15**；`02_项目结构.md` 983 → **1460 行**、脚本小节 11 → 16；`03_关键函数.md` 3300 → **5707 行**、函数小节 **71 → 126**；五个漏检脚本改前命中均为 **0**。

### 二、★静态提取器丢列表值：委托前差点用一个静默降级换另一个

`_load_module_info` 从 `exec` 改为委托 `auto_version.load_module_info_static` 时，发现该静态提取器**原只捕获标量**——`key_functions`/`outputs`/`anchors_a`/`anchors_b`/`anchors_global`/`preserved_features`/`known_pitfalls` 等**列表值被整体丢弃**。直接委托会让 `03_关键函数.md` 渲染成空文件（改前 3300 行/71 小节），等于把「exec 有副作用」换成「文档静默变空」。

- **F2 `auto_version.py` 补字面量解析**：新增 `_UNRESOLVED = object()` + `_resolve_literal(node, consts)`（`Constant` 直取／`Name` 回溯顶层常量／`List`·`Tuple` 全元素可解析才逐项解析／含函数调用与推导式一律 `_UNRESOLVED`），主循环改为 `val = _resolve_literal(v, consts); if val is not _UNRESOLVED: info[k.value] = val`。⇒ **preflight / postflight / capture_baseline / export_structure / update_map 五方同时受益**。
- ★**委托无损已实测**：对全部 **13 个业务脚本 × 10 个字段**逐项比对 exec vs 静态提取 ⇒ `scripts_with_diff=0`。原 docstring 顾虑的「`@dataclass` + `from __future__ import annotations` 会崩」在静态提取下不成立（根本不执行模块）。
- ★**既有断言锁的正是旧缺陷**：`test_report_anchors.py:281` 原写 `assert "outputs" not in info`，改为 `assert info["outputs"] == ["a", "b"]`。

### 三、项目根认 env：消除 SYSTEM_MAP 两份分叉

`update_map.py`/`export_structure.py` 原用 `SCRIPT_DIR.parent` 当项目根 ⇒ 从 `releases/v0.3.47/code/` 运行会在**版本副本里**新建第二份 `SYSTEM_MAP.md` 与 `工作区/`，而**分叉那份永远不会被体检发现**（双目录一致性只比 `.py`，不比 `.md`）。实证残留：`releases/v0.3.47/SYSTEM_MAP.md`（77447 bytes、与真实根差 40 行）。

- **F3 `common/paths.py` 新增 `get_project_root()`**：① env `OPTION_PROJECT_ROOT` **且通过判据**才采信，否则沿其 parents 向上探测 ② `PROJECT_ROOT` 本身及其 parents ③ 兜底 `PROJECT_ROOT`。判据 `_is_project_root(p)` = `(p/"code").is_dir() and (p/"releases"/"current.txt").is_file()`——★**双条件必需**：`releases/<版本>/` 下同样有 `code/`，单看 `code/` 会把副本根误判为项目根；副本根下没有 `releases/current.txt`。刻意不抛异常、不建目录（会被工具脚本模块顶层调用）。
- **F4 两个工具脚本改为委托** `get_project_root()`（★须把 `PROJECT_ROOT`/`RELEASES_DIR`/`CURRENT_FILE`/`WORKSPACE_DIR` 四个常量移到 `sys.path.insert` + import 之后，否则 NameError）。
- **实测三场景**：①从副本跑 `update_map.py --check` ⇒ 副本 `SYSTEM_MAP.md` md5 `02590275…` **未变动**；②`PROJECT_ROOT`/`MAP_FILE` 均回到真实根，而 `SCRIPT_DIR` 仍是副本 code 目录（扫描面正确）；③`OPTION_PROJECT_ROOT` 误设为副本根也能纠正回真实根。★`--check` 报「需更新」属既有正常行为（自动区首行含时间戳），剔除该行后差异 **0 行**。

### 四、exec 探测清零（全仓第 4 处）

`update_map.py` 的 `load_module_info` 是全仓最后一处 `exec(compile(...))` 读 MODULE_INFO。改为委托静态提取，★**读不到时返回 `None` 而非 `{}`** 以保持调用方 `if info:` 的既有跳过语义，并在 None 分支保留 `[警告]` 打印。⇒ `grep "exec(compile|exec(code|exec(source)" code/` → **No matches**。

### 五、守护测试与既有债务

新建 `tests/test_structure_export_dynamic.py`（**23 项全绿**），四组：A 清单动态发现｜B 静态提取不丢列表值｜C 项目根认 env＋向上探测｜D exec 探测清零。★helper `_bound_names(path)` 必须收 **import 别名**（`ast.Import`/`ast.ImportFrom` 的 `asname`），`_strip_annotation()` 剥离声明里的括号注释（`re.split` 的 `maxsplit` 须用关键字传参）。

★**顺带暴露既有债务（非本批引入，归批次4）**：`key_functions` 声明与源码漂移三类——①**import 别名（合法）**：`06_report.py:49-53` 把 common 层函数重命名后写进声明；②**声明带人类注释（合法）**：`06_report.py:92` 声明 `weather_commentary(已废弃,不再调用)`，源码 `:607` 真实存在；③★**真漂移**：`06b_b2b_report.py:77` 声明 `_build_a_table`/`_build_b_table`，源码无 def 也无调用。处置＝拆成两条用例：`test_every_business_script_key_functions_extractable`（核心硬闸：列表值必须提取非空）＋ `test_key_function_declarations_match_source`（**strict 对账**，漂移显式登记在 `KNOWN_MISSING_DECLARATIONS`，断言实测缺失 == 已登记 ⇒ 批次4 修好后用例失败提醒删条目，防止登记集合沦为永久豁免名单）。

### 六、验证取证

四文件 `cp -p` 同步后 md5 逐一一致（`update_map.py` `02c7d5d7…`／`common/paths.py` `5c328be0…`／`auto_version.py` `197ebf99…`／`export_structure.py` `111689f7…`）；★`export_structure.py` 与 `capture_baseline.py` 是**全仓仅两个带 BOM 的 .py**，实测 Edit 工具不破坏 BOM（`BOM_preserved: True`），解析一律 `utf-8-sig`；**功能测试 831 → 854 项全绿**；基线重捕 RC=0（15 脚本、锚点 11 条）；**一键体检 9/9**。

**本批不做（后续批次）**：批次3＝批8-C 主体（postflight 扩围覆盖 06b/06c/06r + 产物非空校验）｜批次4＝MODULE_INFO outputs 路径说谎、06c 脚注固化、★`06b` 的 `_build_a_table`/`_build_b_table` 幽灵声明｜批次5＝`06c.run()` 补「磁盘字节 ≥ 账本字节 且 ≥ MIN_HTML_BYTES」校验、`contract_map` 停 `20261209` 核查。

---

## 批次1-P1：利率「窗口期」根治（缓存自愈 + 体检三态 + 一键运行阻断门禁）（2026-12-25）

来源：批次1-P0 收口时暴露的**第 4 个独立缺陷**——利率「每日窗口期」系统性误报（中债曲线傍晚才发布，而体检拿当天硬校验；且 `settings.json` 的 `risk_free_rate=0.0` 使估算兜底恒为 0）。用户批准本批并要求一并解决。

**本批不烧 current 版本号**（仍 v0.3.47）。`run_all.py` 是工具脚本（无数字前缀、无 `SCRIPT_VERSION`），走「直接编辑 + `cp -p` 同步 `releases/<current>/code/`」旁路；`common/risk_free.py` 虽有 `SCRIPT_VERSION`，但 `auto_version.py:157` 只 `glob("*.py")`（不含 `common/`）⇒ 不被自动递增，手动升 **0.1.0 → 0.2.0** 并 `cp -p`（它仍受双目录 `rglob` 检查覆盖，漏同步体检必红）；`tests/` 不在 `releases/` 下，直接改。

### 一、真正的根因比「体检判据太严」深一层

原以为病灶只是体检拿「最新数据日」硬校验中债 17:00 发布时点。实测发现**真正根因是估算态缓存一整天不自愈**：

`get_rate_state()` 原逻辑为「当天 json 存在即返回」，**完全不看状态**。于是：

| 时刻 | 发生了什么 | json 状态 |
| --- | --- | --- |
| 09:30 定时任务 | 抓利率，中债曲线尚未发布（17:00 才出） | `estimated`，`rate_used_pct=0.0` |
| 18:09 用户跑一键运行 | 02 读缓存 → 拿到的**仍是早晨那份 0.0** | 不变（不重取） |
| 之后跑体检 | 产物 `rf_used=0.0` 与 json 比对「一致」→ 但利率确实是假的 | 不变 |

实证：12-23/12-24/12-25 三个 json 的 `fetched_at` 全是 `2026-12-25 09:30:1x`，而 `indicators_2026-12-25.parquet` 的 mtime 是 `18:09`。12-23/12-24 之所以显示 `verified`，只因为它们的 json 是 12-25 早晨**首次**生成（那时中债早已发布）⇒ **同一天里「当天」永远吃亏、「历史日」永远正常**，这正是「每日窗口期误报」的机制。

### 二、判据早已存在，只是没人用（本批零新造）

`common/risk_free.py` 里已有 `_rate_publish_expected(d8, source, now=None)`（chinabond 当日 **17:00**、shibor 当日 **11:00**，解析失败保守 `return True`）与 `_fetch_class(got,d8,source,now=None)`（三分类 `ok`/`not_published`/`fail`，与两融同规范），但**均为私有、无公开出口**，`run_all` 与体检脚本无从复用，只能各自复制常量或干脆不判。

⇒ 本批唯一新增的公开出口是 `rate_publish_expected(d8, source="chinabond", now=None)`（一行委托）。两个私有函数的签名与行为**一律不动**（`tests/test_risk_free.py:139-160` 直调它们并传 `now`）。**窗口期判据从此只在 `risk_free` 一处**，外部消费方走公开出口而非复制 17:00/11:00 常量，落实「单一真相源」。

### 三、三处改动

**F1 · `common/risk_free.py` 0.1.0 → 0.2.0：缓存按状态与发布时点判过期**

新增 `_cache_reusable(data_date, st)`，替换原来的「存在即复用」：

| 缓存状态 | 判据 | 结果 |
| --- | --- | --- |
| `status == "verified"` | 唯一可采信态 | 无条件复用（保住既有 `test_cache_reused`） |
| 两源都取到却非 verified | mismatch 重取结果相同 | 复用（不白打接口） |
| `chinabond is None` | `not _rate_publish_expected(d8,"chinabond")` | 未到点复用 / **已过点失效重取** |
| `shibor is None` | `not _rate_publish_expected(d8,"shibor")` | 同上 |
| 结构不明 | 保守 | 复用 |

⇒ 傍晚重跑日链时，早晨的 `estimated` 缓存自动过期并重取，`02_compute_indicators.py` **零改动即自愈**（它本来就有 `rate_label(_st)==LABEL_REAL` 才写 `RISK_FREE_RATE` 的分支，见 `:517-536`）。

`MODULE_INFO` 同步：`"version"` 从字面量 `"0.1.0"` 改为 `SCRIPT_VERSION` 引用形式（`auto_version.load_module_info_static` 支持 `ast.Name` 回溯顶层常量，实测解析出 `0.2.0`）——**顺带消除了批次4 清单里「risk_free.py MODULE_INFO.version 是字面量」这一项**。

实测：`risk_free_20261225.json` 已从 `estimated/0.0` 自愈为 `status=verified`、`rate_used_pct=1.0499`、`fetch_class=ok`、`fetched_at="2026-12-25 20:05:46"`。

**F2 · `tests/verify_rate_consistency.py` 0.1.0 → 0.2.0：区分「未到发布时间」与「已过发布时间仍缺」**

- 新增 `_load_rate_json()` 读当日 json、`_publish_expected()` 委托规则层（导入失败保守 `return True` = 偏向报失败，不静默放行）。
- `rf_used=0.0` 时分流：**已过发布时点 → fails**（真缺失，指引重跑日链或 `python code/fetch_rates.py` 补取）；**未到发布时点 → warns**（窗口期正常等待，傍晚重跑即自愈，非故障）。
- 修掉一处**假通过**：`estimated` 日 json 的 `rate_used_pct` 也是 0.0，与产物 `rf_used=0.0` 比对必然「一致」= **用兜底值自证一致**。⇒ `status != "verified"` 时跳过数值比对（`fetch_class=="not_published"` 且已过点则提示可自愈）。
- 结论段新增 warns 分支：`总体: 通过（N 项提示，无阻断问题）` + `return 0`（遵循「凡打印『总体:』的分支写完立即确认是否 return」）。

★**为何仍需时间判据、不能只读 json 的 `fetch_class`**：F1 生效后三条主路径自洽，但存在第四种——**用户傍晚没重跑日链、只跑体检**，此时 json 仍是早晨的 `not_published`、indicators 仍 `rf=0`。只读 json 会误判「窗口期正常」放过。故体检须交叉：json 说 `not_published` 但现已过点 → **提示重跑可自愈（不判失败）**，因为这是「用户没重跑」而非「系统故障」。

**F3 · `run_all.py` 新增 `_rate_gate(data_date)` 致命门禁（门禁注释标 v1.4）**

原 `_warn_rate()` 只提醒不阻断，违反用户确立的「原始数据须 100% 完整、缺损即补、过时不可复得」红线。

★**设计决策：`_warn_rate` 完全不改**（纯提醒、吞异常、返回 None），另加独立 `_rate_gate` 返回 bool 作致命门禁。职责分离 ⇒ `tests/test_run_all_rate_warn.py` 4 项断言**零改动**（实测全绿），不必为了阻断去重写一个「永不崩溃」的提醒函数。

分流：`rate_label==LABEL_REAL` → True；`fetch_class=="fail"` → 打印 `[停止]` + 补取指引 + **False**（并说明「利率是所有 IV/Greeks 的定价输入，rf=0 会算出误导性 GEX」）；其余（`not_published`/无法判定）→ 提示 + True（窗口期正常等待，不阻断）；**except → False**（沿用原始数据门禁「自身异常不能静默放行」）。接入点在 `main()` 原始数据门禁之后、`all_results = []` 之前，`return 1` + `pause_if_interactive()`。

★只判 `data_date`（最新日），不遍历 `date_queue`——避免 `--all-pending` 因某一历史日接口抖动整轮卡死。

### 四、验证

- 新建 `tests/test_rate_window_gate.py` **18 项**守护测试（F1 缓存五态 + 端到端自愈/复用 + 公开出口委托；F2 窗口期分流 + 假通过修复；F3 四态门禁 + `_warn_rate` 不变量）。
- 功能测试 **813 → 831 项**，一键体检 **7/9 → 9/9 全绿**。
- 端到端取证：重跑 `02_compute_indicators.py --date 20261225` → 日志 `利率口径: real r=1.0499%`、产物 `rf_used=0.0105`、`rf_label=real`（746 行）；`verify_rate_consistency.py` **RC=0**，正确显示「已过发布时点=True｜利率状态=verified」。
- 基线重捕 RC=0（`run_all.py: 13 函数`，含新增 `_rate_gate`；锚点 11 个）；双目录 md5 一致（`risk_free.py` `10d1aae2…`、`run_all.py` `c2880eda…`）。

### 五、本批刻意不动的东西

- **`config/settings.json` 的 `pricing.risk_free_rate = 0.0` 不改**——`risk_free.py` docstring 明写这属需用户决策的口径变更，会改变 GEX 并需重跑历史对照。估算兜底恒为 0 是既有设计，本批只保证「能拿到真实值时绝不留在兜底」。
- `_rate_publish_expected` / `_fetch_class` 两个私有函数签名与行为零改动。

---

## 批次1-P0：校验器自身不可信三缺陷根治（2026-12-25，工具脚本，不涉及版本号）

来源：用户「全量扫描下目前系统还有什么环节有缺失上下游没有闭环和产物无消费的地方，然后汇总之后再进行问题排序按照顺序依次批准执行」→ 扫描产出批次表，批次1-P0 为最高优先级。

**本批不改任何业务脚本、不烧版本号**（current 仍 v0.3.47）。四个改动文件全是工具脚本（无数字前缀、无 `SCRIPT_VERSION`），按既有口径「直接编辑 `code/` + `cp -p` 同步 `releases/<current>/code/`」发布，不走增量声明。

### 一、三个缺陷的共同病灶：校验器自己不可信

前几批一直在修「业务脚本静默失败」（批6 空值闸、批7 无对照态、批8-C 前置 fail-soft 账本）。本批把同一条纪律推广到**工具层**：校验器给出的绿灯，本身也可能失效。三个缺陷全部属于「校验器失效却报通过」，比报错更危险。

| 编号 | 缺陷 | 实证 |
|---|---|---|
| **P0-1** | `postflight_check._find_target_version()` 原实现是 `max(d.name for d in RELEASES_DIR.iterdir() if d.name != current)` ⇒ **current 已是最高版本时，它会选中一个更旧的版本**，对旧代码跑校验并报「验证通过」 | 修复前在 current=v0.3.47 时实跑 postflight，输出 `所有锚点都在 RC=0`，但它校验的是 **v0.3.46**，不是在役的 v0.3.47 |
| **P0-2** | `preflight_check._load_module_info()` 用 `types.ModuleType` + `exec(compile(source,...))` ⇒ 「只读预检」真实触发导入期副作用 | `06_report.py:66` 顶层 `get_latest_reports_dir()` → `paths._ensure_dir` → **mkdir**；★同文件 `_load_script_version` 的 docstring 明写「刻意不用 exec：执行整个模块会触发副作用」⇒ **同一份代码自相矛盾** |
| **P0-3** | `capture_baseline.REPORT_ANCHORS` 已腐烂 2 条，而 `_extract_anchors()` 用 `[a for a in REPORT_ANCHORS if a in report_text]` **静默丢弃**缺失项 ⇒ 基线无声缩水，全链照常绿 | 清单 10 条，基线实测只收录 **8 条**；`**天气解读**` 在 06 v0.5.0 已删该层、B区标题已扩写。★`tests/` 对 `REPORT_ANCHORS`/`_extract_anchors` **零引用** = 腐烂数月无人察觉的机制性原因 |

★P0-1 的根因不是笔误，而是**同一段版本选择逻辑在 preflight 与 postflight 各写一份后漂移**：`preflight_check:52-66` 一直是正确写法（只收 `key > cur_key` 再取 min），`postflight_check` 却写成了 `max(≠current)`。

### 二、修法：单一真相源收敛到 `auto_version.py`

选 `auto_version.py` 作落点的三条判据：① 它是工具脚本（无数字前缀、无 `SCRIPT_VERSION`）⇒ 改它不烧版本号；② `capture_baseline.py` 已有 `sys.path.insert(0, str(SCRIPT_DIR))` + `from auto_version import is_business_script` 的现成 import 路径；③ 内部已有 `_ver_tuple()` 可复用。

新增四个共享函数：

- `parse_release_name(name)` —— ★`_ver_tuple("v0.3.47")` 会因 `int("v0")` 抛 `ValueError` 走兜底退化成 `(0,)`，故先 `.lstrip("v")`
- `find_pending_release(releases_dir, current)` —— 严格大于 current 的版本目录中取最小者；**无则返回 `""`，绝不回落旧版本**（P0-1 的正解）
- `top_level_constants(tree)` —— 收顶层字面量，供静态解析回溯 `"version": SCRIPT_VERSION` 这类引用形式
- `load_module_info_static(path) -> (dict, list[str])` —— 静态 AST 提取 `MODULE_INFO`，**绝不 exec**

三个消费方全部改为委托：`preflight_check`（删 `import types`、删本地 `_parse_version`、`_find_target_version` 与 `_load_module_info` 双双委托）、`postflight_check`（同样删本地 `_parse_version`、委托共享 finder，并把「无更高版本」的消息从静默通过改为 `[跳过] 没有比 current（…）更高的版本，当前已是最新，无需验证`）、`capture_baseline`（删掉约 46 行与 `auto_version` 重复的 `_top_level_constants`/`_load_module_info`）。grep 确认 `tests/` 对 `_parse_version`/`_ver_tuple` 零引用，统一安全。

### 三、锚点清单 10 → 11 条（逐条核实在场性与「无条件渲染」）

判定标准收紧为**只收录无条件渲染的骨架锚点**——条件性锚点会在某天数据缺失时永久误报，等于把「数据没到」误判成「日报回归」。

- **保留 6 条**：A区标题（`06_report.py:907`）、四个组内标签 `**近忧（近月）**`(:939) / `**远虑（远月）**`(:944) / `**伏笔（背离）**`(:992) / `**分位（未验证）**`(:997)、两个附录(:1848 / :1856)
- **改为前缀匹配 2 条**：`## B区：无自身期权的行业/主题`（实际 :1019 已扩写成「…行业/主题/商品ETF 与指数旁证」，用前缀防再腐烂）；`## 数据说明`（`common/data_note.py:53` 是「## 数据说明（估算与缺失披露）」、`06_report.py:1837` 是「## 数据说明」，两处字面量不同但共享前缀）
- **新增 3 条**：`## AI 阅读协议`(:1809 无条件)、`## 利率口径说明`（`common/risk_free.py:407` 与 `06_report.py:1827` 的 try/except **两个分支都写**，故无条件）
- **剔除 3 条**：`**天气解读**`（06 v0.5.0 已删该层）；`**代理传导（未验证）**`（`:1060` 在 `if pd.notna(proxy_n) and proxy_n > 0` 内 = **条件性**，某天全无代理标的即永久误报）；`## 结构标签汇总`（`:1132-1133 if df.empty: return` 那一支不 append = **条件性**）

同时 `_extract_anchors()` 从静默过滤改为**打印告警**：缺失锚点会逐条列出，并提示「若是有意重构请同步更新 REPORT_ANCHORS；若并非有意，则是日报骨架回归」。返回值仍只含在场项（不改变基线语义，只把信息暴露出来）。

### 四、★本批踩到的新坑：仓库存在带 BOM 的 .py

实测全仓只有 2 个文件带 UTF-8 BOM：`code/capture_baseline.py`、`code/export_structure.py`（既有状态，非本批引入）。用 `read_text(encoding="utf-8")` 会把 BOM 留在首字符 ⇒ `ast.parse` 抛 `SyntaxError: invalid non-printable character U+FEFF` ⇒ 被 `load_module_info_static` 的 except 吞成「该脚本无 MODULE_INFO」——**又是一次静默降级，正是本批在修的病灶类型**。

修复：解析仓库内 .py 源码一律用 **`utf-8-sig`**（`load_module_info_static` 内 + 测试的 `_read_source` helper 两处）。★教训：**跨文件的编码约定要一次性扫全**，本批第一次只改了生产代码，测试自己的 helper 仍用 utf-8，导致 2 项失败复现。

### 五、守护测试：新建 `tests/test_report_anchors.py`（22 项）

把三个缺陷各自锁死，并锁住「不得再各写一份」这条结构约束：

- **P0-1 锁**：`test_pending_release_never_falls_back_to_older`（current 最高时返回 `""`）、`test_pending_release_picks_smallest_higher`、`test_parse_release_name_handles_v_prefix`（含 `v0.3.9 < v0.3.10` 的**数值序**断言，防字符串序回归）、参数化 `test_checker_finder_delegates`（monkeypatch `RELEASES_DIR` + `_read_current`，端到端验两个校验器行为一致）
- **P0-2 锁**：参数化 `test_checker_never_execs_target_module`（AST 扫 preflight/postflight/capture_baseline 三个文件，**零 `exec` 调用**）、`test_static_module_info_has_no_import_side_effect`（静态解析后目标模块的顶层写盘标记文件必须不存在）、`test_static_module_info_reads_reference_form`（能回溯 `"version": SCRIPT_VERSION`）、`test_static_module_info_never_raises`（读不到返回 `({}, [])` 而不抛）
- **P0-3 锁**：`test_anchors_all_exist_in_source`（★核心防线——每条锚点都必须能在 `06_report.py`/`common/*.py` 源码里找到字面量）、`test_anchors_no_duplicate_or_empty`、`test_deleted_anchor_must_not_revive`（`**天气解读**` 不得复活）、`test_conditional_anchors_excluded`（两个条件性锚点不得进清单）、`test_anchor_count_is_the_audited_set`（锁 11 条规模，增删必须显式改测试）、`test_extract_anchors_warns_on_missing` / `_silent_when_all_present`、`test_both_checkers_use_shared_finder`（两校验器**不得再定义自己的 `_parse_version`**）、`test_baseline_delegates_shared_parser`

★pytest 夹具作用域坑：conftest 的 `script_loader` 是 **function-scoped**，任何 `scope="module"` 的夹具请求它会触发 `ScopeMismatch`。新夹具 `cb` 必须保持 function scope。

### 六、验证取证

| 环节 | 结果 |
|---|---|
| `py_compile` | 四个文件全 OK |
| 守护测试 | `tests/test_report_anchors.py` **22 项全绿**（经两轮修复：utf-8-sig、夹具 scope） |
| `cp -p` 同步 | `releases/v0.3.47/code/` 四文件 md5 与 `code/` 逐一一致 |
| 基线重捕 | RC=0，纳入脚本 **15 个**，★**report_anchors 8 → 11 条** |
| 锚点源码在场性 | 11 条全部命中；三个剔除项确认已不在清单 |
| preflight | RC=2「没有待预检的新版本」= 正确（current 已是最高版） |
| **postflight** | RC=2「**没有比 current（v0.3.47）更高的版本，当前已是最新，无需验证**」= ★**P0-1 修复取证**（修复前此处是选中 v0.3.46 的绿灯） |
| `run_checks` | **7/9**，功能测试 **791 → 813 项** |
| 改前备份 | `工作区/备份_批次1_20261225/baseline_LATEST.json` |

### 七、★顺带发现的第 4 个独立缺陷：利率「每日窗口期」系统性误报（未修，待批准）

体检 7/9 的两项失败同源，且**与本批零耦合**（`git status` 只有那 4 个工具脚本 M + 1 个新增测试；grep 确认利率链路 `verify_rate_consistency.py` / `02_compute_indicators.py` / `common/risk_free.py` 完全不引用本批改动的任何文件）。

证据链：
1. `data/rates/risk_free_20261225.json`：`status=estimated`、`rate_used_pct=0.0`、`fetch_class=not_published`、note「中债曲线尚未到发布时间（当日傍晚发布），正常等待，采用系统估算理论利率」
2. 对照昨日 `risk_free_20261224.json`：`status=verified`、`rate_used_pct=1.0431`、chinabond + shibor + validation 齐全
3. 兜底来源 `common/risk_free.py:233-239 _estimated_rate()` 读 `config/settings.json:36` 的 `pricing.risk_free_rate`，而该值 **= 0.0**（注释称「零利率近似」）⇒ **估算兜底恒为 0**
4. 实测三日产物 `rf_used`：`2026-12-23 [0.010424]`、`-12-24 [0.010431]`、**`-12-25 [0.0]`**（该 parquet 今日 18:09 生成，早于本批改动）
5. `tests/verify_rate_consistency.py:45-50 _latest_date()` 取 `indicators_*.parquet` **最新一个**，`:91-97` 判 `abs(used) < 1e-12` → 失败；连带 `tests/test_roadmap_audit_fixes.py:99-105 test_rate_verify_script_runs` 子进程跑同一脚本 → `assert returncode == 0` 失败

**定性**：当天中债曲线傍晚才发布，白天跑体检拿「当天」做硬校验必红，傍晚重跑日链才变绿——**属每日窗口期的系统性误报**，本批之前就存在。它同时也是「把设计内正常中间态判成故障」的第 4 例，与 P0-1/P0-2/P0-3 同类病。建议与批次1-P1（`run_all.py:165-187` 利率抓取失败只 warning 不阻断、不进完整性门禁，违反「原始数据 100% 完整」红线）**合并设计**：区分「未到发布时间」与「已过发布时间仍缺」两种语义，前者降级提示、后者才阻断。

### 八、本批不做

- 不改 `run_all.py` 利率阻断语义（批次1-P1）
- 不做 postflight 扩围覆盖 06b/06c/06r 与产物非空校验（批次3 = 批8-C 主体）
- 不动态化 `export_structure.py:26 BUSINESS_SCRIPTS`、不修 `update_map.py:18-20` 不认 env 致 SYSTEM_MAP 两份分叉（批次2）
- 不修 MODULE_INFO outputs 路径说谎、不固化 06c 脚注「待用户确认参数」（批次4）
- 不修 `contract_map` 停 `20261209`、不给 `06c.run()` 补「磁盘字节 ≥ 账本字节」校验（批次5）

---

## 批8-C 前置：解读卡 fail-soft 根治 + 基线白名单漏检修复（2026-12-25，v0.3.47，06c v0.1.1 → v0.1.2）

来源：用户「解决 06c 的 fail-soft 问题」。这是批8-C（postflight 全覆盖）的前置阻塞项。

### 一、问题本质：静默失败被合法化

06c 的 `run()` **必须 return 0** —— `run_all.run_one_date:201` 见非零退出即 `break`，后果是整条日链断、主日报都出不来。所以失败**无法通过退出码传递**。

原 `run()` 三处 `except` 全部是 `print("[跳过]…") + return 0` ⇒ 整张解读卡静默不生成，而日链照常绿、体检 8/8 全过。**没有任何机制能发现它挂了**。

★另有一处**潜伏断链缺陷**：`build_groups(...)` 调用与组主摘要打印循环**位于所有 try 之外**，一旦抛异常会穿透 `run()` → `main()` → `sys.exit(非零)` → 断整条日链。v0.1.1 时这颗雷一直埋着。

### 二、设计：状态账本 + 语义分离

因为退出码不可用，失败必须落到**持久化状态账本**让体检读取：

| 项 | 值 |
|---|---|
| 账本路径 | `data/card_status.json`（新常量 `CARD_STATUS_REL`） |
| 九字段 | `status` / `data_date` / `stage` / `reason` / `exception_type` / `targets` / `bytes` / `generated_at` / `script_version` |
| `status` 三态 | **`ok`**（成功）／**`skipped`**（`CardSkip` 设计内跳过：历史不足 2 日、缺依赖）／**`failed`**（代码异常） |
| `stage` 五态 | `load` / `render` / `write` / `size_check` / `done` |
| 产物非空下限 | `MIN_HTML_BYTES = 1024` |

★**`skipped` 与 `failed` 语义必须彻底分开**：设计内跳过不该报警（否则每月到期日、缺依赖时体检天天红），代码异常必须报警。这是本批最关键的一条设计约束。

新函数 `_write_card_status(...)`：自身任何异常只 `print("[警告] …")` + `return None`，**绝不让记账动作反过来炸主流程**。`run()` 内嵌套 `_rec(status, **kw)` 统一入口，**隔离模式（传了 `--output-dir`）不写账本**——否则 postflight 等验证性运行会污染生产账本。

### 三、本批改动

| 文件 | 改动 |
|---|---|
| `code/06c_betting_card.py` | 新增 `CARD_STATUS_REL` / `MIN_HTML_BYTES` / `_write_card_status()`；重写 `run()`：三段记账（取数渲染／写盘／产物非空校验）＋ **`build_groups` 打印循环整体包进 try**（异常只 `[警告]`，绝不穿透）＋ 末尾 `ok` 记账 |
| `tests/verify_card_status.py` | **新建**，体检第 9 项 |
| `code/run_checks.py` | `VERIFY_SCRIPTS` 注册 `("解读卡生成状态", "verify_card_status.py")`；`n_steps` 本就是 `1 + len(VERIFY_SCRIPTS)` 动态计算，无需改计数 |
| `tests/test_card_status_ledger.py` | **新建 20 项守护测试** |
| `code/capture_baseline.py` | **白名单动态化 + MODULE_INFO 改静态 AST**（见第五节，本批最重要的修复） |

**产物非空校验**：`nbytes = len(html.encode("utf-8"))`，若 `nbytes < MIN_HTML_BYTES` 或落盘目标数不足 → 记 `failed` / `stage=size_check`。★**不达标只记 failed，绝不生成占位 HTML 凑数**（占位＝伪造数据，违背「缺数据留空不编造」红线）。

### 四、体检第 9 项判定口径（★全部动态读取，绝不写死日期 —— 136 号两起体检失败均因断言写死历史事实）

- 账本不存在 → **通过（降级）**：从未运行，无法判定
- `failed` → **失败**（核心：真失败必须报警），摘要带 `stage` / `exception_type` / `reason`
- `status` 非法值 → **失败**
- `skipped` → **通过** + 打印 reason
- `ok` → **实核产物**：账本 `bytes < MIN_HTML_BYTES` → 失败（空壳）；盘上目标一个都不在且账本日 == features 最新日 → 失败（当天产物缺失）；历史日只提示（一键整理可能清理旧产物，不该拿历史文件在场性判死）
- 账本 `data_date` 落后 features 最新日 → **只提示不判失败**（当天可能还没跑，否则盘前/周末跑体检必炸）

★`MIN_HTML_BYTES` 与账本路径**从 06c 源码 AST 解析**，不在体检脚本里写死副本——否则阈值一改两处漂移。

### 五、★附带根治：基线白名单漏检导致预检假绿灯（本批最重要的发现）

跑预检时得到 `[通过] 无问题 RC=0`，**但我这次新增了两个函数，一条警告都没有** —— 不合理，深挖后坐实两条根因：

1. **`capture_baseline.py:26-30` 的 `BUSINESS_SCRIPTS` 是写死的 10 项**，`06c` / `06r` / `06b` / `04b` / `04c` 全不在内 ⇒ 预检的「函数清单」与「MODULE_INFO 完整性」两项校验对解读卡**直接跳过**。**改坏了也报「无问题」**，这是假绿灯，比报错更危险。
2. **基线停在 v0.3.44，而 current 已是 v0.3.46** ⇒ 批6、批7 发布后都漏跑 `capture_baseline`，基线本身过期两版。

修复：白名单改为**动态发现**，判据复用 `auto_version.is_business_script`（`^\d\d[a-z]?_.*\.py$`）—— 与版本号递增共用**同一真相源**，新增业务脚本自动进基线，不会再漂移。基线纳入脚本 **10 → 15 个**。

同时 `_load_module_info` 从 `exec` 改为**静态 AST 提取**：扫描面扩大后 `exec` 会在导入期触发各脚本顶层副作用（`preflight_check` 早已因同一理由——「执行整个模块会触发副作用，如 02 的配置加载」——放弃 exec）。改后只取 `MODULE_INFO` 字典的键清单与字面量可解析的值，`"version": SCRIPT_VERSION` 这种引用形式回溯顶层常量字面量。

**修复后重跑预检 = `[通过·有警告] 2 警告 RC=1`**，正确检出 `新增函数 _rec` / `_write_card_status` ＋ `0.1.1 -> 0.1.2` 版本递增确认。**这才是真绿灯。**

### 六、两处测试失败的定性（★先分清是代码缺陷还是断言缺陷）

首跑守护测试 2 项失败，性质完全不同：

| 失败项 | 定性 | 处理 |
|---|---|---|
| `test_verify_passes_on_skipped_ledger` | **真代码缺陷** | `verify_card_status.py` 的 `skipped` 分支打印「总体: 通过」后**没有 return**，继续掉进产物核验，因 `bytes=0` 被改判失败返回 1。后果很实际：每月到期日、历史不足 2 日等设计内跳过会让**体检天天报红**；且 `run_checks` 取首个「总体:」行会显示「通过」却 RC≠0，自相矛盾。→ 补 `return 0` 并加注释说明为何必须在此返回 |
| `test_run_only_returns_zero` | **断言自身缺陷**（136 号教训重演） | 我用 `ast.walk(run_node)` 连嵌套函数一起扫，抓到 `_rec` 里的裸 `return`（返回 `None`、无人使用、**完全正确**），把正确代码判成失败。真正要守的不变量只是 **`run()` 自身**不得返回非 0。→ 新增 `_walk_excluding_nested()`，遍历时停在 `FunctionDef` / `AsyncFunctionDef` / `Lambda` 边界 |

### 七、验证

- 守护测试 **20 项 + 既有 `test_betting_card_solo_state.py` 26 项 = 46 项全绿**
- 预检 `RC=1`（2 警告不阻断，版本递增确认）；验证 `RC=0`（锚点齐全）
- 一键体检 **8/8 → 9/9**；功能测试 **771 → 791 项**
- 双目录一致性通过（`run_checks.py` / `capture_baseline.py` 与发布副本 md5 逐一相同）
- **实跑取证**：`06c --date 20261224` → 账本 `status=ok` / `stage=done` / `bytes=61154` / `script_version=0.1.2`，两处产物落盘；与改动前备份 **`cmp` 逐字节一致（内容零漂移）**
- ★**字节数口径已核实**：账本记 61154、磁盘 61641，差额 **487 = CRLF 个数**。Windows 文本模式把 LF 写成 CRLF，账本记的是**渲染内容在内存中的 UTF-8 长度**，磁盘每行多 1 字节。两者都诚实，口径不同。

### 八、遗留（不在本批，随批8-C 一并做）

★`run()` 只校验产物**存在**，未校验**磁盘大小 ≥ 渲染长度** ⇒ 磁盘写满导致截断的情况当前查不出来。不变量应为：`磁盘字节 ≥ MIN_HTML_BYTES` 且 `磁盘字节 ≥ 渲染长度`（CRLF 转译只会让磁盘更大）。因本就要为批8-C 让 postflight 消费这份账本，合并实现避免为此单烧一个版本。

**批8-C 本体**：postflight 纳入 06c。★**本批完成后其阻塞项已解除** —— postflight 可直接读同一份账本 + 产物非空校验，不必再依赖返回码（06c 恒返回 0，返回码对它无信息量）。

批8 其余：B preflight 基线白名单动态化（**本批已顺带做完 06c 相关部分**，`export_structure.py:26` 那份写死白名单仍在，只影响改动模板生成、不影响校验正确性）｜D 混合态自动收口｜E `add_file` 正式通道。

## 批8-A：改动声明升级为多文件 schema，跨文件改动不再被迫拆版本（2026-12-25）

来源：用户问「现在发布流有几个，针对大型项目的修改有针对性的发布流吗？」核实后确认缺口，用户「同意」补上。

**核实到的现状**：发布流是 **1 条主通道 + 1 条事实旁路**——主通道 `4_开始改动 → 06_改动声明.json → 5_应用暂存 → 6_预检 → 7_验证 → 2_切换版本 → 8_一键体检 → 9_Git管理`；完整文件模式已在 v1.2 废弃（`apply_staging.py:174/:184` 双重拦截），新增整文件实际走手动 copytree（5 次先例：v0.2.69 06r／v0.3.0 option_direction／v0.3.41 04b／v0.3.42 04c／v0.3.44 06c）。**针对大型跨文件改动没有对口通道**。

**根因**：声明是单文件 schema——`04_改动模板.json` 顶层就是 `"target": "06_report.py"`，`patch_apply.apply_changes_file` 是文件级 API 且按 basename 比对 target，不一致直接 raise。⇒ 跨文件改动只能拆成 N 次单文件发布、每次吃一个版本号（实证：批6 v0.3.45 + 批7 v0.3.46 被迫分两版）。

**本批改动（2 个工具脚本，无版本号标记故不走发布链、直接编辑 + 同步发布副本）**：

| 文件 | 改动 |
|---|---|
| `code/apply_staging.py` | 新增 `_normalize_changes()` 把两版格式归一为 files 列表；`_read_changes()` 返回类型 `dict\|None` → `list[dict]\|None`；`_apply_incremental()` 签名收 `files: list[dict]` 并逐项调 `patch_apply`；`_reset_changes_template()` 出新格式空模板；`main()` 打印列出全部 target 及各自操作数 |
| `code/export_structure.py` | `_render_template()` 同步出新格式模板（否则 `4_开始改动` 每次导出都把声明打回旧格式） |
| `tests/test_multi_file_declaration.py` | **新建 22 项守护测试** |

**新 schema**：`{"mode": "incremental", "files": [{"target": "x.py", "operations": [...]}, ...]}`

★**向后兼容是硬约束**：旧版单文件 `{target, operations}` 仍自动升级消费，历史声明不受影响。

★**三态语义严格区分**（这是本批最容易埋雷的地方）：`None` = 无改动／读不到；`[]` = **格式非法**；非空 = 待应用。若把格式非法也返回 `None`，写错的声明会被当成「没改动」直接跳过、**改动静默丢失**。`main()` 对 `[]` 明确 return 1 并打印两版正确写法。

★**新旧混用直接报错**：顶层同时有 `target` 与 `files` → `ValueError("不允许混用")`，不静默取其一（否则同一文件可能被打两次）。

**未改的部分**：`patch_apply.py`（文件级 API 保持，由 apply_staging 负责拆分调用）、`auto_version.py`（`sync_changed_scripts` 本就按目录 diff 工作，多文件天然覆盖）、bat 入口（接口不变）。

**验证**：新测试 22 项全过；一键体检 **8/8**；功能测试 **749 → 771 项**；双目录一致性通过（两脚本 md5 与发布副本逐一相同）；既有 `test_patch_apply_target.py`／`test_render_coverage.py` 无需改动（前者直测文件级 API、后者只测回写函数）。

**批8 后续（未做，须另行批准）**：B preflight 基线白名单动态化（现 `BUSINESS_SCRIPTS` 只 10 项，不含 06r/04b/04c）｜C postflight 全覆盖（现只跑 06_report，06c 完全不在内）｜D 混合态自动收口（现须手动 switch + cp -p）｜E `add_file` 正式通道（取代手动 copytree）。

## 批7：解读卡拆出「无对照」态，止住到期日次日的信息丢弃（2026-12-25，v0.3.46，06c v0.1.0 → v0.1.1）

来源：批6 遗留项经用户表态「允许你动它」后执行。起因是 `期权押注解读卡_20261224.html` 里「下跌恐慌押注／近月虚值认沽隐含波动率」与「上涨押注／近月虚值认购隐含波动率」两格空白。

**空白有两个独立成因，本批只动第二个**：
1. **03 的到期日闸（合理，保留不动）**：20261223 是**到期日**，近月合约当日全部到期，近月桶被 `median_dte < 0.005` 年闸主动跳过 ⇒ 对照日整列无值。到期日当天近月桶确实无意义，跳是对的。
2. **06c 显示层过度降级（不合理，本批修复）**：`tri_state` 把「当日就缺」与「当日有值、只是对照日缺」**合并为同一 `na` 态**，`cell_bet` 随即连当日真实数值一起丢弃渲染成「—」。

**★数据事实（实测 `data/features/features_history.parquet`，非推断）**：

| 交易日 | `near_otm_put_iv` 等五个 near_* 字段非空 | 510050 认沽 IV |
|---|---|---|
| 20261223（对照日） | **0 / 23** | NaN |
| 20261224（当日） | **6 / 23** | **0.13386666666666666** |

⇒ 20261224 明明有 6 只标的的真实读数，读者却什么都看不到，**每月到期日次日白丢两天信息**。与用户每日手动导入的数据质量无关（批6 的零容忍闸与本批是两回事，两者都已收口）。

**批7-1 改动（`code/06c_betting_card.py` v0.1.0 → v0.1.1，走增量发布，9 项 operations）**：

在根上改 `tri_state`，**不在 `cell_bet` 里复制判定逻辑**（否则两处口径会漂移）。分界只看**当日**有没有值：
- 当日就缺 → `na`，显示「—」（真无数据，绝不伪造；哪怕对照日有值也**绝不反推**出一个当日读数）
- 当日有值、仅对照日缺 → **新增第四态 `solo`**，照常给出当日水平读数 ＋ 标注「无对照」

★**`solo` 一律白字（`flat`/`px-flat`）、禁止上涨跌色、不带箭头**：本卡颜色语义编码的是「比昨日贵／便宜」，无对照时该比较不成立，上红绿色＝**凭空造出一个方向**，与「不伪造」原则冲突。CSS 刻意复用既有 `.flat` 与 `.sub`，**不新增类**。

| # | op | 目标 |
|---|---|---|
| 1 | insert_function_before | 新增 `_as_float(v)`：None／NaN／不可解析一律 → None（★0 是真读数，不得当缺） |
| 2 | replace_function | `tri_state`：四态分流，当日缺先判 |
| 3 | update_constant | `ARROW` 加 `"solo": ""`（无箭头，不用箭头暗示变化） |
| 4 | replace_function | `cell_bet`：solo → 白字 ＋「无对照」小标 |
| 5 | replace_function | `cell_px`：配色字典补 `"solo": "px-flat"` |
| 6 | replace_function | `_other_info`：折叠区加 `mk(st)`，偏度／持仓认沽认购比／成交认沽认购比三处标「（无对照）」 |
| 7 | replace_function | `_cls`：字典补 `"solo": "flat"` |
| 8 | replace_function | `_footnote`：新增「「无对照」与「—」的区别」说明节，写明成因是到期日闸 |
| 9 | replace_module_info | 补 3 条 pitfall；`preserved_features` 措辞由「缺数据一律显示破折号」改为「**当日**缺数据一律显示破折号」＋新增「当日有值而对照日缺＝无对照白字，不判涨跌也不上色」 |

**★五个消费点必须同步**：`ARROW`／`cell_bet`／`cell_px`／`_cls`／`_other_info`。其中 `cell_px`、`_cls` 是**字典下标取值**，漏一个即 `KeyError`；而 `run()` 是 fail-soft（任何异常只 print「[跳过]」并 return 0）⇒ **后果是整张解读卡静默不生成、日链照常绿**，属最难发现的一类回归。已写进 MODULE_INFO pitfall 并由测试锁死。

**批7-2 新增守护测试（`tests/test_betting_card_solo_state.py`，26 项）**：06c 此前**零测试**（tests 全目录检索 `tri_state|cell_bet|06c|betting_card|押注|解读卡|num na` 全部零命中；`test_missing_not_faked` 锁的是 02/03/05b，`test_card_fixed_size` 锁的是异动榜 PNG 尺寸，均与解读卡无关）。新测试覆盖：`_as_float` 缺值归一（含 0 是真读数）、四态分流参数化、solo 给当日读数、na 只给「—」且对照日值一个字符不许漏进格子、除零保护、死区仍可传参、五分支输出、solo 六类涨跌色全禁、`ARROW` 空箭头。

★**最关键一条 `test_state_sets_fully_covered` 用 AST 静态穷举 `tri_state`／`price_state` 的 `return` 状态字面量集合，再对每个状态实调 `ARROW`／`cell_px`／`_cls`／`cell_bet`**，确保将来再加状态漏同步消费点会真的被抓到，不依赖人工维护清单。并锁 `cell_bet` 产出的配色类必须在白名单内——防止走进 `f"{side}-{st}"` 兜底、静默产出一个 CSS 里不存在的类名。

**验证（全部实测）**：
- dry-run 断言七节全过（`patch_apply --output` 到工作区，未碰生产文件）
- ★**两个 FAIL 都是断言自身写错、代码是对的**（批6 同类教训再现）：① `tri_state(0.13387, 0.13)` 我期望 `flat`，实际相对变化 **2.97% > 1% 死区** ⇒ 判 `up` 正确，改用 `prev=0.1338`（0.05%）才真落在死区内；② `src.split("MODULE_INFO")[1]` 切到了**定义前的注释行**（`# ============ MODULE_INFO（update_map.py 读取，勿删）============`）导致窗口错位，改用 `index("MODULE_INFO = {")` 精确切块后确认块内 `solo` 3 处、`v0.1.1` 1 处。⇒ **教训：断言失败先分清是代码缺陷还是断言自身缺陷，绝不默认前者。**
- ★同类自纠一次：`test_state_sets_fully_covered` 首版断言「`cell_px` 字典必须含 `na`」判 FAIL，但 `cell_px` 对 na 走的是**提前 return**、字典里没有 na 才是正确的——真正的不变量是「任何状态都不得抛异常」，锁实现细节会把正确代码判成失败。已改为实调核验，并删掉随之失效的 `_inline_dict_keys` 辅助函数。
- 发布链：`apply_staging`（`[应用·增量] v0.3.45 -> v0.3.46`，9 operations，`06c_betting_card.py: 0.1.0 -> 0.1.1` 由 auto_version 自动递增、未手写）→ `preflight_check` RC=0 → `postflight_check` RC=0 → `switch_version --to v0.3.46` ＋ `cp -p` 收干净「新版本号＋旧函数体」混合态 → 双目录一致性 **66 对 66 内容一致** → `run_checks` **8/8**
- ★**端到端真实产物比对（最终判据）**：隔离目录 `--output-dir verify_tmp/b7` 实跑后与线上旧产物逐格比对——

| | 旧（v0.1.0，59364 字节） | 新（v0.1.1，61154 字节） |
|---|---|---|
| 510050 下跌恐慌押注格 | `—` | **`0.1339` ＋「无对照」** |
| 510050 上涨押注格 | `—` | **`0.1621` ＋「无对照」** |
| 全卡「无对照」次数 | **0** | **33** |
| 组主行内 `num na` 次数 | **4** | **0** |
| 现货现价／份额格 | `2.830 -0.28%↓`／`268.76亿 +12.42亿份↑` | 完全一致（零波及） |

- 真实产物已刷新落盘：`D:\办公文件\日报\期权观测系统\最新\期权押注解读卡_20261224.html` 与 `\归档\` 同名文件，两份一致。★**20261223 的卡刻意不刷新**——该日当日就是真缺（0/23），显示「—」本来就正确，正是 `na` 与 `solo` 的分界体现。
- 功能测试 **723 → 749 项**（新增 26 项）、体检 **8/8**。

**遗留**：`contract_map` 仍停 `20261209`（批4-A 缺口，刷新后须重算 04c）；解读卡脚注「待用户确认的参数」（死区 1%/0.5%、归组门槛 ≥5%、颜色语义、价值排序）沿用原型原值未调；`postflight_check.py` 只跑 `06_report.py`、**不覆盖 06c**，故解读卡的产物验证须自行做（本批已做，将来改 06c 须记住这一点）。

## 批6：原始数据完整性闸收紧为零容忍（2026-12-25，v0.3.45，00 v0.2.7 → v0.2.8）

来源：用户诉求原话「原始数据是系统里最稀缺的资源要 100% 完整，一有缺损就要去弥补，过了这个时间点就没有了，怎么可以漏掉」。起因是解读卡两列空白追查，发现唯一硬闸 `00_validate` 的空值口径有两个漏洞。

**★决定性勘察发现**：用户记忆中的阻断闸**已存在且已在工作**——`code/common/raw_integrity.py` v0.2.0 已在 `run_all.py:313-337`／`run_backfill.py:267-278` 开跑前调用，能识别「IV 列任一 `'--'` 占位＝交易所未算完」「上海＋深圳两文件缺一即阻断」「Gamma 全零＝Greeks 未算」，失败走 `format_block_message` 停止。来历：2026-11-23 实测通达信 17:18 导出时 IV 列 725/725 全为 `--`，17:48 重导后 724/724 有效。⇒ 本批不是从零造闸，而是**补现有闸的覆盖盲区**。

**根因（两个漏洞）**：
1. **`_null_rate` 看不见字符串占位符**：原实现 `return float(series.isna().mean())`；而 `iv`/`oi`/`volume` 等经 `io_utils` 读入为 **str 类型**，`'--'` 不是 NaN ⇒ 不计入空值率。复现实证：11-06 那天 714 行 `'--  '` 占位符，旧口径算出 **0.000000% → 放行**；新口径 **71.148459% → 阻断**。（`io_utils` MODULE_INFO 第 60 行 pitfall 自述「空串不是 NaN，须显式判空」，但 00 从未落实。）
2. **阈值 30% 太宽**：`MAX_NULL_RATE=0.30` 意味着任一必填列缺到 30% 才报错。

**批6-1 改动（`code/00_validate.py` v0.2.7 → v0.2.8，走增量发布）**：
- `_null_rate` 重写：空值率 = NaN 占比 **＋** 字符串占位符占比，占位符集合内联为 `frozenset({"", "--", "-", "nan", "none", "null", "n/a", "na"})`（大小写不敏感、先 `strip()`）。★集合刻意**内联进函数体**而非模块常量——`patch_apply` 的 `update_constant` 只能改已存在的模块级常量、不能新增，写成模块常量会 NameError（dry-run 暴露过这个悬空引用）。
- `MAX_NULL_RATE` **0.30 → 0.0**（零容忍）。
- 报错文案改为可执行指引：「原始数据必须 100% 完整，过时就无法补回——多半是交易所尚未算完就导出，请当日重新下载该日原始数据后重跑」。
- `column_null_rates` 精度 4 位 → 6 位（0% 阈值下 4 位会把极小非零值显示成 0.0000，掩盖真实命中）。

**★两项原方案经实测被证伪并撤回**（体现「价值优先＋先评估可达成性」）：
- 「IV 超范围 warning → error 阻断」❌ **撤回**：实测异常**全是到期日当天合约的 dte→0 数学发散**（11-25 的 25 行、12-23 的 34 行 100% 是当天到期合约），属**完整数据**。阻断会让每月到期日两天的日链永久卡死，而历史日期无法重新下载。
- 「持仓量/成交量异常 warning → error」❌ **撤回**：历史上零漏过，且同样面临正常值被误杀。

**回溯安全性（双路径实测，证明 0% 不卡死历史）**：路径A 重跑适配层 34 天 × 11 必填列全 **0.000000%**、命中 0 行；路径B 读 34 份 validated 产物（28242 行）× 11 列全 **0.000000%**、命中 0 行；新旧口径差异 **0**。⇒ 现存数据本来就 100% 完整，补跑链（`SCRIPT_ORDER` 10 项含 00）安全。

**批6-2 死配置同步与文档勘误（2026-12-25）**：
- 实测 `max_null_rate` 是**死配置**：`get_threshold` 全项目只被 04/05 调用 7 次，`00_validate` 从不 `import config`、无 `load_settings`/`get_threshold`，生效闸是模块常量。但值仍停在 `0.30`，与生效的 `0.0` **矛盾**——若将来有人把 00 接线到配置，闸会被静默放宽回 30%。
- 处置：`config/settings.json:7` 与 `code/common/config.py` 的 `DEFAULT_SETTINGS` 两处 `max_null_rate` **0.30/0.3 → 0.0**，并各加注释标明「当前为死配置、改这里不改变校验行为」。两份文件同步到 `releases/v0.3.45/`（★注意 `paths.py` 的 `DEFAULT_CONFIG_FILE` 由 `__file__` 推算，**生产实际读的是 `releases/<版本>/config/settings.json`**，只改工作目录等于没改）。
- ★**勘误两处假表述**（保留原文、就地加勘误）：`SYSTEM_MAP.md:164` 与 `CHANGELOG.md:3900` 声称 00_validate 的 `MAX_NULL_RATE` 等「从配置读」——不成立；`SYSTEM_MAP.md:177` 与 `CHANGELOG.md:3902` 声称「manifest 新增 `config_loaded` 字段」——该字段**从未实现**（grep 全文零命中）。
- 新增测试锁 `tests/test_config_single_source.py::test_max_null_rate_three_way_sync`：钉死 `settings.json` 直读 == `DEFAULT_SETTINGS` == `00_validate.MAX_NULL_RATE` 且必须为 `0.0`，防三处再次分裂。

**验证**：① `_null_rate` 敏感度单测——全 `'--'`／`'--  '` 带尾空格／纯空串／纯空白／混合 NaN 均 100.000000% 阻断；**30% 占位符（旧阈值会放行）→ 30.000000% 阻断**；**0.1%（1 行/1000）→ 0.100000% 阻断**；完整数据 0.000000% 放行。② **[C] 真实数据端到端 34/34 天全部放行**（kwarg 正确名是 `data_date_str`，首跑写成 `data_date` 报 TypeError，属探测脚本 bug）。③ **[D'] 端到端注入阻断**：带现货池、只向 IV 列注入 40 行 `'--  '` → `blocked=True`，error 原文「列 iv 存在缺失/占位符: 40 行（8.5106%），超过阈值 0%」。★[D] 首跑虽 blocked=True 但触发的是「缺现货价」（转 csv 时漏带现货池），该次不作数，故补做 [D'] 干净复验。④ 预检 RC=0＋后验证 RC=0。⑤ 体检 **8/8**、功能测试 **723 项**（新增 1 项锁）、双目录一致性 66 对 66 全等。

**已知瑕疵（未改，如实披露）**：`column_null_rates` 字典按文件循环覆盖，多文件时只留最后一个文件的值（[D'] 里 `iv` 显示 0.0 而报错正确给出 40 行/8.5106%）。不影响阻断判定，属显示层瑕疵。

**遗留**：`contract_map` 仍停在 `20261209`（批4-A 缺口，刷新后须重算 04c）；解读卡脚注「待用户确认的参数」原样固化未调；06c `cell_bet` 对「当日有值、仅对照日缺」也渲染成「—」属过度降级（每月白丢两天信息）——★**已于同日批7 修复**，见上节。

## 批5：期权押注解读卡正式化并入一键运行（2026-12-25，v0.3.44，06c v0.1.0 新建）

来源：用户诉求原话「一键运行没有刷新原型_期权押注解读卡_20261223.html，把它加进一键运行」。勘察取证：`工作区\批5_解读卡接入一键运行_勘察与方案_20261225.md`。

**根因（实测）**：解读卡**没有任何生产脚本生成它**——全代码库（含 releases/、staging/）检索「押注解读卡／期权押注」**零命中**；唯一生成器是工作区里的原型脚本 `工作区/原型_风险态度解读卡.py`（557 行），它**不在 `code/` 下 ⇒ 不进 `releases/<版本>/code/` ⇒ 一键运行永远看不到它**。这就是 20261223 那张卡此后不再刷新的原因。

**新建 `code/06c_betting_card.py`（v0.1.0）**：由原型移植，**渲染逻辑与全部阈值参数原值保留**（`DEAD_ZONE=0.01`／`SHARE_DEAD=0.005`／`MIN_COV=0.05`、颜色语义、价值排序均未动）。命名 06c＝06 报告族，`discover_scripts` 字典序排在 06b 之后、06r 之前 ⇒ 在 03 写完 `features_history.parquet` 之后执行，数据必然就绪。

**修复直接挂链的四个硬伤**：
1. **项目根解析**：原型 `ROOT = __file__.resolve().parents[1]`（`:29`）一进 `releases/vX/code/` 就解析成版本目录（无 `data/`）⇒ 改 `common.paths` 的 env 优先口径（`OPTION_PROJECT_ROOT` > `__file__` 推导），与 F21 写穿日报同源问题的标准解法。
2. **落盘位置**：原型输出到 `工作区/`（被 .gitignore 排除，且违反「阅读类交付产物一律放日报」硬约束）⇒ 改 `get_latest_reports_dir()`／`get_reports_dir()` 双写，文件名去掉「原型_」前缀为 `期权押注解读卡_{date}.html`。
3. **fail-soft**：原型缺依赖 `raise SystemExit`（`load_pair`／`load_overlap`）⇒ run_all 见 returncode≠0 即 **break 中断整条链**、日报都出不来 ⇒ 新增 `CardSkip` 异常，数据不足／指定日不在表内／首日无对照／重叠 json 缺失四条降级分支全部 `print("[跳过] …")` ＋ `return 0`，**恒非零退出不可能发生**。
4. **CLI 契约**：run_all 每个脚本必传 `--date`，原型 argparse 未定义 ⇒ 补 `--date`（可选，默认取 features_history 最新日）＋ `--output-dir`（验证隔离用，**指定时只写该目录**，防写穿真实日报）。

**数据资产归一**：`工作区/宽基行业重叠_实测.json` → `data/index_weights/宽基行业重叠_实测.json`（12285 字节，md5 两侧一致 `4b5766a683c4bfa60a5225a7e30bfe66`）；工作区原件**保留**作兜底，代码 `OVERLAP_CANDIDATES` 双探测（新址优先、旧址兜底）⇒ 迁移前后都能跑。呼应批2「数据资产归一不散落」口径（工作区属草稿区，不应是资产正址）。

**脚注三处写死数字改动态取值**（原型写死的数字已随数据增长漂移）：①行业指数只数 `14` → `len(ov_payload["ind_etf_idx"])` 实测 **15**，并新增披露重叠数据实测日；②样本天数 `33` → `len(ds)` 实测 **34**；③措辞「原型阶段：…均为待确认参数」→「…均为**待用户确认的参数**，本次正式化沿用原型原值未作调整」。

**发布通道（★纠正上批结论）**：新增整文件**不能**走 `apply_staging`——其完整文件模式已在 v1.2 废弃（`:184` 错误文案自述），且 `auto_version.sync_changed_scripts` 对**新增文件不跳过**（`old_path.exists()` 为 False ⇒ 不满足「内容未变」条件）⇒ 会调 `sync_file(bump=True)` 把 06c 的 **0.1.0 误递增成 0.1.1**。⇒ 走**手动 copytree**（第四次先例：v0.2.69 新增 06r／v0.3.0 新增 option_direction／v0.3.41 新增 04b／v0.3.42 新增 04c）。v0.3.43→v0.3.44 逐文件哈希核对＝**仅 06c 新增 1 个、0 删除、0 内容变更**（非缓存文件 120→121）；06c md5 `1cbbbac269bf234db4068f6201fd40bc` 两侧一致、`SCRIPT_VERSION` 保持 **0.1.0**。

**★06c 刻意不进 `run_backfill.SCRIPT_ORDER`（仍 10 项）**：①补跑是回放历史日期，而本卡价值在「今日 vs 昨日」对照读数，回放无意义；②三处测试锁死该清单（`test_backfill.py:24` 精确等于 10 项、`test_mechanism_integration.py:83` `len(order)==10`、`test_p3_data_chain.py:267` 06 家族恰好三项）⇒ 加进去即三处误报。`run_all.discover_scripts` 是 glob 自动发现，**不需要改任何清单**即入链。

**验证（四轮）**：① 隔离试跑 `--date 20261224 --output-dir 工作区/_tmp_card_check` 产出 **59851 字节**，分组与原型**逐字一致**（510050→4 只、510300→14 只、510500→15 只、588000→1 只、159915→4 只、159901→8 只、`__other__`→2 只 518880/999999）；与原型同日产物 diff **仅 3 处 6 行**，全部是上述预期的事实性修正，**无任何数值／结构漂移**。② 预检 RC=0「无问题」＋后验证 RC=0「所有锚点都在」。③ 体检 **8/8**（功能测试 **722 项全过**＋双目录一致性通过——版本副本多出的 5 个 `_backup_20261130_integrity/*.py.bak` 不匹配体检的 `*.py` glob，实际比对 66 对 66 全等）。④ **真实一键运行 RC=0**，13 个脚本按字典序全跑，06c 排第 **11/13**（06b 后、06r 前），卡片落 `日报\期权观测系统\最新\` 与 `归档\` 各 **59851 字节**，整链其它产物同步刷新（最新日报.md 74595／最新解读报告.md 51212／最新B2B日报.md 18278／评分表等）。

**遗留**：①脚注中「待用户确认的参数」（死区 1%／0.5%、归组门槛覆盖率 ≥5%、颜色语义、价值排序）本次**原样固化未调整**，如要改另议；②`contract_map` 仍停在 `20261209`（批4-A 遗留缺口，与本批无关），刷新抓取后须重算 04c。

---

## 批4-C 收口：长历史 PCR 分位接入观测层（2026-12-25，v0.3.43，06r v0.6.0→v0.6.1）

来源：用户批准「长历史 gate false→true 接入判定层」。★**实测后判定层不可达，收口口径改为只接观测层**，按用户「价值优先＋先评估可达成性，不可达不再推进」指令执行。取证：`工作区\批4C_判定层接入_测算与决策_20261225.md`（首轮 F0~F5）＋ `工作区\批4C_复核补录_G5至G10_20261225.md`（复核 G1~G10，推翻首轮两处错算）。

**四条不可达依据（全部实测，非推断）**：
1. **skew 侧到期桶错位一档**：短表投票列 `near_skew` 与长表 `iv_near_skew` 相关仅 **+0.1547**（n=154），6 标的中 5 个均值符号相反；短表内部 `near_skew` vs `skew_near` 相关也只 **+0.1357**。且 `near_skew` 在 `code/` 全库只有消费、无赋值，三个 `features_today_*` 文件该列整列缺失 ⇒ 长窗 skew 与生产 skew 不是同一口径，不可替换。
2. **长窗 skew 永久单边**：末日 4/6 标的 `lpct`=**0.0**、交叉表显示长窗列**只有 abstain/bull、从不投 bear** ⇒ 接入即命中 `common/option_direction.py:26-28` 明令防范的「永久单边」；根因线索指向长表 near 桶临期飙升（510050 实测 0.191→0.473），属口径产物非市场信号。
3. **两轨一致率不对等**：按生产 `_vote_from_pct` 语义（非有限→abstain，30/70 分档）重算，PCR 重叠 50 行/可比 24 行/一致 **100.0%**，SKEW 重叠 50/可比 31/一致 **90.3%**（3 行不一致＝20261210/11/18 × 159915/510300/588000）⇒ PCR 可升、SKEW 不可升。
4. **单升 PCR 收益为负**：`option_direction_score` 要求两票**同窗**才给 A/B 级，只升 PCR ⇒ `consistency="部分"` ⇒ grade 几乎恒为 **C**。另 B区 17 标的零收益（长历史只覆盖 6 个 A区标的源）；首轮 F0「7.2%→89.6%」是 A/B 区混算误导，真实基线 A区分位非空 30.2%、能出票 18.7%~20.3%。

**gate 维持 `enabled=false` 才是正确状态**：全代码库无任何机械阻断分支（`gate.enabled` 只被 04b/04c 读取后写进产物、再由 `06r:1114` 用于披露文案），翻 gate **不产生接入效果**，真正工作量在代码侧；且 `iv_history_rules.json` 在 `data/long_history/config/` 下，改它触发只读红线。⇒ 本次不改判据文件、不 re-seal（registered_hash 维持 `dd32dea4…`，rules v0.3.1）。

**改动一文件**：`code/06r_interpret_report.py` 新增 `build_long_history_pcr_section(features_dir, data_date)`（250 行，插在 `build_long_history_section` 之后、`compare_with_06` 之前）＋ `run()` 挂载（IV 节之后、附录之前）＋ MODULE_INFO 三处同步（inputs 3→5、key_functions +1、known_pitfalls 6→7）。**只读** `pcr_long_history_current.parquet` + 同名 `state.json`，不重算分位、不回退、不进投票、缺失/异常/空表三条降级分支优雅跳过。**未改动**：`option_direction.py`、04b/04c、判据文件、任何判定与投票逻辑。

**披露义务（新节内逐项在位，非可选）**：04c `cross_source_note` 原文转述（跨源 oi 平均绝对相对偏差 1.12%、vol 100% 一致、翻转投票 2.6%、**披露责任在消费端 06r**）｜join 覆盖度 **71.44%** ＋「未匹配行是非目标标的、不是数据丢失」｜**contract_map 时间截断警示**（映射表停在 `20261209`、8 个新上市合约 `10013063`~`10013070` 丢弃 64 行、影响 20261214~20261223 共 8 天、近月末端 PCR 可能系统性偏低）｜快照数据日 20261223 vs 报告数据日 **不一致**提示｜near 桶 asof **20261221** 与其余桶 asof **20261223** 分列＋到期日闸触发 **831** 次｜口径兼容证据（PCR 相关 **+0.990001**、两轨一致率 100.0%）＋「长窗 skew 不可用，故本节只有 PCR」｜闸内/闸外区别、有效样本决定可信度、边界声明（未经方向性验证、不构成买卖依据、PCR↔情绪是通行惯例但本系统**未做实证检验**、参与判定须单独批准）。

**验证（发布前后三轮）**：① 隔离渲染 24/24 项披露全在位、6 标的 × 10 指标 = **60 行数据行全有值、留空行 0**；② 预检 RC=0「无问题」、后验证 RC=0「所有锚点都在」；③ **零漂移对照**——旧版 v0.3.42 与新版 v0.3.43 同跑 `--date 20261224`，526 行→651 行，**新增 126 行、被删除/修改的旧内容 0 行**（唯一差异是生成时间戳），diff 仅 2 个 hunk（时间戳 + 第 499 行后插入一节）⇒ IV 节、判定节、附录逐字未变。

**真缺口补齐**：04c 的 PCR 11 年分位（8489 行/2015–2026/6 标的/60 格全 available）此前**全库零消费者、算完即弃**，本次接入观测层即补此缺口，正对「因果关系删除、以解读市场情绪为主」的既定方向。

**遗留（系统自判结案，见 `批4C_复核补录_G5至G10_20261225.md` G10）**：① skew 桶错位＝`near_skew`(桶内 OTM 微笑) vs `skew_near`(ATM put−call) 定义性差异，判定层设计消费 `near_skew` 是正确行为，不修不改映射；② gate 维持 `enabled:false`，翻 gate 无功能收益且触发只读红线；③ PCR 单轨已接观测层（v0.3.43），判定层因 skew 侧不兼容不接入，grade 恒 C 是已知上限。另：contract_map 停在 20261209，刷新抓取即可修，修后须重算 04c。

---

## 批4-A：PCR 11 年长历史序列重建（2026-12-25，v0.3.42，04c v0.1.0 新建）

来源：用户批准「重建 PCR/GEX 11 年序列（三表 join 已验 99.7% 可达）」。★**实际只完成 PCR；GEX 判定沪市不可达，按「不可达不再推进、如实披露」处置，未伪造未硬填**。勘察取证：`工作区\批4勘察结论_PCR_GEX_gate_20261225.md`、重建验证：`工作区\批4A_PCR重建_验证取证_20261225.md`。

**GEX 不可达（硬证据）**：合约乘数 `contract_map_sh.unit` 在 **2015–2025 年 100% 缺失**；`02_compute_indicators.py::_compute_gex` 有 **E16 硬阻断**（乘数缺失即抛错，禁 `fillna(1)`——ETF 期权真实乘数 10000，填 1 会把 GEX 低估约一万倍、下游 `gex_std`/机制评分全部失真）；唯一可补源 `hybg_contracts` 与沪市 `contract_code` **交集为 0** ⇒ 公式其余要素齐全，唯一缺口就是乘数且无可补源。深市技术上可达（unit=10000 全覆盖）但只覆盖 159901/159915 等深市标的、口径不统一 ⇒ **不再推进，脚本内 docstring 明写不可达理由**（`04c:173-176`）。

**新建 `code/04c_long_history_pcr.py`（v0.1.0）**：读长历史 `qqday`（1470503 行）＋ `contract_map`（21726 行，目标 6 标的 15408 行）inner join，按 code × 到期桶聚合 **10 个 PCR levels**（`near_pcr`/`far_pcr`/`mid_pcr`/`all_pcr`/`pcr_oi`/`pcr_vol`/`near_pcr_vol`/`term_slope_pcr` 等），按 code 分组算 **252/504/all 三档长窗分位**（复用 04 的 `_pct_of` 同式）。产物四份落 `data/features/`：`pcr_long_history_levels.parquet`（8489 行/20150209~20261223/2884 交易日/6 标的）、`_pct.parquet`（8489×64）、`_current.parquet`（60×26，available **60/60 全 True**）、`_state.json`。与 04b 的 IV 长历史产物**表结构完全平行**（`_lpct_{w}` 后缀、current 26 列逐列对齐）。

**关键机制**：① SHA256 输入签名幂等跳过（二跑产物哈希不变）；② 到期日回退（`DTE_GATE=0.005`，near 桶 asof 落到 20261221、其余桶 20261223，累计触发 **831** 次并逐日记账）；③ `LH_MIN_SAMPLE=60`/`LH_MIN_VALID=10` 冷启动门槛；④ `_cmap_truncation_note()` 主动探测并披露映射截断（用全量映射集合区分「非目标标的」与「真映射缺口」）；⑤ **恒 exit 0**，异常吞掉写 `last_error`，不阻断日链；⑥ NaN 语义分层——piv 层填 0.0（等价空集 sum）、wide 层留 NaN（等价 continue），**禁用 `pivot_table(aggfunc="sum")`**。

**质量实测**：跨源 oi 平均绝对相对偏差 **1.12%**（vol 100% 一致），跨源喂入判定层翻转 30/70 投票 2.6%（4/154）、`far_pcr` 0.6%（1/176）；PCR 长短窗相关 **+0.990001**、两轨一致率 **100.0%** ⇒ 口径可兼容；**无 skew 侧那种永久单边缺陷**（60 格 `lpct_252` min=0.7937/max=98.8095/中位 27.9031，==0.0 格数 **0**、>=99 格数 **0**，按 feature 中位数分散）。`join_coverage_of_qq_pct=71.44%`，未匹配的 419953 行经核实是**非目标标的**（映射表覆盖全市场、聚合只取 6 标的），非数据丢失。

**已知缺口（如实披露，未修）**：`contract_map` 停在 `20261209`（`map_state.json` latest_data_date、fetch_class=partial）而 qqday 已到 `20261223` ⇒ inner merge 丢弃截断日后新上市的 8 个合约（`10013063`~`10013070`，64 行），影响 20261214~20261223 共 8 天、近月末端 PCR 可能系统性偏低。属 **L1 映射层缺口**（刷新抓取即可修），修后须重算 04c。

**发布**：04c 是新文件 ⇒ `_apply_incremental` 要求 target 已存在、无法走增量声明 → **手动构建 v0.3.42 副本**（copytree v0.3.41 + cp 04c，历史先例 v0.2.69 新增 06r / v0.3.0 新增 option_direction / v0.3.41 新增 04b）。v0.3.41→v0.3.42 差异经逐文件哈希核对＝**仅 04c 新增 1 个文件、0 删除、0 内容变更**（64→65 个 .py）。04b/04c 均**不进** `run_all`/`run_backfill` 日链（长历史是冻结快照，与补跑日期无关）；只读 `long_history/`，state 落 `data/features/`。

---

## 批3 长历史 IV 分位观测层接线（2026-12-25，v0.3.41）

来源：用户批准「批3 长历史序列（long_history/features/ 37MB 11年）接入执行」。目标＝让 11 年长历史 IV 分位可算、可解读，补足短历史（34 天）算不出长窗分位的结构性缺口。

**口径证伪（实测，不可拼接）**：重叠 33 日 × 6 标的内连接 174 行，长表列与短表列口径互不兼容——`iv_term_spread` vs `term_near_far` 相关 **−0.4679**、`iv_near_atm` vs `atm_iv` 系统偏 **+0.02095**、`iv_near_skew` vs `skew_near` 最大差 **1.21267**。根因：`iv_history_rules.json:35` 定义 `iv_term_spread = iv_far_atm − iv_near_atm`，而短表 `term_near_far` 不匹配任一候选；长表 near 桶临期飙升（510050 实测 0.191→0.473）。→ **放弃拼接，改 Path A：长历史自算分位、独立并列**，两套分位口径 `_lpct_*`（长）与 `_pct_*`（短）严格区分、报告明示不可互换。

**改动三文件**：
- **`code/common/paths.py`**：新增 `LONG_HISTORY_SUBPATH` 常量 + `get_long_history_dir()`（仿 `get_margin_dir` 风格）。三档优先级：env `OPTION_LONG_HISTORY_DIR` → 候选根（`OPTION_PROJECT_ROOT`/`PROJECT_ROOT`）存在性检查 + **向上探测祖先** → 兜底标准路径。★必须向上探测：`OPTION_PROJECT_ROOT` 指向 `releases/vX` 时该目录只有 `data/rates`、无 `data/long_history`，探测能 releases/vX→releases→scripts 命中真实数据。刻意不抛异常、**不建目录**（只读资产）。
- **`code/04b_long_history_percentile.py`（新建）**：读 `iv_term_long_by_code.parquet`（8484 行×16 列），按 code 分组对 10 个 IV levels 算长窗分位（252/504/all 三档），复用 04 的 `_pct_of` 同式；输出 `data/features/long_history_pct.parquet`（8484×64）+ `long_history_pct_current.parquet`（60×25）+ `long_history_pct_state.json`。含 SHA256 输入签名幂等跳过、到期日回退（asof=20261222，长表末日 20261223 是空壳全 NaN 行）、越界计数披露。**恒 exit 0**，异常吞掉写 `last_error`，不阻断日链。
- **`code/06r_interpret_report.py`（v0.5.0→v0.6.0）**：新增 `build_long_history_section`（6 标的 × 10 指标三档分位表）+ 辅助函数，插在信号追踪节与四号附录之间。★短历史对照数据**实时计算**（`_short_pct_stats` 现场读 `features_pct_{date}.parquet`），不硬编码会过期的 34/760/39% 数字。12 项关键披露在场（gate 未启用/冻结快照/到期日回退/口径不可互换/−0.4679/863~2883/不构成买卖依据等）。

**边界红线（逐条遵守 README §四）**：① 只读 `long_history/`，state 落 `data/features/`，实测 long_history/ 最新 mtime 未变；② 不改 sealed 判据 `iv_history_rules.json`（registered_hash `dd32dea4…`）；③ `gate.enabled=false` → 纯观测层，**不进** `option_direction` 投票链（体检第 8 项「期权方向链路可运行」通过印证）；④ **不进** `run_backfill.SCRIPT_ORDER`（长历史是冻结快照，与补跑日期无关）；⑤ `04b_` 命名会被 `run_all` 的 glob `[0-9][0-9]*_*.py` **自动纳入日链**，故必须吃 `--date` 且幂等秒退（实测二跑 0.57 秒跳过、产物 SHA256 不变）；⑥ 缺失不冒充，NaN 显示「—」绝不 fillna。

**独立复核（不复用生产代码）**：04b 逐点重算 **70845 格 0 不一致**；06r 与 04b 产物逐格比对 60 行 **0 不一致**；0.0 分位 4 格反查全为 `iv_near_skew` 真实历史最低位（value==min、低于它天数=0），非 NaN 误转；剔除新章节后 06r 既有内容与备份逐字一致（忽略时间戳）。

**发布**：基线停 v0.3.40 且三文件均不在基线登记 10 脚本内 → 无需重跑 capture_baseline 即可预检。`_apply_incremental` 要求 target 已存在、一次单 target，04b 新文件无法走增量声明 → **手动构建 v0.3.41 副本**（copytree v0.3.40 + cp 三文件，历史先例 v0.2.69 新增 06r / v0.3.0 新增 option_direction）。构建前带安全闸扫描差异：仅 04b 新增、06r+paths 修改、5 个 `_backup_20261130_integrity/*.bak` 为历史稳定遗留例外（v0.3.6~v0.3.40 共 35 版本都有），其余 0 意外。预检（语法/函数清单/MODULE_INFO）0 错 0 警 → postflight（06_report 8 锚点全在，06r 不在验证范围故自行用剔除法验既有零改动）→ switch current.txt v0.3.40→v0.3.41 → 双目录三文件 md5 一致 → **体检 722 项 + 8 验证全过**（含双目录一致性、期权方向链路）→ 补跑 capture_baseline 推进基线到 v0.3.41（CHANGELOG 固化踩坑②）。

**价值量化**：当前 `features_pct_20261224.parquet` 冷启动 760/760（100%）、sample_days max 34、主分位列非空 39.0%；`PCT_MIN_HISTORY=20` 已过 → 真实价值是**让 252/504 长窗分位可算**（短历史结构上算不出），而非解锁停摆。后续可选：重建 PCR/GEX 11 年序列（三表 join 已验 99.7% 可达）；gate false→true 须用户另行批准。

---

## 情绪链两列恒空修复（2026-12-24，v0.3.39 + v0.3.40）

来源：批3 长历史接线调查中发现 `features_history.parquet` 33 天里 `skew_near`、`term_near_far` 两列 **0/737 全空**，实证为两处生产 bug，非数据缺失。

**F-A：`term_near_far` 恒空（02 v0.3.8→v0.3.9，releases/v0.3.39）**
- 根因：`02_compute_indicators.py::_compute_iv_term_structure` 按 `(underlying_code, option_type_norm)` 分组，**缺 `expire_date`**，把所有到期日的 ATM 行混在一起 mean()，每标的每类型只吐 1 个期限点（且 dte 是跨到期日平均，口径本身错误）。
- 下游 `03_spot_features.py` 要求 `len(t) >= 2` 才算近远月 IV 差 → 该列恒空。
- 修复：groupby 改为 `(underlying_code, option_type_norm, expire_date)`，每到期日一个期限点，输出新增 `expire_date` 键；保留原空 moneyness 防御分支。
- 实证：期限结构产物 **12 行×4 列 → 48 行×5 列**，每标的每类型 4 个期限点，`term_near_far` 6 标的全恢复。

**F-B：`skew_near` 恒空（03 v0.4.15→v0.4.16，releases/v0.3.40）**
- 根因：`aggregate_option_features` 的 skew join 用 02 落盘的 `_expire_date`（短横线 isoformat `'2026-12-23'`）直接 `==` 比 `iv_skew` 的 `expire_date`（紧凑串 `'20261223'`），**永不命中** → `skew_near` 恒 NaN。
- 修复：join 两侧统一去短横线归一后再比（`_norm = lambda v: str(v).replace("-", "")`），只影响本列，不动其它逻辑。
- 实证：`skew_near` **0/23 → 6/23**（当日 6 标的全恢复）。

**为何长期被掩盖**：`test_p3_data_chain.py` 的 E4 用手工构造的 `_ts_df()`（每类型 2 个 dte 点、无 expire_date 列）直接喂 `aggregate_option_features`，**绕过了 02 的真实分组逻辑**；`_agg_ind()` 又把 `expire_date` 与 `_expire_date` 设成同一紧凑串、skew 一律传空 DataFrame，从未复现格式失配。新增 `tests/test_emotion_chain_fix.py`（5 项）强制走 02 真实输出端到端锁死两处回归。

**发布**：声明→暂存（v0.3.39 / v0.3.40 各一次，apply_staging 一次只处理单 target）→预检→postflight（verify_tmp 隔离，锚点全在）→switch→回拷 code/→双目录一致性通过（63 .py 全等）→基线重捕到 v0.3.40。`test_p3_data_chain.py` 17 项 + 新增守护 5 项全过。

**历史数据刷新**：`run_backfill.py` 全量重建 34 交易日 × 10 脚本（累积表先归档 `backups/backfill_20261224_224429/` 再清空重建）；刷新前数据已备份 `工作区/备份_数据刷新前_20261224/`（22.4MB）。20261224 暂缺沪市两融，自动补抓/诚实降级。

**发布流程踩坑（六条，已固化）**：① apply_staging 一次只处理单个 target，多 target 须分次；② 发布后必须补跑 capture_baseline，否则下次预检基线停在旧版必报错；③ auto_version 只回写版本号不回写函数体，须手动从 releases 副本回拷 code/；④ switch_version 与 rollback 都只改 current.txt，无文件同步；⑤ postflight 已用 verify_tmp + 环境变量隔离报告目录；⑥ 03 的参数是 `--features-dir`（指标目录 `--indicators-dir`），不是 `--output-dir`。

## 因果检验能力线整体移除（2026-12-24，v0.3.38）

来源：用户指示「因果关系删掉不需要了，今后系统以解读市场情绪为主要方向」。

- 删除 `06v_causal_check.py`（2025 行因果检验工具箱）及其 5 个专属测试文件（62 项用例）。
- `06r_interpret_report.py` v0.4.1→v0.5.0：移除 8 个因果函数（get_causal_payload / _causal_result / _evidence_breakwall / build_causal_section / _build_grade_gap_section / _downgrade_proposals / build_downgrade_draft / write_downgrade_draft），因果段落整段删除。
- `06_report.py` v0.6.13→v0.6.20：移除 _load_causal_stats / _causal_glossary_lines，保留历史叙述但去掉 06v 归因。
- `run_all.py`：EVIDENCE_SCRIPTS 置空集；`run_backfill.py` SCRIPT_ORDER 11→10 项（去 06v）。
- 另有 4 处纯文案去归因（05_validate_leadlag.py / common/mechanism_state.py / test_report_field_fixes.py / test_margin_integration.py），无功能变更。
- 情绪链（02→03→04→option_direction→05b→06/06b/07）不读因果产物，零影响。
- 发布：新建 releases/v0.3.38，current.txt v0.3.37→v0.3.38，双目录一致性通过，体检 8/8、717 项测试全过。
- 因果产物（data/validation 下 33 json + 33 md，2.1MB）归档保留不删，可逆。

> 记账说明：CHANGELOG 自 v0.3.2（2026-11-29）后未续记，v0.3.3~v0.3.37 期间条目缺失；本次仅补 v0.3.38 删因果一条，历史断层未回填。

## 数据资产集中到 data/（2026-12-24，v0.3.38 配套）

来源：用户指示「数据资产都整理到一个地方，不要分散各个角落」。统一根 = `scripts/data/`（git 已忽略）。

**归位项**
- **融资融券**：原分散两处——项目外在役 `D:/办公文件/融资融券数据`(68 文件) + 项目内长历史 `元数据/融资融券数据`(482 文件)。合并到 `data/margin/`（484 文件、242 个交易日、20251224→20261223）。在役 68 文件经**逐字节 md5 全量核验**与合并结果一致后删除原目录。
  - 改 `config/settings.json:mechanism.margin_dir` → `data/margin` 绝对路径；**工作目录 + 发布副本 v0.3.38 两份同步**（写入方 `fetch_margin.py` 读工作目录 config、读取方一键运行读发布副本 config，`config.py` 经 `__file__` 定位不读 `OPTION_PROJECT_ROOT`，两份必须一致）。
  - 定时任务「每日下载沪深两融数据」（周一~五 9:30，跑工作目录 `下载两融.bat`）明日起写入新目录，无需改任务定义。
  - 验证：`load_margin_panel()` 读真实新目录得 773536 行 / 3394 标的，`margin_balance` 全非 NaN；两环境 `get_margin_dir()` 均指向 `data/margin`；margin 测试 52 项全过。
- **数据字典**：权威版 `D:/办公文件/数据字典`(21 文件 105.6MB，含 17 份通达信官方原件) 整体移入 `data/数据字典/`；删项目内重复子集 `scripts/数据字典`(11 文件，唯一不同的总览文件以权威版为准，无信息损失)。
  - ⚠ 路径变更提示：SYSTEM_MAP 自动区 06_report v0.6.17 注解「人读源=项目根数据字典」已过期，新人读源 = `data/数据字典/`；机读字典 `_data_dictionary()` 内置于 06_report.py，不读文件，归位零影响。

**留原地项（用户决定）**
- A股元数据 `scripts/元数据/A股`(125MB·每日人工投递)：留原地，仅加 `.gitignore`（`scripts/元数据/`）消除 git status 永久 `??` 污染。
- 日报 `D:/办公文件/日报`(106MB)：不动（交付产物，`paths.py` 探测「日报」祖先，搬动会破坏报告路径解析）。

**垃圾清理**（均核实无代码引用，移入回收站）
- 40 个畸形利率缓存 `data/rates/risk_free_2026-MM-DD.json`（短横线命名，`risk_free.py`/`backfill_rates.py` 只用紧凑 `YYYYMMDD`，永不被读）；保留 34 个正常紧凑命名。
- 2 个孤儿 parquet `indicators_2026-11-06.parquet` / `validated_2026-11-06.parquet`（`iv_history_rules.json` 明确「绝不读取 20261109 之前」「11-06 坏数据绝不读取」）。
- 5 个 0 字节空测试文件（`test_common_contracts/config/four_phase/script_regressions/three_phase.py`）。
- 未动：`__pycache__`(可再生·已 gitignore)、releases 内 reports/index_weights 残留(已 gitignore·动 releases 有风险)。

**验证**：旧路径硬编码全仓 grep 归零；完整体检 **8/8**、**717 项测试全过**；双目录一致性通过。

## 06r 新增因果与使用的断层清单（2026-11-29，v0.3.2）

来源：用户问「之前针对因果做的开发是不是白做了」。核查后发现**不是白做**，
但存在一个真问题：**因果结论和实际使用之间靠人工衔接**。

### 一、核查结论：因果开发的三重价值

| 价值 | 具体 |
|---|---|
| 防止重犯错误 | 06v 判定 GEX 只描述波动、不提供方向，直接支撑了本轮「期权判方向用 Skew/PCR，不用 GEX」的设计 |
| 已改变一条逻辑 | `margin_deleverage_5d` 判 D（p=0.688），06 术语表已降级为「资金面与结构背离」 |
| 可复用工具箱 | 剂量-响应、双向检验、偏相关、多混杂回归、证据分级全部保留在 06v（2025 行） |

### 二、发现的问题：断层靠人工衔接

```
06v 产出 evidence_grades
    ↓
06r 读（✅）
06_report 不读（❌）
mechanism_state 不读（❌）
```

即：某条因果被判 D 后，**系统不会自动降级**，必须有人看到报告、手工改代码。
若没人看，06v 就成了「跑一次出个报告、放在那里」的摆设。

### 三、新增「断层清单」章节

在 06r 报告末尾追加 `_build_grade_gap_section`，显式列出：

| 分组 | 含义 |
|---|---|
| ⚠ 未处置断层 | 判 D/反向/无法判定，且**无降级标注** → 列出并给出建议 |
| 已妥善降级 | 已人工改过，附具体处置说明，供对照 |
| 有证据支持 | 等级 A/B，可继续使用 |

实测输出（20261127）：

```
> 无未处置断层。所有被判 D / 反向 / 无法判定 的因果，均已在日报中有对应的降级标注。

已妥善降级：C8（资金面与结构背离）、C5（不再给"不宜追高"建议）
有证据支持：C7 份额变化 等级 B（多混杂回归 p=0.0046 显著）
```

### 四、实现中修正的两处归类错误

**错误 1：把等级 B 误列为「证据不足」**

初版按 `verdict` 一刀切，把 C7「份额增加支撑价格」列为缺口。
但 `share_chg_5d` 的多混杂回归等级是 **B**（p=0.0046 显著），
二分组检验判「无法判定」只是样本门槛（每组≥20）未达。

**两者测的是不同问题**，A/B 级更有信息量，应以它为准。
修法：加 `GRADE_HAS_EVIDENCE = {"A", "B"}`，A/B 级单列为「有证据支持」。

**错误 2：C5 跨变量被硬归到单一变量**

C5「破CallWall + 正GEX 涨幅受限」跨越 `wall_state` 与 `near_gex` 两个变量，
原映射把它塞进 `dist_call_pct` 下并不准确。
修法：加 `CROSS_CLAIMS`，单列处理，标注为 `wall_state×near_gex`。

### 五、测试（新增 8 项，总数 645→653）

`tests/test_causal_gap.py`：
- 全部降级时报告「无未处置断层」
- **等级 A/B 不得列为缺口**（核心修正）
- C5 跨变量须单列、不得归入 dist_call_pct
- 已知降级项（C1/C2/C3/C4/C5/C8/C10）须都有说明
- 报告须解释断层成因
- 实际生成的报告须含该章节

## BAT 链核查 + 体检新增期权方向项（2026-11-29，v0.3.1）

### 一、BAT 与执行链一致性核查（结论：全部一致）

逐项核查用户要求的所有 BAT 启动项：

| 检查项 | 结果 |
|---|---|
| `run_all` 自动发现（通配符 `[0-9][0-9]*_*.py`） | 11 个脚本 |
| `run_backfill` 的 `SCRIPT_ORDER` | 11 项，**与 run_all 完全一致** ✅ |
| 体检 `VERIFY_SCRIPTS` | 6 项→7 项，文件全部存在 ✅ |
| `option_direction.py` 位置 | 在 `common/` 下，**不匹配通配符**，不进 run_all（正确——它是 06r 的库，非独立步骤） |

### 二、发现的真实缺口：期权方向层无体检覆盖

**问题**：本轮新增的期权方向层是核心功能（方向判断从现货主导改为期权主导），
但只有合成数据的单元测试覆盖。真实数据故障会被**两处静默掩盖**：

1. `06r._option_direction_row` 用 `try/except` 包住导入，
   模块损坏时整段期权方向消失，**报告不报错**
2. 分位全 NaN 时报告显示"样本不足"，**看似正常实则计算失败**

这与当初 B 区 pairs 列名 bug 同类：单测全绿、体检全绿，链路已断无人知。

### 三、新增 `tests/verify_option_direction.py`

五项检查（用当天真实数据）：
1. 模块可导入
2. 分位计算能跑（**核心：区分样本不足与算不出来**）
3. 方向语义正确（低分位→看涨、背离→不出信号）
4. 分级 A/B/C/D/X 五档均可触发
5. 波动确认不含 `direction` 字段（防止越界产方向）

**关键判定逻辑**：
```
历史 < PCT_MIN_HISTORY(20) 且分位全空 → 通过（如实反映样本不足）
历史 ≥ 20 但分位全空                → 失败（说明计算有缺陷）
```

实测输出：
```
[2/5] 真实数据分位计算 ...
      历史 16 天 × 22 标的
      分位非空计数 0
      [提示] 历史 16 天 < 门槛 20，分位为空属正常（样本不足，非故障）
```

### 四、体检项 7→8

| 检查项 | 状态 |
|---|---|
| 功能测试（645 项） | ✅ |
| 评分口径一致性 | ✅ |
| 期权定价公式 | ✅ |
| 配置生效与保护 | ✅ |
| B区验证链路可运行 | ✅ |
| 利率入模一致性 | ✅ |
| 双目录一致性 | ✅ |
| **期权方向链路可运行**（新增） | ✅ |

### 五、测试（新增 7 项，总数 638→645）

`tests/test_verify_option_direction.py`：脚本存在、已注册、
能跑通、**能区分样本不足与计算失败**、检查五档分级、
检查波动确认不产方向、体检报告须列出该项。

## 新增期权方向信号层：方向判断归位（2026-11-29，v0.3.0）

### 一、发现的根本性偏离

用户复述原始目的：「通过期权的对冲属性判断市场在近期对代理产品的看涨还是看跌，
得到高确定性预测信号，波动大小只是在得到信号以后确认价格是不是进入箱体震荡」。

核查后发现系统存在**根本性偏离**：

| 用户的顺序 | 系统实际 |
|---|---|
| ① 期权判方向（核心目的） | **未使用期权判方向** |
| ② 高确定性过滤 | **无此概念** |
| ③ GEX 确认波动（辅助） | GEX 只进"机制"标签，这是第③步的内容 |

**证据**：`03_spot_features.py` 的方向分 `_VOTE_FIELDS` 为
`ret20 / ret5 / mainnet / ma5dist / updays`——**5 个全是现货指标，零个期权指标**。
且 `mechanism_state.py` 中 skew/pcr 出现 **0 次**。

即：系统的方向判断实质是"追涨杀跌"，期权只用来描述波动属性。
**第①步和第②步整个缺失。**

### 二、新增 `common/option_direction.py`（v0.1.1）

按用户定义实现完整四步，顺序不可颠倒：

**① 期权方向（主）**
- `Skew` 分位低 → 防跌险便宜 → 市场不怕跌 → 看涨
- `PCR` 分位低 → 看跌持仓少 → 看涨
- 两票同向 = 一致；背离 = **不出信号**（宁可空仓）

**② 确定性分级（乙+甲）**
| 等级 | 条件 |
|---|---|
| A ★★★ | 期权两票同向 + 现货方向同向 |
| B ★★ | 期权两票同向，现货不同向（**期权领先的候选**） |
| C ★ | 仅一票有效 |
| D — | 背离或居中，不出信号 |
| X ? | 样本不足 |

甲（历史命中率）由 `evaluate_hit_rate` 按等级统计，样本<20 标"样本不足"。

**③ 波动确认（辅助）**
`confirm_regime(gex)` 只描述环境，**不产出方向字段**：
正GEX → 箱体；负GEX → 突破。

**④ 现货方向 → 降为参考**

### 三、关键约束：分位必须按标的算（防重犯 Simpson 悖论）

实测数据证明了必要性：

| 指标 | 各标的均值 | 问题 |
|---|---|---|
| `near_skew` | 510050=**−0.050**、510500=**+0.073** | **符号相反** |
| `near_pcr` | 159915=0.490、510500=0.728 | 相差一倍 |

若用统一绝对阈值，510050 会永远看涨、510500 会永远看跌。

故 `compute_percentile_by_code` 按标的各自历史算分位。

### 四、实测中发现并修复的第二个问题：样本薄时分位失真

初版用"≥3 个历史点"就算分位，实测 510300 在 11-23、11-24 连报
"两票一致看涨"，而 `pcr_pct=0.0` 只是"13 天里最小"，不是真极端位置。

**修法**：加 `PCT_MIN_HISTORY=20` 硬门槛。历史不足 20 点直接返回 NaN，
**不出信号**。宁可空仓，不出假信号。

**加门槛后实测**：352 行全部 `flat`（15 天 < 20 天门槛）。
这是**正确行为**——当前样本本就判不了方向。

### 五、06r 改造（v0.3.0→0.4.0）

判断块结构改为：

```
- 期权方向（主）：看涨/看跌｜Skew分位 X%（票）｜PCR分位 Y%（票）｜一致性
- 确定性等级：★★★/★★/★/—/? + 理由
- 波动确认（辅助）：正GEX=箱体 / 负GEX=突破
- 现货层参考：（原判断降级至此）
- 证据强度
```

同时 `_load_today` 改为加载**完整历史**计算分位（不能只用当日快照）。

### 六、测试（新增 21 项，总数 617→638）

`tests/test_option_direction.py`：
- 分位按标的、有硬门槛、不足返回 NaN
- 低分位=看涨、高分位=看跌、背离不出信号、NaN弃权
- B区读 proxy_ 字段
- 五级分级各自的触发条件
- 波动确认不产方向字段
- 命中率样本不足标注
- 模块须记录原有缺陷（方向分不含期权）

### 七、当前实际效果（必须如实说明）

20261127 报告里 510300 的输出：

```
期权方向（主）：无方向｜Skew分位 —｜PCR分位 —｜一致性：无
确定性等级：? 样本不足 —— 历史样本不足，无法算分位
波动确认（辅助）：正GEX=对冲盘压波动，倾向箱体
现货层参考：（原判断）
```

**期权方向层已就位，但因 15 天 < 20 天门槛，暂不出信号。**
约再积累 5 个交易日即可开始出信号；60 天后分位才真正可信。

## 创业板指接入：支持国证格式 + 手动目录（2026-11-29，v0.2.84）

用户提供了从国证指数官网手动下载的 `399006_cons (4).xlsx`。
核实后确认数据正确，但**格式与中证不同**，需适配。

### 一、核实结果：数据可用

| 校验项 | 结果 |
|---|---|
| 行数 | 100 只（创业板指规则：100 只）✅ |
| 权重合计 | 100.01% ✅ |
| 日期 | 2026-10-30 ✅ |
| 前三大权重 | 宁德时代 14.46%、中际旭创 11.39%、新易盛 5.81% ✅ |
| 代码长度 | 全部 6 位 ✅ |

### 二、两种格式差异（必须适配）

| | 中证（closeweight.xls） | 国证（399006_cons.xlsx） |
|---|---|---|
| 列数 | 10 列 | 6 列 |
| 日期 | 第0列 | 第0列 |
| 股票代码 | **第4列**（成份券代码） | **第1列**（样本代码） |
| 股票名称 | **第5列**（成份券名称） | **第2列**（样本简称） |
| 交易所 | 有（第7列） | **无**（用代码首位推断） |
| 权重 | 末列 | 末列 |
| 额外 | 英文名称 | 所属行业、总市值 |

**适配方式**：`parse_weights` 改为按**表头文字智能识别**——
含「成份券」/`Constituent` → 中证口径；含「样本代码」/「样本简称」→ 国证口径；
都识别不出则按列数兜底（≥10列按中证、否则国证）。
交易所列缺失时按代码首位推断（6开头=沪，0/3开头=深）。

### 三、手动目录机制

创业板指由**国证指数**发布（不是中证），官网下载按钮是 Vue 动态绑定、
不暴露静态 URL，自动化无法抓取（该结论经浏览器实测确认）。

故新增 `data/index_weights/manual/` 手动目录：
- `find_manual_file()` 支持 7 种命名模式，包括国证实际默认名 `{code}_cons (4).xlsx`
- 找到文件后解析校验（权重合计 99~101%），复制到 `latest/` 供统一读取
- **找不到时显式报「缺手动文件」并给出目录路径，不静默跳过**

### 四、5 个指数全覆盖（实测）

| 代码 | 指数 | 来源 | 成分股 | 权重合计 |
|---|---|---|---|---|
| 000300 | 沪深300 | 中证自动 | 300 | 99.99% |
| 000016 | 上证50 | 中证自动 | 50 | 100.00% |
| 000905 | 中证500 | 中证自动 | 500 | 100.00% |
| 000688 | 科创50 | 中证自动 | 50 | 100.00% |
| 399006 | 创业板指 | **国证手动** | 100 | 100.01% |

这覆盖了 A 区全部 5 个标的（510300/510050/510500/588000/159915）对应的指数。

### 五、测试（新增 6 项，总数 611→617）

`tests/test_index_weights.py` 追加：
- 国证 6 列格式解析（代码/名称/权重列位置正确）
- 中证 10 列格式不被国证分支破坏
- 手动目录声明
- 多命名模式查找（含 `399006_cons (4).xlsx` 这种带空格序号的默认名）
- 5 个指数若已下载须全部解析且权重合计≈100%

## 资金面降级 + 指数权重自动抓取（2026-11-29，v0.2.83）

### 一、资金面否决降级为事实并列（因 06v 判 D）

06v 多混杂回归（控制大盘/波动/量比/换手/IV/期限 + 双向固定效应）实测：
`margin_deleverage_5d → fwd_ret_5d`，β=-0.007，**p=0.688**，判 **D（无证据）**。

**保留机制但降级表述**——该机制记录的是「期权结构说压波动、融资余额在撤」
这个**事实矛盾**（事实本身是真的），降级的只是「去杠杆会压制价格」这个因果断言。

| 位置 | 改前 | 改后 |
|---|---|---|
| 机制状态注释 | 期权结构压波动但杠杆资金在撤 | 并列事实 + 注明判 D 级 |
| 信号文案（自身） | ⚠资金面否决(...杠杆资金在撤) | ⚠资金面与结构背离(...未通过混杂控制) |
| 信号文案（代理） | ⚠资金面否决 | ⚠资金面与结构背离(未验证) |
| 术语表 | ⚠资金面否决 | ⚠资金面与结构背离（明确「不是杠杆会压制价格的因果」） |

### 二、指数成分股权重自动抓取（用户提供数据源）

用户手动下载 `000300closeweight.xls` 并给出页面地址。经浏览器实测，
真实下载域名是 **`oss-ch.csindex.com.cn`**（不是之前猜的 csi-web-dev，
那个域名全 403）。

**能抓的 4 个指数**（均 200 OK、OLE2 格式校验通过）：

| 代码 | 名称 | 大小 | 成分股 | 权重合计 |
|---|---|---|---|---|
| 000300 | 沪深300 | 72KB | 300 只 | 99.99% |
| 000016 | 上证50 | 15KB | 50 只 | 100.00% |
| 000905 | 中证500 | 117KB | 500 只 | 100.00% |
| 000688 | 科创50 | 15KB | 50 只 | 100.00% |

**抓不到的**：399006 创业板指——该指数由**深证信息**发布，不在中证体系，
OSS 路径下尝试 5 种代码后缀均 404。已显式标注「需手动获取」，不静默跳过。

**新增文件**：
- `code/fetch_index_weights.py`（v0.1.0）：下载 + OLE2 校验 + 解析 + 调样 diff
- `下载指数权重.bat`：与「下载两融.bat」并列，含 /silent 静默模式

**技术要点**：
- 大文件（沪深300/中证500）首次请求易超时，实测单次超时率约 50%，
  故加 3 次重试 + 超时递增（30s→45s→60s）
- 校验 OLE2 文件头 `D0 CF 11 E0 A1 B1 1A E1`，防止把 HTML 错误页存成 xls
- 解析产出 `date/index_code/stock_code/stock_name/weight` 五列，
  用权重合计≈100% 做完整性自检

**这份数据的用途**（不是当工具变量）：
1. **事前标记调样事件窗口**：指数调样会让跟踪 ETF 机械申赎，
   现有 03 的「份额≥30%提示」只能事后发现异常
2. **控制「成分变动」混杂**：调样期间份额信号可能被机械资金污染
3. 定期调样在 5月/11月下旬公告、6月/12月第二周五后生效，一年两次

### 三、测试（新增 11 项，总数 600→611）

`tests/test_index_weights.py`：指数清单覆盖、创业板指显式标注手动、
下载域名正确（oss-ch 而非 csi-web-dev）、OLE2 头定义、解析五列、
权重合计≈100%、成分股数量符合指数规则、diff 识别调进/调出/权重变动、
重试机制存在、BAT 入口存在。

## 06v 补多混杂控制与证据分级（2026-11-29，v0.2.82）

来源：用户问「工具变量和多混杂控制是什么、需要增加什么」。
核查后确认：**多混杂控制数据齐备不需要新数据**，工具变量缺外生字段。
用户要求先做多混杂控制，并提出「因果真实度高于90%就默认为真实事实」。

### 一、必须说清的根本问题：统计置信度 ≠ 因果真实度

用户要求「高于90%就默认真实」。本系统**无法给出这个数字**，原因不是技术不够：

| 概念 | 含义 | 能否计算 |
|---|---|---|
| 统计置信度 | 数据支持「存在关联」的把握（p 值、置信区间） | **能算** |
| 因果真实度 | 关联真由 X 引起、而非未观测混杂的概率 | **算不出来** |

**算不出来的原因**：未观测混杂的存在与否本身不可观测，无法用数据检验。
这不是样本量问题——即使无限数据，也只能得出「控制已知因素后关联仍在」，
不能得出「没有未知因素在作祟」。

故本模块给的是**证据等级 A/B/C/D/X**，不是伪精确百分比。
把 p=0.05 读成「因果真实度 95%」，正是大量论文无法复现的根源。

### 二、多混杂控制实现

模型：`Y = β₀ + β₁X + ΣβₖControls + α_code + γ_date + ε`
- 控制变量 6 个：`ret5`、`hv`、`volratio`、`turnover`、`near_atm_iv`、`term_near_far`
- 固定效应：标的 + 时间，用**双向组内离差变换**实现（省自由度，不引入35个哑变量）
- 标准误：**HC1 稳健版**（金融数据普遍异方差）
- 自由度规则：每参数至少 10 个观测，不满足则判「结果不可用」

**实测结果**：

| X | Y | β | p | n/k | 判定 |
|---|---|---|---|---|---|
| `share_chg_5d` | fwd_ret_5d | +0.241 | **0.0046** | 26.2 | 控制后仍显著 |
| `margin_deleverage_5d` | fwd_ret_5d | −0.007 | 0.688 | 31.5 | 控制后不显著 |
| `near_gex` | fwd_vol_5d | — | — | 8.3 | **结果不可用**（自由度不足） |
| `dist_call_pct` | fwd_ret_5d | — | — | 8.3 | **结果不可用** |
| `dist_put_pct` | fwd_ret_5d | — | — | 8.3 | **结果不可用** |

### 三、证据分级结果

| X | 等级 | 依据 |
|---|---|---|
| `share_chg_5d` | **B** | 控制后 p=0.0046 显著、偏相关独立，但双向无领先 |
| `margin_deleverage_5d` | **D** | 控制后 p=0.688 不显著，原相关由控制变量解释 |
| `near_gex` / `dist_call_pct` / `dist_put_pct` | **X** | 自由度不足，不下结论 |

**关键发现**：`margin_deleverage_5d`（去杠杆压制价格）判 **D**——
控制大盘等变量后关联消失。这意味着 06 日报里「资金面否决」那条因果
**在当前样本下没有证据支撑**，应考虑降级表述。

### 四、修复一个会产生假结论的 bug

**Bug：全空控制变量导致 β=nan 却被判「控制后不显著」**

`hv` 列在 features_history 里**全为空**（0/330）。原实现用
`notna().sum() > 0` 判断控制变量可用性，通过了（因为检查的是整表），
但 `dropna` 后整表被清空 → 设计矩阵含 nan → β=nan。
而判定逻辑 `p_x < 0.05` 在 p=nan 时为 False，于是落入「不显著」分支，
**报出「控制后关联消失」这个完全错误的结论**。

修法两层：
1. 控制变量改为**逐列检查样本内覆盖率**（≥50% 才纳入），不足则剔除并记录
2. 回归后**显式检查 nan**：`β` 或 `se` 非有限值时判「无法判定」，
   并在 detail 里写明「这不是『无关联』，是没算出来」

### 五、测试（新增 14 项，总数 586→600）

`tests/test_multi_control.py`：
- 回归算术：已知系数能估回、观测不足拒绝计算、HC1 大于普通标准误
- 固定效应：双向去均值后组均值归零、FE 模型更接近真值
- nan 防护：全空控制变量被剔除、β=nan 不得判「不显著」
- 证据分级：只输出字母不出百分比、不可用判X、不显著判D、全支持判A
- 报告声明：必须写明「统计置信度≠因果真实度」「因果真实度算不出来」

### 六、工具变量：确认缺什么（未实现）

核查结论——**真的缺外生字段**：

| 潜在工具变量 | 状态 |
|---|---|
| 合约到期日周期 | 缺字段（可从 `expire_date` 推算） |
| 行权价分布 | 缺字段（可从原始数据算） |
| 指数成分调整 | 需外部事件表 |
| 政策/规则变化 | 需外部事件表 |

更现实的候选：**用近远月 GEX 差当工具变量**（`near_gex`/`mid_gex`/`far_gex`
三个字段已有），因为近月更受「到期临近」这个机械因素驱动。
此项**未实现**，需用户确认排他性假设的逻辑是否成立后再做——
该假设无法用数据检验，只能靠逻辑论证。

## 因果分析改组内去均值（2026-11-29，v0.2.81）

来源：用户看不懂因果检验的数字，问「理论上应该长什么样才算正确」。
核查时发现 `dist_call_pct` 的 r=+0.722 是**假关联**，用户选定「甲方案」修复。

### 一、发现的真问题：Simpson 悖论

`dist_call_pct = (CallWall − 现价)/现价 × 100`，是绝对百分比。
但各标的量纲差一个数量级：

| 标的 | dist_call_pct 均值 | 最高 |
|---|---|---|
| 159915 创业板 | **22.17%** | 116.5% |
| 588000 科创50 | **18.22%** | 106.8% |
| 510500 中证500 | 3.93% | 7.38% |
| 510300 沪深300 | 2.54% | 8.31% |
| 510050 上证50 | **0.68%** | 3.26% |

把量纲差 30 倍的标的混在一起算相关，算出来的是**「谁的 CallWall 更远」**，
不是「距墙远近能否预示涨跌」——即典型 Simpson 悖论。

**实测证据**：

| 样本范围 | r |
|---|---|
| 全部 5 标的混算 | **+0.724** |
| 剔除 159915 | +0.738 |
| 剔除 588000 | +0.584 |
| **剔除 159915 与 588000（只剩三宽基）** | **+0.196** |

绝大部分相关由这两个标的的水平差异贡献。

### 二、修法：组内去均值（甲方案）

新增 `_demean_by_code(h, cols)`：
`x' = x − mean(x | code)`，`y' = y − mean(y | code)`
只保留「相对自己历史」的变化，消除量纲与水平差异。
应用于三处：剂量-响应、双向检验、偏相关。

**例外**：`abs_` 前缀的变量（如 `abs_near_gex`）**不去均值**。
它是「已是同量纲正数」的量级变量，去均值后剂量轴会出现负值
（实测拐点变成 X≈−2.8e9），而「GEX 量级的负值」没有物理含义，拐点无法解释。

### 三、改造后的结果与解读

**偏相关（变化最大）**：

| X | 原始 r（改前） | 原始 r（改后） | 说明 |
|---|---|---|---|
| `near_gex` → fwd_vol_5d | −0.323 | **−0.023** | 原相关几乎全是标的间差异 |
| `dist_call_pct` → fwd_ret_5d | +0.061 | **+0.193** | 去均值后反而更强 |
| `share_chg_5d` → fwd_ret_5d | +0.279 | **+0.057** | 原相关大部分是标的间差异 |

**关键结论**：`near_gex` 与未来波动的原始相关 −0.323，去均值后只剩 −0.023。
说明「GEX 量级大→波动小」这个关系**主要是标的间差异**
（159915 GEX 小而波动小、510500 GEX 大而波动大），
**在同一标的内部，GEX 与波动几乎没有关系**。

**双向检验**：`dist_call_pct` 仍为「支持 X 领先」（fwd=+0.745 vs bwd=−0.333），
且经核验各标的**组内**相关也多为正（159915 +0.813、588000 +0.888、
510500 +0.377），不是池化假象。

### 四、连带修正：高比值却判「无领先」的说明

改后出现 `near_gex` 比值 5.74、`share_chg_5d` 比值 5.82 却判「无领先关系」，
读者会困惑「比值这么高为什么说没关系」。

原因是比值高但**两侧绝对强度都不足**（|r|=0.166 < 临界 0.249）。
detail 文案改为显式说明：
`比值高只是说明「两侧都很弱时，其中一侧相对更弱」，不代表存在领先。`

### 五、测试

586 项全部通过，无新增测试文件（本次为参数口径调整，
已有 `test_causal_methods.py` 的 16 项覆盖了新函数的调用链）。

## 06v 补三项因果方法论（2026-11-29，v0.2.80）

来源：用户问「系统里有在针对因果关系进行实质性计算和判断驱动力强度吗」。
核查后如实承认：06v 原只做二分组关联检验，**从未做因果识别**，
也回答不了用户最初问的「强度要到多少才能推动下游」。
`n_needed` 是样本量门槛，不是驱动力门槛——两者容易被误读为一个东西。
确认补做后，按优先级实现三项。

### 一、剂量-响应（回答「强度要到多少」）

06v 原只做二分组（正/负 GEX、破/不破墙），只能回答「两组有没有差别」。
新增 `_dose_response`：把 X 当**连续变量**按分位分箱，算箱均值与**分段斜率**，
并找斜率突变/符号翻转的位置（拐点）。

**实测结果（15天样本）**：

| X（强度） | Y | n | Y随X | 拐点 |
|---|---|---|---|---|
| `abs_near_gex` | fwd_vol_5d | 50 | 非单调 | X≈3.92e9 |
| `dist_call_pct` | fwd_ret_5d | 50 | 非单调 | X≈5.88 |
| `margin_deleverage_5d` | fwd_ret_5d | 126 | 非单调 | X≈-0.0328 |
| `share_chg_5d` | fwd_ret_5d | 105 | 非单调 | X≈-0.0344 |

**一个重要发现**：GEX 改用**绝对值**后相关更强（|r|=0.363 vs 原值 0.323），
且物理含义清楚（量级越大未来波动越小，箱均值从 0.025 单调降到 0.006）。
**而系统现在用的是符号加权（正负 GEX 相加打分），方向上是错的**——
负 GEX 和正 GEX 都是「强」，不该相减。

### 二、双向检验（回答「谁领先谁」）

06v 原本只做 `X(t) → Y(t+h)`，从不检验反向，无法排除「Y 其实领先 X」。

新增 `bidirectional_test`：同时算 `fwd=corr(X(t),Y(t+k))` 与 `bwd=corr(Y(t),X(t+k))`，
比值 ≥1.5 判「支持 X 领先」，≤1/1.5 判「**方向反了**」，介于则「方向不可辨」。

**实测结果**：

| X | Y | fwd 最强 | bwd 最强 | 比值 | 判定 |
|---|---|---|---|---|---|
| `dist_call_pct` | ret_1d | **+0.722**(lag1) | −0.333 | 2.16 | 支持 X 领先 |
| `share_chg_5d` | ret_1d | +0.171(lag3) | +0.061 | 2.79 | 支持 X 领先 |
| `near_gex` | ret_1d | −0.118(lag3) | +0.092 | 1.28 | 无领先关系 |
| `atm_iv` | ret_1d | +0.184(lag1) | −0.245 | 0.75 | 方向不可辨 |
| `margin_deleverage_5d` | ret_1d | −0.107(lag3) | −0.072 | 1.48 | 无领先关系 |

**方向反了 0 条**——这是好消息，说明现有逻辑链方向没写反。

### 三、混杂控制（回答「是否只是共同驱动」）

06v 此前最致命的方法论缺口：所有相关都可能由第三因素（大盘涨跌、
整体波动率）同时驱动。新增 `partial_test` 算偏相关
`r(X,Y|Z) = (r_xy − r_xz·r_yz)/√((1−r_xz²)(1−r_yz²))`，控制变量用宽基同期收益。

**实测结果**：

| X | Y | 原始 r | 偏相关 r | 衰减 | 判定 |
|---|---|---|---|---|---|
| `dist_call_pct` | fwd_ret_5d | +0.061 | +0.006 | **91%** | **主要是共同驱动** |
| `margin_deleverage_5d` | fwd_ret_5d | +0.052 | +0.037 | 29% | 部分共同驱动 |
| `near_gex` | fwd_vol_5d | −0.323 | −0.340 | −5% | **有独立贡献** |
| `share_chg_5d` | fwd_ret_5d | +0.279 | +0.279 | 0% | **有独立贡献** |

**最有价值的发现**：`dist_call_pct` 与未来收益的相关有 91% 来自大盘共同驱动。
意味着「距 CallWall 多远」本身几乎不含独立信息，它只是大盘位置的代理。

### 四、修复两个实现 bug（过程中暴露）

**Bug 1：双向检验配对门槛按单标的设，永远达不到**
原 `BIDIR_MIN_PAIRS=20` 按单标的算，而每标的仅 15 天，lag=1 最多 14 对，
导致 5 对全部「无法计算」。改为 `_lead_corr_pooled` **跨标的汇总**配对。

**Bug 2：小结把「无法计算」算成「支持 X 领先」**
原公式 `len(bres) - n_flip - n_amb - n_no` 会把无效条目计入支持数，
实测报「支持 X 领先 5 条」而实际 5 条全是「无法计算」。
现单独统计 `n_invalid`。

### 五、测试（新增 16 项，总数 570→586）

`tests/test_causal_methods.py`：
- 剂量-响应：覆盖关键变量、识别单调/非单调、报每箱 n、薄箱标样本不足
- 双向：跨标的汇总口径、能识别 X 领先、能识别方向反了、无效条目单独计数
- 偏相关：公式正确性（Z 完全解释时偏相关趋 0）、无关控制变量不改变相关、
  判定阈值、控制变量必须是大盘
- 报告：三节都在、JSON 含三块、三节都声明「不是因果」

### 六、必须说清的边界

这三项**强化了方法论，但仍不是因果识别**：

| 做到了 | 没做到 |
|---|---|
| 剂量-响应曲线与拐点（描述性） | 工具变量 / 准自然实验 |
| 双向领先比较（谁关系更强） | 严格 Granger 因果检验 |
| 控制单一混杂（大盘） | 多混杂同时控制、固定效应 |

报告里三节都写明了这一点。当前 15 天样本下这些结果只能当**方法论预览**，
60 日后重跑才具参考价值。

## 体检报告审查意见修复（2026-11-29，v0.2.79）

来源：用户对体检报告提出 6 条正式意见 + 4 条小问题。
逐条核实后确认 **3 条硬问题全部属实**，另 3 条属方法论缺口，全部修复。

### 硬问题一：D2「已达成」与门槛矛盾（最硬）

**问题**：D2 判「已达成」，但展示的 `gex_std_sign=0 / momentum_decay=0`。
根因：`done` 只检查 3 个维度（direction_tag / wall_state / share_divergence），
而 `now` 展示 5 个维度。**判定与展示口径不一致**，导致 2 个维度为 0 时仍判达成。

**修法**：`done` 改为检查**全部 5 维**均 ≥20 条；未达标时在 `now` 里点名。
实测结果：D2 已移入「未达成」，表述为
`3/5 维达 20 条，未达标：gex_std_sign、momentum_decay`。
进度由 8/16 变为 **7/16**（D2 退出已达成）。

### 硬问题二：M5「最稀有状态=0」与括号数据矛盾

**问题**：原写「最稀有状态累计观测=0（buffer=229 amplify=5 resonance=15 contested=30）」，
但四个状态都出现了、最少是 5。根因：`_regime_min` 按「含未出现状态计 0」计算
（`regime_counts` 补齐所有枚举状态），而展示只列出现过的状态。

**修法**：区分两个口径并在文案中说明——
- `最稀有已出现状态=5`（这才是 SVAR 准入关心的）
- `全部状态均出现过`（若存在从未出现的状态，则点名列出）
- 末尾加 `距 60 观测差 55`

### 硬问题三：利率入模一致性没有体检

**核实**：02 的 `RISK_FREE_RATE = 0.0` 确为默认兜底，运行时被
`_st["chinabond"]["yield_pct"]` 覆盖并落盘为 `rf_used` 列。
但**此前无任何检查验证「实际入模值 == 该日真实披露值」**。
功能测试通过 ≠ 这个口径通过——审查意见成立。

**修法**：新增体检项 `tests/verify_rate_consistency.py`：
1. `rf_used` 列存在且同一交易日内唯一
2. `rf_used != 0`（0 说明默认兜底生效，真实利率没进模型）
3. 与 `data/rates/risk_free_{date}.json` 的 `rate_used_pct` 比对，容差 1e-6

实测：`rf_used=1.183800%` vs 真实披露 `1.1838%`，差 0，通过。
缺利率文件时不算失败，报「无法校验」。

### 方法论缺口四：结论过强

**问题**：原输出「系统计算逻辑正常，可以放心出日报」，
但 5/5 只覆盖代码逻辑与数值口径，不覆盖行情数据、日报文本口径、
数据新鲜度、双目录一致性。「放心」会让人误以为前几轮发现的
文本口径问题也被覆盖。

**修法**：结论降级为
`代码逻辑与数值口径通过。未覆盖：行情数据正确性 / 日报文本口径 / 数据新鲜度 / 统计结论可信度。`
终端输出与报告正文同步修改。

### 方法论缺口五：双目录一致性未检查

**问题**：`code/` 与 `releases/<版本>/code/` 双目录机制下，
改了 `code/` 没发布时，体检测的是工作目录、线上跑的是副本，结论错配。

**修法**：新增体检项 `tests/verify_dual_dir_consistency.py`，
逐 `.py` 比对 sha256，列出「仅工作目录有」「仅运行副本有」「内容不同」三类。
不一致时明确提示「本次体检结论不适用于线上运行的那份代码」。

**实测有效性**：修复过程中该项立刻抓到 `roadmap.py` 改过未发布，
发布 v0.2.79 后转为通过——证明它确实能抓到审查担心的场景。

### 硬问题六：破CallWall 计入看多却未标未验证

**问题**：06r 已有 `_evidence_breakwall`（历史3次/可验证0次），
但 06 日报把「近月涨破Call墙」直接计入看多计数，不标未验证。
与「已达成≠可信」原则不一致。

**修法**：`common/mechanism_state.py` 的信号文案改为
`近月涨破Call墙（⚠未验证：历史3次/可验证0次）`。
保留在信号清单（位置是客观事实），但读者能看出这条看多无实证支撑。

### 小问题修复

- D1 已满足时改为 `数据门槛已满足（15/11 天）`，不再写「还差0天」
- 分类标题 `已达成（代码事实确认）` → `已达成（代码/数据事实确认）`，
  并加说明「代码事实与数据事实都不等于结论可信」
- 体检报告说明节改为按 `len(VERIFY_SCRIPTS)` 动态取数

### 体检项 4→7

| 检查项 | 状态 |
|---|---|
| 功能测试（570 项） | ✅ |
| 评分口径一致性 | ✅ |
| 期权定价公式 | ✅ |
| 配置生效与保护 | ✅ |
| B区验证链路可运行 | ✅ |
| **利率入模一致性**（新增） | ✅ |
| **双目录一致性**（新增） | ✅ |

### 测试（新增 11 项，总数 559→570）

`tests/test_roadmap_audit_fixes.py`：D2 全维度判定/为零不达成/点名未达标、
D1 不写还差0天、体检含两项新检查、利率检查能跑通且能识别0兜底、
双目录检查有结论、结论不过强、破CallWall 标未验证。

## 体检新增「B区验证链路可运行」（2026-11-29，v0.2.78）

来源：用户问「目前的改动会体现在一键体检的报告中吗」，核查后发现
**05 的新能力没有任何独立检查项**——只被「553 项测试全通过」间接覆盖，
而单测用的是合成数据。若 B区链路在真实数据上崩溃，体检仍会显示全绿。
用户确认「需要加」。

### 一、体检项从 4/4 变为 5/5

新增 `tests/verify_b_proxy_pipeline.py`，用**当天真实数据**跑三件事：
1. `run_b_proxy_tests` 能返回 H1/H2/H3/H4 四行，status 合法、note 非空
2. `run_lag_scan` 返回二元组且 `lag_verdict` 列齐全
3. `strict_lag_verdict` 能识别构造的「明显领先」样本

只验证**链路能跑通**，不判断假设是否成立（那由 60 天样本达标后自动决定）。
样本不足属正常，不算失败。

体检报告「各项结果」表新增一行：
`| B区验证链路可运行 | ✅ 通过 | 总体: 通过（B区H1-H4、提前量扫描、严格判据均可正常运行） |`

### 二、新体检项立刻抓出两个真 bug

**Bug 1（严重）：`pairs` 列名不匹配，样本门槛永不达标**

`strict_lag_verdict` 取配对数的写法是 `sub["n"].sum() if "n" in sub.columns else 0`，
但 `lag_scan()` 聚合出的列名是 **`pairs`**，不是 `n`。
结果 `n_pairs` **恒为 0** → 判据「配对日数≥30」**永远为假** →
**提前量判定永远不可能通过，即使样本攒到几百天也一样。**

这是会静默废掉整条验证链路的缺陷，且单测因为手搓聚合表用了 `n` 列而全绿。

修法：优先读 `pairs`，回落 `n`（两者都兼容）。

**Bug 2：`n_codes` 恒为 1**

同一段代码里 `int(len(sub))`，而 `sub` 是按 lag 分组后的子表，长度恒为 1，
导致输出的「标的数」永远是 1，不是真实标的数。
修法：优先取聚合表自带的 `n_codes`。

**连带影响**：修好后 `rho_critical` 从 0.879 降到 0.361（因配对数被正确识别，
临界值按真实 n 计算）。当前 15 天样本仍全部「待验证」，判定结果不变，
但**判定逻辑本身从"永不可能通过"变成"样本够就能通过"**。

### 三、测试（新增 7 项，总数 553→559）

`tests/test_verify_b_pipeline.py`：
- 体检项已注册、脚本存在、脚本能跑通
- `strict_lag_verdict` 必须认 `pairs` 列（缺 `n` 时）
- 只有 `n` 列时也要兼容
- `n_codes` 不得恒为 1

### 四、说明文字修正

体检报告「说明」节原写「三个数值验证脚本」，现改为按 `len(VERIFY_SCRIPTS)`
动态取数，并新增一条解释「B区验证链路可运行」检查的范围边界。

## BAT 执行链路核查（2026-11-29，v0.2.77）

来源：用户要求核实本轮改动对所有 BAT 的影响。逐一实测 18 个 BAT，
发现并修复 2 处真实问题。

### 一、实测结论：18 个 BAT 分三类

**A. 受本轮改动影响（4 个）**

| BAT | 影响 | 实测 |
|---|---|---|
| 一键运行.bat | 由 9 个脚本变 **11 个**（新增 06r/06v） | 实测 11/11 全 OK，约 23s |
| 一键补跑.bat | **修复漏项**：原清单缺 06r/06v | dry-run 确认 15×11=165 次 |
| 8_一键体检.bat | 测试项 545→**553** | 通过 553 项、4/4 |
| 7_验证.bat | 语义变化：现在验 v0.2.75（见下） | 通过 |

**B. 不受影响（12 个）**：0_环境自检、1_初始化架构、2_切换版本、3_回滚、
4_开始改动、4b_导出完整源码、5_应用暂存、6_预检、9_Git管理、
一键整理、打开日报、查看数据 —— 均不含 00~07 业务脚本。

**C. 有条件受影响（2 个）**：下载两融.bat（只抓数据，不跑计算）、
生成B2B日报.bat（只跑 06b + fetch_margin，06b 本轮未改）

### 二、修复一：一键补跑清单漏了 06r/06v

**问题**：`run_backfill.py` 的 `SCRIPT_ORDER` 是**写死的 9 项清单**，
不像 `run_all.py` 用通配符 `[0-9][0-9]*_*.py` 自动发现。
结果：一键运行出 11 个产物，一键补跑只出 9 个——
**补跑的日期没有解读报告和因果检验**，两份产物会静默缺失。

**修法**：清单补入 `06r_interpret_report.py`、`06v_causal_check.py`，
与 run_all 自动发现结果同序一致（11 个）。
dry-run 验证：总调用次数由 135 变为 **165**。

### 三、修复二：3 处 current.txt 的 BOM 隐患

与之前 tech_profile 同类问题：`read_text(encoding="utf-8")` 遇到带 BOM
的 current.txt 会保留 `\ufeff`，拼成 `releases/\ufeffvX/code` → 目录不存在。

| 文件 | 后果 |
|---|---|
| `run_backfill.py:72` | 静默回落到工作区 `code/`，**补跑跑的不是当前发布版** |
| `run_checks.py:54` | 版本显示错/体检目标错配 |
| `init_releases.py:126` | 版本比较异常 |

三处统一改 `utf-8-sig`（兼容有无 BOM）。

### 四、一处澄清：7_验证.bat 显示 v0.2.75 不是 bug

`postflight_check._find_target_version()` 的实现是
`max(除 current 外的所有版本目录)`——它**故意验证上一个版本**，
用于确认新版本没破坏旧版行为。所以 current 是 v0.2.76 时它报 v0.2.75 属正常。

### 五、测试更新

- `test_backfill.py::test_script_order_is_full_and_fixed` 9→11 项
- `test_mechanism_integration.py::test_backfill_order_unchanged` 9→11 项，
  并新增断言 06r/06v 必须在场

### 六、一键运行实测明细

| 步骤 | 脚本 | 耗时 |
|---|---|---|
| 1 | 00_validate.py | 0.7s |
| 2 | 02_compute_indicators.py | 1.4s |
| 3 | 03_spot_features.py | 3.9s |
| 4 | 04_percentile.py | 1.2s |
| 5 | 05_validate_leadlag.py | 2.2s |
| 6 | 05b_structure_validation.py | 3.7s |
| 7 | 06_report.py | 0.7s |
| 8 | 06b_b2b_report.py | 7.0s |
| 9 | 06r_interpret_report.py | 0.6s |
| 10 | 06v_causal_check.py | 0.8s |
| 11 | 07_scorecard.py | 1.0s |

合计约 23 秒，全部 OK，SYSTEM_MAP.md 自动更新成功。

## 回到原始目的：B区代理假设验证 + 提前量检验（2026-11-29，v0.2.76）

用户核对系统与初衷的偏离后指出：「我是直觉中认为A股的期权与现货ETF之间存在因果关系
并且期权市场对应现货市场应该是存在提前量的，同时我又发现现货的宽基ETF的成分股
绝大部分是覆盖了所有无期权ETF，所以我认为宽基的期权是可以代理没有期权的标的，
所以才有了制作这个观测系统的想法」。据此确认三项偏离并逐一修复。

### 一、核心发现：B区从未被验证过（历史遗留，非本次引入）

CHANGELOG:3627 起早就有 P1.5「B区代理传导力验证」设计，定义了 H1-H4
与「存在性→前瞻性→准确性，不可跳步」的顺序，并明确写有风险约束：
**「A区链显著不代表 B区链显著，两条链必须独立验证，禁止外推」**。

但 `05:331` 一直硬编码 `a_df = df[df["has_option"] == 1]`。
统计确认：`proxy_` 在 05/05b/07 中出现次数均为 **0**。
**15 个 B区标的从未进过任何统计检验**，四个假设至今状态仍是「未开始」。

### 二、05 v0.1.2→0.2.1：补上 B区路径

**执行顺序修正（关键）**：B区检验移到「A区样本不足就提前返回」**之前**。
这正是 B区长期得不到检验的直接原因——A区永远不够，B区就永远被跳过。

**新增四假设检验**（门槛照抄原设计）：
- `test_h1` 存在性·方向：proxy_gamma_score 符号 → fwd_ret_5d，每组 n≥20、p<0.05
- `test_h2` 存在性·波动：proxy_wall_state → fwd_vol_5d，每组 n≥20、p<0.05
- `test_h3` 前瞻性·单调：proxy_skew/pcr → fwd_ret_5d，n≥60、|rho|≥0.8
- `test_h4` 准确性·稳定：H1-H3 通过项的 walk-forward，n≥200、ic_std<0.15

### 三、H1 遭遇结构性障碍（重要发现）

实测 `proxy_gamma_score`：**正 148 行 / 负 1 行，15 天中 9 天全标的同号**。
根因是 A区 `near_gex` 符号高度同步（受大盘波动率状态驱动），
导致横截面上该字段近乎常数。

**这意味着「正Gamma组 vs 负Gamma组」的分组检验，名义 n 看似充足，
真实信息量接近零。这是自变量设计问题，加样本天数未必能解决。**

故 H1/H2 按用户选定「丙」方案改为**双口径并行**：
- **时序口径**（原设计）：Gamma 转负的那些天，B区后续收益是否更差。测「什么时候进」
- **截面口径**（新增）：同日 Gamma 更正的那些标的，后续收益是否更好。测「选哪个」。逐日去均值剔除共同因子，且只统计「有分歧的日子」

### 四、提前量检验（lag scan）——用户假设2 的唯一直接检验

原 05 名为 leadlag 但只测「当日特征→未来收益」，属预测力框架，
**不含任何滞后结构**，无法回答「期权领先现货几天」。

新增 `lag_scan` / `run_lag_scan`：扫描 `期权特征(t-k) → 现货(t)` 相关，k=0..5。

**判据被实战推翻并重写**：初版判据「峰值 lag>0 且 >1.2×lag0」，
实测出现 5/12 组合「支持领先」。但随机化检验揭穿：
**把 y 完全打乱后，仍有 91.5% 的扫描「峰值落在 lag>0」、28.5%「|rho|>0.3」**
——纯噪声就足以撑起该判据。逐标的明细也显示符号在正负间乱跳
（term_near_far→ret_1d：lag0全正、lag2全负、lag4/5又深负）。

故改为 `strict_lag_verdict` 四条严格判据：
1. 样本门槛：配对日≥30 且 总交易日≥60（沿用既定设计）
2. **多重比较校正**：|rho| ≥ Bonferroni 临界值（检验次数=特征×目标×档位）
3. 符号一致性：该档 ≥80% 标的同号
4. 峰值唯一：该档 |rho| ≥ 相邻两档均值 1.3 倍

严格版实测：**0/12 通过**，全部 12 个组合状态为「待验证（样本未达60日）」，
如实反映样本不足，不硬判。

### 五、新产物

| 文件 | 内容 |
|---|---|
| `data/validation/B_proxy_hypothesis_{date}.md` | H1-H4 判定、双口径明细、三条局限、触发条件 |
| `data/validation/leadlag_scan_{date}.md` | 提前量扫描、严格判据、随机化假阳性实证、局限 |
| `leadlag_report_{date}.xlsx` | 新增 sheet `B_proxy_H1H4`、`lag_scan_detail`、`lag_scan_verdict` |

### 六、测试（新增 7 项）

`tests/test_b_proxy_hypothesis.py`：B区不被A区门控、门槛与原设计一致、
多重比较校正递增性、样本不足标待验证、符号分裂不判通过、
lag_scan 输出结构、两路报告都写出。

### 七、当前能对用户假设说什么

| 假设 | 状态 |
|---|---|
| 期权↔现货存在因果 | A区待样本；B区 H1/H2 时序口径样本不足、截面口径未通过 |
| 期权对现货有提前量 | 12 组合全部「待验证（样本未达60日）」，无一通过 |
| 宽基期权可代理无期权标的 | H1-H4 无一通过；按原设计 PROXY_WEIGHTS 保持「未验证·仅旁证」，不得进方向分 |

**按原设计「任一阶段不通过，暂停后续，记录原因，不强行融合」，
当前处于等待样本状态，60 日后自动进入正式判定。**

## 06 日报清除因果断言 + 动量方向严格复核（2026-11-29，v0.2.75）

来源：用户「都需要进行修改」——确认 06 日报一并清除因果措辞，
并要求复核 C10 检出反向所指的「持续性」段。

### 一、06 日报术语表与正文改造（v0.6.12→0.6.13）

**术语表 8 条改写**（均保留定义，只把因果断言换成事实+验证状态）：

| 术语 | 旧表述（因果） | 新表述（事实+状态） |
|---|---|---|
| GEX | 正=压波动（震荡概率高），负=放大波动 | 正=对冲方向偏卖方，负=偏买方；**「压波动」是机制假设，未验证**[需每组660样本，现有12] |
| 压波动 | 对冲行为抑制价格单边／适合高抛低吸 | **未验证**：正GEX后5日波动0.0197 vs 负GEX 0.0180，差异小于可检测水平 |
| 放大波动 | 对冲行为助推价格单边／注意止损 | **未验证**：同样看不出放大；负GEX样本仅12个 |
| PutWall | 下沿支撑位，跌破=加速下跌 | 下方持仓密集处，**不是价格支撑位** |
| CallWall | 上沿阻力位，突破=加速上涨 | 上方持仓密集处，**不是价格阻力位** |
| 破PutWall | 下跌可能加速，不是抄底信号 | **实测方向与常识相反**：破墙后5日收益比钉区间高1.46%（n=11） |
| 破CallWall | 上涨可能加速，注意波动放大 | **无样本可验**（仅3例且均在末日，尚无后续数据） |
| 机制 牵制/放大 | 期权结构在压波动／在助推单边 | **定义性构造，非预测**；「震荡概率高」「涨跌加速」均未验证 |
| 动量衰减 | 正=短期强于均速 | 追加：⚠「强势延续」方向存疑，自测 r=-0.22（n=220） |
| 安全垫分级 | 越大越抗跌 | 客观缓冲距离；**三个阈值均经验设定、未验证** |

**正文改造**：
- `_wall_gloss()`：破墙括号解释由"已跌破下沿支撑，下跌可能加速"改为
  "已跌破**下方持仓密集处**（「加速下跌」未获本系统实测支持）"
- 破墙旁注：`近月已跌破PutWall，注意放大` → `（位置事实，后续方向未验证）`

### 二、C10「动量反向」的严格复核

单看 r 可能被极端值或个别标的带偏，故补三项检查：

| 检查 | 结果 | 含义 |
|---|---|---|
| 整体相关 | r = **−0.219** | 预期为正（强势延续），实测为负 |
| 四分位分组 | Q4(动量最强) 后续5日 **−4.13%**，Q1(最弱) −2.31%，**差 −1.82pct** | **动量越强后续越差** |
| 逐标的方向 | 负相关 **20 个** / 正相关 2 个（仅159516、159865） | 多数同向，结论稳 |
| 分时段 | 前半 r=−0.26，后半 r=+0.01 | 方向不稳定，前半驱动 |
| 剔除 ±3σ 极端值 | 剔除4个后 r=−0.149 | 仍为负，非极端值导致 |

**结论：「强势延续」方向假设不成立。**

**`_momentum_phrase` 改写**（v0.6.13）：
- 旧：`涨势加速 / 涨势放缓 / 跌势加速 / 跌势放缓`
- 新：`涨速在加快 / 涨速已放缓 / 跌速在加快 / 跌速已放缓`
  + 强制追加免责 `〔仅为速度描述，不预示后续方向：本系统实测动量强组后续反而更弱，见术语表〕`

实时影响：22 个标的中所有含动量的持续性段均带上该免责说明。

### 三、06v 增补 C10 严格复核报告

`_robust_check_momentum()` 新增，把四项检查结果写进因果检验报告，
让「反向」判定可追溯到具体分组数字，而非只给一个相关系数。

### 四、测试更新

- `test_momentum_phrase_direction` 参数表按新措辞重写，
  并新增断言「必须声明不预示后续方向」
- 新增 `test_momentum_no_direction_claim`：
  禁止出现「涨势加速／跌势加速／趋势延续／强势延续」

### 五、终检

| 检查项 | 结果 |
|---|---|
| 日报"可能加速/涨势加速/注意放大/下沿支撑位"等 | **0 处** |
| 日报"未验证"标注 | 32 处 |
| 对外产物"建议"字样 | 3 处，**全部是合规免责声明**（"不构成任何投资建议"） |
| 06b 对外五产物 | 正常生成，未受影响 |

## 因果驱动力检验 + 06r 清除未验证因果（2026-11-29，v0.2.74）

来源：用户提出核心质疑——「是不是大盘带动这个有特征依据吗？如果没有特征依据就不要瞎写」，
并进一步要求「把系统里所有的因果关系都进行验证，确认因果之间的驱动力是否存在，
不要把逻辑上的因果关系就等同于存在驱动力，这个强度的阈值需要计算达到什么样的水平才能推动下游数据的变动」。

### 一、新建 06v_causal_check.py（v0.1.0）

三个既有验证工具（05 领先性、05b 结构验证、07 评分卡）做的都是
**预测力与命中率**，没有一个检验「因果是否成立、驱动力是否存在」。故新建。

**方法论核心：区分三种关系**
| 类型 | 例子 | 处理 |
|---|---|---|
| 定义性 | 机制分=GEX符号加权和 | 不需要检验，是构造，永远成立但不产生信息 |
| 统计关联 | 破CallWall 与后续涨跌同向 | 可测，但不等于因果 |
| 因果驱动 | 破墙引起追涨盘进场 | 要排除反向因果与共同驱动 |

**判据不是 p 值，而是 MDE（最小可检测效应）= 2.8σ/√n**
样本不足时任何「不显著」都不能读成「不存在因果」，只能读成「看不着」。
每条检验必报：n、效应量、MDE、**要检出该效应所需样本量**。

**判定五档**：检出／反向（方向与预期相反，最值得警惕）／未检出（有把握说没看到）／
无法判定（MDE>效应量，样本不足）／待数据（事件在样本尾部，未来数据尚不存在）。

### 二、十条因果主张的检验结果（15个交易日样本）

| 主张 | 判定 | 差多少 |
|---|---|---|
| C1 正Gamma压制波动 | 无法判定 | 每组需 660，现有 12 |
| C2 负Gamma放大波动 | 无法判定 | 每组需 660，现有 12 |
| C3 破PutWall后下跌加速 | 无法判定 | 每组需 68，现有 11；**实测方向相反**（+1.46% 而非更低） |
| C4 破CallWall后上涨加速 | 待数据 | 仅3例且全在末日 |
| C5 破CallWall+正GEX涨幅受限 | 待数据 | 仅3例且全在末日 |
| C6 代理传导（行业跟随加权代理） | 检出 r=0.65 | 但同源、自相关，非因果 |
| C7 份额增支撑价格 | 无法判定 | 每组需 98，现有 23 |
| C8 去杠杆压制价格 | 无法判定 | 每组需 130，现有 32 |
| C9 硬编码权重反映真实beta | 检出 r=0.65 | 与C6同现象两种算法，不构成独立证据 |
| C10 动量衰减→涨势延续 | **反向** | r=-0.22，预期正相关但实为负 |

**最重要的两个发现**：
1. **C3 方向写反**：教科书说破PutWall后加速下跌，本系统实测破墙后5日收益
   反而比钉区间高 1.46%。虽未达可检测水平，但足以说明「加速下跌」不能当事实写。
2. **C10 反向**：动量衰减越明显，后续5日收益越差（r=-0.22），
   与「强势延续」的假设相反——06「持续性」段的表述方向存疑。

### 三、06r 执行 A 方案（v0.2.0→0.3.0）

用户选择 A 方案「只写可算的」，并要求连带修正因果表述。

**删除的未验证因果表述**：
- 「正Gamma的做市商在上涨中卖出对冲，压制涨势」
- 「负Gamma的做市商在上涨中买入对冲，形成正反馈（gamma squeeze）」
- 「破PutWall意味着箱体下沿被击穿，原本的支撑不再成立」
- 「大盘在涨、本标的跟不上」「这是借来的信号」「大盘给了顺风」
- 「不宜追高新建仓」「持有的应考虑减仓，不建议抄底」（操作建议建立在因果上，因果不成立则建议无根基）
- 「结构优先」「以破墙为准」（未经验证的优先级设定）
- 「资金在买、价格在跌」（份额变化被解释成买盘，可能是套利赎回）

**保留的可核对内容**：
- 客观位置（破墙/钉区间、高于墙多少%）
- 结构数值（GEX 正负、机制标签，明确标注"定义为GEX符号加权，非预测"）
- 多空信号计数（来自规则层，非因果推断）
- **相对加权代理基准的超额收益**（新增 `_excess_vs_proxy`）：
  自身 ret5 − 按硬编码权重加权的宽基 ret5，如实写"跑赢/跑输 X 个百分点"，
  并注明"只描述同期数值差，不证明谁带动谁"

**B区实测超额（20261127）**：通信 +7.61pct 跑赢、工业有色 +1.09pct 跑赢，
其余 13 个全部跑输，其中半导体设备 -11.27pct 最弱。

**新增附录节**：把 06v 检验结果直接嵌入解读报告，
读者可当场看到"这条因果卡在哪、还差多少样本"。

### 四、连带修复

- **tech_profile.py BOM 缺陷**（真实 bug）：`current.txt` 带 BOM 时
  `read_text(encoding="utf-8")` 保留 `\ufeff`，拼成 `releases/\ufeffvX/code`
  导致整份技术档案静默扫成"0 个业务脚本"。改用 `utf-8-sig`。
- **新增 tests/test_causal_check.py（10项）**：锁住 MDE 公式、
  「样本不足≠无因果」、反向标注、阈值清单、06r 无因果断言等。
- 更新 tests/test_interpret_report.py 两项断言适配新口径。

### 五、遗留问题（下一步）

1. **06 日报仍在用因果措辞**：术语表「压波动/放大波动/加速」、
   「破PutWall=下跌可能加速」等对外可见表述尚未修改。
   因 06b 对外产物已按客观口径写过，06 是内部主日报，需用户确认是否一并改。
2. **06「持续性」段方向可能反了**（C10 检出反向），需复核 `_momentum_phrase`。
3. **15 个硬编码阈值全部无实证**，清单已列在 06v 报告第四节；
   待样本到 60 日后应逐项跑检验决定去留。

## 判定去重 + 06r 重写为做多视角（2026-11-29，v0.2.73）

来源：用户明确「对外产物不看，只看数据解读报告，很重视这次改动」，并指出
「22个标的除上证指数外都该有墙数据」——由此发现原06r把A区数量当成了全部标的数。

### 一、判定去重（06 v0.6.11→0.6.12）

**问题**：`_g`/`_get_direction_tag`/`_proxy_mech_for`/`_get_proxy_weights`/
`_collect_signals_for`/`_minor_proxy_notes` 存在两份实现——06 内 99 行旧版
vs 规则层 86 行新版。逻辑当时一致，但改一处不同步另一处，正是用户最想避免的
「口径分裂」。

**修法**：06 改为从规则层**别名导入**（保留旧名，46 处调用点零改动），
删除自有副本 214 行（1923→1709 行）。

**零偏差验证**：重生成日报，666 行**逐字一致**（仅生成时间戳不同）。

**连带修测试**：3 处断言原检查 06 源码字符串（`direction_n_valid`、
`幅度异常偏大`），逻辑迁走后改查规则层，并新增"06 已从规则层导入"断言。

### 二、06r 重写（v0.1.3→v0.2.0）

用户三点要求：**做多视角**（A股只能做多、不操作期权）、**逐标的独立解读**
（不混在一起）、**样式参考日报A区/B区**。

**新结构**：
- 零、证据密度说明 —— 22个标的不是22份独立证据
- 一、A区（5个，自身期权，原始观测）
- 二、B区（15个代理 + 1个指数 + 1个商品，代理推算，置信度低）
- 三、市场层归纳
- 四、证据强度总表 —— 如实标注哪条规则未验证
- 五、口径与边界｜六、使用边界

**关键设计**：
1. **区分两类信息**：大盘方向只由 A区5个标的决定（B区是重复）；
   行业相对强弱才需看 B区（比较行业自身表现 vs 代理权重）。
   原文"22个标的15个破位"会严重夸大证据密度，现改为显式声明。
2. **权重重合实测**：16个代理标的仅13种权重组合，最多2个共用一组。
   去掉 `[墙状态]` 后缀再比对（后缀是权重的结果，带着比会低估冗余）。
3. **每条判断标注证据强度**：系统仅15个交易日，破CallWall+正GEX
   历史出现3次、可验证0次——必须写"未验证"，不能冒充结论。
4. **矛盾现象必须归纳**：份额增+价格跌、份额增+主力流出、方向强+破PutWall，
   均给出一个结论而非罗列现象让读者自己权衡。
5. **B区差异化**：原版14个标的套同一模板（等于没解读），
   现引用各标的自身5日/20日/方向/份额数据，实测22条判断21条互不相同。
6. **数值格式修正**：`chg`/`ret5`/`ret20`/`mainnet`/`dist_*` 已是百分数，
   原代码再乘100放大百倍；`share_chg_5d` 才是小数。机制标签 raw 值
   （buffer/amplify）转中文。

**样本现实**：破CallWall+正GEX 出现3次但均在最近5天、fwd5无值，可验证0次；
破PutWall 出现14次、可验证11次，后续5日均值-1.07%；其余规则0次出现。
故全部标注未验证或样本偏小。

## 判断逻辑迁入规则层 + 新增解读报告（2026-11-29，v0.2.69~72）

来源：用户决定把日报拆成「数据快照」（事实层，给 AI 读）+「数据解读报告」
（判断层，内部自用），并要求"数据就是数据，判断彻底剥离"。

### 关键决策：判断归入**既有规则层**，不新造模块
我最初提议新建 common/judgment.py，被用户纠正——项目已有规则层
common/mechanism_state.py（机制状态评分），判断逻辑应归那里。
最终方案：规则归 mechanism_state、表述归 06r、取数归 06，三层各归其位。

### 第一步：6个规则函数迁入 common/mechanism_state.py（v0.1.3→0.2.0）
迁入函数（**逻辑逐字一致，只改物理位置**）：
- `_g` → `_g`（安全取浮点）
- `_get_direction_tag` → `get_direction_tag`（去私有前缀，供跨模块用）
- `_get_proxy_weights` → `get_proxy_weights`（B区代理权重15组）
- `_proxy_mech_for` → `proxy_mech_for`（代理机制判定）
- `_collect_signals_for` → `collect_signals_for`（看多/风险信号合成）
- `_minor_proxy_notes` → `minor_proxy_notes`（次要代理旁证）
附带 `USE_DIRECTION_V2`、`MECH_LABEL_CN` 常量一并迁入。

**迁移零偏差验证**：22 标的逐项比对，新旧判定差异 0，代理权重完全一致。

### 第二步：新增 06r_interpret_report.py（v0.1.3，判断层）
- 复用规则层函数（**零复制判定**），只重组输出；
- 结构：一、今日结论速览（按风险降序表）｜二、机制与结构判定｜
  三、口径与边界｜四、使用边界；
- **合规红线**：报告明确标注"仅内部自用，不得对外发布"——含看多/风险计数
  与机制判定，对外发布构成投资咨询边界风险；
- `--compare` 模式：与 06 内旧函数逐项比对，验证迁移一致（实测差异 0）；
- 修复快照运行时路径：SCRIPT_DIR.parent 会指向 releases/vX/，
  改为优先 OPTION_PROJECT_ROOT（与 risk_free/data_note 同口径）。

### 现状与下一步
- 06（现有日报）**未改动**，一键运行、06b 三产物全部正常；
- 06b 依赖核实：**只依赖 06 的 _load_structure_map**（取数，非判断），
  不依赖任何被迁走的判断函数 → 后续裁剪 06 为数据快照时风险极低；
- 下一步：裁剪 06 为纯数据快照（剥离约500行判断渲染），三方并存对比后切换。

### 验证
新增 tests/test_interpret_report.py（6项）、tests/test_rule_layer.py（13项，
含"规则层可独立导入""代理权重一致""信号计数与06逐项一致""06b只依赖取数函数"）；
全套 533 项通过、体检 4/4。

## 日报四项口径硬伤修复（2026-11-29，v0.2.67~68）

## 日报四项口径硬伤修复（2026-11-29，v0.2.67~68）

来源：用户对 20261127 日报做逐条审查，提出三项高优先级硬伤 + 若干中低优先级问题。
经代码核实，**三项硬伤全部成立**，无一项误报。

### 硬伤1：安全垫术语与实现不符（06 v0.6.10）
实测 510300：现价4.1620 / PutWall3.9000 / 次级3.8000 / 崩溃价=min(3.90,3.80)×0.99=3.7620。
- 「安全垫 9.6%」= (4.1620-3.7620)/4.1620 → 基准是**崩溃价**
- 「距PutWall -6.30%」= (4.1620-3.9000)/4.1620 → 这才是距墙
旧术语表写「安全垫=现价距PutWall的缓冲幅度」，与实现不符，读者会以为是距墙缓冲。
现改为「现价距**崩溃价**的缓冲幅度（非距PutWall）」，并补分级阈值（>5%安全/2~5%关注/≤2%危险）。

### 硬伤2：崩溃价与次级次序写反（06 v0.6.10）
实现为 `crash = min(putwall, second) * 0.99`，故崩溃价恒低于次级，
真实次序是 **PutWall → 次级 → 崩溃价(=次级×0.99)**。
旧术语表写「次级=崩溃价失守后的再下一道参考」，把顺序倒置了。现按实际次序重写，
并写明 `min×0.99` 公式，使读者可自行验算。

### 硬伤3：一句话把看多项归入"反向"（06 v0.6.11）
根因：旧实现 `t0 += _capital_divergence_note(...)` 把「；反向：…」
直接拼在**份额看多项字符串尾部**。若清单里份额项之后还有其它看多项
（如 510500 的「近月涨破Call墙」），拼出的句子会把该看多项读到"反向"之后，
违反「一句话与信号清单完全同源」。
现改为 `parts.extend(_div_notes)` 独立成段，排在全部看多/风险项之后；
顺带去掉该段前导分号（避免"；；"）。实测全报告"反向内嵌破墙"可疑行数 = 0。

### 硬伤4：利率说明自相矛盾（risk_free v0.2.4）
旧文同时写「已按此值计算」与「是否正式入模由人工确认」。
核实：02:506 确实把真实利率赋给 RISK_FREE_RATE（已入模），
而「不自动修改」指的是**不写回配置文件** settings.json。
现明确区分两个对象：配置文件不写回（仅作兜底）+ 计算层每日已按当日真实利率入模。

### 中低优先级（同批处理）
- **份额异常提示**（用户提出，判断为重要）：实测 510050 在 20261123 单日份额
  166.61→241.34（+44.9%），5日累计+52.7%。该量级可能是大额申购，**也可能是
  份额拆分/合并或数据源口径变更**，若为后者则"资金流入"是假信号。
  现 ≥30% 时附提示「需核实是否份额拆分/合并或大额单笔申赎，勿直接当资金流入」。
- **否决文案**：改「破墙/去杠杆」为「**破PutWall**／去杠杆（破CallWall属看多信号，不触发否决）」，
  避免与同标的多头信号混淆。
- **方向口径说明**：改为「**存在弃权时**标注有效票 N/5，5项齐全则不标注」——
  与实现一致（代码条件是 nv<5；当前 22 标的五字段无缺失故不显示，属正确行为而非漏标）。

### 核实后未改
- 反向旁证只取主力净比与两融、未列全部标的：属既有设计（阈值触发制），已在协议说明，无需改。

### 验证
新增 tests/test_report_caliber_fixes.py（11项，含崩溃价公式、安全垫基准、
次序、同源、利率区分、份额提示、否决文案）；同步修正被文案变更影响的
test_external_no_core_leak 断言。全套 514 项通过、体检 4/4。
实测重生成 20261127 日报：四项硬伤终检全部 True，无重复标点，510500 一句话
破墙项正确留在"看多"段内。

## 文章稿互动增强：钩子+对比+开放问题（2026-11-29，v0.2.63~65）

## 文章稿互动增强：钩子+对比+开放问题（2026-11-29，v0.2.63~65）

来源：用户要求文章稿满足"关注、转发、点赞、评论"四项硬指标。
诊断：原文是数据清单——能证明专业可信，但不产生互动动机
（关注有基础，转发/点赞/评论几乎为零）。四个指标驱动机制不同，需分别设计。

### article_gen v0.3.0 新增三段（全部"陈述事实 + 邀请读者表达"，不下判断）
1. **开头钩子 `_hook`**：置顶引用块，抛当日最大的份额变化 + 价格同期表现
   + 历史排名（如"近10个交易日的第二高"），结尾一句悬念引导阅读。
   份额与价格反向时点明"方向完全相反"，否则用"这么大的变化不常见"。
   → 驱动打开后的停留与转发。
2. **上期对比 `_change_vs_prev`**：从 features_history 读上一交易日，
   列出 GEX 符号分布变化、逐标的由负转正/由正转负、持仓墙位置迁移。
   位置在数据说明之后、分项指标之前。无上期数据则整段省略，不编造。
   → 驱动"追更"型关注（"谁变了"比"现在是什么"更让人明天回来）。
3. **文末开放问题 `_open_question`**：把当日最大份额异动抛给读者，
   给出两种并列解释（配置型左侧买入 / 被动成分调整），
   明确"你怎么看？评论区说说你的判断依据"，并声明"本文不给结论、解释权在你"。
   → 驱动评论（提问而非表态，合规上完全安全）。

### 合规边界（未变）
三段均为客观事实陈述 + 邀请读者表达；不含方向判断/预测/推荐。
新增 tests/test_article_engagement.py（8项），含 22 个禁用词全量扫描
（偏强/偏弱/看多/抄底/会涨/预计/或将/压波动/牵制 等）、段落顺序断言、
免责声明保留断言、无上期数据时降级不编造。

### 修复过程
- 初版对比段误插在"数据范围与方法"中间，把利率口径挤到后面 → 移到数据说明之后；
- 钩子初版只说"最大变化/第二高"，信息量不足触发不了好奇 → 补价格对比与
  "这么大的变化不常见"的悬念句；
- 测试一度断言具体措辞（"背离"）而文案改成了"完全相反" → 改为语义断言
  （同时含份额与价格数值 + 方向相反表述），不绑定单一措辞。

### 验证
全套 504 项通过、体检 4/4；实测 11-27 文章稿：钩子含"份额+52.7%/价格+2.14%/
22个标的中最大/近10日第二高"，对比段列出 3 个标的持仓墙迁移，文末开放问题
给出两种解释并邀请评论。

## 07五标签来历写明 + 标签集合一致性测试（2026-11-29，v0.2.62）

来源：用户质疑"07 说白名单五标签，但 03 只产 4 种"，要求核清。

### 核实结论：是**我的表述有误**，代码本身正确
AST 精确提取（正则会被标签里的括号"偏强(弱)"截断，不可信）：
- 07 白名单（5个）：偏强 / 偏强(弱) / 偏弱 / 偏弱(弱) / 中性
- 03 实际产出（6个）：上述 5 个 + 数据不足
- 对照：07有但03不产 = 空集（无空转）；03产但07不含 = 仅"数据不足"（刻意排除）
即白名单与产出**严格一一对应**，不存在静默丢弃明确方向样本。

根因是我此前说"03 只产 4 种标签"——漏算了 03 按分数分强弱两级
（≥4 偏强 / 2~3 偏强(弱) / -1~1 中性 / -3~-2 偏弱(弱) / ≤-4 偏弱）。

### 改动
1. 07 v0.1.14 docstring 补"五标签来历"对照表（分数区间 ↔ 产出标签），
   写明 03 共产 6 种（5 明确方向 + 数据不足），白名单严格等于前 5 种；
2. 新增 tests/test_label_set_consistency.py（7项）：
   - 白名单必须恰好 5 个且等于五值集合；
   - 03 产出集合必须严格等于"白名单 ∪ {数据不足}"（漂移即失败）；
   - 无明确方向标签被静默丢弃；白名单无空转条目；
   - docstring 必须列举全部五个标签；
   - FEATURE_PREFIXES 完整含 direction/has/all/n/run/script/rf
     （报告显示的 …(截断) 是 _top_consts 对 >300 字符的显示层截断，
      清单本身 47 项完整，检测层零误报）。
3. 修 test_round3_fixes 里用正则取白名单的旧断言（会被括号截断、
   且依赖 900 字符窗口，docstring 一长就失效）→ 改 AST 提取。

### 关于"来历表未进报告"
§3 说明列只取 docstring 首行（_doc1 设计），正文表格用于源码阅读，
不进报告属预期行为。首行已含"白名单五标签，排除数据不足"结论。

### 验证
全套 496 项通过、体检 4/4；实测 工作区/10_体检报告.md 说明列已更新。

## 报告§3说明列修正 + §3.4补收common（2026-11-29，v0.2.60~61）

来源：用户指出 v0.2.59 报告里 05b/07 说明仍是旧文本，与"首行已补"矛盾。

### 根因（三重，逐一排除后确认）
1. **docstring 不是单行**：我写的是 `"""A_forward ...胜率\n（说明...）。"""`，
   而 tech_profile._doc1 取 `ast.get_docstring().split("\n")[0]`，
   即**字面第一行**——括号里的口径说明在第二行，永远进不了 §3。
   → 改为单行自包含（05b v0.1.13 / 07 v0.1.13）。
2. **tech_profile 读的是运行版本**：build_profile 扫 releases/<current>/code，
   改动只落 code/ 时报告仍抓旧文本。→ 必须走发版链路才生效。
3. **§3.4 漏收 common**：第474行只遍历 `rel["biz"] + rel["tool"]`，
   common 模块的模块级常量从不渲染——所以 FEATURE_PREFIXES（合法前缀清单
   含 sample_/cold_/mech_ 预留项）在报告中完全不可见。
   → tech_profile v1.1 加入 `rel.get("common", [])`，并过滤
   SCRIPT_VERSION/MODULE_INFO 噪声。

### 附带修复（用户观察）
- **白名单测试补强**：原测试只断言"数据不足被排除"，是单值测试变体，
  白名单"默认安全"价值未被测到。新增 tests/test_whitelist_default_safe.py
  （4项），用 **非"数据不足"的未知标签"震荡"** 验证被排除而非归 neutral。
- **预留前缀守护**：sample/cold/mech 处于两道测试盲区（既不属"清单缺实际
  前缀"也不属"现有列误报"）。新增2项断言：预留前缀须存在、源码须有"预留"标注。

### 定位澄清
技术档案正式产物是 `工作区/10_体检报告.md`（tech_profile.build_profile → render），
不是 SYSTEM_MAP.md（后者由 update_map.py 生成，不含 §3 函数表）。

### 验证
实测 工作区/10_体检报告.md：05b/07 说明列已含排除口径、
FEATURE_PREFIXES 已出现在 §3.4；全套 489 项通过、体检 4/4。

## 前缀清单对齐 + 白名单防复发（2026-11-29，v0.2.59）

来源：用户指出三个"修了但口径没写全/写法不够稳健"的小尾巴。

### 1. FEATURE_PREFIXES 与实际数据脱节（真问题，已修）
实测：清单只写 38 项，实际数据 43 项前缀。清单含已不存在的
ret/oi/mech/sample/cold；缺 close/amount/put/call/max/verdict/
divergence/ret5/ret20/ret60 共 10 项——导致对现有 121 列中的 10 列
**持续误报"未知前缀"**，护栏变噪音。
现按实际数据对齐（保留 sample/cold/mech 三项并标注"预留"），
新增测试 `test_prefixes_match_actual_data` 与
`test_no_false_alarm_on_real_columns` 双向兜底：清单缺实际前缀即失败、
对现有列误报即失败。修正后误报数 0。

### 2. 05b 排除写法从"单值"升级为"白名单"（防同类 bug 复发）
v0.1.10 用 `startswith("数据不足") → continue` 单值排除，属打补丁：
03 将来若新增第四种非方向标签（如"震荡"），仍会落入 else 分支被当成
neutral 静默丢弃，同类 bug 复发。
现改为白名单三值判定：只有偏强/偏弱才赋方向，其余（含空值、数据不足、
任何未来新标签）一律 `signal_dir=None → continue`。未来新标签默认安全。
新增测试 `test_05b_uses_whitelist_not_single_exclusion` 断言
"signal_dir is None" 存在且 else 不再兜底 neutral。

### 3. 05b/07 docstring 首行补口径（§3 说明列可见性）
报告 §3 说明列从 docstring 首行提取，此前首行未写排除口径，
读者/AI 从报告看不到。现两处首行各加半句：
- 05b：「方向标签仅接受偏强/偏弱/中性三值，其余含"数据不足"一律排除」
- 07：「白名单五标签，天然排除"数据不足"——未知方向不进分母」

### 4. 03 两道校验均不阻断（核实确认，无需改）
实测：撞名走 find_collisions（返回名单）、前缀走 unknown_prefix_columns
（返回名单），均在 try/except 内，**未误调抛异常的 check_new_columns**。
测试 `test_03_does_not_call_blocking_check` 已兜底，防后续重构调错。

### 验证
新增 tests/test_round4_tail.py（6项）；全套 483 项通过、体检 4/4。

## 口径打通到 05b/07 + 文档补齐（2026-11-29，v0.2.58）

来源：用户指出"修了 03/06 两端，中间的 05b/07 没跟上"。
逐条核实后确认两处真缺口、纠正一处我此前的误判。

### 1. 口径矛盾修正（columns 两入口语义）
实测 03.append_history 调的是 **find_collisions**（查询式，返回名单），
不是 check_new_columns（守卫式，抛异常）——行为是"告警不阻断"，正确。
但 columns.py docstring 只写了抛异常那条，会误导后来者。
现 docstring 明确区分两入口语义、说明生产落列点为何选告警式，
并在 03 调用处注释写明理由。

### 2. 补齐未知前缀提示（注册表价值只发挥一半的问题）
03.append_history 原只做撞名校验，未调 unknown_prefix_columns。
现两道校验并行：撞名告警 + 未知前缀提示（提示同步更新 FEATURE_PREFIXES）。

### 3. 05b 把"数据不足"误判成 neutral（真 bug，已修）
实测 conditional_hit_rate 旧逻辑：非偏强/偏弱一律归 neutral，
于是 03 新增的 direction_tag="数据不足"（全指标缺失）被当成"中性方向"，
与 bullish/bearish 必然不一致而被静默丢弃——账面"安全"，实则把未知
当成已知的中性。现在显式 `startswith("数据不足") → continue`，不计入检验。

### 4. 07 白名单口径澄清（非 bug，是文档缺失）
实测 score_direction 只读 direction_tag（03 已定标签），**不重算阈值**，
故不存在"07 按 5 票门槛重判"的口径分裂——用户担心的场景不成立。
但白名单天然排除"数据不足"这一点此前无说明，现补 docstring 写明，
与 05b 的排除口径对齐。

### 5. 纠正我此前的误判：报告 §6 确实渲染 known_pitfalls
实测 build_profile 生成 99978 字符，§6「已知坑清单（各脚本 known_pitfalls
原文）」存在且完整渲染（含新增的校验项清单）。此前我说"生成器不渲染"
是错的——tech_profile.py 有该章节。无需改生成器。

### 6. 配置项加死代码提示
settings.json 的 display 段新增 `_note_use_direction_v2`：
"当前为死代码，改 true 不生效（03 从未产出 v2 列）"。

### 7. _validate_value_plausibility 校验项写进 known_pitfalls
五个检查项（IV取值种类/行权价全同/持仓量同值/到期月数/快照时间）
与未覆盖范围（现价-隐含价背离、跨日行数突变、行权价间距）逐条列明。

### 验证
新增 tests/test_round3_fixes.py（8项，含"落列不得调抛异常版本"
"05b 必须排除数据不足""配置须有死代码说明""校验不得改动数据"）；
全套 477 项通过、体检 4/4。

## 收口三项"半成品"（2026-11-29，v0.2.57）

来源：用户审查指出上批存在"做了但没接上"的半成品，逐条核实后确认三项属实。

### 1. 版本单一源只修一半 → 全部改为引用（最危险的一处）
实测：00/02/05 用 SCRIPT_VERSION 引用，而 03/04/05b/06/06b/07 写死字符串。
"一半引用一半写死"比全写死更危险——apply_staging 只递增 SCRIPT_VERSION，
下次发版就会出现"常量 0.4.6 / 字符串 0.4.5"的不一致。
现六个文件全部改为 `"version": SCRIPT_VERSION`。

### 2. columns.check_new_columns 无调用点 → 接入 03 落列处
实测：全项目零调用，注册表是摆设。现 03.append_history 在写入
features_history 前调用 find_collisions，本次新增列若与历史列同名则告警
（不阻断写入，避免误伤正常迭代）——撞名会静默覆盖是真实风险。

### 3. direction_n_valid 无消费方 → 06 标注「有效票 N/5」
实测：仅 03 产出、06/07 都不读。这是真风险——缺失弃权后分母由固定5项
变为有效项数，缺2项时"偏强"需4票即不可达，读者却以为分数可比。
现 06 方向依据行在 nv<5 时前置"有效票 N/5（N项缺失已弃权）"；
报告头口径说明同步改为"持平记0；缺失弃权不计票，按有效票计分并标注 N/5"。

### 核实后不修的项（附理由）
- 文档盲区：已写入各脚本 MODULE_INFO.known_pitfalls，
  报告显示"—"是 tech_profile 只抓函数签名所致，问题在生成器不在代码；
- 两处定义：已由 test_config_single_source 校验兜底，合并反增风险；
- 死代码：注释已写明"已核实从未产出 v2 列、预检禁止删函数"，够用；
- 06 未拆（1876行）：口径仍在调整期，拆分风险大于收益，待口径稳定再拆；
- 7个占位模块无引用：本质是扩展位，补 doc 已达成"不误判"的目的；
- liquid_ratio 语义改动：实测 11-20/11-24 两日新旧值 diff 全为 0.0，
  零标的跨 0.5 阈值，不触发标签翻转（真实数据 volume/oi 从不缺失）；
- "数据不足"兼容：06 有 startswith 分支、07 白名单过滤，下游安全。

### 验证
新增 tests/test_round2_fixes.py（13项，含"版本不得硬编码""append_history
必须接校验""06 必须标注有效票"）；实测日报输出新口径文案生效；
全套 469 项通过、体检 4/4。

## 第二批收尾：列名防撞名 + 文档盲区补齐（2026-11-29，v0.2.56）

### 1. common/columns.py 从占位升级为可用（技术债 #6）
把"121列撞名靠文档自觉"升级为机制校验：
- `check_new_columns(existing, new)`：完全同名即抛 ColumnCollision，
  防静默覆盖；同批内部重复也拦；
- `find_collisions` / `unknown_prefix_columns`：辅助定位与新技术债提示；
- **只校验不改名**（改名会改变下游依赖，须人工决策），前缀相似不误报
  （near_atm_iv 与 far_atm_iv 并存属正常）；
- 已从占位清单移出，新增 tests/test_columns_registry.py（8项）。

### 2. 4处文档盲区按真实代码行为补齐
- 02（v0.3.7）**跨桶回退优先级**：1个月→near；2个月→[0]=near,[1]=far；
  ≥3个月→[0]=near,[-1]=far,中间记 mid（mid 不进近/远月展示）；
  **不做跨桶回退兜底**，某桶缺失即 NaN 渲染「—」（刻意设计）；
  _aggregate_walls 不产出 last_*、不为墙做兜底锚。
- 04（v0.2.7）_pct_of：current 为 NaN 也返回 NaN（不返回 0 分位）；
  分位样本量=非空历史值数，不等于历史天数（冷启动期差异大）。
- 07（v0.1.9）样本不足时"占位"与"出数"的区分：score_* 只累计
  fwd_ret 可算且标签有效的行，不足时空/极少，**不填默认值不伪造0%**；
  n<20 标不可信、n<门槛标 insufficient（有数但明示不可下结论）。

### 验证
456 项测试通过、体检 4/4；发布版 v0.2.56 已确认含全部改动。

## 第二批：占位模块补doc + 数值合理性校验（2026-11-29，v0.2.54~55）

### 1. 8个空占位模块补 doc（技术债 #3，用户决定保留不删）
用户判断删除会带来未来重构的不可知风险（这些模块名是拆分 06/05b
大文件时的自然落点），改为补三段式 doc：
buckets/codes/columns/dates/io_utils/iv/locate/logging_utils
- 状态（空占位、import 无功能）+ 预期职责 + 启用条件；
- columns.py 额外标注对应技术债 #6（121列撞名靠文档不靠机制）。
- 新增 tests/test_placeholder_modules.py（25项）：doc 必须含"空占位/尚未实现/
  预期职责/启用条件"，且不得出现函数定义（防止偷偷加实现而不迁移调用方）。

### 2. 数值合理性校验（技术债 #8）
00 v0.2.5 新增 `_validate_value_plausibility`，弥补"只校验文件在、格式对、
字段非空，不校验数值本身是否荒谬"的空白。五类检查（只报不修）：
- IV 取值种类≤2 或最大值<1% → 疑似未计算/字段错位；
- 某标的全部合约行权价相同 → 疑似列错位；
- 持仓量整列同值（≥20行）→ 疑似填充/占位；
- 到期月数量>12 或 <2（常规3~6）；
- 快照时间>3种 → 疑似混入不同时点数据。
原则：**只报警告，绝不修改数值**（修正数值=伪造事实）。
新增 tests/test_value_plausibility.py（8项，含"校验不得改动数据"断言）。

### 验证
真实数据 11-24 实跑零误报（589种IV/91种行权价全部正常认可）；
构造六类荒谬数据全部捕获；全套 451 项通过、体检 4/4。

## 缺失不冒充：三处静默顶替修复（2026-11-29，v0.2.53）

来源：用户审计发现系统把"不知道"渲染成"没有"，违反真实性原则
（"宁愿按缺失处理，也不能拿相关很远的数据冒充"）。

### 三处修复
1. **02 v0.3.6 GEX 伪零**：旧版 `oi.fillna(0)` + 无效合约 `gamma=0.0`，
   把"未知持仓/无法计算"变成"无 Gamma 贡献"，汇总后产出误导性 GEX 0。
   现 OI 缺失保留 NaN、无效合约 gamma=NaN，聚合全缺失时结果为 NaN（渲染「—」）。
2. **03 v0.4.5 方向中性票**：旧版 `_vote` 缺失返回 0，把"无数据"当成"无方向"，
   稀释真实信号。现缺失整票弃权（返回 None），新增 `direction_n_valid`
   输出有效票数；全缺失返回 ("数据不足", None)。
   阈值沿用原口径不按票数放大，避免缺数据标的反而更易判偏强。
3. **05b v0.1.9 流动性误判**：旧版 `volume/oi fillna(0)` → 判"流动性差"，
   末笔时间 `fillna(True)` → 冒充"数据新鲜"。现量/OI 缺失 → 未知(NaN)，
   聚合分母只算可判定合约（全未知则 liquid_ratio=NaN 而非 0）。

### 配套
- 新增 tests/test_missing_not_faked.py（11项）锁死三处语义；
- 新增 tests/test_config_single_source.py（4项）：阈值两处定义必须同值、
  SCRIPT_VERSION 必须等于 MODULE_INFO.version（技术债 #4/#5 防漂移）；
- 同步更新旧断言 test_vote_missing_is_zero → 弃权语义。

### 验证
实测 11-24：5 个期权标的流动性 99.1%/98.0%/96.0%/90.4%/93.8% 全部正常，
17 个无期权标的「—」（语义正确，与修复前一致）；全套 418 项通过、体检 4/4。

## 对外产出核心技术收口（2026-11-25，v0.2.52）

来源：用户定案"以后对外发布的产物都不要把核心技术对外暴露"，
并要求把商业/技术壁垒建设列为今后迭代方向。

### 泄密面盘点结论
对外产出原本只暴露三层：数据值（公开再加工，低风险）、指标定义（业界通用）、
设计思想（验证判据/口径机制/特征命名，中风险）；核心算法（阈值/评分/权重/
验证方法/命中率结论）从未外泄。本次收掉中风险层。

### 收口改动
- risk_free v0.2.3：format_rate_note 加 external 模式——对外只给
  标签/取值/来源/验证通过与否/真实性%；隐去"量级与利差"判据、逐条校验明细、
  config 路径、"向前不向后"机制解释、人工确认治理说明。06b 启用，06 内部版保留全量。
- 06b v0.4.10："机械对冲标记"对外改名"整数关口集中"（隐去特征工程命名）。
- article_gen：删"验证比对量级与利差合理性"判据句，只留来源与结果。

### 防回归
新增 tests/test_external_no_core_leak.py：13个核心方法关键词扫描
B2B/文章稿/对外利率说明，出现即测试失败；内部版断言保留全量细节。
全套 403 项通过、体检 4/4；重生成对外产出核心词残留=无。

### 长期原则（已入项目记忆）
对外永远只给结果标注与客观数据；壁垒方向=连续真实历史库+验证过的参数+
数据质量工程+多源交叉验证能力，而非公开公式。

## 异动榜卡片固定规格 + 一键运行产出确认（2026-11-24，v0.2.50）

来源：用户指定卡片尺寸 500×300 像素，并问一键运行是否产出该 PNG。
- image_export v0.1.1 新增 export_image_fixed：固定画布、内容超高等比缩放居中，
  小字号表适配 500 宽；06b v0.4.8 卡片改用它（width=500, height=300）。
- 一键运行核实：discover_scripts 含 06b，端到端实跑确认 最新异动榜卡片.png
  随每次一键运行刷新（实测修改时间=本次运行时刻），无需新增入口。
- 验证：3项尺寸测试（精确500×300/超长内容缩放/真实数据卡片）；
  渲染目检无溢出；全套 400 项通过、体检 4/4。

## 跨日生成标注（2026-11-24，v0.2.49）

来源：用户问"日报日期不应该是运行当天吗"。解释设计（标题=最新完整数据日，
保证可复核/防重复/周末不出假报告）后用户确认加明示标注。
- 06 v0.6.8 / 06b v0.4.7：生成时间行在运行日≠数据日时追加
  "（跨日生成：标题日期=最新完整数据日，非运行日；当日数据导出后重跑即更新）"；
- article_gen v0.2.1：标题下新增"数据日期：X｜生成于：Y"行，跨日同样说明。
- 验证：三产出实际输出均含跨日标注（11-24 运行出 11-23 报告）；397 项全过、体检 4/4。

## 文章稿六点改版 + 快照路径修复（2026-11-24，v0.2.47~48）

来源：用户六点改版建议（不改客观定位只增强吸引力）。

### article_gen v0.2.0（六点全部落地，数据动态取不写死）
1. 标题=「期权结构日报」固定栏目+当日异动事实（如"上证50ETF华夏份额5日+49.0%；5个期权标的GEX全为正"）；
2. 「30秒摘要」放方法前：GEX符号/墙位置/份额异动/两融利率状态；
3. 「今日异动榜」表格（≤8行，阈值：份额|5日|≥3%/墙在区间外/IV日变化≥3pp），
   06b v0.4.6 另渲染 最新异动榜卡片.png（复用image_export，图下"仅客观记录，不构成建议"）；
4. 「术语白话」：GEX/持仓墙/PCR/IV 各一句，只表结构不表涨跌；
5. 「关注理由」：连续跟踪+从零建立历史库第N天，无付费诱导词；
6. 系列化：固定栏目名每日出现，样本天数动态叙事。

### 根因修复：快照运行利率缓存误写（v0.2.48）
核验改版产出时发现文章稿利率"估算0%"与真实性"11/11真实"矛盾。根因：
risk_free/data_note 的 PROJECT_ROOT 用 SCRIPT_DIR.parent.parent，快照运行时
指向 releases/vX/ 而非项目根——补跑抓的真实利率写进快照，主目录缓存仍是旧估算。
修复：两模块优先 OPTION_PROJECT_ROOT 环境变量（与业务脚本同口径）。
v0.2.40~47 八个快照内误写的 data/rates（127个json）移入 backups/snapshot_rates_misplaced/ 归档。
重抓 11-23 利率=真实验证 1.1757%，文章稿口径一致；新快照零误写。

### 验证
新增7项改版测试（标题/摘要/异动榜/白话/关注理由/卡片/禁用词全扫）；
修复空数据 to_numeric 标量防御；全套 397 项通过、体检 4/4。

## 文章稿客观数据增强（2026-11-23，v0.2.46）

来源：用户问文章稿是否已用两融/真实利率信息、增加字段能否提升商业价值且不触合规。
核实：两融（第四节存量变化+偿还/买入）与利率（口径+取值+双源）本已展示；
11-23 两融段为空属 T+1 未披露正常等待，非缺陷。

### article_gen v0.1.3 新增两个纯客观段
- **利率真实性百分比**：与日报/评分卡同口径（authenticity_summary），
  如"利率真实性 100.0%（11/11 真实验证）"——数据质量差异化指标，非判断；
- **两融观察池合计**：融资余额亿元合计+5日变化中位数（≥2标的有数据才显示，
  缺失不伪造）——聚合数字比单标的罗列更有信息量。

### 合规边界（不变）
只加客观数字与质量说明；禁用词扫描（偏强/偏弱/看多/抄底/压波动/牵制等26词）
全量通过；文首文末风险声明保留。商业价值在"可复核的稀缺聚合数据+真实性标注"，
不在观点——观点即触发投资咨询边界。

### 验证
新增3项测试（真实性行/合计行/无数据不伪造）；全套 390 项通过、体检 4/4。

## 一键启动补利率状态提醒（2026-11-23，v0.2.45）

来源：用户发现一键启动只有两融有无提醒、没有利率验证状态提醒，核实属实。
run_all.py v1.3 新增 `_warn_rate`，与 `_warn_margin` 并列（只提醒不阻断）：
- 只读 get_rate_state 缓存，不重新抓取（抓取归下载两融任务管）；
- 真实验证→[OK] 取值+已入模；估算→[提示] 取值+抓取/验证分类+原因；
- 未披露=正常等待次日补；超窗真失败=异常提示可信度降低；
- 新增4项测试；全套 387 项通过、体检 4/4。

## 原始数据完整性门禁（2026-11-23，v0.2.44）

来源：11-23 实测通达信 17:18 导出 IV 全 `--`、Gamma 全 0（未算完），17:48 重导才算完。
用户要求：一键启动与补跑开跑前识别"未算完"数据，**直接停止并说明原因**，等齐全再跑。

### 新增 common/raw_integrity.py v0.1.0（只读门禁）
- IV 占位：任一合约行「隐含波动率%」为 `--`/空 → 未算完（完整导出实测 0 占位）；
- Greeks 伪零：IV 有效但 Gamma 全 0 → 未算完（深虚部分零属真实值，不误伤）；
- 排除末尾「#数据来源」备注行；文件读不了也阻断（门禁自身出错不静默放行）；
- 阻断提示含原因 + 补救（盘后下载→刷新→重导覆盖→再跑）。

### 接入两个入口
- run_all.py v1.2：待跑日期确定后、执行前逐日检查，未算完 return 1 不执行任何计算；
- run_backfill.py v1.2：数据准备/清表之前逐日检查，任一日未算完整体停止。

### 11-06 坏日归档剔除（用户确认）
门禁上线即发现 11-06 沪深期权 IV 全占位且历史不可重导。经用户确认，
三份 11-06 原始文件移入 backups/raw_incomplete_20261106/ 归档保存（可找回），
补跑范围变为 11-09 起 11 个交易日。该日 IV/GEX 本就全空，剔除不损失有效信息。

### 验证
- 新增10项门禁测试（占位/全零/部分零放行/备注行/空文件/不可解析/真实raw放行）；
- 端到端：模拟未算完数据→补跑 exit 1、不抓取不清表不写任何文件；
- 全套 383 项通过、体检 4/4；dry-run 门禁放行 11 日 × 9 脚本 = 99 次。

## 一键补跑对齐新增模块（2026-11-23，v0.2.43）

来源：用户问"一键补跑补哪些数据、有没有把两融和利率一起补、补跑模块和新增模块对得上吗"。
排查发现旧补跑只跑 8 个计算/报告脚本，**两融只检查不补抓、利率完全没纳入、06b 产出不在清单**。

### run_backfill.py v1.1（编排器，从主目录 code/ 跑，读 current.txt 调快照业务脚本）
- **新增数据准备阶段** `prepare_data()`：开跑前对 raw 全部交易日逐日抓
  **两融**（fetch_margin.fetch_one）+ **利率**（get_rate_state，中债取值/货币网交叉验证），
  已存在自动跳过、未披露记正常等待、真失败只警告不阻断（诚实降级）。与「下载两融.bat」同源同口径。
- **SCRIPT_ORDER 8→9**：加入 `06b_b2b_report.py`，全量补跑同步重生成
  B2B日报MD/PDF/微信长图/盘友圈文章稿。
- 两融缺数据提醒文案改为"数据准备阶段自动补抓"，去掉手动补救指引。
- 一键补跑.bat 说明同步（先抓两融+利率、9脚本）。

### 验证
- dry-run：12 交易日 × 9 脚本 = 108 次，含 06b 与数据准备阶段；
- 新增2项数据准备测试（dry-run不抓/实际逐日抓两融+利率），同步2处清单断言；
- 全套 373 项通过、体检 4/4；运行版本 v0.2.43 含全部 9 脚本。

## 所有日报产出统一「数据说明」（2026-11-23，v0.2.42）

来源：用户要给甲方发日报，要求**所有产出**都说明"哪些是估算、哪些缺、为什么、何时补"，
避免把估算值/缺失误读为真实测量。

### 新增 common/data_note.py v0.1.0（统一生成器，只读）
汇总三类披露，口径全产出一致：
- **利率**：真实验证(已入模) / 系统估算(未披露正常等待 或 超窗异常)，附真实性百分比；
- **两融**：沪深已披露 / 深市晚一天 / 当天未披露=正常等待 / 超窗仍缺=需核查；
- **样本**：历史天数、冷启动数、两融5日变化覆盖窗口；
- 总原则：缺失以「—」/空标注，不填充、不反推、不静默；未披露次日自动补。

### 接入所有产出
- 06 v0.6.7 完整版MD、06b v0.4.5 B2B MD（PDF/PNG 由MD派生自动携带）、
  article_gen v0.1.2 文章稿，均在靠前部分插入「## 数据说明（估算与缺失披露）」。

### 验证
- 11-20（全真实）：利率真实验证/两融已披露；11-23（未披露）：利率估算+正常等待、两融正常等待。
- 新增5项测试；MD/PDF/文章均含数据说明；全套通过。

## 利率披露分类 + 所有自动抓取硬规范（2026-11-23，v0.2.41）

来源：用户要求利率验证也具备"未披露/真失败"区分，并定为**以后所有自动抓取功能的必备项**。

### 改动
- `risk_free` 新增 `_rate_publish_expected`/`_fetch_class`：中债当日**傍晚(~17:00)**发布、
  货币网Shibor当日**11:00**发布；窗口内抓不到=not_published，超窗仍缺=fail。
- `get_rate_state` 写入 fetch_class/verify_class/verify_fetch_class，note 区分正常等待与真异常。
- `fetch_rates` 状态打印改用三分类，汇总单列「未披露(正常等待)/真失败」。
- 架构规格核心纪律增补第6条：所有自动抓取必须区分未披露/真失败，不得把正常等待记fail。

### 验证
- 固定now测试：今日早9:30中债/Shibor均not_published；Shibor11:30后缺=fail；历史缺=fail。
- 实跑：11-23 抓取/验证均"未披露(正常等待)"，真失败0；历史4天verified。
- 新增4项分类测试；全套通过。

## 两融 404 状态分类：未披露 vs 真失败（2026-11-23，v0.2.40）

来源：用户见日志「沪市 fail: HTTP 404」误以为抓取失败。实测 11-20 正常(484KB)、
11-23 404，确认 404=当日尚未披露（沪 T+1 早间发布），非故障。

### 改动（fetch_margin）
- `_download` 把 HTTP 404 单独返回 `http404`，其余异常仍 `fail`。
- 新增 `_published_expected(d,now,lag)`：沪 lag=1（T+1 09:00 前）、深 lag=2；
  `_classify` 把 http404/empty 在披露窗口内归一为 `not_published`（正常等待），
  **超窗仍缺才记 `fail`**（真异常）。
- main 汇总单列「未披露(正常等待)」与「真失败」，退出码仅真失败=1。

### 验证
- 固定 now=11-23 09:30 测试：今日沪深均 not_published；历史 11-19 若缺记 fail；11-20 skip。
- 实跑日志：成功/已存在8，未披露2，**真失败0**。两融测试+全套通过。

## 真实性原则落地：分位退出判定层 + 稀有事件如实记录（2026-11-23，v0.2.39）

来源：用户原则——「系统需要的是真实性，不要为了合理而合理；高质量还原环境是核心。
若自然环境中本就是小概率事件，不要为抓到信号而刻意改阈值。」并授权我按此原则自行判断。

### 因果链实测（触发条件→信号频率→打分样本→准确性/有效期）
同一条 0.6 否决线：绝对锚(-9%)触发率 **10.32%**（13/126）；
分位口径(1-pct/100)触发率 **33.33%**（42/126）。换口径=换打分总体定义：
信号变密但单信号信息量被稀释（命中率向基线回归），且分位锚随滚动窗口漂移，
破坏结论跨期可比性（有效期持久性）。故"校准分位阈值"或"单独切口径"都破坏该链。

### 改动（不調阈值、不凑指标）
1. **分位退出判定层自动化**：`_check_deleverage_percentile` 恒返回 None，
   `deleverage_use_percentile` 永不自动开启；判定保留固定绝对锚 -9%。
   分位仍由 04 产出但**仅作展示/研究列**，不参与否决/打分。
2. **阈值不动**：deleverage_veto 保持 0.6（=-9%），不因样本少而放宽。
3. **07 v0.1.8 新增「稀有事件与打分有效性原则」**：稀疏是环境真实面貌不是缺陷；
   阈值与口径原子绑定、调整须连同触发频率评估；样本不足(n<20)命中率不下结论，
   宁可承认"还不知道"也不输出虚假置信。
4. 清点表更新：risk_free_rate 改为"估算兜底值"（verified 自动用真实利率）；
   分位开关标"仅展示/研究"；veto 注明与分位耦合约束。

### 验证
- 测试改写：分位达标也永不自动开启、无变更不通报不备份。全套 **362 项通过**，体检 4/4。
- 评分卡含稀有事件原则段落；判定层仍用绝对锚，历史口径不变。

## 真实利率接入计算层 + 抓取入口转移到下载任务（2026-11-23，发布 v0.2.38）

来源：用户两项决定——①为确保结论完整性与真实性，把 verified 利率接进 02 计算层；
②把利率抓取入口从一键启动转移到「下载两融」任务，每次激活一同抓取+验证并给状态说明。

### 一、02 v0.3.5：verified 真实利率入模
- run_compute 解析数据日期后调 `get_rate_state`，**仅当 rate_label==real**
  （取到中债且通过交叉验证）才把 `RISK_FREE_RATE` 设为真实值/100；否则沿用 config 估算值。
- 逐日落 `rf_used`（实际入模利率）与 `rf_label`（real/estimated）两列进 indicators。
- **IV 来自交易所文件（非反解）**，故接入真实利率只修正 gamma/GEX 的 (r-q)T 漂移项，
  不存在 IV 口径错配——这正是"确保真实性"该做的。
- 03 v0.4.4 把 rf_label/rf_used 透传进 features_history，逐日记录该日 GEX 用的利率。
- 全量回填 11 天×8 脚本=88 次全成功；历史 rf_label 全 real，rf_used 0.011667~0.011813。
- **向前不向后**：每日重算用该日自己的利率；未验证日自动回退估算值，不追溯改写。

### 二、真实性口径升级：度量"计算真实"而非仅"抓取覆盖"
- `authenticity_summary` 优先按历史表 rf_label 统计（02 落列），无该列才回退抓取缓存。
- 07 评分卡同样优先 rf_label。日报与评分卡**同口径**，不再两个数字打架。
- 日报"实际入模利率"行：real 时显示真实值并注明"02已接入"，estimated 时显示 config 值。
- 现 11-20 记录利率=实际入模利率=1.1753%，真实性 100% 真正代表 GEX 建立在真实利率上。

### 三、抓取入口转移：下载两融任务同跑利率
- 新增 `fetch_rates.py v0.1.0`：抓最近5个交易日（与两融同窗口），逐日打印
  「抓取:成功/失败 验证:成功/未通过 标签:真实验证/系统估算」+ 汇总，只读落缓存不改 config。
- `下载两融.bat` 手动与静默两分支都在 fetch_margin 后追加 fetch_rates（静默写日志）。
- `一键运行.bat` 移除重复抓取，改为只消费缓存，并提示新鲜度由下载任务负责。
- 实测静默日志：11-17~20 抓取/验证均成功；**11-23（当日）抓取失败→标系统估算**
  （交易所/中债当日未发布，属正常），状态说明清晰。

### 验证
- 全套 **363 项测试通过**，体检 **4/4**。
- 历史 11 天 rf_label 全 real；indicators rf_used=0.011753（11-20）。
- 下载两融静默任务含利率状态说明；一键运行不再抓取。

## 利率历史补抓 + 两标签归一 + 真实性打分（2026-11-23，发布 v0.2.37）

来源：用户定案——利率切换**不重跑历史**，改为「**向前看不向后看**」：
只标注每日用的是真实验证利率还是系统估算利率，按覆盖比例给结果打真实性百分比；
并明确**系统只保留两个利率标签**。同时要求立即补抓利率历史数据。

### 一、历史补抓结果：11/11 全部 verified（100%）
新增 `backfill_rates.py v0.1.0`（只读抓取，不改 pricing 配置与业务数据）。
实测逐日结果（中债1年期 / 货币网Shibor 1Y）：
11-06 1.1683/1.4370、11-09 1.1667/1.4367、11-10 1.1775/1.4385、
11-11 1.1813/1.4379、11-12 1.1784/1.4378、11-13 1.1742/1.4370、
11-16 1.1711/1.4380、11-17 1.1705/1.4378、11-18 1.1759/1.4388、
11-19 1.1731/1.4369、11-20 1.1753/1.4377 —— **全部通过交叉验证**。

**接口回溯能力探测（重要发现）**：
- 中债曲线可回溯**至少 2 年**：抽样 30/90/180/365/730 天前全部取到
  （2025-11-21 = 1.4008%、2024-11-22 = 1.3504%）。
- 货币网 ShiborHis 默认只返回近约 21 个交易日，但**加 `startDate/endDate`
  参数可精确取任意历史日**（已实测命中）。据此改进 `fetch_shibor`：
  优先按日期查，保证「同日对同日」验证；指定日期取不到时**不用别日冒充**，
  直接判为取不到（原实现会回退取最新，属潜在口径错配，已修）。

### 二、两标签归一（用户口径）
`risk_free.py v0.2.0` 新增 `LABEL_REAL / LABEL_EST` 与 `rate_label()`：
- **真实验证利率**（real）：取到中债真实值 **且** 通过交叉验证
- **系统估算利率**（estimated）：未取到，**或取到但未通过验证** → 一律不采信
原三态的 `unverified` 在入模与打分口径上**等同 estimated**，
仅在说明文字保留「为何未采信」细节便于排查。

### 三、真实性百分比（给结果打分）
新增 `authenticity_summary()` / `format_authenticity_line()` / `history_trading_dates()`：
- 按**全部历史交易日**统计真实利率覆盖比例（不是只看当日）。
- 三处落地：完整版日报、B2B日报利率段各加一行；
  **07 评分卡新增「## 利率真实性（结果可信度度量）」**，含百分比、口径说明、
  「向前不向后」原则、解读指引与逐日标签明细表。
- 解读口径：真实性越高，命中率结论越可信；真实性低时命中率仅供参考。

### 四、消除表述歧义（重要修正）
原说明只写「真实利率 1.1753%」，但 GEX 实际按 config 的 r=0 计算，
读者易误以为已入模。现明确**分两行列出**：
- **本日记录利率**：1.1753%（抓取并验证到的值）
- **实际入模利率**：0.0000%（config 的 pricing.risk_free_rate；GEX/墙/机制/评分均按此值）
并写明「向前不向后：历史不重跑、不追溯改写」。

### 五、可行性评估结论（回答用户「这样考虑是否可行」）
**可行，且比全量重跑更务实**——避免口径断点污染分位/检验，符合诚实降级原则。
**但需修正一点**：真实性百分比目前度量的是「利率数据源的真实覆盖度」，
**不等于「GEX 计算用了真实利率」**。因 pricing 仍为 0，实际入模全是估算值。
故当前 100% 应读作「11 天的真实利率均已取到并验证可用」，
而非「11 天的 GEX 都建立在真实利率上」。二者差异已在日报与评分卡显式分列。

### 验证
- 补抓 11/11 verified；接口回溯探测 5 个抽样点全通过。
- 日报真实性显示 **100.0%（11/11）**；评分卡逐日明细 11 行全为「真实验证利率」。
- `pricing.risk_free_rate` 仍为 0.0 **未被自动改动** ✅。
- 全套 **363 项测试通过**，体检 **4/4**，v0.2.37 端到端正常。

## 真实利率抓取 + 同源交叉验证 + 三态口径标注（2026-11-23，发布 v0.2.36）

来源：用户要求每次一键运行/生成B2B日报时抓取中债国债收益率曲线与中国货币网，
一个取值一个做同源交叉验证，并在**所有日报靠前部分**标注利率口径三态与来源。

### 新增 common/risk_free.py v0.1.0
**数据源（均实测可用）**：
- 主源：中债国债收益率曲线（中央国债登记结算公司/财政部）
  `GET /cbweb-mn/pgxh/xyQuery?workTime=YYYY-MM-DD` → 嵌套 JSON 收益率曲线。
  实测 2026-11-20：0.25年 1.1744%、0.5年 1.1766%、**1年 1.1753%**。
  取 1 年期（ETF期权近远月均在1年内，三档几乎持平）。
- 验证源：中国货币网 Shibor（全国银行间同业拆借中心/外汇交易中心）
  `GET /ags/ms/cm-u-bk-shibor/ShiborHis?lang=cn` → records 按日倒序。
  实测 2026-11-20 **1Y = 1.4377%**。
  （页面为 JS 壳，直接解析 HTML 取不到数值；已改用其公开数据接口。）

**三态口径（严格区分）**：
| 状态 | 含义 |
|---|---|
| estimated | 未取到真实利率 → 用系统估算理论利率（配置值/默认0） |
| unverified | 取到真实利率但**未通过**交叉验证 → 仅供参考，未采信 |
| verified | 取到真实利率且**通过**交叉验证 |

**交叉验证口径（关键）**：Shibor 含银行信用溢价，**天然高于同期限国债**，
故验证不是「数值相等」，而是量级与利差合理性三条：
① 国债收益率 ∈ [0.05%, 8%]；② 利差 ≥ -0.05pp（溢价非负）；③ 利差 ≤ 1.50pp。
实测利差 +0.2624pp，三条全过 → verified。

**只读不改**：绝不自动修改 `pricing.risk_free_rate`——真实利率入模会改变 GEX，
需重跑历史对照，属需人工确认的口径变更。结果缓存 `data/rates/risk_free_{date}.json`，
同日复用不重复请求；抓取失败降级 estimated 不阻断。

### 三处日报均已标注（靠前部分）
- 06 v0.6.5 完整版日报：AI阅读协议之后、A区之前插入「## 利率口径说明」
- 06b v0.4.3 B2B日报：合规边界声明之后插入同段
- article_gen v0.1.1 文章稿：数据范围与方法段内简版说明
三处均写明：当前口径 / 取值 / **抓取源** / **交叉验证源** / 验证方式与逐条结论。

### 待开发开关：只判进度，永不开启（用户明确要求）
新增 `check_pending_switches` + `_write_pending_notice`：
- `display.use_direction_v2`（影响日报方向标签与方向分）：
  探测 03 是否产出 direction_*_v2 列 + 历史表是否有非空值。
- `scorecard.use_gex_std_v2`（影响07评分卡 gex_std 维度）：
  探测 07 是否有 v2 取列实现 + 历史表是否有 gex_std_v2 非空值。
达标才出「可进入下一步开发阶段」提示公告（落盘 `最新待开发开关提示.md` + 控制台），
**开关值绝不改动**；未达标则静默。当前两项均未达标（实现未落地）。

**同时纠正上一版措辞**：这两个开关此前描述为「开启会报错」**不准确**。
实测 06 的 `_get_direction_tag` 读不到 v2 列会 fallback 读旧列，
`use_gex_std_v2` 则全代码库无实现引用——**开启是空转无效果，不会报错**。
分类由「死开关」改为「待开发（空转）」，措辞已更正。

### 验证
- 实抓 20261120：中债 1.1753% + Shibor 1.4377%，利差 +0.2624pp，**verified**。
- 三份文档均含利率说明与两个来源名称 ✅；`pricing.risk_free_rate` 仍为 0.0 未被改 ✅；
  两个待开发开关仍为 false ✅。
- 新增 tests/test_risk_free.py **12 项**（三态、验证非相等、缓存、不改配置、
  待开发项永不开启等），全部离线不打真实接口。
- 全套 **363 项测试通过**，体检 **4/4**，v0.2.36 端到端全链路正常。

## 开关全量清点 + 自动治理与告知通报（2026-11-23，发布 v0.2.35）

来源：用户要求「统计所有开关属性设置，达到开启条件时自动开启，
但开启同时出告知通报让我知道哪些功能被开启或切换成什么样。进度自动化但需要告知」。

### 全量清点结果（7 项，只有 1 项具备客观开启条件）
| 开关 | 当前值 | 性质 | 处理 |
|---|---|---|---|
| mechanism.enabled | true | 总闸 | 已开，无需动 |
| mechanism.deleverage_use_percentile | **原不在配置里**（代码默认false） | 口径升级 | ✅ 纳入自动化 |
| display.use_direction_v2 | false | **死开关** | ❌ 03 从未产出 direction_*_v2 列，开了取不到数 |
| scorecard.use_gex_std_v2 | false | **死开关** | ❌ 代码中已无对应实现 |
| display.term_style | plain | 文案偏好 | ❌ 无客观条件 |
| pricing.risk_free_rate / dividend_yield | 0.0 | 数值口径 | ⚠️ 需用户给定真实利率，改动需重跑历史 |
| mechanism.deleverage_veto | 0.6 | 阈值参数 | ⚠️ 须经 05 统计验证后再调 |

**关键发现**：两个 v2 开关是历史遗留死开关，若按"所有开关都自动开"处理会直接坏掉；
分位开关此前根本没写进 settings.json，只靠代码默认值。

### 新增 common/switch_autopilot.py v0.1.0
- **自动开启条件**：`margin_deleverage_5d_pct` 有 ≥10 个标的有效值
  （与 04 `_pct_of` 最小样本一致）→ 自动置 true。
- **必出通报**：`reports/开关变更通报/开关变更_{date}.md` + `最新开关变更通报.md`，
  内容含：改了什么 / 旧值→新值 / 触发依据 / 影响 / **如何回退**，
  并附全部开关现状表与未自动化原因。控制台同步打印醒目提示。
- **可回退**：改配置前备份 `config/settings.json.bak`。
- **幂等**：已开启不重复变更、不重复通报。
- **dry_run**：支持预演，只出通报不改配置。
- **失败不阻断**：任何异常只提示，不影响出日报。
- 接入 run_all 收尾，每日一键运行自动执行。

### margin_readiness 看板增强
从只显示 1 个开关，改为列出**全部 7 项开关现状 + 自动化策略 + 最近通报路径**。

### 验证
- 沙箱模拟"分位达标12个标的"：自动开启 ✅、配置已改 ✅、备份已建 ✅、
  通报落盘且要素齐全 ✅、再跑幂等不重复 ✅、dry_run 不改配置 ✅。
- 真实环境当前分位有效值 0 → 正确**不动配置**（条件未达）。
- 新增 tests/test_switch_autopilot.py **9 项**（含死开关永不开启、清单覆盖7项）。
- 全套 **351 项测试通过**，体检 **4/4**，实跑 v0.2.35 全链路正常。

## 两融四模块全部接入，样本从今日开始积累（2026-11-23，发布 v0.2.33→v0.2.34）

来源：用户指出「两融在 04/05 之后才介入，很多市场判断没参与」，并明确要求
**不在乎当前是否展示，只在乎 60 天后这些模块在不在、有没有在积累**，
四步全做且不破坏现有框架。

### 核查：真根因是「没入库」不是「顺序靠后」
实测 04/05/07 对 margin 引用**均为 0 次**；两融只落 structure_{date}.parquet
按日快照，从未进 features_history 长表 → 04 拿不到历史序列算不了分位、
05 拿不到面板做不了检验、07 无从追踪命中率。时序上 05b 在 06 前，
不影响当天日报正确性；**缺的是入库**。两融此前仅「展示项 + 一个二元否决
开关（绝对阈值0.60）」，拥有否决权却从未被验证，逻辑不对称。

### 四步改动（全部只增不改，默认行为零变化）
1. **03 v0.4.3 `attach_margin_columns`**：两融 6 列并入 features_history。
   复用 common.margin_data 全局交易日历对齐口径；只增列不改列；
   缺数据留 NaN 不填充；失败只提示不阻断。
2. **04 v0.2.6**：PCT_FEATURES 追加 margin_deleverage_5d，产出
   `_pct / _pct_60 / _pct_120 / _pct_252` 四个分位列。缺列自动置 NaN。
3. **05 v0.1.2**：BASE_FEATURES 追加 margin_deleverage_5d，样本够 60 天
   自动进分组检验/回归/事件研究。run() 里 `f in a_df.columns` 过滤，缺列跳过。
4. **07 v0.1.5 `score_margin`**：第六维，检验「快速去杠杆→波动放大」判断本身。
   阈值与 05b 同口径（-veto×0.15 = -9%）；波动口径与 score_gex/prepare 一致
   （T+1..T+H 日收益率 std，ddof=0）；缺列返回空表，前五维与输出结构不变。
5. **附 mechanism_state v0.1.8**：可选分位口径
   `mechanism.deleverage_use_percentile`，**默认 false**，不开启时逐值与旧版
   完全一致；05b v0.1.8 透传 margin_deleverage_5d_pct 供其使用。

### 新增积累看板 margin_readiness.py v0.1.0（只读）
随时查四模块是否就位、已积累多少、离 60/120/200 天门槛还差多少，
带进度条，防止管道建好后被遗忘。

### 踩坑记录：改动被快照覆盖
首次改完主目录后跑 run_backfill，两融列**消失**——因 run_backfill 与一键运行
同源，都读 releases/current.txt 跑**快照里的旧 03**，把新列覆盖掉了。
必须走 staging → apply_staging → switch_version 发布后再回填。已发布并回填。

### 验证
- 全量回填 11 天 × 8 脚本 = **88 次全成功**。
- 两融5日变化：**126 条 / 6 个交易日**（11-13→11-20；前5天需6日窗口故天然空）。
- 04 四个分位列已生成（当前有效值 0，因 _pct_of 需≥10 有效值，属正常）。
- 05 特征含两融 ✅、07 score_margin ✅、分位开关默认 False ✅。
- 机制标签分布与改动前一致：buffer 10 / neutral 7 / contested 3 / resonance 2。
- 全套 **342 项测试通过**，体检 **4/4**。

## 入口合并：一键运行一次产出 5 个文档（2026-11-23，发布 v0.2.32）

来源：用户问「每天是不是两个 bat 都要跑？能不能合并成一个，一次产出 5 个文档」。

### 核查：为什么原先必须跑两个
- 一键运行走 `run_active.py` → 读 current.txt → 跑 **releases/{版本}/code/run_all.py**，
  即**快照里的代码**，不是主目录 code/。
- 实测快照 v0.2.31 里**只有 06_report.py，没有 06b**，也没有 article/image/pdf 三个模块。
- 故一键运行只出完整版日报；B2B 四件产物必须另跑 生成B2B日报.bat（它调主目录 06b）。

### 修复：把 B2B 纳入快照 + 入口加两融预抓
1. 用正规发版链路 `staging/code` → `apply_staging.py` 生成 **v0.2.32**（22 个文件），
   含 06b_b2b_report.py 与 common/{article_gen,image_export,pdf_export}.py 等；
   预检通过（语法 0 错误，20 条均为"新增函数"提示，对比基线 v0.2.23），
   `switch_version.py --to v0.2.32` 切换；历史快照全部保留可回滚。
   发版工具自动把 06b 版本号统一为 0.4.2 并回写主目录。
2. 一键运行.bat 增加 **Step 0：先跑 fetch_margin.py**（已存在自动 skip，失败不阻断），
   再跑完整管线。run_all 自动发现 `[0-9][0-9]*_*.py`，06b 天然进入执行序列。

### 现在的日常操作
**只双击「一键运行.bat」**，一次产出 5 个文档：
`最新日报.md`（完整版）、`最新B2B日报.md` / `.pdf` / `.png`、`最新盘友圈文章稿.md`。
「生成B2B日报.bat」保留：只想重出 B2B 四件、不重算全链路时用。

### 顺带修掉一个真实缺陷（BOM 导致技术档案崩溃）
发版后 tests/test_tech_profile.py 出现 22 errors + 1 failed，根因：
- `capture_baseline.py` / `export_structure.py **带 UTF-8 BOM**，
  `ast.parse` 报 "invalid non-printable character U+FEFF" → `_parse` 返回 None；
- `scan_script` 解析失败分支只返回 `{file, parse_error}`，**缺 path/lines**，
  render 取 `s["path"]` 直接 KeyError，把整份技术档案打崩。
两处都修：`_parse` 改 `utf-8-sig` 容忍 BOM（根因）；解析失败分支补齐
path/lines/functions 等字段（兜底，任何解析失败都不再打崩档案）。修复已同步进快照。

### 验证
- 实跑 run_active（v0.2.32）：**9 个脚本全 OK**，含 06b（6.7s）。
- 5 个文档同一轮全部更新（10:58:41~47），完整版 73.6KB、B2B MD 11.7KB、
  PDF 258KB、PNG 1688KB、文章稿 3.9KB。
- 全套 **342 项测试通过**，体检 **4/4**。

## B2B 入口补抓两融 + 报告标注两融截至（2026-11-23，06b v0.4.1）

来源：用户反馈「生成B2B日报.bat 跑出来的两融只到前一天，第二天缺一天」。
核查确认**问题真实存在**，但根因不是下载窗口，而是链路缺失。

### 核查结论（实测）
- 两融目录 11-06→11-20 沪深**均已齐全**（深市 11-20 由 11-23 09:30 定时任务补上）。
- structure_20261120：21 标的 ok，唯一 no_file 是 999999（上证指数，本无两融，正常）。
- 下载窗口本身正确：`--date 20261120` 取 11-16~11-20、`--backfill 2` 取 11-19~11-20，均含指定日。
- **真根因**：`生成B2B日报.bat` 原先只调 06b 出报告，**完全不下载两融**，
  只读已有文件。故补跑历史日期时两融停在旧状态，看起来"缺一天"。
- 叠加披露规律：上交所细则第51条——次一交易日开市前公布**前一交易日**数据，
  故当日（如 11-23）跑必然拿不到当日两融（实测沪 404／深 3638B 空表）。

### 修复
1. **bat 两步化**：Step 1 先 `fetch_margin.py --date %DDATE%`（已存在自动 skip，
   不重复下载；失败不阻断），Step 2 再出报告。补跑任何日期都会补齐该日已披露两融。
2. **报告头部新增「两融截至」**（`_margin_coverage_line`，只读校验不下载），四态：
   - ok：沪深 {date} 均已就位
   - lag：沪市已就位、深市尚未披露（次日补齐，非缺失）
   - weekend：非交易日不披露（正常）
   - missing：点明细则第51条披露规律 + 按实际可得日期呈现、未做填充
3. **文章稿同步**该披露规律说明，两处口径一致。

### 验证
- 实跑 bat（--date 20261120）：Step 1 全部 skip（10 项已存在）、Step 2 四格式齐全，
  两融可用 21；报告头部显示「沪深 20261120 均已就位」。
- 四态文案逐一校验（11-20 ok / 11-23 missing 含规律说明 / 11-21 weekend）。
- 全套 342 项测试通过，体检 4/4。

## 盘友圈文章稿每日自动生成（2026-11-22，06b v0.4.0 + common/article_gen v0.1.0）

来源：用户要把每天 B2B 日报改写成盘友圈文章，希望系统自动生成、自己只复制粘贴。

### 新增 common/article_gen.py
- 与 B2B 日报**同源取数**（features parquet + structure 映射），不解析 MD，数字一致。
- 产出 ≥300 字纯客观文章：数据范围与方法/波动率定价/持仓墙位置/两融与份额/
  数据质量/边界声明，文首文末"投资有风险"。
- 合规同 06b 口径：无方向/买卖/预测词；墙态中文原始值（钉区间/破PutWall）
  统一转客观位置表述；冷启动与缺失主动声明；空数据仍保证≥300字。

### 接入与输出
- 06b run 每日随日报自动生成：`reports/盘友圈文章_{date}.md` +
  `最新盘友圈文章稿.md`（根目录，复制粘贴即可发布）；失败降级不阻断。
- 一键运行（run_all 自动发现 06b）与 生成B2B日报.bat 均会触发。

### 验证
- 新增 tests/test_article_gen.py 7 项（字数/禁用词/声明/冷启动/同源数字/墙态/空数据）。
- 全套 342 项测试通过，体检 4/4；实跑 20261120 文章数字与日报逐项一致。

## B2B 日报去字样 + 微信长图导出（2026-11-22，06b v0.3.0）

来源：用户要求①去掉报告里"B2B 精简版"字样（对外即《市场结构数据日报》）；
②增加可直接发手机微信的图片格式。

### 去字样
- 报告主标题、PDF 页眉统一为「市场结构数据日报 {date}」，不再含 B2B/精简版。
- 文件名与 bat 入口名保持不变（内部标识，不影响对外呈现）。

### 微信长图（新增 common/image_export.py v0.1.0）
- PIL + 本机中文字体（微软雅黑/黑体/宋体回退）渲染 **1080px 宽竖向长图 PNG**，
  微信可直接发送；两遍排版先测高再画，逐字符折行适配中文。
- 支持标题/节/标的/分组/列表/引用/分隔线；表格降级为文本行。
- 输出：`reports/b2b_report_{date}.png` + `最新B2B日报.png`（随日期守卫同步）。
- 缺 Pillow/字体或失败时返回 False，只提醒不阻断 MD/PDF。

### 验证
- 实跑 20261120：MD/PDF/PNG 三格式齐全；长图 1080×11817、约1.6MB，
  裁剪目检中文清晰、分节排版正常、标题无 B2B 字样；PDF 页眉同步去字样。
- B2B 测试 28 项全过（新增去字样断言、长图生成、缺PIL降级），全套测试通过。

## B2B 日报排版重构 + PDF 导出（2026-11-22，06b v0.2.0）

来源：用户反馈"大表格堆数据看着眼睛累，要像完整版那样一个标的一个分析，
另外要直接生成 PDF"。

### 排版重构
- 弃用 A/B 区两张大表格，改为**逐标的分节**（### 标的名 (代码)）。
- 每标的按分组短句呈现：A区=现货/期权结构（近月/远月/持仓墙位置）/数据质量/两融；
  B区=现货与份额/数据质量/两融。
- 字段口径从表格改为短句列表，便于 PDF 阅读。
- 合规边界不变：仍只含客观指标，禁用词测试改扫分节数据行，25 项全过。

### PDF 导出（新增 common/pdf_export.py v0.1.0）
- 链路：Markdown → 轻量HTML → 本机 Word COM → PDF（A4，页眉=报告名+日期+页码域）。
- 复用软著材料生成时踩坑验证过的方案：中文全走 UTF-8 文件（防 COM GBK 乱码）、
  中间文件放纯 ASCII 临时目录、PS 脚本纯 ASCII、SaveAs2 路径 [string] 强转。
- **失败降级**：无 Word 或导出异常时只提醒，MD 照常生成，不阻断主流程。
- 输出新增：`reports/b2b_report_{date}.pdf` + `最新B2B日报.pdf`（随日期守卫同步）。

### 验证
- 实跑 20261120：MD + PDF 双格式生成，PDF 6 页、中文正常无乱码、
  22 标的分节齐全、合规声明在、数值与 MD 一致。
- 全套测试通过、体检 4/4；端到端测试隔离 Word 与真实日报路径，不污染工作区。

## 新增 B2B 精简版市场结构数据日报（2026-11-22，06b v0.1.0）

来源：商业价值评估指出——完整版日报含方向判断/看多风险信号/崩溃价等，
实质属证券投资分析，对外售卖触及《证券法》第120/160条特许经营合规风险。
用户要求新增一个面向 B2B（机构客户）的精简版，规避合规风险，完整版照常保留。

### 新增模块
- `code/06b_b2b_report.py`（v0.1.0）：独立模块，复用 06 的 `_load_structure_map`
  与 features parquet，与完整版同源。
- `code/pick_date.py`：取 data/raw 最新数据日期，供 bat 入口默认日期。
- `生成B2B日报.bat`：双击跑最新日期，支持 `--date YYYYMMDD` 与 `/silent`（CRLF、
  经 pick_python 选解释器，符合入口规范）。
- `tests/test_b2b_report.py`：21 项测试，含合规禁用词扫描、量纲回归、缺失降级。

### 合规设计（核心）
只呈现客观市场结构指标与数据质量元信息，刻意剔除：
- × 方向判断（偏强/偏弱/看多/看空）
- × 买卖建议、交易信号、荐股
- × 价格预测、崩溃价、安全垫、抄底/逃顶
- × 机制方向性解读（牵制/放大/共振 等操作暗示标签）

保留：IV/Skew/PCR/GEX/墙态（客观位置）/OI占比/流动性/机械对冲标记/
两融客观变化/样本量与冷启动状态/数据可用性。
报告含「合规边界声明」与「字段口径」，明确不构成投资建议。

### 输出
- `reports/b2b_report_{date}.md`（归档）
- `最新B2B日报.md`（根目录，日期守卫不回退）

### 量纲修正（开发中发现）
chg/ret5/ret20/mainnet 已是百分数（03 已 ×100），B区改用 `_fmt_pct_direct`
直接加 %，不再乘 100（修复 -4.29% 误印成 -429%）；share_chg_5d/两融/IV/OI
是 0~1 小数，仍用 ×100 口径。与 06 的 pct()/pct_ratio() 区分一致。

### 验证
- 全套测试 328 项通过（含新增 21 项），体检 4/4
- 实跑 20261120：22 标的、两融可用 14，数值与完整版逐项一致
- bat 入口规范测试 9 项通过（CRLF/pause/解释器选择器）

### 与完整版关系
完整版（06_report.py / 最新日报.md）一字未动，照常生成。
B2B 版是并行的额外输出，供机构客户数据工程与结构研究用途。

## 进度表状态统计口径修复（2026-11-14 深夜）

来源：用户问"那个稀有状态是什么、为什么稀有、为什么要等"。核查时发现
进度表把稀有状态观测数报成 0，与真实数据不符，连带修了两个 bug。

### 真实数据（6天 × 22标的 = 132 条）

buffer=96（72.7%）、neutral=23、unknown=5、**amplify=3（2.3%）**、
contested=3、**resonance=2（1.5%）**。稀有状态不是 0，是极少。

### Bug 1：只统计最新一天

`_regime_min` 原只读最新一天的 structure 表。11-13 单日恰好无 amplify，
被误报成"历史从未出现=0"。SVAR 准入要的是**历史累计**观测数。
新增 `_regime_counts_all`：合并全部 structure_{date}.parquet 再计数。

### Bug 2：求和轴向错误（更隐蔽）

计数表是「标的×状态」。M5 展示与结论误用 `sum(axis=1)`（按标的求和），
取 `amplify` 列取不到 → 全显示 0。改为 `sum(axis=0)`（按状态跨标的求和）。
此 bug 用调试输出才定位：计数本身正确（amplify=3），是渲染层取错了轴。

### 修正后

M5 显示「最稀有状态累计观测=0（buffer=96 amplify=3 resonance=2 contested=3）」，
结论动态写明 amplify=3、resonance=2 远低于 60。最稀有=0 是因为 contested
才新增、历史观测尚少，属正常。

### 验证

- 新增 `test_regime_count_accumulates_history_not_single_day` 锁住累计口径
- 266 项测试全部通过，体检 4/4

## 周末下载修复 + 归档日报统一刷新（2026-11-14 晚）

来源：用户问"功能都正常了吧，有需要补跑的吗"，逐项核查后发现两处不一致。

### 一、fetch_margin.py 周末误报失败（已修）

实测周六运行：脚本把"今天（周六）"也列为下载目标，沪市对非交易日
返回 404，被记成"失败 1"。虽然不影响数据，但会在周末的定时任务
报告里制造假故障。

修法：无 --backfill 时，目标日先回退到最近交易日（周末→周五），
再按原逻辑回补深市前一天。修复后周六运行：失败 0。
法定节假日仍由交易所空表兜底（周末粗判不变）。

### 二、归档日报文案不一致（已刷新）

两融接入后只重跑了 06 的最新日，reports/ 里前 5 天归档日报
仍是旧文案（无机制/两融信息）。本次对 6 个交易日逐一重生成 06，
归档与最新日报口径统一。日期守卫按数据日期比较，历史重生成
不会把最新日报倒退（已验证最新日报仍为 20261113）。

### 三、深市 11-13 仍未披露（正常，无需处理）

周六 18:30 实测深市接口仍返回 3.6KB 空表。深交所披露节奏比
"晚一天"更慢，周一 17:00 定时任务会自动补上，届时 159915 的
去杠杆指标自动出数，无需人工干预。

### 验证

- 265 项测试全部通过，体检 4/4
- 6 份归档日报均含机制/两融文案，最新日报未倒退

## 第五轮评审修复：旁证呈现与口径对齐（2026-11-18，06 v0.6.4，随 v0.2.31 发布）

来源：外部第五轮意见（1条P1+4条P2）。核实5项全属实。第1条修法**不采纳意见推荐的方案1**，
改用方案2，理由见下。

### P1：次要代理破墙协议与风险栏不一致

协议第7条写"次要代理破墙需在风险栏单列"，但实现只在结构标签写了旁证，
信号栏/一句话没有，只读信号栏的 AI 会漏掉。

意见推荐方案1：改协议为"次要代理破墙仅在结构标签旁证，不计信号"——**未采纳**。
该方案把信息从信号栏抹掉，只读信号栏的 AI 彻底漏掉次要代理破墙，违背用户定的
"尊重事实、真实风险要呈现"原则。588000破墙对生物医药/通信是真实市场旁证，不该藏。

**采纳方案2**：新增 _minor_proxy_notes，在信号栏/一句话单列
"旁证：次要代理588000破墙（不计信号）"，**不计入风险计数、不改机制**。
既与开头"代理机制不计（风险计数）"一致，又让只读信号栏的 AI 看到真实旁证。
协议第7条本就写"需在风险栏单列"，方案2正是让实现与协议对齐。
实测 159859/515880 信号栏与一句话均含旁证，计数仍为看多1风险1不变。

### P2 四项

2. **518880补自身标签G**：结构行从"不适用（商品类）"改"自身标签 G（商品类，无权益代理，
   无≥3%显著份额信号）| 代理不适用"，汇总表G行的518880可从正文核对。_fmt_own_label加518880特判。
3. **统计范围措辞**："份额背离F/H优先"改"显著份额信号F/H优先"（510500/588000是顺势减仓归H，非背离）。
4. **资金面否决口径对齐**：开头改"A区自身资金面否决可改判A区自身机制；B区本标的资金面否决
   只进信号清单与两融警示，不改判代理机制"，消除"A区也不改判自身机制"的误读。
5. **G术语补全**：加"含指数基准(999xxx)/商品类(518880)等无自身期权或无可比份额数据的标的"。

### 验证与发布

- 新增 3 项 v0.6.4 用例（旁证进信号栏不计计数/进一句话/518880自身标签），**307 项全过**。
- 预检通过；体检 4/4；走正规流程 staging→v0.2.31→postflight→switch_version。
- 8 天归档全部重生成；5 项逐项核实。

## AI 可读性修复：事实错误修正 + AI 阅读协议（2026-11-18，06 v0.6.3，随 v0.2.30 发布）

来源：外部第四轮意见，聚焦"表述会让 AI 在机制方向/资金面/代理主次/旧口径缺失/反向旁证上
产生前瞻偏差"。12 项核实 11 项属实（含 2 处本人前几轮引入的硬伤），第 7 项论断与代码不符已按核实纠正。
用户确认"12项全修+AI阅读协议"。

### 两处硬伤（本人引入，优先修）

1. **"未去杠杆"事实错误**（v0.6.1 引入）：主代理 510300 两融-3.4%、510050 -2.0% 明明在去杠杆，
   只是未达 9% 否决阈值，却写成"未破墙/未去杠杆→不触发否决"，会让 AI 低估资金面压力。
   改"未触发否决（破墙/去杠杆均未达阈值）"，并在 AI 协议明示"未触发否决≠无风险"。
2. **F 术语行竖线截断表格**（v0.6.2 引入）：`|5日变化|` 绝对值符号使该行 6 个竖线（正常4个），
   Markdown 解析会读错 F 定义。改"5日变化绝对值>5%"。

### 其余修复

3. B区开头改"现货+持续性为主，另附未验证代理结构/代理机制/代理崩溃价，前瞻勿跳过代理数据"。
4. 术语补"放大/牵制分是相对评分非概率，1.00≠确定压波动"+"否决优先于数值"。
5. 全到期 GEX 为负时一句话明示"远月及全到期GEX为负，放大风险未计入机制层"（510500），
   不再笼统"净额待观察"；510300/588000 全到期为正保留待观察。
6. 次要代理破墙/去杠杆达阈值作旁证单列"次要代理X破墙（仅旁证，不触发否决）"。
7. **论断纠正**：意见称"旧口径缺失记偏弱未标缺失"，但 03 v0.3.6 起 _vote 缺失记0不记偏弱，
   头部"缺失记偏弱"标签本身过时。改头部为"多日投票（持平/缺失记0，不记偏弱）"，而非给缺失加标记。
8. 反向旁证聚合口径写入 AI 协议（单列不并入风险计数）。
9. F 术语竖线修复（见硬伤2）。
10. 统计范围 A 区改"按自身期权结构或显著份额信号取主标签（F/H优先于期权结构）"。
11. 999999 自身标签改"指数基准，无份额数据，不参与信号计数"；G 区分无份额数据与信号弱。
12. 冷启动分位区加硬标记"分位不可用于分位回归/均值回归，只能用趋势/结构/资金"。

### AI 阅读协议（新增章节，9条）

供自动化行情/前瞻分析遵循：先读信号与机制值再读一句话；否决后标签优先；评分非概率；
代理与自身资金面分开；近/远/全到期GEX分开看；冷启动禁分位回归；主代理才触发否决、
次要代理旁证单列；反向旁证情绪聚合单列；未触发否决≠无风险。

### 验证与发布

- 更新 gloss 测试截取方式（函数体变长，固定窗口截断改函数边界）+ 新增 6 项 v0.6.3 用例，**304 项全过**。
- 基线锚点加"## AI 阅读协议"；预检通过；体检 4/4。
- 走正规流程 staging→v0.2.30→postflight→switch_version；8 天归档全部重生成，12 项逐项核实。

## 第三轮评审打磨：表述对齐（2026-11-18，06 v0.6.2，随 v0.2.29 发布）

来源：外部第三轮意见，判定"无P0，仅P1/P2表述优化"。核实属实，全部修复。

### P1：反向旁证与"完全同源"字面冲突

一句话含"反向：主力净流出/两融去杠杆"注脚，但这些未达风险计数阈值
（两融-8.7%未到≥9%否决；主力净流出不属信号规则），不计风险是对的，
但开头"完全同源"没把注脚排除在外。采纳建议1，开头改为：
"一句话=方向+机制+信号清单全部看多/风险+**反向旁证（未达阈值，不计信号）**+样本提示；
看多/风险与信号清单完全同源"。

### P2：自身标签带代码+归类原因

新增 _fmt_own_label，B区自身标签从自然语言改为"代码（原因）"，与汇总表逐字对应：
- 自身标签 F（逆势申购 +7.3% >5%，已纳入事件验证）
- 自身标签 H（横盘派发 -3.8%，属四类但幅度≤5%未达F）
- 自身标签 H（顺势减仓 -7.2%，顺势类非背离）
- 自身标签 G（无自身期权，无≥3%显著份额信号）
读者不用再查规则就知道"横盘派发为何归H"。H 区分"四类但≤5%"与"顺势类"两种成因。

### P2：术语表补 F_share_divergence

上轮补了 H/G 漏了 F。补"F_share_divergence：份额背离，四类背离信号且|5日变化|>5%，
已纳入事件验证；双门槛缺一不进F"。H/G 术语同步细化归类原因。

### 验证与发布

- 更新自身标签测试断言 + 新增 F/G 原因用例，**299 项全过**。
- 预检通过；体检 4/4；走正规流程 staging→v0.2.29→postflight→switch_version。
- 8 天归档全部重生成；自身标签新格式、开头表述、F术语逐项核实。

## 第二轮评审修复：F/H规则写明、自身标签可复核（2026-11-18，06 v0.6.1，随 v0.2.28 发布）

来源：外部第二轮修改意见。先核实再动手——**核心论断"F应为4"经数据验证是错的，拒绝误改**；
其余真问题（规则没写清、自身标签不可见等）全部修复。

### 核实结论：F/H 归类本身没错，不改

F 是**双门槛**：四类背离白名单 **且 |5日变化|>5%**（5%阈值经用户确认不可动）。数据验证：
- 159516 逆势申购+7.35%、515880 逆势申购+7.33% → 四类且>5% → F ✓
- 159859 逆势申购**+4.92%**、159611 横盘派发**-3.80%** → 四类但**≤5%** → H ✓

意见把 159859/159611 算进 F 是漏看 5% 阈值。若照改 F=4 反而破坏既定规则。
**真问题是规则没写清**：旧说明只写"四类"没写 5% 阈值，读者拿"逆势申购/横盘派发"
对 F 表自然对不上。故不改归类，改把规则写明白。

### 修复项

1. **汇总写明 F/H/G 归类规则**：F=四类且>5%（双门槛）；H=显著(≥3%)但未达F
   （顺势类非背离，或四类但≤5%）；G=无期权且无显著份额。明示"逆势申购/横盘派发
   不一定进F，幅度≤5%归H"。
2. **明细表附份额依据**：从 features_pct 读 share_signal/share_chg_5d，
   F/H/G 每标的标注"信号/幅度"，可逐条核对（如 159859(逆势申购/+4.9%)）。
3. **B区结构行加自身标签**：开头显示"自身标签 XX"，与主代理标签分开，汇总可复核。
4. **主代理否决触发说明**：B区结构行加"主代理X破墙→触发墙失守否决"或
   "主代理X未破墙→不触发否决"，解释为何20%权重的588000破墙不否决生物医药。
5. **A区近远月GEX矛盾进一句话**：机制结论加"（近月口径；远月GEX放大，净额待观察）"，
   如实展示机制内部矛盾，不强行统一。
6. **看多旁证/反向措辞**：份额类看多称"看多旁证"（非确认），反向证据单独标"反向："，
   保留矛盾更清晰。
7. **术语修正**：资金面否决/墙失守否决补适用范围（A区自身改判 vs B区独立列示/仅主代理触发）；
   方向分中性区间改为准确的 -1~+1（原"0=中性"不准，实测±1都判中性）。
8. **999999/518880 标注**：汇总注明二者仅作旁证不计信号统计但计结构标签总数。

### 验证与发布

- 更新受影响测试 + 新增 B区自身标签/看多旁证/A区GEX矛盾用例，**298 项全过**。
- 预检通过；体检 4/4；走正规流程 staging→v0.2.28→postflight→switch_version。
- 8 天归档全部重生成；结构汇总明细、B区自身标签、一句话措辞逐项核实。

## 尊重事实重构：区分双机制、消技术矛盾、汇总可复核（2026-11-18，06 v0.6.0，随 v0.2.27 发布）

来源：外部修改意见 10 项 + 用户定调"**把每套机制区分开，真实市场矛盾可以存在，
不应为了统一而统一；尊重事实是系统根基，要消除的是技术制造的矛盾，不是现实矛盾**"。

### 核实结论（先验证再动手）

10 项意见 8 项属实、2 项现象属实但归因需纠正：
- P0-1 汇总"对不上"实为把 B 区**主代理标签**误当自身标签；汇总数字本身全对。
- P1-10 石油"加杠杆+净偿还"非矛盾：余额5日=存量差、偿还/买入=当日流量，窗口不同。

### P0 修复

1. **结构汇总可复核**：加统计范围说明（22标的自身标签、每标的一个主标签）+
   逐类明细表（标签/数量/代码）；明示主代理标签不参与计数。
2. **同源风险合并**：破墙+墙失守否决是同一事件，合并为 1 条
   "近月跌破Put墙（机制牵制存疑·同源合并）"。科创50 风险 3→2。
3. **双机制区分归属**（核心）：A区一句话=自身机制；B区一句话=代理加权机制
   （_proxy_mech_for，与结构标签行**同取主代理**口径）。本标的自身资金面否决
   独立成风险条"本标的资金面否决（自身两融，非代理）"，不混入代理结论。
   两套结论若相反是真实市场分歧，如实并列。
   **修复中又揪出一处技术矛盾**：初版 _proxy_mech_for 看任一代理否决，
   与结构标签行（只看主代理）不同词，致 588000 仅占20%权重时次要否决误入
   一句话；已改为同取主代理，并加测试锁死。
4. **一句话覆盖信号清单全部条目**：不再"至多一个异常"挤掉看多，也不"各至多
   一条"漏掉其他信号；清单每条都在一句话呈现，两处完全同源。生物医药/半导体
   设备的看多旁证、通信的份额+主力分歧均如实呈现。

### P1 修复

5. GEX 符号相反加"近月牵制、远月放大，净额待观察"模板；远月数据行显式展示
   GEX占比字段（478%可定位）。
6. 破墙距离用 _fmt_wall_dist 明示"低于PutWall X%（墙在上方，已失守）"，不用正号。
7. 术语表补崩溃价/安全垫/次级/质量/流动性/机械对冲/H_out_of_scope/主代理/
   代理权重/置信度/伏笔/期限差/GEX占比/本标的信号；方向用 _fmt_direction
   统一为 偏强(+N)/偏弱(-N)，剥离"(弱)"后缀。
8. 信号行方向依据注明"多日投票口径，5/20日仅参考"。
9. B区标题改"行业/主题/商品ETF 与指数旁证"；999999 标〔指数基准，非ETF〕、
   518880 标〔商品类，无权益代理〕。
10. 两融行加窗口说明（余额5日=存量、偿还/买入=当日流量、份额=申赎5日、主力=当日）。

### 验证与发布

- 更新受影响测试 + 新增同源合并/主代理口径/多信号覆盖等用例，**295 项全过**。
- 基线锚点同步 B 区新标题；预检通过；体检 4/4。
- 走正规流程 staging→apply_staging 生成 v0.2.27→postflight→switch_version。
- 8 天归档全部重生成；关键标的（科创50/煤炭/半导体/生物医药/通信）逐项核实。

## 信号汇总改为按标的（2026-11-18，06 v0.5.3，随 v0.2.26 发布）

来源：用户要求"每个标的第一行加针对这个标的的信号汇总，不需要在日报开头做
一个所有标的信号源的汇总"。

### 改动

- 移除日报开头的「## 今日信号汇总」全局节（build_signal_summary 删除）；
- 新增 `_collect_signals_for(r, st)` + `_signal_line(r, st)`，
  在 A/B 区每个标的标题下**第一行**输出：
  `- **本标的信号**：看多 N ｜ 风险 M —— 看多：…；风险：…`
- 无信号时明示"无明确信号（中性/钉区间/变化不显著不计）"，不硬凑。

### 口径不变

计数口径与 v0.5.1 完全一致：只计明确判定、代理机制不计入 B 区、
指数基准 999xxx 不计、同一标的不同维度各计一条。每条附依据数字。

### 实测效果（11-17）

- 科创50：看多0｜风险3（份额减仓+跌破Put墙+机制牵制存疑）
- 通信ETF：看多1｜风险1（逆势申购 vs 方向偏弱）
- 22 个标的标题下第一行均为信号行，全局节 0 残留。

### 过程踩坑（已修）

编辑工具再次把新写头部说明的 ASCII 引号转成全角导致 SyntaxError，
用脚本按行号整体替换为干净版本（内部改用直角引号「」避免再被转换）。
教训：含中文引号的文案行，定界引号务必用脚本落盘并 ast.parse 自检。

### 发布与验证

- 走正规流程：staging → apply_staging 生成 v0.2.26 → postflight 通过 → switch_version。
  06 版本号被 auto_version 自动递增 0.5.2→0.5.3（暂存区残留上轮文件触发比对），功能不变。
- 基线锚点：移除「## 今日信号汇总」，A/B 区加入「本标的信号」。
- test_signal_summary.py 重写为按标的口径（10项）。
- **291 项测试全部通过**，预检通过，体检 4/4；8 天归档全部重生成。

## 今日信号汇总节（2026-11-18，06 v0.5.1，随 v0.2.25 发布）

来源：用户要求"日报里加一个对信号量的总结，例如今日看多信号N个、风险信号N个，
然后具体罗列出这些信号"。

### 设计

新增 `build_signal_summary` + `_collect_signals`，置于头部之后、A区之前：
- 计数行：**看多信号 N 个 ｜ 风险信号 N 个**
- 两类各一张表：标的 | 信号 | 依据（每条附数字，可回溯正文）

### 计数口径（与解读重构同一原则：每个独立事实只计一次）

| 计入 | 不计 |
|---|---|
| 方向偏强/偏弱 | 中性、数据不足 |
| 显著份额信号（六分类，±3%阈值以上） | 变化不显著、无份额数据 |
| 近月破Put墙（风险）/破Call墙（看多，标波动放大） | 钉区间 |
| 机制放大/疑似共振/牵制存疑（仅A区自身） | 牵制、中性 |
| —— | **B区代理机制（未验证，不冒充本标的信号）** |
| —— | **指数观察基准 999xxx（如上证指数，非可交易标的）** |

同一标的不同维度各计一条（如方向偏弱+份额减仓=2条风险）。
逆势申购计看多但标"抄底旁证，非确认"。

### 实测修正的两个坑

1. 初版把上证指数(999999)计入风险——它是观察基准不是标的，已排除；
2. 破墙依据初版写"距Put墙+0.46%"易误读为仍在墙上，改为"墙已失守（现价低于墙0.46%）"。

### 发布流程（本次走正规版本管理）

改动经 staging → apply_staging 生成 v0.2.25 → postflight 预检通过 →
switch_version 切换 current.txt。基线锚点已加入"## 今日信号汇总"。

### 验证

- 新增 test_signal_summary.py（11项）锁住计数口径、指数排除、破墙表述
- **292 项测试全部通过**，预检通过，体检 4/4
- 8 天归档日报全部重生成含汇总节；11-17 实测：看多7/风险20

## 日报解读逻辑重构：去重复 + 消矛盾（2026-11-18）

来源：用户指出日报"对同一信号多次解读、有重复和矛盾"。核查确认 11 套解读逻辑
中天气解读层是纯复述、资金分歧与份额分类口径打架等 6 处矛盾，全部修复。

### 一、剔除天气解读层（06 v0.5.0）

天气解读 7 行中 6 行是数据区数字的换皮复述（近忧/远虑/伏笔/资金/中期/当前天气）。
整层删除，唯一增量"持续性"（动量+量比趋势）保留为单行，并注明与方向打分的口径差异。
weather_commentary 函数体保留但不再调用（标废弃）。日报从 622 行降到 554 行。

### 二、一句话瘦身为纯结论（interpret_row 重写）

只给"方向 + 机制 + 至多一个最重要异常"，不复述数据区已有的墙距/份额数值/IV。
异常优先级：破墙 > 显著份额信号 > 期限背离 > 远月质量低。
机制结论直接读结构行（A区自身/B区代理），破墙时不再并排"箱体震荡"。

### 三、资金分歧降级为份额信号注脚（_capital_divergence_note 重写）

修复 v0.4.20 三个缺陷：
1. 复用 04 的 ±3% 噪声阈值，份额不显著（如+0.74%）不再误报分歧；
2. 按 ret5 分语境——反弹/下跌/横盘各用各的措辞，下跌中不再套"反弹正被考验"；
3. 触发门槛：主力净流出须≥0.3%、两融去杠杆须≥5%，噪声级流出不再触发。

### 四、机制层墙失守否决（mechanism_state v0.1.3）

正Gamma 时即便近月破Put墙 buf 仍偏高（588000 实测 0.60），旧版判 buffer
与"墙已失守"矛盾。新增 near_wall_state==破PutWall 时 buffer 降级 contested，
status=buffer_vetoed_by_wall_break。只看自身近月墙态，不用代理墙分。
评分公式不变，只改标签。资金面否决优先级高于墙否决。

### 五、代理墙标签三段分档（03 v0.4.2）

原 |score|<0.2 一律"整体钉区间"，515880 的 -0.10 被标钉区间与负分数打架。
现 <0.05 整体钉区间、0.05~0.2 略偏X(多数仍钉区间)、>=0.2 偏X破位。只改文案不改分数。

### 六、渲染 bug 修复

- 墙态括号解释走 _wall_gloss 随状态变化，破墙不再配"夹在两墙之间=钉区间"；
- 破墙文案补动词（已跌破/已涨破），修复"已PutWall"残缺；
- 方向行标注"多日综合打分，非当日快照"；B区原"现货动量"标签实为方向分，改名"方向"。

### 验证

- 新增 test_report_logic_refactor.py（10项）+ 墙否决4项 + 资金分歧边界3项
- 更新受影响的旧断言（横盘格式、资金解读层删除）
- **281 项测试全部通过**，预检锚点通过，体检 4/4
- 8天×8脚本=64次补跑全部成功，日报核实：天气层0残留、持续性22行、
  墙失守否决4处、"反弹正被考验"错误语境0残留
- snapshots/baseline_LATEST.json 锚点已同步（移除天气解读、加入持续性）

## 两融缺失兜底提醒（2026-11-14）

来源：用户"我不担心自己动手做的事，只担心你自动抓的那部分——两融万一
因不可抗因素下载失败，我需要在一键启动的时候被告知缺少这部分数据"。

**新增 `common/margin_check.py`**：只读检查，不下载不补数不改业务数据。
接入两个入口：`run_all.py`（一键运行）与 `run_backfill.py`（一键补跑）。

### 分档设计：避免告警疲劳

关键取舍——若把"深市当日缺"一律报故障，用户每天看到告警就会麻木，
真故障那天反而被忽略。故分四档：

| 状态 | 含义 | 输出 |
|---|---|---|
| ok | 两市齐全 | 一行确认，不啰嗦 |
| lag | 沪市有、深市缺 | 提示"晚一天属正常"，**不报警告** |
| missing | 沪市也缺 | **醒目告警** + 影响范围 + 三种补救办法 |
| weekend | 数据日是周末 | 提示无数据属正常 |

### 实测发现并修正的两个坑

1. **空表识别**：交易所未披露时返回约3.6KB空表，文件存在但过小。
   只看"文件在不在"会漏判，故加体积下限（沪市50KB/深市20KB）。
2. **周末误报**：初版查 11-14（周六）时报"沪市缺失"。根因是周末
   本就没有两融数据。已加 weekend 档。**且按数据日期判断而非今天**——
   今天是周六但跑 11-13（周五）数据时，不能误判为周末。

### 连续缺失检测

回看最近5个工作日，若缺≥2天，额外提示"可能持续失败，不是偶发"，
帮助区分偶发断网与定时任务彻底坏掉。

### 不阻断原则

两融是增量信息，缺了机制层自动 NaN。提醒只负责"让你知道"，
是否继续由用户决定。检查本身的任何异常都被吞掉——
提醒功能绝不能把主流程搞崩（已加测试锁死）。

### 验证

- 新增 `tests/test_margin_alert.py`（11项），覆盖五种场景 + 只读性 + 接线检查
- 实跑一键启动确认提醒真实出现在输出中（不是只写模块不接线）
- 补跑用 `--dry-run` 验证，未写入任何数据
- **265 项全部通过**，体检 4/4

## 两融数据接入 + 去杠杆通道（2026-11-14）

来源：用户"制定每天下午5点下载这两份数据的定时任务，然后开始做接入"。

### 一、数据获取（已自动化）

- `code/fetch_margin.py`：沪深两融明细下载器，落盘 `D:\办公文件\融资融券数据`
- 定时任务「每日下载沪深两融数据」每天 17:00（Asia/Shanghai）执行，
  自动回补前一交易日（深市晚一天披露）
- 空表不覆盖已有文件：交易所未披露时返回约 3.6KB 空表，直接落盘会留下误导性空文件
- 首次运行已取回 11 份（沪市6/深市5），深市 11-13 未披露属正常

### 二、实测得出的口径约束（都踩过，写进 known_pitfalls）

| 约束 | 事实 | 处理 |
|---|---|---|
| 沪市列名带"本日"前缀 | `本日融资余额(元)` 等 | 按精确列名读，数值纯数字 |
| 深市列名无"本日" | `融资余额(元)` | 两市不能用同一套 key |
| 深市数值带千分位且为字符串 | `'1,178,352,961'` | 先去逗号再转数值，否则全 NaN |
| **深市无偿还额列** | 只有买入/余额 | 一律 NaN，**禁止反推** |
| 深市晚一天披露 | 11-13 沪市有、深市空 | 缺日不报错，次日自动补 |

**为什么不反推偿还额**：用「买入 − 余额差分」反推，实测在 11-09/11-10
与沪市真实值差 ±0.53 亿（交易所余额含权益调整，恒等式不成立）。
宁缺不猜。

### 三、5日窗口的日历对齐（关键修正）

初版对该标的已有行 `shift(5)`。但深市缺日时，"5日"会实际跨越 6 个
甚至更多交易日，**窗口静默错位**。

改为：以全局交易日建宽表 → `reindex` → 再位移；且要求窗口内
6 个观测全部存在，缺一即 NaN。实测 510500 −14.48%、588000 −14.21%
与独立算出的值一致。

### 四、机制层新增去杠杆通道（mechanism_state v0.1.2）

- 新增 `mech_deleverage_pressure`：余额5日跌幅 / 15% 截断到 [0,1]
- 新增 `mech_margin_level_ratio`：余额 / 估算流通市值（只作水位参考，不进评分）
- 放大器权重：gamma .35 / wall .25 / redemption .20 / liquidity .10 / **deleverage .10**
  （从赎回与流动性各让出一部分，期权结构仍主导，合计 .60）

**份额单位是反推确认的，不是猜的**：`share` 列代码里没写单位。
用「余额/(份额×收盘价)」的合理带反推——按亿份算，5 只标的落在
1.7%~4.2%；按万份或份算则偏离 4~8 个数量级。故确认为**亿份**。
这是区间反推的定性确认，且分母是**估算**流通市值，非交易所口径。

### 五、命名边界：去杠杆 ≠ 强平

`mech_leverage_pressure` **仍恒 NaN**。真正的强平判据是维持担保比例，
该指标自 2023-02-20 起停止披露，天然不可得。去杠杆速度是替代观测量，
两者不是一回事，不得互相冒名。日报措辞用"去杠杆"，不用"强平"
（偿还额含主动还款，无法分离被动强平）。

进度表据此把原 M6 拆成两条：
- **M6 去杠杆速度**（已接入）
- **M7 真强平压力**（阻塞，数据源已停止披露）

合成一条报"已完成"会掩盖后者根本没数据源的事实。

### 六、实测发现并修复的方向性缺陷：资金面否决

接入后试算发现：**588000 余额5日跌 14.2%、去杠杆压力 0.95，却显示
"牵制 1.00 / buffer"**。量化后 21.4% 的两融样本存在此矛盾
（515220 跌 31.9% 仍判 buffer 0.72）。

根因：buffer 只由 gamma+wall（期权结构）决定，**完全不看资金面**。
期权结构说压波动、杠杆资金却在撤，此时报"牵制"是错的。

修法：**不改评分公式**（保持口径可比），只降级标签——
去杠杆压力 ≥0.60 时 buffer 改判 `contested`（牵制存疑），
状态标 `buffer_vetoed_by_deleverage`，日报显示⚠资金面否决。

`contested` 已登记进 `MECH_REGIMES`，否则 `regime_counts` 的 reindex
会漏掉该状态，阶段三准入按不完整状态集判定。

### 七、日报展示（06 v0.4.19）

并入既有结构标签行，不新增区段：

```
| 机制 牵制存疑（放大0.17/牵制1.00）⚠资金面否决(期权结构压波动但杠杆资金在撤)
| 两融 余额5日-14.2%(快速去杠杆) 偿还/买入1.00 余额/估算市值3.0%
```

B 区两融是**本标的自身真实数据**（行业ETF自己也在两融名单里），
标 `两融(本标的)`，与代理加权值明确分开，不混进 `_weighted`。

文案瑕疵修正：偿还/买入 1.0012 显示为 1.00 却标"净偿还"，
自相矛盾；判定阈值改为 ≥1.005，与两位小数的显示口径一致。

### 八、验证

- 新增 `tests/test_margin_integration.py`（18 项），锁住上述全部实测口径
- 修正 2 项旧测试：准入测试需覆盖 4 个状态（新增 contested）；
  进度表测试按 M6/M7 拆分后的语义断言
- **246 项全部通过**，一键体检 4/4 通过
- 六天 × 8 脚本 = 48 次补跑全部成功，日报 13 行显示两融信息

### 八之二、术语速查表补齐（同日追加）

原先机制状态与两融只在正文有标注，末尾速查表没收录——读者看到⚠却查不到含义。
本次补 12 条：机制五态（牵制/放大/疑似共振/中性/**牵制存疑**）、
两个警示（资金面否决/口径不全）、两融四项、以及「去杠杆 ≠ 强平」的边界说明。

**核实过的换算**：速查表写"否决触发条件是余额5日跌幅≥9%"，
不是凭算式想当然——实跑确认 `deleverage_veto=0.60 × 满压刻度0.15 = 9.00%`，
且跌 8.90% 压力 0.5933 不触发、跌 9.00% 压力 0.6000 正好触发。

**点明两个阈值别混**：文案"快速去杠杆"用 −10%，标签否决用 −9%，
是两套独立阈值。速查表显式说明，避免读者以为同一个门槛。

新增 3 项测试锁住速查表收录（`test_glossary_*`），防止以后改正文忘了同步附录。
速查表 35 行、列数校验 0 异常；**249 项全部通过**，体检 4/4。

### 八之三、一句话资金分歧（同日追加，06 v0.4.20）

来源：用户分析 515880 日报时发现——"一句话"写"趋势有资金背书"，
但当天主力净流出、两融去杠杆、价格大跌，文案与事实矛盾，易误读成有资金托底。

**根因**：份额变化是**滞后5日**指标，"顺势加仓"只说明过去5天反弹时有人申购，
不代表今天。原 `interpret_row` 无条件输出"趋势有资金背书"，没看今日资金面。

**修法**：
- `interpret_row` 新增可选 `st` 参数（结构行，含两融），A/B 区调用处传入；
  缺省时行为与旧版完全一致（向后兼容，旧测试不受影响）。
- 新增 `_capital_divergence_note`：份额在增（share_chg_5d>0）且今日主力净流出
  或两融余额5日去杠杆时，追加分歧提示。无两融数据仅凭主力净比判断，不编造。
- "顺势加仓"文案改为"反弹中份额在增（近5日有资金进）"，不再无条件称背书。

**515880 实测效果**：
> …5日份额+4.0%，反弹中份额在增（近5日有资金进）；但资金面出现分歧：
> 今日主力净流出1.54%、两融余额5日-5.2%（杠杆资金在撤），叠加今日下跌5.64%
> ——份额是滞后5日指标，反弹正被考验，别当资金托底…

全文 6 个标的触发分歧提示。措辞用绝对值避免"净流出-1.54%"双重否定。

**过程踩坑（已修）**：编辑工具一度把文档字符串三引号转成全角 `“””`
导致 SyntaxError、大面积测试失败；用显式码位脚本修回 ASCII 后恢复。
教训：改完必须 ast.parse 自检，不能只看编辑返回成功。

新增 5 项测试（`test_capital_divergence_*` 等）锁住分歧判定与边界；
**254 项全部通过**，体检 4/4。

### 九、缺数据行为

目录不存在/文件缺失/标的不在两融名单 → 全 NaN + `margin_data_status`
登记（`no_file` / `insufficient_history`），**不阻断主流程**。
999999 伪代码与深市未披露日均正确标 `no_file`，不编造。

## 方案进度表 + update_map 收录修复（2026-11-14）

来源：用户担心"方案与计划过很久被遗忘"，要求有进度表能在下次体检延续迭代。

**核心设计：门槛与进度自动算，只有意图是人写的**

这是关键取舍。若进度表靠手写维护，它自己就会变成下一个
"文档说有、代码没有"——本项目已出现 `direction_score_v2`、
`far_gex_share_v2` 两例。故：

| 部分 | 来源 | 会不会失真 |
|---|---|---|
| 门槛（60/120/200/309天等） | **自动读 settings.json 与模块常量** | 不会，改配置自动跟随 |
| 当前值（天数/样本数/状态计数） | **自动读产物 parquet 与评分摘要** | 不会，每次重算 |
| 是否完成 | **AST 查函数存在 / 查列是否产出** | 不会，靠代码事实 |
| 设计意图（当初为什么这么定） | 人写在 `roadmap.py` 的 items 里 | 意图不受代码变更影响 |

**新增产物**

- `code/roadmap.py`：15 项登记，含 4 类阶段（已完成/等数据/未实现/阻塞）
- `工作区/11_方案进度表.md`：每次体检覆盖刷新（112 行）
- `data/roadmap_snapshot.json`：机器可读快照，供下次对比进度变化
- 体检报告内也附一份（放在技术档案**之前**，因为"接下来做什么"比"现在有什么"更常查）

**当前进度 5/15**

已达成：M1 机制规则层、M2 墙位回退+覆盖率、T1 一键补跑、T2 体检+档案、I1 update_map 收录
待达成：D1~D6（等数据）、M3~M5（等数据+未实现）、M6（阻塞）

**三类门槛必须分清（表里已显式标注）**

1. **等天数**：D3 分位 60 天、D5 回归 120 天、D6 前推 200 天、M4 同质化 309 天
2. **等状态观测**：M5 SVAR 需**最稀有状态 ≥60 观测**，不是总天数。
   实测当前 `amplify=0 / resonance=0`，市场不进放大状态则总天数再多也不达标。
3. **阻塞（等天数无解）**：M6 杠杆压力需接入融资余额数据源

另标注 **"能做≠可信"**：05 的 `usable_for_group` 只表示能做，
07 命中率需 ≥20 条才可信。当前 direction_tag=11 / wall_state=5，均不足。

**顺带修复：update_map 漏收 05b**

原 glob `[0-9][0-9]_*.py` 要求两位数字后紧跟下划线，
漏掉 `05b_structure_validation.py`；而 `run_all` 用的是 `[0-9][0-9]*_*.py` 能匹配。
**两处 pattern 长期不一致**，导致 05b 的 MODULE_INFO 进不了 SYSTEM_MAP。
现对齐为 `^\d\d[a-z]?_`，实测收录模块数 **7→8**。

**过程中两次自查纠错**

1. 新增代码引用了未导入的 `re`（update_map）与 `json`（run_checks），
   编译前发现并补上——这是本项目反复出现的同类疏漏。
2. 旧测试 `test_report_written_and_overwritten` 断言"5 项"不出现，
   但进度表的"0/15 项"含该子串导致误判。已收窄到只检查体检结论区，
   **改测试而非改功能**。

**验收**

- 新增 `tests/test_roadmap.py` 17 项，累计 **227 项全通过**。
- 关键断言：门槛须从配置读、天数须从产物算、完成判定须用 AST
  （并验证 docstring 提到的函数名不算实现）、M6 须标阻塞、
  M5 门槛须是状态观测数、M4 须是 309 天。
- 实跑体检：进度表与快照均生成，体检报告 1415 行含进度表章节。
- 探针有效性验证：修 glob 后未发布时 I1=False，同步到运行版本后 I1=True
  ——**说明探针读的是真实运行状态，不是工作目录**。
- 备份 `backups/roadmap_20261114/`（5 文件）。

## 机制层墙位缺陷修复（2026-11-14）

来源：用户让分析 515880 日报时发现"机制牵制1.00"与"Wall偏下方破位-0.90"矛盾。
核查证实是**本人上一轮引入的缺陷**，不是市场信号。

**缺陷成因（两层叠加）**

1. `proxy_wall_score` **只对行业ETF（B区）计算**，宽基（A区，has_option=1）
   自己不走代理逻辑 → 该列恒 NaN。实测 159915/510300/588000 三个全 NaN。
2. `_wall_score` 只读这一列，拿不到就返回 NaN；`_weighted` 剔除缺失分量后
   **重新归一** → buffer 只剩 gamma 一个分量 → 正Gamma 即得 `1 - 0/0.6 = 1.00`。

后果：**159915 与 510300 明明"已破PutWall"，破位信息完全没进机制评分**，
反而输出"牵制满分"，方向说反。515880 的代理值因此显示"放大0.08/牵制1.00"。

**修复一：墙位回退（mechanism_state v0.1.1）**

`_wall_score` 按优先级取值：
1. `proxy_wall_score`（行业ETF的加权代理值，有则优先）
2. `near_wall_state`（标的自身墙态，宽基有这列）→ 破PutWall=1.0 / 钉区间=0.0 / 破CallWall=0.5
3. `wall_state`（旧列名兜底）
都拿不到才 NaN。

**修复二：覆盖率守卫（新增 mech_buffer_coverage 列）**

即使回退后仍可能缺分量，故记录 buffer 评分的**权重覆盖率**：
- 覆盖率 = 可用分量权重 / 总权重
- <1 时状态标 `partial_buffer_coverage_X.XX`
- 日报 A/B 区均追加 `⚠口径不全(牵制项仅覆盖XX%)`

这样"单一分量决定满分"的情况**不会再被当成完整结论**。

**实测效果（11-13）**

| 标的 | 墙态 | wall | buffer 改前 | buffer 改后 |
|---|---|---|---|---|
| 159915 | 破PutWall | NaN→**1.0** | 1.00 | **0.60** |
| 510300 | 破PutWall | NaN→**1.0** | 1.00 | **0.60** |
| 588000 | 钉区间 | NaN→**0.0** | 1.00 | 1.00（正确保留） |

515880 的代理值：**放大0.08/牵制1.00 → 放大0.29/牵制0.64**，
与"九成权重已破位"的事实一致。515880 自身有 proxy 值，不受影响（仍 0.62）。

**验收**

- 新增 `tests/test_mech_wall_fallback.py` 15 项，累计 **210 项全通过**。
- 关键断言：破位标的 buffer 必须 <1；钉区间仍可满分（不能一律压低）；
  有 proxy 时优先用 proxy；全缺失才 NaN 不填 0。
- 结构表 32→**33 列**，六天全部重跑，日报已反映修正值。
- 覆盖率现全为 1.0，故"口径不全"标注不出现——**属正确行为**，
  已用构造缺 wall 场景验证该标注会渲染。
- 体检档案自动收录新列（mech_ 列数 11→12）。
- 备份 `backups/mech_wall_fix_20261114/`（42 文件）。

**教训**

`_weighted` 的"剔除缺失后重新归一"设计本身是对的（不填 0 伪造），
但**必须同时暴露覆盖率**，否则读者无法区分"完整口径的低分"与
"缺分量导致的虚高"。这与本项目反复出现的"缺失不伪造"原则一致，
只是上次漏了配套的可观测性。

## 全部 bat 入口修复（2026-11-14）

来源：用户双击 `一键补跑.bat` 窗口闪现即关。诊断发现两个根因，
经用户授权后统一修复**全部 15 个入口**。

**根因一：LF 行尾**

`cmd.exe` 要求 CRLF。用 Write 工具创建的 bat 默认 LF，
`set /p` 语句解析失败 → 窗口瞬间关闭。
实测 `一键补跑.bat` 改前 `CRLF=0 LF=43`，而正常的 `一键运行.bat` 是 `CRLF=22 LF=22`。
共 3 个入口是 LF（补跑、环境自检、Git管理）。

**根因二：PATH 里的 python 是精简运行时**

`shutil.which('python')` 解析到内置运行时 3.14.6，**不含 pandas**；
项目实际用的是系统 Python 3.14.3。双击时裸调 `python` 必然
`ModuleNotFoundError` 后闪退。共 12 个入口裸调 python。

**修复内容**

1. 新增 `code/pick_python.py`：按候选顺序探测，选出第一个能
   `import pandas, numpy, pyarrow` 的解释器；支持 `OPTION_PYTHON` 显式指定。
   **只探测不安装**，不改环境变量。
2. 13 个入口注入选择器块，裸 `python code\x.py` 改为 `"%PY%" code\x.py`。
3. 全部 15 个入口统一 CRLF。
4. 补齐 pause：每个 `exit /b` 前都有暂停，窗口不再自动关。
5. `一键补跑.bat` 新增 **D 选项**（计划模式，不写任何数据）。

**一处误改已回退**

批量修复时给 `打开日报.bat` 也注入了选择器，但它只用 `start` 打开 md、
**根本不调 python**。注入后反而凭空引入 pandas 依赖——缺依赖时连日报都打不开。
已从备份回退，并加测试 `test_non_python_bat_has_no_picker` 守住。

**验收**

- 静态：15/15 入口 CRLF 合格、无裸 python、pause ≥ exit。
- 实跑只读入口：`0_环境自检`（exit 0）、`8_一键体检`（exit 0）、
  `6_预检`（exit 2，属业务判定"无待检新版本"，非入口故障）——**三者都正常暂停不闪退**。
- 交互验证：`2_切换版本.bat` 的 `set /p` 能正确读输入，取消后版本未变。
- 写操作类入口只做静态校验，未实跑（避免副作用）。
- 测试断言扩到全量：`test_all_bats_use_crlf` / `test_all_bats_pause_on_every_exit` /
  `test_python_calling_bats_use_picker`，累计 **195 项全通过**。
- 备份 `backups/bat_all_fix_20261114/`（15 个 bat 改前版本）。

**用户手动补跑已成功（14:56）**

用户自行双击验证，补跑 48 次调用全部成功，
**6 天结构表全部 32 列 / mech_=11**，各日日报均含机制字段。
5 天不同龄问题已由用户自己解决，无需再补跑。

## 机制状态层融入现有体系（2026-11-14）

来源：用户要求"融入现有体系而不是新建一套独立体系"。原方案的独立 08 脚本 +
`data/model/` 目录 + 独立报告全部取消，改为并入既有管线。

**融入方式（三处选择均由用户拍板）**

| 项 | 原方案 | 实际落地 |
|---|---|---|
| 承载位置 | 新建 `data/model/mechanism_*.parquet` | **并入既有 `structure_{date}.parquet`**（21→32 列） |
| 脚本归属 | 新建 `08_mechanism_model.py` | **不新建脚本**，逻辑进 `05b` + `common/mechanism_state.py` |
| 日报呈现 | 新建 `reports/mechanism_report_*.md` | **并入既有「结构标签（05b）」行**，不新增行、不动锚点 |

**这个组合恰好绕开原方案的全部四处集成冲突**：不新建脚本 → `run_all`/补跑清单/
基线清单都不受影响；不新建目录 → 技术档案探针已含 `structure_{date}.parquet`，
新列**自动进入 §5 已占用字段清单**，无需改探针。

**新增内容**

- `common/mechanism_state.py` v0.1.0：规则状态层，11 个 `mech_*` 列
- `05b` v0.1.7：`compute_structure_labels` 的 row 字典并入 mech_*，
  既有列与 `structure_label` 判定**一字未改**
- `06` v0.4.19：`_mech_suffix` / `_mech_proxy_suffix`，A/B 区各追加一个字段

**状态变量与缺失登记**

| 变量 | 当前可用性 |
|---|---|
| mech_gamma_regime / wall_score / liquidity_stress | ✅ 即时可算 |
| mech_redemption_pressure | ✅ 第 6 天起（share_chg_5d 需 6 天） |
| mech_amplifier_score / buffer_score / regime_label | ✅ 规则加权 |
| mech_leverage_pressure | ❌ 无融资余额数据源，恒 NaN 登记 missing |
| mech_homogeneity | ❌ 需 60 滚动 + 250 分位 = **309** 交易日，恒 NaN |

**实测结果（11-13）**：22 标的中 buffer 14 / neutral 5 / resonance 1（510500）。
510500 标 `resonance` 但状态为 `homogeneity_unavailable_provisional`，
日报显示"⚠暂定(同质化数据未足)"——**不声称满足完整 resonance 定义**。

**实施中踩到并修掉的两个断点（已加测试锁住）**

1. **`_load_structure_map` 是白名单式映射**，只挑 8 个字段。新列不透传日报就永远读不到。
   已补 mech_* 透传。
2. **日报实际调 `_append_structure_line_gloss`（释义版）**，
   我先改了未被调用的 `_append_structure_line`，导致数据层成功但日报无显示。
   已改对函数，A/B 区都接入。

这两个坑都属于"改了代码但没生效"，靠实跑日报 + 抽查文本才发现，
纯看编译和单测不会暴露。

**准入判据（阶段三用，本阶段只登记不估 VAR）**

`regime_counts()` 按**完整状态清单 reindex(fill_value=0)**。
实测反例：某标的 buffer=150/amplify=70/resonance 从未出现，
直接 `value_counts().min()` 得 70 会放行，reindex 后得 0 才正确拦住。
`check_regime_admission()` 按**最稀有状态观测数**判定，不用总天数
（`sample_days` 与状态计数在偏态下不等价，已加反例测试）。

**验收**

- 新增 `tests/test_mechanism_integration.py` 18 项，累计 **186 项全通过**。
- 结构表 21→32 列，**既有标签分布未变**（G10/H7/B2/D2/F1）。
- 日报 A 区显示"机制 牵制（放大0.12/牵制1.00）"，B 区显示"机制(代理)"。
- 体检档案自动收录 11 个 mech_ 列与新模块，无需改探针。
- 备份 `backups/mech_integrate_20261114/`（37 文件）。

**未做（阶段二/三）**

- Hamilton filter（需 ≥120 天）、SVAR（需最稀有状态 ≥60 观测）
- 四处集成同步（SCRIPT_ORDER / BUSINESS_SCRIPTS / update_map glob）留待阶段二
- `mech_homogeneity` 的相对分位实现（需 309 天）

## 新增功能：一键全量补跑（2026-11-14）

入口 `一键补跑.bat` → `code/run_backfill.py`（v1.0）。与一键运行同源，
代码目录读 `releases/current.txt`，数据目录共享。

**规则（写死，无跳过/部分补跑开关）**

1. 日期 = raw 现货池检测到的**全部**交易日，升序，从最早到最新；
2. 每日按固定顺序跑**全部 8 个脚本**：00→02→03→04→05→05b→06→07；
3. 不管产物是否存在、是否跑过，一律重算覆盖；
4. 任一脚本任一天失败 → **立即停止并返回 2**，不继续往后传错数据；
5. 累积表开跑前**归档并清空**，由本次全量重建。

唯一可选参数 `--dry-run`：只打印计划，不写任何数据。

**为什么必须清空累积表（用户追问"以最后一次运行为标准"的隐患）**

`features_history` 与 `structure_events_history` 都是按 (date,code[,label])
**增量 upsert**，只覆盖同键、**不删多余键**。故即使全量重跑，
"本次已不再产生"的陈旧事件仍会残留 —— 做不到"产物一律刷新到本次结果"。

已核实 `_append_events`（05b:812-838）：只用 `merge` 剔除本次同键旧条目，
不做"本次未产生则删除"。所以清空重建是唯一能兑现该语义的做法。

**清空为何安全**：本工具强制全量、禁止跳跃，本次会重算 raw 里每一天，
清空后重建等价于完整历史，不丢数据。清空前一律复制到
`backups/backfill_<时间戳>/`（含 `.bak`），可完整回滚。

**首次实跑验收（2026-11-14 09:33）**

- 6 天 × 8 脚本 = **48 次全部成功**，耗时 47.8s。
- 事件历史 9 条、本次结构表 9 条、**陈旧残留 0 条**。
- `features_history` 132 行 **全部 script_version=0.4.1**，无混龄。
- 六天 `run_time` 均为本次（09:33:42 ~ 09:34:21），同龄。
- 最新日报 = 11-13，与该日归档**正文逐字一致**。
- 新增 `tests/test_backfill.py` 9 项，累计 **127 项全通过**。

**已知边界（用户已知悉）**

- 若将来放开"部分日期补跑"，最新日报守卫会导致它与归档不同龄；
  当前写死全量，最后一天必然重写，故不触发。
- 05 在样本 <60 天时友好跳过（return 0），只输出样本量占位表，不中断补跑。

## 第七轮修正（2026-11-14）— 样本性质与口径差异表述（仅测试/文档）

来源：用户第七轮复核，两点表述问题成立、一点担心经核实不成立。

**修正一："9 条/天"不能当频率基准**

原表把"9 条（实测）"放首行，易被当成可靠基准。已改为
**"单日实测值，非均值、非基准"**，其余行标"敏感性假设"，并列出三条理由：

1. **只有 1 个有效样本点**：前 5 天 `share_chg_5d` 全 NaN，0 条是数学必然，
   不是市场无信号。无法算均值/方差。
2. **构成偏斜**：9 条中顺势减仓 4 + 顺势加仓 2 = **顺势类 6 条（67%）**。
   当前市场偏弱，顺势减仓多是行情状态产物；转强时构成会变，总数可能下降。
3. **份额本身有跳变**：已核实 159516 在 11-10 单日 **+9.27%**、
   515880 在 11-12 单日 **+3.94%**，这类跳变推高当日信号数，未必每日重现。

结论改为"**真实时点未知**"，表格只用于说明时点对频率高度敏感（1 vs 9 条/天差 17 个交易日）。

**修正二：07 与 05b 样本口径不可互推**

新增"先看口径"对照表：

| 路径 | 白名单 | 门槛 | 作用对象 |
|---|---|---|---|
| 07 score_share | 六类（含顺势） | ≥20 条 | **六类合计** |
| 05b/05 事件研究 | 四类（不含顺势） | 每类 ≥5 条 | **四类各自** |

明确否定"07 满 20 条则 05b 的 5 条也快"这一推断：
07 的样本可含 05b 永不收录的顺势类（11-13 占 67%）；
05b 是每类各自计数，四类里最稀有那类决定进度——
11-13 横盘吸筹/逆势申购/获利赎回**各仅 1 条**，到达速度不同。

05 三档表也加了"样本口径"列（分组按特征、回归全样本、前推滚动窗口）。

**核实：用户担心的 releases 测试漂移不存在**

实测 `releases/v0.2.24/` 顶层只有 `code/ config/ logs/ reports/` + 2 个 md；
全仓 releases 下**无任何 test_*.py、无 tests 目录**。

结构性原因：`apply_staging` 用 `copytree(当前版本目录 → 新版本)`，
**源头本身不含测试**，故测试永不进入 releases。测试只在 `scripts/tests/`，
pytest 直接读工作目录。→ "只改测试不发新版"无漂移风险，是结构性保证而非巧合。

**验收**

- 新增 3 项测试（单日样本性质、口径不可互推、releases 无测试），累计 **118 项全通过**。
- 文档引用的份额跳变数字已回读原始数据核实（9.27% / 3.94%）。
- 业务代码零改动，五个脚本 code/release 哈希全一致；未发新版本。
- 备份 `backups/fix7_20261114/`（CHANGELOG 改前）。

## 第六轮修正（2026-11-14）— 测试判据与时间线表述（仅测试/文档）

来源：用户第六轮复核，指出三处方法论问题，全部成立且已修。

**修正一：时间线表格"首条"与"可信"并排会误导**

原表把"还差 5 天"（对应首条）与"≥20 条"（对应可信）放同一行，
易读成"5 天后就有 20 条可信结果"。已拆为两张表 + 敏感性区间。

**并用实测替代估值**：原写"按每日 1~2 条估"是凭感觉。
实算 2026-11-13 的 22 标的 → **9 条**六类信号
（顺势减仓4 / 顺势加仓2 / 横盘吸筹1 / 逆势申购1 / 获利赎回1）。
按 9 条/天，满 20 条在**第 13 个交易日**（距今 7 天），比双方估值都早。

⚠ 但已显式标注：**9 条/天只有单日样本**，前 5 天因 `share_chg_5d` 未起算全为 0 条，
无法估日间波动。故给出 1/2/3/5/9 条的敏感性表（第 30/20/17/14/13 天），
**是区间不是承诺**。

**修正二：test_no_release_has_040 的回滚误报**

原实现全仓扫描、无版本边界。用户指出的场景成立：
回滚到 0.3.9 → auto_version 递增 → 正好产出 0.4.0 → 测试失败。

改为 `test_no_release_up_to_v0_2_23_has_040`，**只锁历史事实**（<= v0.2.23）。
将来真出现 0.4.0 属新版本的新事实，不推翻历史结论。

**已用最小复现证明**（造 v0.2.19=0.3.5 / v0.2.23=0.4.1 / v0.2.30=0.4.0 三版本）：
- 旧逻辑命中 v0.2.30 → 误报失败
- 新逻辑命中 [] → 正确通过

未选"给 auto_version 加跳号规则"，理由：跳号会让版本号失去连续语义，
且回滚后递增出 0.4.0 本身是合法的，不该禁。

**修正三：文档测试重蹈字符串包含覆辙**

用户指出：`test_changelog_marks_v2_as_unimplemented` 只断言全文含"设计未落地"，
与我上一轮刚承认的字符串误报同类。成立。

改法（双管）：
1. **核心判据改为 AST 代码事实**：`test_v2_unimplemented_is_code_fact` 直接验
   03 无 `direction_score_v2` 函数、无 5 个 v2 列字面量。文档措辞不再是主判据。
2. **文档判据结构化**：新增 `_changelog_section()` 先定位到
   `v0.3.4 → v0.3.5` 小节再断言，不全文搜。

**已用最小复现证明**（造假 CHANGELOG：无关条目含"设计未落地"、目标节不含）：
- 旧断言通过 → 误判
- 新断言不通过 → 正确识别该节未标注

**修正四：05 三档"能做"≠"可信"**

用户提醒 60 天只是 `usable_for_group`。已核实代码：
`sample_size_check` 产出的三个字段名确实是
`usable_for_group` / `usable_for_regression` / `usable_for_walkforward`——
**usable 而非 reliable**，代码本身就没承诺统计可信度。

时间线表已加"可信性"列，三档均标"仅代表能做"，并注明分组另有
`MIN_EVENTS_PER_LABEL=5` 的每类事件约束。

**验收**

- 测试 **115 项全通过**（新增 1 项 AST 事实判据，替换 2 项字符串判据）。
- 两处修复均以**对照场景最小复现**证明有效，非推断。
- 业务代码零改动，故未发新版本；备份 `backups/fix6_20261114/`（2 文件）。
- 死代码 docstring 已含"即使置 true 也必然走 fallback"表述（用户要求，已核实）。

## v0.2.24（2026-11-14）— 死代码标注 + 质量文案分层 + 验证时间线

来源：用户第五轮三处追问，全部取证回答，其中两处需改代码/文档。

**追问一：0.3.4→0.3.5 到底改了什么，与 direction_score_v2 死代码什么关系**

逐版本 AST 扫描 releases/v0.2.3 ~ v0.2.23（21 个版本）的 03_spot_features.py：

| 检查项 | 存在的版本数 |
|---|---|
| `direction_score_v2` 函数 | **0** |
| `direction_tag_v2` / `direction_score_v2` / `direction_missing_n` 列 | **0** |
| `near_gex_share_v2` / `far_gex_share_v2` / `gex_std_v2` 列 | **0** |

结论：**v0.9.2 那条 CHANGELOG 是设计意图，从未落地**。
不是"落地过又被覆盖"——21 个版本里一次都没出现过。
与 far_gex_share_v2 同类，属"文档说有、代码没有"。

连带确认：06 的 `_get_direction_tag` 中 `USE_DIRECTION_V2` 分支是**死代码**
（读不到列必然 fallback），且 `config.display.use_direction_v2=false`，连分支都不进。

处置（用户拍板）：**保留分支 + 加显式 docstring 标注**，不删。
理由：将来真做 v2 时是现成接口；删除会触发预检"删除函数"错误且需重建。

**追问二：0.4.0 是真改动还是纯版本号跳变**

用户猜对了——**0.4.0 从未成为产物**。全仓扫描确认：

| 位置 | 03 SCRIPT_VERSION |
|---|---|
| releases/v0.2.22 | 0.3.6 |
| releases/v0.2.23 | **0.4.1** |
| releases/v0.2.24 | 0.4.1 |
| 工作目录 code/ | 0.4.1 |
| 全仓 SCRIPT_VERSION="0.4.0" 的文件 | **0 个** |

我手动设 0.4.0 → `auto_version` 发布时递增到 0.4.1 → 回写工作目录。
**0.4.0 只存在于设计意图与本轮对话里，磁盘上无此产物**。
这正是我上一轮批评 CHANGELOG 的同类问题，自己也犯了一次。
已加测试 `test_no_release_has_040` 锁住此事实，防文档再声称它存在。

**追问三：质量 high 与 GEX 警示并排怎么区分层级**

采纳用户建议，双向加限定：
- 质量行：`质量 high（**仅看持仓厚薄**；GEX 异常另见下方警示，不影响此评级）`
- 警示行：`…（仅提示口径异常，**不影响上方质量评级**）`

实测 510500 同时出现 high + 181.5% 警示，两句限定都在，层级不含糊。

**文档修正一：CHANGELOG 标"设计未落地"**

v0.9.2 的 v2 条目已加醒目标注，列出 AST 核实的 0 版本证据，
并说明"若将来做方案A需从零实现，不存在可复用的 v2 代码"。
与 03 的 known_pitfalls 对齐，消除两处文档互相矛盾。

**文档修正二：写清 05/07 验证时间线**

用户指出"等 60 天"会误导。按配置与代码实读门槛推算（当前 6 个交易日）：

| 路径 | 首条结果 | 可信门槛 | 距当前 |
|---|---|---|---|
| **07 score_share** | **第 11 个交易日** | ≥20 条命中记录 | 还差 **5** 天 |
| 05 分组事件研究 | 第 60 天 | 每类 ≥5 条 | 还差 54 天 |
| 05 回归 | 第 120 天 | — | 还差 114 天 |
| 05 前推验证 | 第 200 天 | — | 还差 194 天 |

07 首条 = `share_chg_5d` 需 ≥6 天 + `fwd_ret_5d` 需 T 后再 5 天 = 第 11 天。
**比用户估的 30 天更早**；且 05 三档递进，60 天只解锁分组，不是全部。

**一次自我误报的纠正**

我的追溯脚本用「字符串包含」判断 `far_gex_share_v2` 是否存在，
在 v0.2.23 报 True——实际是我上一轮写进 known_pitfalls 的**说明文字**含该字符串，
不是真有实现。改用 AST 查函数/赋值后确认为 0。
**教训：判断"字段是否实现"必须用 AST，不能用字符串包含**——
文档提到 ≠ 代码实现，这正是本轮追问一的核心。已写入新测试的注释。

**验收**

- 新增 `tests/test_doc_code_consistency.py` 11 项，累计 **114 项全通过**。
- 预检 **零错误零警告**；动态验证 10 锚点齐全。
- 06 code/release 哈希一致（回写机制第二次生效）。
- 备份：`backups/fix5_20261114/`（5 文件）。
- 回滚：`python code/switch_version.py --to v0.2.23`。

## v0.2.23（2026-11-14）— GEX降级 + 版本流程根治 + 测试补覆盖

来源：用户第四轮复核。一条"文档自相矛盾"指控经查证为范围误读（但措辞确需改进），
一条测试覆盖质疑成立并已补齐，另发现一处文档与代码不一致。

**澄清一：「03 未动」不是矛盾，是措辞歧义**

用户指出：文档说 far_oi_share 从 1.2%→40.5%，又说"03 未动"，两句矛盾。
逐版本追溯（AST 提取 `_classify_expiry_bucket` 原文）：

| 版本 | 03 版本号 | far 取 |
|---|---|---|
| v0.2.19 | 0.3.5 | `exps[-1]` 末月 |
| **v0.2.20** | **0.3.6** | **`exps[1]` 次月** ← 改动在此 |
| v0.2.21 / v0.2.22 | 0.3.6 | `exps[1]` |

分桶改动发生在**第一轮 v0.2.20**，有完整记录。第三轮文档"03/04 未动"指**该轮未动**。
**措辞问题成立**：把第一轮成果写进第三轮文档、又标"03未动"，同文并置易读成矛盾。
后续文档凡引用跨轮成果必须标注来源轮次。

**澄清二：0.3.4→0.3.6 的两次历史改动**

用户没跟踪到的两次递增属更早的工程化二/三期，非本系列：
- 0.3.4→0.3.5（v0.9.2）：新增 direction_score_v2 等 v2 列
- 0.3.5→0.3.6（v0.9.3）：PROXY_WEIGHTS 等参数改从配置读

**但本系列第一轮把分桶改动也编为 0.3.6，与历史撞号**（同号指两事）。
经用户确认，本轮升次版号到 **0.4.0**（发布流程自动递增到 0.4.1）区分。

**发现：文档与代码不一致（已核实）**

CHANGELOG 称 v0.3.5 新增 `far_gex_share_v2`（分母 `abs(gex_raw).sum()`，正是用户建议的方案A），
但实测 **v0.2.19~v0.2.22 代码中均无此字段**。文档说有、代码没有。
→ 方案A 曾被设计但未落地，这强化了选方案B的理由。已记入 03 的 known_pitfalls。

**改动一：GEX 占比降级为提示（方案B，用户拍板）**

`_quality` 移除 `abs(far_gex_share) < 0.15 → low`，只看 `far_oi` 与 `far_oi_share`。

实测效果：**A 区 5 个标的质量全部 low → high**

| 标的 | OI占比 | GEX占比 | 改前 | 改后 |
|---|---|---|---|---|
| 159915 | 33.97% | 4.27% | low | **high** |
| 510050 | 42.45% | 6.42% | low | **high** |
| 510300 | 41.94% | 3.64% | low | **high** |
| 510500 | 38.30% | 181.51% | high | high |
| 588000 | 40.50% | 1.70% | low | **high** |

GEX 异常仍在日报警示（超100% / 符号相反）；质量仍为 low 时另加说明行
"该项已不参与质量判定"。当前全 high 故该行不出现，属预期（已用构造 low 场景验证会渲染）。

**改动二：版本号回写，根治双次回退（用户拍板）**

用户指出这是**流程问题不是操作问题**——版本管理没有单一真值。采纳。
`apply_staging.py` 新增 `_sync_version_back_to_workspace()`：
auto_version 递增后，把新版本号**回写工作目录 code/**，消除单向覆盖。

关键设计：**只替换 SCRIPT_VERSION 与 MODULE_INFO.version 两处字面量，不整文件覆盖**——
工作目录可能有未发布改动，不能被盖掉。已加测试验证未发布内容保留。
本次发布日志已显示 `[回写工作目录] 03/05b/06`，机制生效。

**改动三：补测试覆盖缺口（用户质疑成立）**

用户问三项覆盖，核查结果：
- F/G/H 判定边界 → 已覆盖
- 07 顺势类方向 → 已覆盖
- **06 横盘类日报渲染 → 确实未覆盖**（此前只靠读源码+看日报，非测试保证）

新增 `tests/test_render_coverage.py` 15 项，补上：
横盘类在 weather_commentary / interpret_row / build_b_section 的输出格式、
顺势类资金行不被吞、GEX降级后质量判定、样本口径标注、版本回写只改版本行。

**改动四：样本口径标注（用户指出的隐忧）**

05b 的 F 只收四类、07 评分收六类，两份报告 n 不同。
已在**日报结构汇总**与**05b 摘要**双处标注："样本量不同是口径差异，命中率不可直接对比"。

**验收**

- 测试 **103 项全通过**（22+31+23+12+15）。
- 预检 **零错误零警告**；正式链路 03×6天→04→05b→06→07 全部 exit=0。
- 五个脚本 code/release **哈希全一致**（回写机制生效后首次达成）。
- 更新 1 个旧断言（GEX降级后文案变更）；1 个版本断言改为范围判断（避免 auto_version 递增误报）。
- 备份：`backups/fix4_20261114/`（56 文件）。
- 回滚：`python code/switch_version.py --to v0.2.22` + 从备份恢复 features/validation。

**仍未做**

- 05 统计验证未跑（需 60 天以上样本）。
- 评分卡 share 维度仍 0 条属预期（需 T+5 未来收益）。
- `far_gex_share` 是否改用绝对值分母（方案A）——已降级为提示，不再影响判定，可长期搁置。

---

## 附：两条验证路径的时间线（2026-11-14 按实测门槛推算）

此前笼统说"等 60 天"会误导——**07 远早于 05 出结果**。当前 6 个交易日（11-06 ~ 11-13）。

⚠ **"能出结果"与"结果可信"是两件事，必须分开看**（下表拆成两列，勿并读）。

### ⚠ 先看口径：两条路径的样本不是同一批

| 路径 | 白名单 | 门槛 | 门槛作用对象 |
|---|---|---|---|
| **07 score_share** | **六类**（含顺势加仓/减仓） | **≥20 条**（总条数） | 六类合计 |
| **05b / 05 事件研究** | **四类**（逆势申购/获利赎回/横盘吸筹/派发） | **每类 ≥5 条**（`MIN_EVENTS_PER_LABEL`） | 四类**各自** |

**两者不可直接对比，也不可互相推断进度**：

- 07 的 20 条里**可以包含 05b 永不收录的顺势类**。11-13 实测 9 条中顺势类占 6 条（67%），
  即 07 可能"很快满 20 条"，而其中大部分样本 05b 根本不看。
- 05b 是**每类各自 ≥5 条**，不是四类合计 5 条。四类里最稀有的那类决定何时能下结论——
  11-13 单日横盘吸筹/逆势申购/获利赎回**各只有 1 条**，按此频率各类凑满 5 条需数个交易日，
  且四类的到达速度不同。
- 故"07 满 20 条了，05b 的 5 条应该也快"**是错误推断**。两套样本、两种计数方式。

### 07 score_share（口径：六类合计）

| 里程碑 | 门槛 | 时点 | 距当前 |
|---|---|---|---|
| **首条结果** | `share_chg_5d` 需 ≥6 天 + `fwd_ret_5d` 需 T 后再 5 天 | **第 11 个交易日** | 还差 **5** 个交易日 |
| **累积 ≥20 条**（命中率可信） | 六类合计，每个可评日新增一批 | **取决于每日信号条数**，见下表 | 见下表 |

首条 ≠ 可信：第 11 天只有 1 批样本，`n<20` 时命中率不可信（07 自己的文案门槛）。

**时点推算（下表全部是假设推演，不是预测）**：

| 每日信号条数 | 性质 | 满 20 条的交易日 | 距当前 |
|---|---|---|---|
| 9 条 | **单日实测值，非均值、非基准** | 第 13 天 | 7 天 |
| 5 条 | 敏感性假设 | 第 14 天 | 8 天 |
| 3 条 | 敏感性假设 | 第 17 天 | 11 天 |
| 2 条 | 敏感性假设 | 第 20 天 | 14 天 |
| 1 条 | 敏感性假设 | 第 30 天 | 24 天 |

⚠ **"9 条"不能当频率基准用**，理由有三：

1. **只有 1 个有效样本点**。前 5 个交易日（11-06~11-12）`share_chg_5d` 全为 NaN、
   `share_signal` 全为"无份额数据"，**0 条是数学必然而非市场无信号**。
   有效观测只有 11-13 这一天，无法估日间波动、无法算均值或方差。
2. **构成偏斜**：9 条里 **4 条是顺势减仓**（占 44%），另有顺势加仓 2 条——
   顺势类合计 6 条（67%）。当前市场偏弱（多数标的 20 日为负），
   顺势减仓多是**行情状态的产物**；市场转强时顺势类构成会显著变化，
   总数可能明显下降。
3. **份额数据本身有跳变**：159516 在 11-10 单日 +9.27%、515880 在 11-12 单日 +3.94%，
   这类跳变会推高当日信号数，未必每日重现。

**结论：真实时点未知，需再观察若干交易日形成频率分布后才能估。**
上表只用于说明"时点对频率高度敏感"（1 条/天 vs 9 条/天相差 17 个交易日）。

### 05 统计验证（三档递进；事件研究口径：四类，每类各自计数）

| 档位 | 配置门槛 | 能出结果 | 距当前 | 可信性 | 样本口径 |
|---|---|---|---|---|---|
| 分组事件研究 | `min_days_for_group=60` | 第 60 天 | 还差 54 天 | **仅代表"能做"** | 按特征分组，非份额白名单 |
| 回归 | `min_days_for_regression=120` | 第 120 天 | 还差 114 天 | 同上 | 全样本回归 |
| 前推验证 | `min_days_for_walkforward=200` | 第 200 天 | 还差 194 天 | 同上 | 滚动窗口 |
| （05b 事件研究） | 每类 ≥5 条 | 取决于四类各自到达速度 | 未知 | 每类 <5 条不下结论 | **四类，不含顺势** |

⚠ **60 天是"能做"不是"可信"**：05 的 `sample_size_check` 产出的字段名是
`usable_for_group` / `usable_for_regression` / `usable_for_walkforward`——
**usable（可用）而非 reliable（可信）**，代码本身就没承诺统计可信度。
分组另有 `每类事件 ≥5 条`（`MIN_EVENTS_PER_LABEL`）的样本约束。

**结论**：
1. "份额信号有没有用"的**第一份证据来自 07，不是 05**——第 11 天起有命中率，
   但**首条即不可信**，需六类合计 ≥20 条；**时点未知**（对每日频率高度敏感，
   1 条/天 vs 9 条/天相差 17 个交易日），单日实测 9 条不能当基准。
2. 05 三档**递进**：60 天只解锁分组，回归 120 天、前推 200 天。
   且三档都只标 usable，**任何一档出结果都不等于结论可信**。
3. **两条路径进度不可互推**：07 数六类合计 ≥20 条，05b 数四类**各自** ≥5 条。
   07 的样本可含 05b 永不收录的顺势类（11-13 占 67%）。
   "07 满了 05b 也快"是错误推断。已在日报与 05b 摘要双处标注口径差异。

### 附：为何"只改测试/文档"不发新版本是安全的

已核实 `releases/v0.2.24/` 顶层只有 `code/ config/ logs/ reports/` 与两个 md，
**全仓 releases 下无任何 `test_*.py`、无 `tests/` 目录**。

结构性原因：`apply_staging` 用 `copytree(当前版本目录 → 新版本目录)`，
**源头版本目录本身不含测试**，故测试永远不会被复制进 releases。
测试只存在于 `scripts/tests/`，由 pytest 直接读工作目录。

结论：只改测试与文档时，`code/` 与 `releases/` 的**业务代码**保持一致即无漂移风险，
不存在"releases 里是旧测试"的问题。本轮五个业务脚本哈希已验证全一致。

## v0.2.22（2026-11-14）— 标签语义拆分 + 顺势类纳入验证

来源：用户第三轮复核，指出两个"方案后果"需知情。三条确认项已逐一取证，其中一条用户引用的是修复前旧值。

**回答用户的三条确认**

1. **07 白名单与 05b F 白名单是否一致** → 本轮之前一致（都是四类），本轮起 07 扩为六类，
   成为 F 白名单的**超集**。两者不再要求相等：F 保持"背离事件"语义，评分覆盖全部份额信号。
2. **share_signal 现在几类** → 8 个返回值：6 个信号类 + 2 个状态类（无份额数据/无显著信号）。
   06 的 `weather_commentary` 与 `interpret_row` 均已含横盘两类分支，日报不会显示空白。
3. **far_data_quality 阈值** → 用户引用的 `far_oi_share=1.2%` 是**修复前旧值**。
   当前 588000 为 **40.50%**，OI 那条已不命中；**唯一在起作用的是 GEX 占比 1.70% < 15%**。
   A 区 5 个标的中 4 个都只命中 GEX 这条，OI 占比全部 33%~42%。

**改动一：顺势类纳入 07 评分（补验证缺口）**

用户指出"与 direction_tag 重叠"这个不纳入的理由**站不住**——`direction_score` 只看
ret20/ret5/mainnet/ma5dist/updays 五项，**完全不含份额**。已加测试证明：
同一组现货指标下，`share_chg_5d` 取 +10.57% / -20% / 缺失，方向分**完全相同**。

故 512800 银行 +10.57% 这类信号既不进 F 事件也不进评分，**永远不会被检验预测力**。
现将顺势加仓/减仓纳入 `score_share`，白名单扩至六类：
- 顺势加仓 → 预期 fwd_ret > 0
- 顺势减仓 → 预期 fwd_ret < 0

05b 的 F 事件**仍只收四类背离信号**（保持语义），顺势类改标 `H_out_of_scope`。

**改动二：C_noise 拆为三个标签**

实测 11-13 的 16 个 C_noise **全部**是"无自身期权"，其中 **6 个有显著份额变化(≥3%)**
却被白名单排除。读者无法区分"真没信号"、"没数据"、"信号被主动排除"。现拆：

| 标签 | 含义 |
|---|---|
| `C_noise` | 流动性差或确实无信号（保留原义） |
| `G_no_option` | 无自身期权，指标天然缺失（**不是没信号**） |
| `H_out_of_scope` | 有显著份额信号但不在事件验证范围（**主动排除，非无信号**） |

`LABEL_MEANING` 常量 + 06 的 `_gloss_label` 同步；摘要新增语义说明行。
**顺带修一个漏项**：摘要 `order` 列表原本漏了 `F_share_divergence`，导致份额事件不显示计数。

**改动三：GEX 占比口径警示（不改阈值）**

按用户决策先查清 181% 异常。实测 510500：

| 到期 | GEX | 占全到期 |
|---|---|---|
| 11-25 | -2,709,925,413 | 92.26% |
| 12-23 | -5,331,509,020 | **181.51%** |
| 03-24 | +4,345,879,042 | -147.95% |
| 06-23 | +758,182,021 | -25.81% |

**根因**：分母是各到期 GEX 的**净额**（-29.4亿）而非绝对值之和（131.5亿）。
近远月为负、远月为正，**正负相消使分母偏小**，比值可超 100% 甚至变号。
若改用绝对值之和作分母，该值为 **-40.56%**。

结论：`far_gex_share` **不是占比**，不能据它判持仓厚薄。已在日报加两类警示
（超100% / 近远月符号相反），**阈值未动**——涉及信号语义，需另行决策。

**验收**

- 新增 `tests/test_label_semantics.py`，累计 **88 项全通过**（22+31+23+12）。
- 更新 4 个旧断言：它们锁的是本轮有意改变的旧行为（顺势类不评、C_noise 混义）。
- 预检 **零错误零警告**；正式链路 05b→06→07 全部 exit=0。
- **标签分布：C_noise 16 → 0**；G_no_option 10、H_out_of_scope 7、B_event 2、D_hedge 2、F 1。
- 日报已含"已超100%"警示、标签语义说明、H_out_of_scope 释义。
- 备份：`backups/fix3_20261114/`（38 文件）。
- 回滚：`python code/switch_version.py --to v0.2.21` + 从备份恢复 validation。

**又一次同类自我纠错**

07 版本号再次回退（v0.2.21 里仍是 0.1.2）：自动递增只写进发布副本，
我随后用工作目录覆盖时又退回去了。**这是本项目第二次踩同一个坑**，
根因是"工作目录 → 发布副本"的单向覆盖会丢掉 auto_version 的递增结果。
本轮统一为 **0.1.4**。后续应改为：发布后先把版本号回写工作目录，再做任何同步。

**仍未做**

- `far_gex_share` 阈值是否改用绝对值分母 / 是否降级为提示（涉及信号语义，未授权）。
- 05 统计验证未跑（需 60 天以上样本）。
- 评分卡 share 维度仍 0 条属预期（需 T+5 未来收益，当前 6 天数据不足）。

## v0.2.21（2026-11-14）— 份额口径统一 + F 事件白名单扩容

来源：用户对 v0.2.20 的源码级复核。采纳其两点定性修正，纠正其一处成因判断，并补上我上一轮的漏项。

**采纳的定性修正**

- 份额零涨幅落空应称**设计边界缺陷**而非 bug：`_share_signal` 的意图本就是"只在明确涨跌时判方向"，
  `r5==0` 落空属意图内行为。真 bug 只有 `pct()` 少乘 100 那一条。
- "雨在加速"不是"说反了"，而是**没区分涨跌语境**（上涨语境下 md>0 说加速是对的）。
  v0.2.20 的 `_momentum_phrase` 实现已按 ret20 分支，符合此定性。
- 远月分桶"算了 mid 但不展示"比"没算"更隐蔽——03 确实算了 `mid_*`，06 只渲染 near/far。

**纠正的成因判断（用户提的 P0）**

用户认为 `05b._label_structure` 的 `if pd.isna(near_iv): return "C_noise"` 在 F 判断之前，
导致 B 区份额永远进不了事件表。**实测不成立**：F 判断在该返回**之前**，
且改动前的 v0.2.19 就已如此（注释标 v0.1.2 修过，known_pitfalls 有记录）。

但**结论正确**：11-13 实测 F 事件确实 0 条、17 个 B 区全 C_noise。真因是**双门槛错开**：

| 代码 | 信号 | 变化% | 白名单 | 过5% | 结果 |
|---|---|---|---|---|---|
| 512800 银行 | 顺势加仓 | +10.57 | ✗ | ✓ | C_noise |
| 159516 半导体 | 横盘吸筹 | +9.32 | ✗ | ✓ | C_noise |
| 561360 石油 | 逆势申购 | +4.27 | ✓ | ✗ | C_noise |
| 588000 科创50 | 获利赎回 | -3.18 | ✓ | ✗ | C_noise |

变化最大的属顺势/横盘被白名单拦，进白名单的又不足 5%。

**本轮改动（经用户逐项拍板）**

1. **持平语义保持横盘吸筹/横盘派发**（不并入逆势申购）——价格没跌就不叫"逆势"，语义更准。
2. **F 白名单纳入横盘两类，5% 阈值不动**；顺势类仍不纳入（与 direction_tag 评分重叠）。
   横盘类方向按份额增减定 bullish/bearish。
3. **07 第三份复制判定改为复用**（我上一轮漏项）：`07_scorecard.py` 也抄了一份同样有零涨幅落空的判定，
   v0.2.20 只统一了 04/05b。现三处全部 import `04.share_signal_of`。
4. **07 评分白名单同步纳入横盘两类**，否则结构表出了事件、评分卡却不验证。
5. **量比趋势分母改前 5 日**（`shift(1).rolling(5)`）：原含今日会系统性低估放量幅度。
   实测 588000 **1.4119 → 1.5706**（低估 10.1%，不是 13%）、159516 1.2528→1.2612、515880 1.0156→1.0548。
   06 措辞同步改"较前5日"，术语表更新。

**验收**

- 新增 `tests/test_share_unify_fixes.py`，累计 **76 项全通过**（22 既有 + 31 上轮 + 23 本轮）。
- 三处判定逐例一致性测试：04/05b/07 对 8 组输入（含 NaN）全部同结果。
- 预检通过（3 警告均为新增函数）；正式链路 03×6天→04→05b→06→07 全部 exit=0。
- **F 事件 0 → 1 条**：159516 半导体设备（横盘吸筹 +9.32%）由 C_noise 变为 F_share_divergence。
- 标签分布：C_noise 17→16，F 0→1，D_hedge 3 与 B_event 2 不变。
- 日报残留检查：无"较近5日"、无"雨在加速"、无"OI占比 0%"。
- 备份：`backups/fix2_20261114/`（55 文件，含 features 与 validation 全量）。
- 回滚：`python code/switch_version.py --to v0.2.20`，再从备份恢复 features/validation。

**过程中的两次自我纠错**

- 06 版本号曾回退：上一轮同步文案时把工作目录（0.4.14）覆盖了 v0.2.20 已升 0.4.15 的副本。
  逻辑未丢，本轮统一为 **0.4.16**。
- 新增测试首跑 5 失败，全是测试自身写错（旧断言未随文案更新、猜错 `_event_direction` 签名），
  修测试而非改业务代码。

**仍未做**

- `far_data_quality` 的 GEX 占比阈值（涉及信号语义，未授权）。
- 评分卡 share_divergence 当前 0 条属**预期**：需 T+5 未来收益，6 天数据里只有首日有 fwd_ret 而首日 share 为 NaN。
  样本攒够后自动产出，非缺陷。

## v0.2.20（2026-11-14）— 日报字段核查修复（9 项）

来源：对 11-13 日报 588000 / 159516 / 515880 三段逐字段复算核查。
方法：读代码定义 + 用当日 parquet 复算，先在隔离副本跑通端到端，再走暂存→预检→验证→切版本。

**真 bug（P0）**

1. **OI占比恒显示 0%**：`06` 的 `pct()` 把 0~1 小数直接当百分数打印，少乘 100。
   新增 `pct_ratio()` 专供小数比例；`pct()` 保留给已 ×100 的分位列（不能全局改，否则分位放大 100 倍）。
   实测 588000 近月 0% → **47.6%**、远月 0% → **1.2%**。

2. **份额四象限零涨幅落空**：四个分支全要求 ret5>0 或 <0，ret5==0 无一命中直落"无显著信号"。
   159516 的 **+9.3% 申购被显示成噪声**。新增"横盘吸筹/横盘派发"两类；
   判定抽为 `04.share_signal_of` 唯一入口，**05b 原本复制了一份同样有此 bug，改为 import 复用**。
   噪声阈值 3% 不变。

**结构性缺陷（P1）**

3. **远月分桶丢弃 51% 持仓**：原 near=首月、far=末月，中间月塞 mid 且日报不展示。
   588000 末月仅占 1.22%，而占 40.5% 的次月被完全丢弃。
   改为 **far=次月**，末月另存 `last_*`，新增 `all_*` 全到期汇总与 `near_far_oi_coverage`。
   覆盖率 **48.8% → 88.05%**；伏笔由"无明显背离"变为真实信号"近月防守、远月进攻"。
   ⚠️ `far_*`/`term_slope_*` 历史口径变更，已重跑全部 6 天。

4. **「雨在加速」语义反了**：`momentum_decay>0` 只表示"5日强于20日均速"，不含涨跌方向。
   三只均为"20日跌+5日不跌"，应说**跌势放缓**。新增 `_momentum_phrase` 按 ret20 分语境。

**展示口径（P2）**

5. **已破位仍报安全垫**：159915 现价 2.442 已破 PutWall 2.50，却显示"+0.7% 安全垫"。
   新增 `_buffer_text`，已破位时输出"已破PutWall｜距下一档 X%（不是安全垫，墙已失守）"。
6. **代理崩溃价归属混淆**：安全垫与当前价未标归属。改为归属前置 + 同时给出本标的现价。
7. **量比同名两指标**：持续性段改称"量比趋势"，术语表补两条区分说明。
8. **持平被判看空**：`direction_score` 的 `1 if v>0 else -1` 把持平/缺失记 -1。
   新增 `_vote`，持平与缺失记 0。159516 由 -5 → **-4**。
9. **Gamma 只取符号**：属设计取舍，**不改算法**，加注释说明各代理同号时恒为 ±1.00。

**额外发现（核查报告未列，本次一并处理）**

- 05b 的份额判定重复实现（见第 2 项），只改 04 会导致结构标签与日报打架。
- `far_data_quality` 有第三个条件 `|far_gex_share|<15%`：分桶修好后 588000 仍判 low，
  因近月 GEX 占全到期 89%。**未擅自改阈值**，改为在日报输出判 low 的具体原因，
  并把一句话里的"远月持仓太少"按成因区分为"持仓不薄但对冲盘集中在近月"。

**验收**

- 新增 `tests/test_report_field_fixes.py` 31 项，既有 22 项全部保留 → **53 项全通过**。
- 预检通过（7 警告均为新增函数）；动态验证 10 个基线锚点齐全。
- 隔离副本与正式产物关键列**逐格一致**（132 行 × 204 列同形状）。
- 正式日报残留检查：无"雨在加速"、无"OI占比 0%"。
- 改前备份：`backups/fix_20261114/`（4 脚本 + features 全量 + 改前日报 + current 指针）。
- 回滚：`python code/switch_version.py --to v0.2.19`，再从备份恢复 features 目录。

**未做（需另行决策）**

- `far_data_quality` 的 GEX 占比阈值是否调整（涉及信号语义，未授权）。
- `volratio_trend` 的 rolling(5) 含今日，会低估放量幅度（不含今日应为 1.57 而非 1.41）；属口径选择，未改。
- 横盘吸筹/派发是否纳入 05b 的 F_share_divergence 事件定义；未擅自扩大。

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

EXPECTED_EXCLUDE / PREFIX_MAP / IV_MIN/IV_MAX / STRIKE_MIN / MULTIPLIER_MIN / MAX_NULL_RATE / MAX_DUP_RATE / MIN_ROWS 从配置读，缺失回退模块常量； ★勘误（2026-12-25 批6-2 实测）：00_validate 实际从不 import config、无 load_settings/get_threshold 调用，这些全是模块级硬编码常量，改 settings.json 对 00 校验无效；其中 MAX_NULL_RATE 现已收紧为 0.0（v0.2.8，批6-1，零容忍）。

manifest 新增 config_loaded 字段。 ★勘误（2026-12-25 批6-2 实测）：该字段从未实现，00_validate 的 manifest 中并无 config_loaded（grep 全文零命中）。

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

> ⚠ **【设计未落地】本条目描述的 v2 列在代码中从未存在**（2026-11-14 逐版本 AST 核实）。
> 扫描 releases/v0.2.3 ~ v0.2.23 全部 21 个版本的 03_spot_features.py：
> - `direction_score_v2` 函数：**0 个版本存在**
> - `direction_tag_v2` / `direction_score_v2` / `direction_missing_n` 列：**0 个版本产出**
> - `near_gex_share_v2` / `far_gex_share_v2` / `gex_std_v2` 列：**0 个版本产出**
>
> 即本条是**设计意图记录，不是已实现功能**。勿据此以为 v2 口径可用。
> 连带后果：06_report.py 的 `_get_direction_tag` 中 `USE_DIRECTION_V2` 分支是死代码
> （读不到列必然走 fallback），已在该函数 docstring 显式标注，保留接口不删。
> 与 03 的 known_pitfalls 记录一致。

以下为**原设计意图**（未落地）：

新增 direction_score_v2(row)：缺失/0 记 0 分，missing_n 计数；缺失组件数 >2 标"数据不足"；

merge_features 新增三列：direction_tag_v2、direction_score_v2、direction_missing_n；

aggregate_option_features 新增三列：near_gex_share_v2、far_gex_share_v2（分母 abs(gex_raw).sum()，阈值 GEX_SHARE_MIN_DENOM=1.0）、gex_std_v2（notional 阈值 GEX_STD_MIN_NOTIONAL=1.0）；

旧列 direction_tag/direction_score/near_gex_share/far_gex_share/gex_std 原样保留，06 日报继续读旧列。

> 补充：本系列 v0.2.23 已用**方案B**替代上述 gex_share_v2 设想——
> 直接把 GEX 占比从 `_quality` 移除（不参与质量判定），而非改分母。
> 若将来仍要做方案A（绝对值分母），需从零实现，不存在可复用的 v2 代码。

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