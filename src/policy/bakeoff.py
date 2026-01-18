from pathlib import Path
import pandas as pd
from datetime import datetime, timezone

def main() -> None:
    data_dir = Path("data/synth/scenario=ssa_v1_seed=42")
    mw = pd.read_csv(data_dir / "merchant_week.csv")
    assigns = pd.read_csv(data_dir / "assignments_policies.csv")
    merchants = pd.read_csv(data_dir / "merchants.csv")

    mw["cycle_id"] = (mw["week"] // 4).astype(int)

    df = mw.merge(assigns, on=["merchant_id", "cycle_id"], how="inner")
    df = df.merge(merchants[["merchant_id", "baseline_risk_band"]], on="merchant_id", how="left")

    # Aggregate by policy x group
    g = df.groupby(["policy_id", "assigned_group"]).agg(
        merchant_weeks=("merchant_id", "count"),
        active_rate=("active_flag", "mean"),
        volume_usd=("approved_volume_usd", "sum"),
        margin_usd=("contribution_margin_usd", "sum"),
        avg_chargeback_rate=("chargeback_rate", "mean"),
        avg_disputes_per_1k=("disputes_per_1k_txn", "mean"),
        high_risk_share=("baseline_risk_band", lambda s: (s == "high").mean()),
    ).reset_index()

    # Treatment cost: sum assignment_cost over treated merchant-cycles, convert to weekly cost (divide by 4)
    treat_rows = assigns[assigns["assigned_group"] == "treatment"].copy()
    treat_cost_cycle = treat_rows.groupby("policy_id")["assignment_cost_usd"].sum().rename("treat_cost_cycle_usd")
    treat_cost_week = (treat_cost_cycle / 4.0).rename("treat_cost_week_usd")

    # Pivot to compute uplift (treat - control)
    p = g.pivot(index="policy_id", columns="assigned_group")
    out = pd.DataFrame(index=p.index)

    for col in ["active_rate", "volume_usd", "margin_usd", "avg_chargeback_rate", "avg_disputes_per_1k", "high_risk_share"]:
        out[col + "_control"] = p[(col, "control")]
        out[col + "_treatment"] = p[(col, "treatment")]
        out["delta_" + col] = out[col + "_treatment"] - out[col + "_control"]

    out = out.join(treat_cost_cycle).join(treat_cost_week)
    out["roi_delta_margin_per_cost_cycle"] = out["delta_margin_usd"] / out["treat_cost_cycle_usd"]
    out["roi_delta_margin_per_cost_week"] = out["delta_margin_usd"] / out["treat_cost_week_usd"]

    # Make it readable
    out = out.reset_index().rename(columns={"policy_id": "policy"})

    # Sort by delta_margin (best first)
    out = out.sort_values("delta_margin_usd", ascending=False)

    report = []
    report.append("# Policy Bake-off — Uplift + ROI (Synthetic SSA v1)")
    report.append("")
    report.append(f"Generated (UTC): {datetime.now(timezone.utc).isoformat()}")
    report.append("")
    report.append("Uplift is computed as (treatment − control) within each policy.")
    report.append("")
    report.append(out.to_markdown(index=False))

    out_path = Path("reports/policy_bakeoff.md")
    out_path.write_text("\n".join(report) + "\n")
    print(f"Wrote: {out_path}")

if __name__ == "__main__":
    main()
