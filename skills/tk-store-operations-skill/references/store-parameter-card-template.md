# 店铺参数卡模板

此模板用于固定全店分池、Top 10 排序、广告去留和执行实验的店铺参数。分析开始前必须选定一个已生效版本；参数缺失、过期或导出 schema 不匹配时，停止输出最终排名。

## 治理规则

- 一份参数卡只适用于一个 `store_id`、站点、币种和时间口径组合。
- 每次更新生成新版本；历史分析继续引用当时使用的版本，不能回写覆盖。
- `approved_by`、`effective_at`、`review_at` 和 `parameter_version` 缺一不可。
- `review_at` 已过期时，排名结果标记 `参数过期`，只能输出候选分层。
- 分析输出必须记录 `parameter_version`、`export_schema_id` 和使用的日期窗口。
- 参数来源必须是当前店铺历史、财务资料、库存资料或用户确认；禁止套用其他店铺金额、比例或样本门槛。

## YAML 模板

```yaml
parameter_version: null          # 必填，示例：PH-main-2026-W43-v1
skill_version: tk-store-operations
store_id: null                   # 必填
store_name: null
owner: null                      # 必填
approved_by: null                # 必填
effective_at: null               # ISO 8601
review_at: null                  # ISO 8601；过期后不得输出最终排名

scope:
  site: null                     # 必填
  currency: null                 # 必填
  reporting_timezone: null       # 必填
  source_modules: []             # 必填
  attribution_windows:
    product_click_days: null
    ad_click_days: null
    ad_view_days: null
    refund_maturity_days: null
  complete_day_cutoff: null      # 必填

sample_gates:
  click_breakpoint:
    min_exposure: null
  cart_breakpoint:
    min_clicks: null
  payment_breakpoint:
    min_clicks: null
    min_atc_events: null
    min_atc_users: null
  after_sales_breakpoint:
    min_orders: null
    min_matured_orders: null
  ad_click:
    min_ad_impressions: null
  ad_order:
    min_ad_clicks: null
    min_ad_spend_same_currency: null
  b_zone:
    min_ratio_of_gate: null      # 0-1；B 区间下限，例如 0.8 表示门槛的 80%

baselines:
  method: null                   # store / category_channel / fixed
  reference_window: null
  overall:
    ctr: null
    click_to_atc: null
    click_to_order: null
    refund_rate_by_revenue: null
    refund_rate_by_units: null
  strata: []                     # 每项至少含 category, traffic_layer, baseline, sample_size

impact_tiers:
  method: null                   # fixed_threshold / frozen_percentile
  sample_scope: null             # store / category_channel
  boundaries: []                 # 必填；frozen_percentile 时写 P50/P75/P90 等
  reference_window: null
  exclude_new_and_seasonal: true
  new_product_days: null
  seasonal_calendar_ref: null

finance:
  contribution_profit_definition: null
  revenue_definition: null       # gross / paid / refund_adjusted
  breakeven_roi_basis: null      # 必须与 revenue_definition 和成本层级一致
  product_level_breakeven_roi_source: null
  ad_revenue_currency: null
  spend_currency: null
  fx_source: null
  fx_rate_date: null
  max_test_spend_same_currency: null
  max_test_loss_same_currency: null

inventory_and_risk:
  status_source: null            # 必填
  inventory_source: null         # 必填
  stockout_statuses: []
  compliance_statuses: []
  fulfillment_incident_statuses: []
  stock_cover_days_min: null
  replenishment_days: null

execution:
  max_active_experiments: 5
  min_full_observation_days: null
  require_change_log: true
  require_control_or_baseline_window: true
  concurrent_event_log_required: true

export_schema:
  export_schema_id: null         # 必填
  source_file_pattern: null
  sheet_name: null
  expected_column_count: null
  key_column_map: []             # 每项含 module, header, zero_based_index
  header_fingerprint: null
  on_schema_mismatch: stop_ranking
```

## 必填校验

以下参数缺失时，不能输出最终 Top 10：

- `parameter_version`、`approved_by`、`effective_at`、`review_at`。
- 对应断点的 `sample_gates` 和 `b_zone.min_ratio_of_gate`。
- `impact_tiers` 的算法、样本范围和边界。
- 售后阈值、利润口径、币种与汇率日期。
- `inventory_and_risk.status_source` 和 `inventory_source`。
- `export_schema.export_schema_id`、关键列位置和 schema 不匹配时的处理。

## 放量护栏

进入 `放量候选` 前必须同时满足：

1. 订单大于 0。
2. 贡献利润大于 0，且与参数卡收入/成本口径一致。
3. 库存、补货、履约可承接。
4. 流量层可拆分，或者明确标记为混合但已有同向广告验证。
5. 退款、取消、迟发、差评和售后原因均未超过参数卡阈值。

任一项售后护栏超阈值时，不得进入 `放量候选`，转入 `优化` 池的售后断点。
