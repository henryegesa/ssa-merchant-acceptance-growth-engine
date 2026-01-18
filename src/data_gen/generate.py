import numpy as np
import pandas as pd
from pathlib import Path
import yaml

def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))

def main() -> None:
    cfg_path = Path("configs/scenario_ssa_v1.yaml")
    cfg = yaml.safe_load(cfg_path.read_text())

    scenario_id = cfg["scenario_id"]
    seed = int(cfg["seed"])
    rng = np.random.default_rng(seed)

    n_merchants = int(cfg["n_merchants"])
    weeks = int(cfg["weeks"])
    cycle_weeks = int(cfg["cycle_weeks"])
    n_cycles = weeks // cycle_weeks

    countries = cfg["countries"]
    sectors = cfg["sectors"]
    city_tiers = cfg["city_tiers"]
    size_bands = cfg["size_bands"]
    acquirer_types = cfg["acquirer_types"]
    terminal_types = cfg["terminal_types"]

    out_dir = Path(f"data/synth/scenario={scenario_id}_seed={seed}")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Ensure deterministic reruns by overwriting merchant_week output
    mw_out = out_dir / "merchant_week.csv"
    if mw_out.exists():
        mw_out.unlink()

    # --- interventions catalog (v1) ---
    interventions = pd.DataFrame([
        {"intervention_id": "NONE", "name": "No intervention", "type": "none", "direct_cost_usd": 0.0, "capacity_units": n_merchants},
        {"intervention_id": "PRICING_MDR_RELIEF", "name": "MDR relief", "type": "pricing", "direct_cost_usd": 6.0, "capacity_units": int(0.25 * n_merchants)},
        {"intervention_id": "LIQUIDITY_FAST_SETTLEMENT", "name": "Fast settlement", "type": "liquidity", "direct_cost_usd": 10.0, "capacity_units": int(0.20 * n_merchants)},
        {"intervention_id": "RELIABILITY_UPTIME_FIX", "name": "Uptime + declines fix", "type": "reliability", "direct_cost_usd": 12.0, "capacity_units": int(0.15 * n_merchants)},
        {"intervention_id": "TOOLING_RECON_PACK", "name": "Reconciliation pack", "type": "tooling", "direct_cost_usd": 8.0, "capacity_units": int(0.20 * n_merchants)},
        {"intervention_id": "PROTECTION_DISPUTE_COVER", "name": "Dispute cover", "type": "protection", "direct_cost_usd": 9.0, "capacity_units": int(0.10 * n_merchants)},
    ])
    interventions.to_csv(out_dir / "interventions.csv", index=False)

    # --- merchants table ---
    merchant_id = [f"m_{i:06d}" for i in range(n_merchants)]
    merchants = pd.DataFrame({
        "merchant_id": merchant_id,
        "country": rng.choice(countries, size=n_merchants, replace=True),
        "city_tier": rng.choice(city_tiers, size=n_merchants, replace=True, p=[0.45, 0.35, 0.20]),
        "sector": rng.choice(sectors, size=n_merchants, replace=True),
        "size_band": rng.choice(size_bands, size=n_merchants, replace=True, p=[0.55, 0.33, 0.12]),
        "acquirer_type": rng.choice(acquirer_types, size=n_merchants, replace=True, p=[0.55, 0.25, 0.20]),
        "onboarding_week": rng.integers(0, weeks, size=n_merchants),
        "baseline_cash_intensity": rng.beta(2.2, 2.0, size=n_merchants),
        "baseline_ops_maturity": rng.beta(2.0, 2.2, size=n_merchants),
    })

    risk_score = 0.65 * merchants["baseline_cash_intensity"] + 0.35 * (1 - merchants["baseline_ops_maturity"])
    merchants["baseline_risk_band"] = pd.cut(
        risk_score,
        bins=[-1, 0.42, 0.62, 2],
        labels=["low", "med", "high"]
    ).astype(str)

    merchants["terminal_type"] = rng.choice(["none"] + terminal_types, size=n_merchants, replace=True, p=[0.25, 0.45, 0.30])

    base_mdr = rng.normal(220, 40, size=n_merchants)
    size_adj = merchants["size_band"].map({"micro": 20, "small": 0, "mid": -15}).astype(float).to_numpy()
    acq_adj = merchants["acquirer_type"].map({"bank": 0, "fintech": 10, "aggregator": 5}).astype(float).to_numpy()
    mdr = np.clip(base_mdr + size_adj + acq_adj, 120, 320).round().astype(int)
    merchants["mdr_bps"] = mdr

    lag = merchants["acquirer_type"].map({"bank": 2, "fintech": 1, "aggregator": 3}).astype(int).to_numpy()
    merchants["settlement_lag_days"] = np.clip(lag + rng.integers(0, 3, size=n_merchants), 0, 5)

    sla = merchants["acquirer_type"].map({"bank": 24, "fintech": 8, "aggregator": 48}).astype(int).to_numpy()
    merchants["support_sla_hours"] = np.clip(sla + rng.choice([0, 0, 0, 12, 24], size=n_merchants), 4, 72)

    merchants.to_csv(out_dir / "merchants.csv", index=False)

    # --- weekly simulation ---
    sector_demand = {s: v for s, v in zip(sectors, [1.05, 1.20, 0.95, 1.10, 0.90, 1.15, 0.80, 1.00])}
    size_demand = {"micro": 0.55, "small": 1.00, "mid": 1.55}
    city_demand = {"T1": 1.15, "T2": 1.00, "T3": 0.85}

    enabled = np.zeros(n_merchants, dtype=bool)
    active_momentum = np.zeros(n_merchants, dtype=float)
    churned = np.zeros(n_merchants, dtype=bool)

    assignments_rows = []

    costs = interventions.set_index("intervention_id")["direct_cost_usd"].to_dict()

    for c in range(n_cycles):
        cycle_start = c * cycle_weeks

        eligible = (merchants["onboarding_week"].to_numpy() <= cycle_start) & (~churned)
        assigned = np.array(["NONE"] * n_merchants, dtype=object)
        group = np.array(["control"] * n_merchants, dtype=object)

        treat_mask = eligible & (rng.random(n_merchants) < 0.35)
        group[treat_mask] = "treatment"

        cash = merchants["baseline_cash_intensity"].to_numpy()
        ops = merchants["baseline_ops_maturity"].to_numpy()
        risk_band = merchants["baseline_risk_band"].to_numpy()
        base_decline = np.clip(0.06 + 0.10 * (1 - ops) + 0.06 * cash, 0.03, 0.25)

        pricing_pref = (cash > 0.60) & (merchants["size_band"].isin(["micro", "small"]).to_numpy())
        reliability_pref = (base_decline > 0.14)
        tooling_pref = (ops < 0.40)
        liquidity_pref = (merchants["settlement_lag_days"].to_numpy() >= 3)
        protection_pref = (risk_band != "high") & (ops < 0.55)

        treated_idx = np.where(treat_mask)[0]
        for i in treated_idx:
            choices = []
            if pricing_pref[i]:
                choices.append("PRICING_MDR_RELIEF")
            if liquidity_pref[i]:
                choices.append("LIQUIDITY_FAST_SETTLEMENT")
            if reliability_pref[i]:
                choices.append("RELIABILITY_UPTIME_FIX")
            if tooling_pref[i]:
                choices.append("TOOLING_RECON_PACK")
            if protection_pref[i]:
                choices.append("PROTECTION_DISPUTE_COVER")
            assigned[i] = rng.choice(choices) if choices else rng.choice(
                ["PRICING_MDR_RELIEF", "LIQUIDITY_FAST_SETTLEMENT", "RELIABILITY_UPTIME_FIX", "TOOLING_RECON_PACK"]
            )

        for i in np.where(eligible)[0]:
            aid = assigned[i]
            assignments_rows.append({
                "merchant_id": merchants.loc[i, "merchant_id"],
                "cycle_id": c,
                "eligible": True,
                "assigned_intervention_id": aid,
                "assigned_group": group[i],
                "assignment_cost_usd": float(costs.get(aid, 0.0)),
            })

        current_assigned = assigned.copy()
        current_group = group.copy()

        for w in range(cycle_start, cycle_start + cycle_weeks):
            onboarded = merchants["onboarding_week"].to_numpy() <= w
            enabled = enabled | (onboarded & (merchants["terminal_type"].to_numpy() != "none"))
            enabled = enabled & (~churned)

            uptime = np.clip(0.90 + 0.08 * ops - 0.06 * cash + rng.normal(0, 0.03, size=n_merchants), 0.60, 0.995)
            decline_rate = np.clip(0.05 + 0.12 * (1 - ops) + 0.07 * cash + rng.normal(0, 0.02, size=n_merchants), 0.02, 0.35)
            recon_err = np.clip(0.03 + 0.12 * (1 - ops) + rng.normal(0, 0.02, size=n_merchants), 0.00, 0.40)

            treated = (current_group == "treatment")

            mdr_bps = merchants["mdr_bps"].to_numpy().astype(float)
            mdr_bps = np.where(
                treated & (current_assigned == "PRICING_MDR_RELIEF"),
                np.clip(mdr_bps - rng.integers(30, 81, size=n_merchants), 80, 320),
                mdr_bps
            )

            settlement_lag = merchants["settlement_lag_days"].to_numpy().astype(float)
            settlement_lag = np.where(
                treated & (current_assigned == "LIQUIDITY_FAST_SETTLEMENT"),
                np.clip(settlement_lag - rng.integers(1, 4, size=n_merchants), 0, 5),
                settlement_lag
            )

            uptime = np.where(
                treated & (current_assigned == "RELIABILITY_UPTIME_FIX"),
                np.clip(uptime + rng.uniform(0.05, 0.15, size=n_merchants), 0.60, 0.999),
                uptime
            )
            decline_rate = np.where(
                treated & (current_assigned == "RELIABILITY_UPTIME_FIX"),
                np.clip(decline_rate - rng.uniform(0.02, 0.08, size=n_merchants), 0.01, 0.35),
                decline_rate
            )

            recon_err = np.where(
                treated & (current_assigned == "TOOLING_RECON_PACK"),
                np.clip(recon_err * rng.uniform(0.40, 0.80, size=n_merchants), 0.0, 0.40),
                recon_err
            )

            disputes_per_1k = np.clip(1.2 + 7.0 * recon_err + 1.5 * cash + rng.normal(0, 0.5, size=n_merchants), 0.0, 25.0)

            protection = treated & (current_assigned == "PROTECTION_DISPUTE_COVER")

            chargeback_rate = np.clip(0.002 + 0.010 * cash + 0.008 * (1 - ops) + rng.normal(0, 0.0015, size=n_merchants), 0.0, 0.08)
            fraud_rate = np.clip(0.001 + 0.008 * cash + 0.004 * (1 - ops) + rng.normal(0, 0.0012, size=n_merchants), 0.0, 0.06)

            sd = np.array([sector_demand[s] for s in merchants["sector"]])
            sz = np.array([size_demand[s] for s in merchants["size_band"]])
            ct = np.array([city_demand[s] for s in merchants["city_tier"]])
            demand = sd * sz * ct

            season = 1.0 + 0.10 * np.sin(2 * np.pi * (w / 52.0))

            approval_quality = np.clip(uptime * (1 - decline_rate), 0.0, 1.0)
            price_drag = 1.0 - np.clip((mdr_bps - 150) / 600.0, 0.0, 0.35)
            enabled_mask = enabled & (~churned)

            lam = 18.0 * demand * season * approval_quality * price_drag
            lam = np.where(enabled_mask, lam, 0.0)
            lam = np.clip(lam, 0.0, 120.0)

            approved_txn = rng.poisson(lam)
            avg_ticket = np.clip(8 + 22 * demand + rng.normal(0, 3, size=n_merchants), 3, 120)
            approved_volume = approved_txn * avg_ticket

            active_flag = (approved_txn >= 5) & (approved_volume >= 200.0)
            active_momentum = np.clip(0.70 * active_momentum + 0.30 * active_flag.astype(float), 0.0, 1.0)

            churn_logit = (
                -4.2
                + 2.2 * (1 - ops)
                + 1.3 * cash
                + 3.0 * np.clip(decline_rate - 0.10, 0, 1)
                + 0.35 * settlement_lag
                + 0.07 * np.clip((mdr_bps - 200) / 50.0, 0, 10)
                + 0.08 * disputes_per_1k
                - 1.2 * active_momentum
            )
            churn_logit = np.where(protection, churn_logit - 0.6, churn_logit)

            churn_p = _sigmoid(churn_logit)
            churn_event = (rng.random(n_merchants) < churn_p) & enabled_mask
            churned = churned | churn_event
            enabled = enabled & (~churned)

            net_revenue = approved_volume * (mdr_bps / 10000.0)

            cost_to_serve = np.clip(0.18 * approved_txn + 0.45 * disputes_per_1k + 10.0 * recon_err, 0.0, 200.0)

            direct_cost = np.zeros(n_merchants, dtype=float)
            for k, v in costs.items():
                direct_cost = np.where(treated & (current_assigned == k), v, direct_cost)
            incentive_cost = direct_cost / float(cycle_weeks)

            cb_cost = approved_volume * chargeback_rate * 0.22
            cb_cost = np.where(protection, cb_cost * 1.20, cb_cost)

            contribution_margin = net_revenue - cost_to_serve - incentive_cost - cb_cost

            df_w = pd.DataFrame({
                "merchant_id": merchants["merchant_id"],
                "week": w,
                "enabled": enabled,
                "uptime": uptime.round(4),
                "decline_rate": decline_rate.round(4),
                "reconciliation_error_rate": recon_err.round(4),
                "disputes_per_1k_txn": disputes_per_1k.round(4),
                "chargeback_rate": chargeback_rate.round(5),
                "fraud_rate": fraud_rate.round(5),
                "approved_txn_count": approved_txn.astype(int),
                "approved_volume_usd": approved_volume.round(2),
                "net_revenue_usd": net_revenue.round(2),
                "cost_to_serve_usd": cost_to_serve.round(2),
                "contribution_margin_usd": contribution_margin.round(2),
                "active_flag": active_flag,
            })

            header = not mw_out.exists()
            df_w.to_csv(mw_out, mode="a", index=False, header=header)

    assignments = pd.DataFrame(assignments_rows)
    assignments.to_csv(out_dir / "assignments.csv", index=False)

    print(f"Generated synthetic data in: {out_dir}")
    print("Files: merchants.csv, merchant_week.csv, interventions.csv, assignments.csv")

if __name__ == "__main__":
    main()
