import pandas as pd
import numpy as np
from pathlib import Path

def demand_score(merchants: pd.DataFrame) -> np.ndarray:
    sector_w = merchants["sector"].map({
        "grocery": 1.05, "fuel": 1.20, "pharmacy": 0.95, "restaurant": 1.10,
        "apparel": 0.90, "electronics": 1.15, "services": 0.80, "transport": 1.00
    }).fillna(1.0).to_numpy()
    size_w = merchants["size_band"].map({"micro": 0.55, "small": 1.00, "mid": 1.55}).fillna(1.0).to_numpy()
    city_w = merchants["city_tier"].map({"T1": 1.15, "T2": 1.00, "T3": 0.85}).fillna(1.0).to_numpy()
    return sector_w * size_w * city_w

def margin_score(merchants: pd.DataFrame) -> np.ndarray:
    # Heuristic: high ops maturity + lower cash intensity + lower MDR + shorter lag => better expected margin response
    ops = merchants["baseline_ops_maturity"].to_numpy()
    cash = merchants["baseline_cash_intensity"].to_numpy()
    mdr = merchants["mdr_bps"].to_numpy()
    lag = merchants["settlement_lag_days"].to_numpy()
    # Normalize roughly
    mdr_n = (mdr - 120) / (320 - 120)
    lag_n = lag / 5.0
    return 0.55 * ops + 0.20 * (1 - cash) + 0.15 * (1 - mdr_n) + 0.10 * (1 - lag_n)

def choose_intervention_row(m: pd.Series) -> str:
    # Margin-aware rule-of-thumb
    if m["baseline_risk_band"] == "high":
        return "NONE"
    if m["baseline_ops_maturity"] < 0.40:
        return "TOOLING_RECON_PACK"
    if m["settlement_lag_days"] >= 3:
        return "LIQUIDITY_FAST_SETTLEMENT"
    # Approx declines proxy: low ops + high cash implies higher declines in our generator
    if (1 - m["baseline_ops_maturity"]) + m["baseline_cash_intensity"] > 1.10:
        return "RELIABILITY_UPTIME_FIX"
    # Pricing only when price-sensitive and not too risky
    if (m["baseline_cash_intensity"] > 0.60) and (m["size_band"] in ["micro", "small"]):
        return "PRICING_MDR_RELIEF"
    return "RELIABILITY_UPTIME_FIX"

def assign_policies(
    merchants_fp: Path,
    out_dir: Path,
    seed: int,
    weeks: int = 52,
    cycle_weeks: int = 4,
    treat_frac: float = 0.35
) -> None:
    rng = np.random.default_rng(seed)
    merchants = pd.read_csv(merchants_fp)
    n = len(merchants)
    n_cycles = weeks // cycle_weeks

    interventions = pd.read_csv(out_dir / "interventions.csv")
    cost = interventions.set_index("intervention_id")["direct_cost_usd"].to_dict()

    ds = demand_score(merchants)
    ms = margin_score(merchants)

    rows = []
    for c in range(n_cycles):
        cycle_start = c * cycle_weeks
        eligible = merchants["onboarding_week"].to_numpy() <= cycle_start

        # A) RANDOM_RCT
        treat_a = eligible & (rng.random(n) < treat_frac)
        grp_a = np.where(treat_a, "treatment", "control")
        int_a = np.where(treat_a, "RELIABILITY_UPTIME_FIX", "NONE")

        # B) VOLUME_CHASER: top by demand score
        k = int(np.floor(treat_frac * eligible.sum()))
        elig_idx = np.where(eligible)[0]
        top_b = elig_idx[np.argsort(-ds[elig_idx])[:k]]
        treat_b = np.zeros(n, dtype=bool); treat_b[top_b] = True
        grp_b = np.where(treat_b, "treatment", "control")
        int_b = np.where(treat_b, "RELIABILITY_UPTIME_FIX", "NONE")

        # C) MARGIN_AWARE: exclude high risk; top by margin score
        eligible_c = eligible & (merchants["baseline_risk_band"].to_numpy() != "high")
        eligc_idx = np.where(eligible_c)[0]
        kc = int(np.floor(treat_frac * eligible_c.sum()))
        top_c = eligc_idx[np.argsort(-ms[eligc_idx])[:kc]] if kc > 0 else np.array([], dtype=int)
        treat_c = np.zeros(n, dtype=bool); treat_c[top_c] = True
        grp_c = np.where(treat_c, "treatment", "control")

        int_c = np.array(["NONE"] * n, dtype=object)
        for i in top_c:
            int_c[i] = choose_intervention_row(merchants.loc[i])

        for i in np.where(eligible)[0]:
            mid = merchants.loc[i, "merchant_id"]
            # Write one row per policy per merchant-cycle
            for policy, grp, iv in [
                ("RANDOM_RCT", grp_a[i], int_a[i]),
                ("VOLUME_CHASER", grp_b[i], int_b[i]),
                ("MARGIN_AWARE", grp_c[i], int_c[i]),
            ]:
                rows.append({
                    "policy_id": policy,
                    "merchant_id": mid,
                    "cycle_id": c,
                    "eligible": True,
                    "assigned_group": grp,
                    "assigned_intervention_id": iv,
                    "assignment_cost_usd": float(cost.get(iv, 0.0)),
                })

    out = pd.DataFrame(rows)
    out.to_csv(out_dir / "assignments_policies.csv", index=False)
    print(f"Wrote: {out_dir / 'assignments_policies.csv'}")

if __name__ == "__main__":
    data_dir = Path("data/synth/scenario=ssa_v1_seed=42")
    assign_policies(
        merchants_fp=data_dir / "merchants.csv",
        out_dir=data_dir,
        seed=42,
        weeks=52,
        cycle_weeks=4,
        treat_frac=0.35
    )
