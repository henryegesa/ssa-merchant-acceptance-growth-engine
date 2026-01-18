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

    # Policy-level aggregations (only eligible rows are present)
    out = df.groupby(["policy_id", "assigned_group"]).agg(
        merchant_weeks=("merchant_id", "count"),
        active_rate=("active_flag", "mean"),
        volume_usd=("approved_volume_usd", "sum"),
        margin_usd=("contribution_margin_usd", "sum"),
        avg_weekly_volume=("approved_volume_usd", "mean"),
        avg_weekly_margin=("contribution_margin_usd", "mean"),
        avg_chargeback_rate=("chargeback_rate", "mean"),
        avg_disputes_per_1k=("disputes_per_1k_txn", "mean"),
        high_risk_share=("baseline_risk_band", lambda s: (s == "high").mean()),
    ).reset_index()

    report = []
    report.append("# Policy Comparison — Synthetic SSA Merchant Acceptance (v1)")
    report.append("")
    report.append(f"Generated (UTC): {datetime.now(timezone.utc).isoformat()}")
    report.append("")
    report.append(out.to_markdown(index=False))

    out_path = Path("reports/policy_comparison.md")
    out_path.write_text("\n".join(report) + "\n")
    print(f"Wrote: {out_path}")

if __name__ == "__main__":
    main()
