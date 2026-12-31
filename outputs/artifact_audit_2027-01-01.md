# 🔍 产物入库审计 · 2027-01-01

> 扫描 170 个产出路径 / 166 个提交路径 / 37 个消费读取路径
> 🔴 高危（被读取且未提交）**0** ｜ 🟡 未提交 **45** ｜ ✅ 已提交 **125** ｜ ❔ 提交但未见生成 54 ｜ 🧬 陈旧副本 **0**

## 🟡 写而未提交（其余，多为研究/一次性产物）

| 产物 | 写出位置 |
|---|---|
| `_latest.json` | quant_scripts/param_contract_audit.py |
| `_latest.md` | quant_scripts/param_contract_audit.py |
| `beast_latest.json` | quant_scripts/beast_report.py |
| `changelog.md` | update_changelog.py |
| `em_concept_map.json` | quant_scripts/fetch_concepts.py |
| `em_industry.json` | quant_scripts/inbull_scan.py, quant_scripts/ladder_rsr.py, quant_scripts/lead_merged.py |
| `industry_list_ths.json` | quant_scripts/sector_rsline.py |
| `industry_map_l3.json` | quant_scripts/ladder_rsr.py, quant_scripts/sector_leaders.py, quant_scripts/yao_gu_pool.py |
| `industry_strength.md` | quant_scripts/industry_strength.py |
| `kline_{var}_{var}_{var}.json` | quant_scripts/fetch.py |
| `ladder_diff.csv` | quant_scripts/ladder_rsr.py |
| `ladder_diff.md` | quant_scripts/ladder_rsr.py |
| `snap0935_.csv` | quant_scripts/bt_snap0935.py |
| `snap0935_{var}.csv` | quant_scripts/snap0935.py |
| `strength_report.md` | quant_scripts/beast_strength.py |
| `sw_l1_industry.json` | quant_scripts/inbull_scan.py, quant_scripts/lead_merged.py |
| `ww_period_{var}_auto.csv` | quant_scripts/wuwei_scan_month.py |
| `ww_period_{var}_full.csv` | quant_scripts/wuwei_scan_month.py, quant_scripts/wuwei_v21_filter.py |
| `ww_period_{var}_v21.csv` | quant_scripts/wuwei_v21_filter.py |
| `ww_period_{var}_v21.md` | quant_scripts/wuwei_v21_filter.py |
| `一统天下_中线5分钟确认_latest.json` | quant_scripts/yitong_midline_confirm.py |
| `一统天下_中线5分钟确认_{var}.md` | quant_scripts/yitong_midline_confirm.py |
| `一统天下_仓位状态_{var}.md` | quant_scripts/yitong_position_track.py |
| `一统天下_短线确认_latest.json` | quant_scripts/yitong_short_confirm.py |
| `一统天下_短线确认_{var}.md` | quant_scripts/yitong_short_confirm.py |
| `一统天下_触发记录.csv` | quant_scripts/yitong_position_track.py |
| `一统天下中线扫描_latest.json` | quant_scripts/yitong_midline_confirm.py, quant_scripts/yitong_midline_scan.py, quant_scripts/yitong_position_track.py |
| `一统天下中线扫描_{var}.md` | quant_scripts/yitong_midline_scan.py |
| `三轨明细_yyyy-mm-dd.md` | quant_scripts/triple_track.py |
| `三轨明细_{var}.md` | quant_scripts/triple_track.py |
| `入牛时点_融合领先_{var}{var}.md` | quant_scripts/lead_merged.py |
| `入牛时点_融合领先{var}_latest.json` | quant_scripts/lead_merged.py |
| `入牛阈值漂移_{var}.md` | quant_scripts/inbull_threshold_monitor.py |
| `全市场一统扫描_{var}_{var}.json` | quant_scripts/plate_beauty_scan.py |
| `全市场一统扫描_{var}_{var}.md` | quant_scripts/plate_beauty_scan.py |
| `全市场一统扫描_{var}_{var}_摘要.md` | quant_scripts/plate_beauty_scan.py |
| `全市场一统扫描_周线_[0-9]-[0-9]-[0-9].json` | quant_scripts/yitong_position_track.py |
| `全市场一统扫描_周线_latest.json` | .github/workflows/plate_beauty_week.yml, quant_scripts/yitong_position_track.py |
| `拥挤度监控_{var}.json` | quant_scripts/crowding_watch.py |
| `拥挤度监控_{var}.md` | quant_scripts/crowding_watch.py |
| `权重提案_{var}.json` | quant_scripts/learn_weights.py |
| `板块美女度_{var}.md` | quant_scripts/plate_beauty_kpl.py |
| `涨停复盘_{var}.md` | quant_scripts/limitup_concept_rank.py |
| `猛兽体系报告_{var}.md` | quant_scripts/beast_report.py |
| `衔接_{var}.md` | quant_scripts/month_screen.py, quant_scripts/month_screen_period.py |

## ✅ 已提交

`123_2b_latest.json`, `ai_chokepoint_watch_{var}.json`, `all_mainboard.csv`, `attrib_latest.json`, `bench_880003.json`, `board_top_latest.json`, `caige_track.json`, `data_guard_audit_{var}.md`, `data_guard_{var}.md`, `env_history.json`, `env_latest.json`, `env_对照_latest.md`, `erp_history.json`, `erp_latest.json`, `fish_body_latest.json`, `hot_emotion_history.json`, `hot_emotion_latest.json`, `hot_emotion_{var}.md`, `htr_latest.json`, `htr_report.md`, `industry_rsr_ths.csv`, `industry_rsr_ths.md`, `industry_strength.csv`, `jingjia_auction.csv`, `jingjia_gxs_prev.json`, `jingjia_shape.csv`, `jingjia_signals.csv`, `kb_health_latest.json`, `kb_health_latest.md`, `kb_health_{var}.md`, `liangxue_latest.json`, `liangxue_minute_check_latest.json`, `liangxue_month_join_latest.json`, `limitup_history.json`, `longtou_pool.txt`, `market_regime_latest.json`, `market_regime_latest.md`, `market_timing.json`, `market_timing.md`, `market_width_latest.json`, `mode_aggregate_latest.json`, `month_screen_latest.json`, `monthly_macd_latest.json`, `panhou_lianghua.csv`, `param_contract_latest.json`, `pipeline_audit.json`, `pool_entries.csv`, `pool_{var}.json`, `premarket_judgment_.json`, `premarket_judgment_latest.json`, `premarket_judgment_{var}.json`, `price_base.csv`, `price_base_history.csv`, `qiankun_a_latest.json`, `quant_results_2.json`, `quant_results_latest.json`, `quant_results_{var}.json`, `reversal_perf_{var}.csv`, `reversal_pool_{var}.json`, `rsv_strength_latest.json`, `sector_component_em.json`, `sector_leaders_{var}.csv`, `sector_leaders_{var}.md`, `sector_rsline.csv`, `sector_rsline.md`, `snapshot_meta.json`, `strength_rsr_low.csv`, `strength_snapshot.csv`, `system_temp_history.json`, `top_signal_latest.json`, `wangzhe_breakout_latest.json`, `wangzhe_breakout_pool.json`, `wangzhe_signals.csv`, `wangzhe_stats.json`, `weekly_rsv_144.csv`, `weekly_rsv_144.md`, `xihu_breadth_history.json`, `xihu_breadth_latest.json`, `xihu_rsv_latest.json`, `xihu_turns_latest.json`, `xunmao_em.csv`, `xunmao_em.md`, `yao_pool.txt`, `yearline_breadth_history.json`, `yearline_breadth_latest.json`, `yitong_pool.txt`, `{var}.json`, `{var}_latest.json`, `{var}_{var}.csv`, `{var}_{var}.json`, `{var}_{var}.md`, `中期信号_latest.json`, `中期信号_{var}.md`, `乖离低买_latest.json`, `仲裁信号日志.csv`, `保命四法_latest.json`, `保命四法_持仓体检_{var}.md`, `信号仲裁_latest.json`, `入牛三重滤网_{var}.csv`, `入牛三重滤网_{var}.md`, `入牛时点_latest.json`, `入牛阈值漂移_latest.json`, `双弦观察池_latest.json`, `四维共振_chinext_kcb_latest.json`, `市场状态判定_{var}.md`, `归因_latest.md`, `情绪指标跟踪.json`, `情绪预判_latest.json`, `执行纪律_latest.json`, `断档分歧_latest.json`, `板块共振_latest.json`, `板块四口径_latest.json`, `板块四口径_{var}.md`, `消息面_latest.json`, `消息面_{var}.md`, `涨停明细_latest.json`, `涨停明细_{var}.md`, `涨停概念排行_latest.json`, `王者突破_{var}.md`, `竞价形态_{var}.md`, `竞价形态跟踪_{var}.md`, `竞价快报_{var}.md`, `竞价统计_{var}.md`, `组合风控_latest.json`, `鱼身报告_latest.md`

## ❔ 提交但未见脚本生成（手工或外部产物）

| 产物 | 提交于 |
|---|---|
| `ai_chokepoint_watch_latest.json` | quant_report.yml |
| `artifact_audit.json` | artifact_audit.yml |
| `artifact_audit_latest.md` | artifact_audit.yml |
| `artifact_audit_{var}.md` | artifact_audit.yml |
| `baoming_state.json` | quant_report.yml |
| `beast_pool_latest.json` | beast_pool.yml, quant_scan.yml |
| `beast_results.txt` | quant_scan.yml |
| `beast_results_{var}.md` | quant_scan.yml |
| `breadth_long_history.json` | breadth_long.yml |
| `breadth_long_latest.json` | breadth_long.yml, quant_scan.yml |
| `caige_articles` | wangzhe_track.yml(via wangzhe_commit.py) |
| `caige_pool.txt` | quant_report.yml |
| `cross_source_latest.json` | selfcheck_daily.yml |
| `cross_source_latest.md` | selfcheck_daily.yml |
| `dragon_pool.txt` | quant_report.yml |
| `execution_cards_latest.json` | quant_report.yml |
| `glm_brief_review_{var}.md` | quant_report.yml |
| `glm_brief_{var}.md` | premarket_report.yml |
| `hot_emotion_latest.md` | quant_scan.yml |
| `ima_cred_last_ok.json` | quant_scan.yml |
| `industry_rsr_self.csv` | quant_scan.yml |
| `market_style_latest.json` | quant_report.yml |
| `param_contract_latest.md` | selfcheck_daily.yml |
| `perf_ledger.csv` | quant_report.yml |
| `pipeline_audit_latest.json` | selfcheck_daily.yml |
| `pool_quality.json` | quant_report.yml |
| `regime_history.csv` | pool_winrate_biweekly.yml |
| `reversal_perf_day.csv` | quant_report.yml, reversal_rescan.yml |
| `reversal_perf_month.csv` | reversal_rescan.yml |
| `reversal_perf_week.csv` | quant_report.yml, reversal_rescan.yml |
| `reversal_pool_day.json` | quant_report.yml, reversal_rescan.yml |
| `reversal_pool_month.json` | reversal_rescan.yml |
| `reversal_pool_week.json` | quant_report.yml, reversal_rescan.yml |
| `silent_failure_audit.json` | selfcheck_daily.yml |
| `silent_failure_latest.md` | selfcheck_daily.yml |
| `step_timing_baseline.json` | selfcheck_daily.yml |
| `一统天下建仓区股池_latest.json` | quant_report.yml, quant_scan.yml |
| `一统天下建仓区股池_latest.md` | quant_scan.yml |
| `入牛时点扫描_{var}.md` | inbull_scan.yml, quant_report.yml |
| `反转数值周线跟踪_$d.md` | reversal_rescan.yml |
| `反转数值日线信号_$d.md` | reversal_rescan.yml |
| `反转数值月线跟踪_$d.md` | reversal_rescan.yml |
| `四态胜率_{var}.md` | quant_report.yml |
| `四维共振_latest.json` | quant_report.yml, quant_scan.yml |
| `复盘报告_{var}.md` | quant_report.yml |
| `妖股池_{var}.json` | yao_gu_pool.yml |
| `妖股池_{var}.md` | yao_gu_pool.yml |
| `涨停型王者_成功率报告` | wangzhe_track.yml(via wangzhe_commit.py) |
| `猛兽本月股池_{var}.md` | quant_report.yml |
| `猛兽突破池_{var}.md` | beast_pool.yml |
| `猛兽股池_{var}.md` | quant_report.yml |
| `盘前市场报告_{var}.md` | premarket_report.yml |
| `西湖rsv全市场_{var}.md` | quant_scan.yml |
| `资金快照_{var}.csv` | quant_scan.yml |

## 🧬 多副本新鲜度（同名产物：仓库根 vs outputs/）

| 产物 | 根日期 | outputs日期 | 判定 |
|---|---|---|---|
| `limitup_history.json` | 2026-11-30 | 2026-11-30 | 同步 |
| `sector_component_em.json` | 2026-12-31 | 2026-12-31 | 同步 |
| `xihu_breadth_history.json` | 2024-06-11 | 2024-06-11 | 同步 |
