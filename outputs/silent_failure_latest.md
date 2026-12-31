# 🔍 体系自检元审计 · 2027-01-01

> 扫描 36 个 workflow ｜ 待审风险项 **126** ｜ 🔴高危 **0** ｜ 🟢受控捕获 **50** ｜ 🟢设计性豁免 **58**（以上 🟢 不计入风险项）

> 口径：本审计扫的是**写法层面**「失败会被吞且无法被人看到」的风险面，不是运行日志。
> 是否真的发生过静默失败，由 `artifact_audit`（产物三方对账）/ `pipeline_audit`（run 状态）
> / `kb_health_check`（KB 反查）+ 各 workflow 产物契约自检四道**事后**校验兜底。

## 🟡中危·吞错误（112）

- artifact_audit.yml :: 提交审计报告 (L84) — 命中 2>/dev/null（屏蔽 stderr）, set +e, || true
- beast_pool.yml :: 准备候选池 (L71) — 命中 2>/dev/null（屏蔽 stderr）, || true
- breadth_long.yml :: 广度长历史回补（均线占比族 + 新高新低） (L74) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- bt_cycle.yml :: 回测周期回归（数据体检 + 基准 + 候选复核） (L33) — 命中 continue-on-error: true, set +e
- bt_cycle.yml :: 提交回测报告 (L51) — 命中 2>/dev/null（屏蔽 stderr）, set +e
- duowei_fish.yml :: 生成沪深主板清单（失败回退仓库缓存） (L77) — 命中 continue-on-error: true, || echo（吞错误）
- duowei_fish.yml :: 动态生成鱼身股票池（近20日日均成交额排名前300） (L93) — 命中 continue-on-error: true, set +e
- duowei_fish.yml :: 提交产物到仓库 (L177) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- evidence_review.yml :: 生成 evidence 复核工作单 (L29) — 命中 || echo（吞错误）, || true
- evidence_review.yml :: 提交工作单到仓库（outputs/） (L41) — 命中 continue-on-error: true
- evidence_review.yml :: 回测周期回归（月度，report-only 不改代码） (L73) — 命中 continue-on-error: true, set +e
- inbull_scan.yml :: 入牛时点扫描 + 上传知识库 + 推送 + 提交 (L50) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- inbull_threshold_monitor.yml :: 季度复算 + 漂移对比 + 上传知识库 + 推送 + 提交 (L35) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- inbull_triple.yml :: 入牛三周期扫描 + 上传 + 推送 + 提交 (L49) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- jingjia_path.yml :: 提交采样 / 形态表 / 报告 (L66) — 命中 || true
- jingjia_path.yml :: 上传《竞价形态》到知识库「报告/竞价」 (L78) — 命中 continue-on-error: true, || echo（吞错误）
- jingjia_path.yml :: 上传《竞价形态跟踪》到知识库「报告/竞价」 (L95) — 命中 continue-on-error: true, || echo（吞错误）
- jingjia_track.yml :: 上传《竞价统计》到知识库「报告/竞价」（快报已并入统计，只传一份） (L142) — 命中 continue-on-error: true, || echo（吞错误）
- lead_merged.yml :: 判断是否本月最后一个交易日 (L54) — 命中 continue-on-error: true
- lead_merged.yml :: 融合扫描·日频（32大类×领先个股 / 细分候选 / 入牛个股） (L59) — 命中 continue-on-error: true
- lead_merged.yml :: 上传知识库（日频） (L66) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- lead_merged.yml :: 融合扫描·月末正式版（只用已收完的月） (L81) — 命中 continue-on-error: true
- lead_merged.yml :: 上传知识库（月末正式版） (L88) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- lead_merged.yml :: 提交产物入库 (L101) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- plate_beauty_day.yml :: 全市场日线扫描（一统天下波段买点→日线底分型→板块美女度→批数） (L55) — 命中 continue-on-error: true
- plate_beauty_day.yml :: 上传知识库（报告·全盘量化） (L63) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- plate_beauty_day.yml :: 微信推送摘要（精简版，PushPlus 2万字上限） (L79) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || true
- plate_beauty_day.yml :: 提交产物 (L96) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- plate_beauty_week.yml :: 判断是否本周最后一个交易日 (L37) — 命中 continue-on-error: true
- plate_beauty_week.yml :: 全市场周线扫描（一统天下波段买点→周线底分型→板块美女度→批数） (L60) — 命中 continue-on-error: true
- plate_beauty_week.yml :: 写 latest 快照（供股池提取器读） (L68) — 命中 2>/dev/null（屏蔽 stderr）
- plate_beauty_week.yml :: 上传知识库（报告·全盘量化） (L79) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- plate_beauty_week.yml :: 微信推送摘要（精简版，PushPlus 2万字上限） (L95) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || true
- plate_beauty_week.yml :: 提交产物 (L112) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）
- pool_winrate_biweekly.yml :: 提交总览到仓库 (L79) — 命中 continue-on-error: true, || echo（吞错误）
- pool_winrate_biweekly.yml :: 上传知识库「报告 / 全盘量化」 (L94) — 命中 continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 猛兽本月股池同步（主池/观察池分层 + 剔除不符合） (L161) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 双弦每日报告+月度股池同步（收编sx2单一出口） (L176) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 才哥战法股池扫描+跟踪（四战法独立股池） (L200) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 龙头战法池扫描（dragon_leader·100分五维） (L226) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 妖股发现与跟踪池（启动入池+出货预警推送） (L271) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 龙头定位扫描（连板梯队+见顶五维预警） (L290) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 市场风格轴扫描（机构主导 vs 游资主导 + 猛兽双模式交叉验证） (L307) — 命中 continue-on-error: true
- quant_report.yml :: 四维共振评分（复用上游 quant_scan 产物，缺失则本地补跑兜底） (L314) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）
- quant_report.yml :: 全系统信号仲裁（统一出口·今日操作清单） (L335) — 命中 continue-on-error: true
- quant_report.yml :: 宁静AI卡位每日观察清单 (L340) — 命中 continue-on-error: true, || true
- quant_report.yml :: 创业板/科创四维补充扫描（代表性补充通道） (L348) — 命中 continue-on-error: true
- quant_report.yml :: 持仓组合风控（portfolio_risk） (L378) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_report.yml :: 实盘执行纪律报告（trade_journal） (L388) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_report.yml :: 个股执行卡生成（持仓 + 当日信号仲裁候选） (L396) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 🛡️ 保命四法 · 持仓纪律体检 (L405) — 命中 continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 入牛时点扫描（板块入牛/个股入牛·月线5线） (L437) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）
- quant_report.yml :: 股池守护（数据源故障则不覆盖历史股池） (L499) — 命中 continue-on-error: true
- quant_report.yml :: 🌡️ 环境唯一化引擎补跑（盘后链路末尾·消除子分滞后） (L531) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）, || true
- quant_report.yml :: env 对照三系统温度（观察期） (L709) — 命中 continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 资金四态胜率（抢筹/进场/控盘/观望） (L723) — 命中 continue-on-error: true, || echo（吞错误）, || true
- quant_report.yml :: 反转数值周线信号上传推送 (L776) — 命中 continue-on-error: true, || true
- quant_report.yml :: 涨停复盘上传 (L802) — 命中 continue-on-error: true, || echo（吞错误）
- quant_report.yml :: 生成三轨看板（趋势/情绪/资金） (L940) — 命中 continue-on-error: true
- quant_report.yml :: 提交三轨看板产物 (L944) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e
- quant_report.yml :: 上传三轨看板到知识库（报告/全盘量化·明细+看板图+决策图） (L961) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_scan.yml :: 生成沪深主板清单（失败回退缓存 all_mainboard.csv，不阻断） (L78) — 命中 continue-on-error: true, || echo（吞错误）
- quant_scan.yml :: IMA 凭证早期预检（失效立即微信告警，不阻断扫描） (L86) — 命中 continue-on-error: true, || true
- quant_scan.yml :: 全量量化扫描（盘后量化） (L147) — 命中 || echo（吞错误）
- quant_scan.yml :: 市场情绪状态与次日预判（emotion_forecast） (L193) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 年线广度扫描（站上年线个股占比） (L201) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 股债性价比 ERP（沪深300近似/全A） (L209) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- quant_scan.yml :: 断档分歧板块择时信号 (L231) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || true
- quant_scan.yml :: 123/2B/ABC反转信号扫描 (L256) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 西湖-RSV 多周期相对强度扫描（全市场） (L264) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 月线MACD监控 (L275) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || true
- quant_scan.yml :: 市场见顶五维监测（top_signal） (L282) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 量学扫描（黑马王子体系，与曾星智月线闸门同级） (L291) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 量学×月线联合输出（月线多头∩量学PASS） (L299) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 量学PASS分时量波验证（人线偏离检测） (L307) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 分时强度分析（信号股分时MACD） (L315) — 命中 continue-on-error: true
- quant_scan.yml :: 板块资金共振（本地复算·无外部依赖） (L320) — 命中 continue-on-error: true
- quant_scan.yml :: 全市场强度快照（RSR / RSVA / 趋势模板） (L329) — 命中 continue-on-error: true
- quant_scan.yml :: 池内寻锚（MAO · 东财扣非） (L335) — 命中 continue-on-error: true
- quant_scan.yml :: RSV相对强度扫描 (L344) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true
- quant_scan.yml :: 行业RSR（指数口径） (L352) — 命中 continue-on-error: true
- quant_scan.yml :: 板块领涨集群（RPS95集群 + 个股买点标签） (L358) — 命中 continue-on-error: true
- quant_scan.yml :: 板块RSLine（行业相对强度比值线） (L369) — 命中 continue-on-error: true
- quant_scan.yml :: 中期信号（日线EMA20 + 周线四周新高/10周线 + 主流热点） (L377) — 命中 continue-on-error: true
- quant_scan.yml :: HTR 情绪（TR 广度 HTR10/20/40） (L383) — 命中 continue-on-error: true
- quant_scan.yml :: 四维共振评分（政策/资金/筹码/关联方四维证据链） (L411) — 命中 continue-on-error: true
- reversal_rescan.yml :: 反转数值三周期重算 + 上传知识库 + 推送 + 提交 (L33) — 命中 set +e, || echo（吞错误）
- snap0935.yml :: 采集 09:35 全市场快照 (L60) — 命中 continue-on-error: true
- snap0935.yml :: 提交快照 (L69) — 命中 || echo（吞错误）
- triple_track.yml :: 安装中文字体 (L71) — 命中 || true
- triple_track.yml :: 提交产物 (L91) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e
- triple_track.yml :: 上传知识库（报告/全盘量化） (L108) — 命中 continue-on-error: true, || echo（吞错误）
- wangzhe_track.yml :: 涨停王者·合格标的漏斗 (L87) — 命中 continue-on-error: true
- wangzhe_track.yml :: 合格标的上传知识库 + 推送 (L92) — 命中 continue-on-error: true, || echo（吞错误）
- wangzhe_track.yml :: 才哥公众号文章跟踪 (L111) — 命中 continue-on-error: true
- weekly_rsv.yml :: 提交产物 (L31) — 命中 || true
- weekly_rsv.yml :: 上传知识库（报告·全盘量化） (L38) — 命中 continue-on-error: true, || true
- weight_learn.yml :: 推送月度提案报告 (L65) — 命中 continue-on-error: true, || echo（吞错误）
- weight_learn.yml :: 上传提案到知识库「报告/指标存档」 (L79) — 命中 continue-on-error: true, || echo（吞错误）
- weight_learn.yml :: ② 权重改进回验（到期项） (L98) — 命中 continue-on-error: true
- weight_learn.yml :: 推送回验报告 (L109) — 命中 continue-on-error: true, || echo（吞错误）
- weight_learn.yml :: 提交提案 + 回验产物 + 台账 (L119) — 命中 set +e
- wuwei_monthly.yml :: 上传精选池到「武威」知识库 (L124) — 命中 continue-on-error: true, || echo（吞错误）
- wuwei_monthly.yml :: 提交产物 (L133) — 命中 continue-on-error: true, || echo（吞错误）
- yao_gu_pool.yml :: 准备主板清单 (L73) — 命中 || echo（吞错误）
- yao_gu_pool.yml :: 上传知识库（报告·全盘量化） (L89) — 命中 continue-on-error: true, || echo（吞错误）
- yitong_midline.yml :: 全市场扫描（中线极品底→底分型→站上MA5 ｜ 长线周线波段买点→底分型→30分钟） (L59) — 命中 continue-on-error: true
- yitong_midline.yml :: 仓位状态机（分层仓位模型 v1.1 · 落库 · 2026-12-21） (L66) — 命中 continue-on-error: true, || echo（吞错误）
- yitong_midline.yml :: 中线 5 分钟确认（极品底 → 5分钟 扣扳机 · 每批3万/3批9万） (L73) — 命中 continue-on-error: true, || echo（吞错误）
- yitong_midline.yml :: 短线档确认（30分钟指导 → 1分钟操作 · 每批3万/2批6万） (L80) — 命中 continue-on-error: true, || echo（吞错误）
- yitong_midline.yml :: 上传知识库（报告·全盘量化） (L88) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）
- yitong_midline.yml :: 提交产物（md + latest json） (L116) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）

## 🟡中危·依赖外部 cron（14）

- artifact_audit.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- beast_pool.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- bt_cycle.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- evidence_review.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- guard_selfcheck.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- intraday_monitor.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- market_regime.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- premarket_report.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- reversal_rescan.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- selfcheck_daily.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- triple_track.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- wangzhe_track.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- weight_learn.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆
- yao_gu_pool.yml :: on: 段 — 原生 cron 已停用，仅靠外部 cron-job.org dispatch → 外部配置丢失即静默停摆

## 🟢信息·设计性豁免（58）

- artifact_audit.yml :: 判断是否交易日 (L34) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- artifact_audit.yml :: 🧪 产物契约自检（当日·artifact_audit） (L101) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- beast_pool.yml :: 判断是否交易日 (L34) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- beast_pool.yml :: 🧪 产物契约自检（当日·beast_pool） (L104) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- breadth_long.yml :: 产物契约自检 (L85) — 命中 || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- bt_cycle.yml :: 🧪 产物契约自检（当日·bt_cycle） (L80) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- duowei_fish.yml :: 判断是否交易日 (L38) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- duowei_fish.yml :: 🧪 产物契约自检（当日·duowei_fish） (L194) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- emotion_backtest_monthly.yml :: 🧪 产物契约自检（当日·emotion_backtest_monthly） (L84) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- guard_selfcheck.yml :: 判断是否交易日 (L31) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- guard_selfcheck.yml :: IMA 凭证预检（失效/疑似过期立即微信告警） (L50) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- guard_selfcheck.yml :: 上传自检报告到盘后量化文件夹（供查阅） (L62) — 命中 continue-on-error: true, || echo（吞错误）；自检类步骤，rc 由「异常告警到微信」汇总推送
- inbull_scan.yml :: 判断是否交易日 (L31) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- inbull_scan.yml :: 🧪 产物契约自检（当日·inbull_scan） (L69) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- inbull_threshold_monitor.yml :: 🧪 产物契约自检（当日·inbull_threshold_monitor） (L55) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- inbull_triple.yml :: 判断是否交易日 (L28) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- intraday_monitor.yml :: 判断是否交易日 (L32) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- jingjia_path.yml :: 判断是否交易日 (L34) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- jingjia_track.yml :: 判断是否交易日 (L37) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- jingjia_track.yml :: 🧪 产物契约自检（当日·jingjia_track） (L162) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- lead_merged.yml :: 判断是否交易日 (L31) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- market_regime.yml :: 判断是否交易日 (L36) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- market_regime.yml :: 🧪 产物契约自检（当日·market_regime） (L112) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- plate_beauty_day.yml :: 判断是否交易日 (L32) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- plate_beauty_week.yml :: 判断是否交易日 (L33) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- pool_winrate_biweekly.yml :: 判断是否交易日 (L40) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- pool_winrate_biweekly.yml :: 🧪 产物契约自检（当日·pool_winrate_biweekly） (L111) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- premarket_report.yml :: 判断是否交易日 (L44) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- premarket_report.yml :: 🧪 产物契约自检（当日·premarket_report） (L111) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- probe_em.yml :: 东财板块接口参数探测（找可用 fs/ 端点） (L21) — 命中 continue-on-error: true；探针/手动工具，不进产物链路
- probe_em.yml :: 同花顺页面数据内容验证（防hexin-v反爬空表） (L25) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）；探针/手动工具，不进产物链路
- probe_em.yml :: 同花顺板块页结构验证（行业列表+成分页） (L39) — 命中 2>/dev/null（屏蔽 stderr）；探针/手动工具，不进产物链路
- probe_em.yml :: 东财板块成分拉取（行业+概念，覆盖全市场含次新） (L79) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）, || true；探针/手动工具，不进产物链路
- probe_em.yml :: 提交东财板块映射到仓库 (L85) — 命中 continue-on-error: true；探针/手动工具，不进产物链路
- quant_report.yml :: 判断是否交易日 (L32) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- quant_report.yml :: 🧪 产物契约自检（当日·quant_report） (L984) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- quant_scan.yml :: 判断是否交易日 (L35) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- quant_scan.yml :: 猛兽体系报告（结构化·生成/上传/设为不可查看） (L450) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- quant_scan.yml :: 🧪 产物契约自检（当日·quant_scan） (L546) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: 判断是否交易日 (L37) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ① 数据源交叉验证（westock × 东财 × 腾讯） (L66) — 命中 continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ② 静默失败元审计（扫 workflow 自身的假绿风险） (L78) — 命中 continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ③ 流水线自愈巡检（run状态/步骤耗时/产物新鲜度/脚本异常） (L90) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ④ 参数契约审计（workflow 传参 vs 脚本识别） (L105) — 命中 continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ⑤ 归因分析（只建议·不自动改） (L117) — 命中 continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: ⑥ 知识库上传健康检查（复盘/盘前/全盘量化是否真的进了 KB） (L130) — 命中 continue-on-error: true, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: 提交自检产物到仓库 (L146) — 命中 2>/dev/null（屏蔽 stderr）, set +e；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: 上传自检报告到盘后量化文件夹 (L191) — 命中 continue-on-error: true, || echo（吞错误）；自检类步骤，rc 由「异常告警到微信」汇总推送
- selfcheck_daily.yml :: 🧪 产物契约自检（当日·selfcheck_daily） (L210) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- snap0935.yml :: 判断是否交易日 (L41) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- triple_track.yml :: 判断是否交易日 (L37) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- wangzhe_track.yml :: 判断是否交易日 (L36) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- wangzhe_track.yml :: 🧪 产物契约自检（当日·wangzhe_track） (L121) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- weight_learn.yml :: 🧪 产物契约自检（当日·weight_learn） (L137) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- yao_gu_pool.yml :: 判断是否交易日 (L30) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- yao_gu_pool.yml :: 🧪 产物契约自检（当日·yao_gu_pool） (L124) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送
- yitong_midline.yml :: 判断是否交易日 (L36) — 命中 continue-on-error: true；自检类步骤，rc 由「异常告警到微信」汇总推送
- yitong_midline.yml :: 产物契约自检（当日·yitong_midline） (L126) — 命中 continue-on-error: true, || true；自检类步骤，rc 由「异常告警到微信」汇总推送

## 🟢信息·受控捕获（50）

- artifact_audit.yml :: 运行产物入库审计 (L62) — 命中 2>/dev/null（屏蔽 stderr）, set +e, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- beast_pool.yml :: 提交产物 (L87) — 命中 set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- duowei_fish.yml :: 校验股票池 (L113) — 命中 2>/dev/null（屏蔽 stderr）, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- duowei_fish.yml :: 上传鱼身报告到「多维量化→多维度」文件夹 (L138) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- emotion_backtest_monthly.yml :: 运行回测（120 交易日） (L48) — 命中 || echo（吞错误）；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- emotion_backtest_monthly.yml :: 提交报告 (L63) — 命中 2>/dev/null（屏蔽 stderr）, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- evidence_review.yml :: PushPlus 推送复核提醒（含待复核/过期统计） (L90) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- evidence_review.yml :: 触发月度回测周期（bt_cycle） (L114) — 命中 continue-on-error: true, || true；但步骤内已有告警通道（::error::），失败对人可见
- jingjia_track.yml :: ✅ 校验完整统计产物（full 模式必须有当日报告） (L123) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- lead_merged.yml :: 异常告警 (L115) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- market_regime.yml :: 提交判定结果到仓库 (L68) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- month_screen.yml :: 衔接月线扫描 + 上传知识库 + 提交产物 (L77) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）；但步骤内已有告警通道（::error::），失败对人可见
- month_screen.yml :: 产物校验 (L103) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true；但步骤内已有告警通道（::error::），失败对人可见
- plate_beauty_day.yml :: 异常告警 (L105) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- plate_beauty_week.yml :: 异常告警 (L121) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- premarket_report.yml :: 生成盘前市场报告 (L74) — 命中 || echo（吞错误）；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- premarket_report.yml :: 提交盘前预判到仓库（供复盘报告真实验证） (L87) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 安装中文字体（Noto Sans SC · 免 apt） (L88) — 命中 || true；但步骤内已有告警通道（::error::），失败对人可见
- quant_report.yml :: 数据源连通性预检 + 股池备份 (L125) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 上游扫描结果检查（失败则告警退出） (L151) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 一统天下建仓区股池扫描+跟踪（多周期共振） (L243) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 生成并上传股池标的跟踪报告（三阶漏斗） (L358) — 命中 continue-on-error: true, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 乖离低买扫描（一统天下·跌破MA5>7%） (L420) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 市场状态判定（三级别力量·内联刷新） (L471) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 盘后数据健康审计（产物可信度） (L511) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 提交报告产物到仓库（供盘前报告引用） (L551) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 自动生成复盘报告并上传 (L593) — 命中 continue-on-error: true, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 股池入池快照（OOS 数据维护） (L747) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 王者突破选股·跟踪池更新 (L821) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 体系自检 — 健康评分 / 市场状态 / 异常检测 (L869) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 推送自检报告到微信 (L887) — 命中 continue-on-error: true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_report.yml :: 🩺 知识库上传健康检查（当日·核对报告是否真的进库） (L912) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 板块成分映射（东财·runner 可达） (L126) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 市场宽度扫描（全主板涨跌家数分布） (L159) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 热点情绪扫描（hot_emotion 连板梯队+情绪温度） (L169) — 命中 2>/dev/null（屏蔽 stderr）, set +e, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 西湖广度扫描（下雨图：强势股/第二阶段/新高/新低） (L218) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 涨停概念排行（涨停股×概念聚合，热点概念排序） (L240) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 一统天下多周期扫描（建仓区+月线反转+RSV50三线强度） (L397) — 命中 continue-on-error: true, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 上传三系统报告（鱼身 md / 猛兽 txt；JSON 已停传） (L417) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 上传全盘量化报告到全盘量化文件夹 (L479) — 命中 || true；但步骤内已有告警通道（::error::），失败对人可见
- quant_scan.yml :: 扫描产物可信度审计 (L511) — 命中 continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 环境唯一化引擎（env 温度 → 仓位总闸） (L527) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || echo（吞错误）, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 提交扫描产物到仓库（供盘前引用/报告workflow读取） (L555) — 命中 2>/dev/null（屏蔽 stderr）, continue-on-error: true, set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 关键扫描产物检查（缺失即告警） (L628) — 命中 continue-on-error: true, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- quant_scan.yml :: 扫描链路失败告警（job 级兜底） (L655) — 命中 continue-on-error: true, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- reversal_rescan.yml :: 产物校验 (L61) — 命中 continue-on-error: true；但步骤内已有告警通道（::error::），失败对人可见
- selfcheck_daily.yml :: 异常告警到微信 (L169) — 命中 2>/dev/null（屏蔽 stderr）, || echo（吞错误）；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- wuwei_monthly.yml :: 产物校验 (L145) — 命中 continue-on-error: true；但步骤内已有告警通道（::error::），失败对人可见
- yao_gu_pool.yml :: 提交产物 (L105) — 命中 set +e, || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见
- yitong_midline.yml :: 异常告警 (L134) — 命中 || true；但步骤内已有告警通道（pushplus/--alert），失败对人可见

## 🟢信息·非关键前置（14）

- beast_pool.yml :: 预热 westock 数据包 (L66) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- duowei_fish.yml :: 预热westock数据包 (L85) — 命中 continue-on-error: true, || true；前置步骤失败会在下游取数/扫描步显性暴露
- emotion_backtest_monthly.yml :: 预热 westock 数据包 (L39) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- inbull_scan.yml :: 安装依赖（pandas + westock CLI 免npx） (L46) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- inbull_threshold_monitor.yml :: 安装依赖（pandas + westock CLI 免npx 备用） (L31) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- inbull_triple.yml :: 安装依赖 (L45) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- pool_winrate_biweekly.yml :: 安装依赖 + 全局 westock（免 npx 加速） (L66) — 命中 || echo（吞错误）；前置步骤失败会在下游取数/扫描步显性暴露
- quant_scan.yml :: 预热westock数据包 (L96) — 命中 set +e, || true；前置步骤失败会在下游取数/扫描步显性暴露
- reversal_rescan.yml :: 安装依赖 (L28) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- selfcheck_daily.yml :: 预热 westock 数据包（避免首个 kl 调用冷启动失败） (L61) — 命中 || echo（吞错误）；前置步骤失败会在下游取数/扫描步显性暴露
- wangzhe_track.yml :: 安装 westock 取数 CLI（免 npx） (L63) — 命中 continue-on-error: true；前置步骤失败会在下游取数/扫描步显性暴露
- weight_learn.yml :: 预热 westock 数据包 (L57) — 命中 continue-on-error: true, || echo（吞错误）；前置步骤失败会在下游取数/扫描步显性暴露
- yao_gu_pool.yml :: 安装依赖 (L63) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露
- yao_gu_pool.yml :: 预热 westock (L69) — 命中 || true；前置步骤失败会在下游取数/扫描步显性暴露

## 各 workflow 静默失败热点

| workflow | 待审风险 | 高危 | 🟢信息 |
|---|---|---|---|
| artifact_audit.yml | 2 | — | 3 |
| beast_pool.yml | 2 | — | 4 |
| breadth_long.yml | 1 | — | 1 |
| bt_cycle.yml | 3 | — | 1 |
| duowei_fish.yml | 3 | — | 5 |
| emotion_backtest_monthly.yml | 0 | — | 4 |
| evidence_review.yml | 4 | — | 2 |
| guard_selfcheck.yml | 1 | — | 3 |
| inbull_scan.yml | 1 | — | 3 |
| inbull_threshold_monitor.yml | 1 | — | 2 |
| inbull_triple.yml | 1 | — | 2 |
| intraday_monitor.yml | 1 | — | 1 |
| jingjia_path.yml | 3 | — | 1 |
| jingjia_track.yml | 1 | — | 3 |
| lead_merged.yml | 6 | — | 2 |
| market_regime.yml | 1 | — | 3 |
| month_screen.yml | 0 | — | 2 |
| plate_beauty_day.yml | 4 | — | 2 |
| plate_beauty_week.yml | 6 | — | 2 |
| pool_winrate_biweekly.yml | 2 | — | 3 |
| premarket_report.yml | 1 | — | 4 |
| probe_em.yml | 0 | — | 5 |
| probe_kpl.yml | 0 | — | — |
| probe_search.yml | 0 | — | — |
| quant_report.yml | 25 | — | 17 |
| quant_scan.yml | 25 | — | 17 |
| reversal_rescan.yml | 2 | — | 2 |
| selfcheck_daily.yml | 1 | — | 12 |
| snap0935.yml | 2 | — | 1 |
| triple_track.yml | 4 | — | 1 |
| wangzhe_track.yml | 4 | — | 3 |
| weekly_rsv.yml | 2 | — | — |
| weight_learn.yml | 6 | — | 2 |
| wuwei_monthly.yml | 2 | — | 1 |
| yao_gu_pool.yml | 3 | — | 5 |
| yitong_midline.yml | 6 | — | 3 |
