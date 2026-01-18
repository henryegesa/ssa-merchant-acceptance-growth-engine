# Synthetic Data Spec v1 — SSA Merchant Acceptance Growth Engine

## 1) Objective
Simulate merchant acceptance growth in SSA and test whether an uplift-style, constrained budget policy improves:
- Active merchant rate
- Approved volume
- Contribution margin (net economics)
while respecting risk/ops guardrails (fraud/chargebacks, support load).

Synthetic-only. No Visa/Mastercard data.

## 2) Time and unit of analysis
- Time horizon: 52 weeks (weekly granularity).
- Decisions occur in "campaign cycles" every 4 weeks (13 cycles).
- Unit of intervention: merchant-cycle.
- Outcomes measured over the next 4 weeks after an intervention.

## 3) Entities and tables

### 3.1 merchants (one row per merchant)
Primary key: merchant_id

Columns
- merchant_id: string
- country: categorical (e.g., KE, NG, ZA)
- city_tier: categorical (T1/T2/T3)
- sector: categorical (grocery, fuel, pharmacy, restaurant, apparel, electronics, services, transport)
- size_band: categorical (micro, small, mid)
- acquirer_type: categorical (bank, fintech, aggregator)
- onboarding_week: int (0–51)
- baseline_cash_intensity: float (0–1) higher = more cash-dependent
- baseline_ops_maturity: float (0–1) higher = better ops/reconciliation capability
- baseline_risk_band: categorical (low, med, high)
- terminal_type: categorical (none, QR, POS)
- mdr_bps: int (merchant discount rate in basis points)
- settlement_lag_days: int (e.g., 0–5)
- support_sla_hours: int (e.g., 4, 24, 72)

### 3.2 merchant_week (one row per merchant per week)
Composite key: merchant_id, week

Columns
- merchant_id
- week
- enabled: bool (acceptance enabled)
- uptime: float (0–1)
- decline_rate: float (0–1)
- reconciliation_error_rate: float (0–1)
- disputes_per_1k_txn: float
- chargeback_rate: float (0–1)
- fraud_rate: float (0–1)
- approved_txn_count: int
- approved_volume_usd: float
- net_revenue_usd: float
- cost_to_serve_usd: float
- contribution_margin_usd: float
- active_flag: bool (definition below)

### 3.3 interventions (catalog)
Primary key: intervention_id

Columns
- intervention_id: categorical
- name: string
- type: categorical (pricing, liquidity, reliability, tooling, protection, onboarding)
- direct_cost_usd: float (per merchant per cycle)
- capacity_units: int (how many merchants can receive it per cycle, if constrained)

Interventions v1
- PRICING_MDR_RELIEF: reduce MDR for 12 weeks
- LIQUIDITY_FAST_SETTLEMENT: reduce settlement lag for 12 weeks
- RELIABILITY_UPTIME_FIX: increase uptime and reduce declines for 8 weeks
- TOOLING_RECON_PACK: reduce reconciliation errors for 12 weeks
- PROTECTION_DISPUTE_COVER: reduce dispute anxiety; lowers churn sensitivity but increases risk cost exposure

### 3.4 assignments (one row per merchant per cycle if eligible)
Composite key: merchant_id, cycle_id

Columns
- merchant_id
- cycle_id
- eligible: bool
- assigned_intervention_id: categorical (including NONE)
- assigned_group: categorical (treatment/control) for simulated RCT
- assignment_cost_usd: float

## 4) Definitions

Active merchant (weekly): active_flag = True if approved_txn_count >= 5 AND approved_volume_usd >= 200 in that week.

Cycle metrics (4-week window):
- active_rate = % merchants with active_flag True at least 2 of 4 weeks
- volume = sum approved_volume_usd
- margin = sum contribution_margin_usd

Contribution margin:
contribution_margin_usd = net_revenue_usd - cost_to_serve_usd - incentive_cost_usd - incremental_risk_cost_usd

Net revenue (simplified):
net_revenue_usd = approved_volume_usd * (mdr_bps/10000)

## 5) Generative assumptions (ground truth)

### 5.1 Merchant heterogeneity
- Sector and size drive baseline volume.
- Cash intensity reduces adoption and increases churn risk.
- Ops maturity reduces reconciliation errors and disputes.

### 5.2 Acceptance mechanics
approved_txn_count and approved_volume depend on:
- latent demand (sector, size, city_tier)
- enabled status and terminal_type
- uptime (higher uptime increases approvals)
- decline_rate (higher declines reduce approvals and harms retention)
- settlement lag (longer lag reduces merchant satisfaction; raises churn)
- MDR (higher MDR reduces willingness to route volume to card)

### 5.3 Risk and cost
- chargeback_rate and fraud_rate increase with high cash intensity, low ops maturity, and certain sectors (e.g., electronics).
- cost_to_serve increases with reconciliation_error_rate and disputes.

### 5.4 Churn / activity dynamics
Merchants transition between:
- inactive (enabled but low volume)
- active
- churned (stop accepting)
Weekly probability of being active increases with:
- prior activity momentum
- lower declines
- higher uptime
- better reconciliation
Churn probability increases with:
- high disputes/chargebacks
- long settlement lag
- high decline rate
- high MDR
- low ops maturity

## 6) Intervention effects (heterogeneous treatment effects)

PRICING_MDR_RELIEF:
- reduces mdr_bps by 30–80 bps depending on segment
- strongest lift for price-sensitive merchants: high cash intensity + micro/small
- expected effect: +5% to +20% volume among those already somewhat active; smaller effect for fully inactive

LIQUIDITY_FAST_SETTLEMENT:
- reduces settlement_lag_days by 1–3 days
- strongest lift for liquidity-constrained segments: micro/small, high seasonality sectors
- expected effect: reduces churn probability and increases sustained activity

RELIABILITY_UPTIME_FIX:
- increases uptime by +0.05 to +0.15 and reduces decline_rate by 0.02 to 0.08
- strongest lift where declines are a binding constraint: high decline baseline, fintech/aggregator acquirers
- expected effect: immediate approval rate lift + retention improvement

TOOLING_RECON_PACK:
- reduces reconciliation_error_rate by 20%–60%
- reduces disputes_per_1k_txn by 10%–40%
- strongest lift for low ops maturity merchants
- expected effect: reduces cost_to_serve, reduces churn sensitivity

PROTECTION_DISPUTE_COVER:
- reduces churn sensitivity to disputes (retention benefit)
- increases incremental_risk_cost_usd when chargebacks occur (economic tradeoff)
- strongest for mid merchants with moderate disputes; avoid for high-risk band

## 7) Evaluation design
- Simulated RCT per cycle: eligible merchants randomly assigned to treatment vs control within each segment stratum.
- Compare:
  - naive targeting (random / largest merchants)
  - propensity targeting (highest churn risk)
  - uplift targeting per intervention
  - constrained optimizer (maximize expected margin under budget + guardrails)

Guardrails:
- chargeback_rate must not increase by > X bps vs control
- support load proxy (disputes_per_1k_txn) must not increase by > Y%
- max fraction of high-risk merchants treated <= Z%

## 8) Deliverables from the generator (outputs)
- merchants.csv
- merchant_week.csv (or parquet later)
- interventions.csv
- assignments.csv
- config.yaml used (seed, parameters)

