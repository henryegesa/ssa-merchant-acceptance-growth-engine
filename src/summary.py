from pathlib import Path
import pandas as pd
from datetime import datetime, timezone

def main() -> None:
    data_dir = Path("data/synth/scenario=ssa_v1_seed=42")
    merchants_fp = data_dir / "merchants.csv"
    weeks_fp = data_dir / "merchant_week.csv"
    assign_fp = data_dir / "assignments.csv"

    merchants = pd.read_csv(merchants_fp)
    mw = pd.read_csv(weeks_fp)
    assigns = pd.read_csv(assign_fp)

    n_merchants = merchants["merchant_id"].nunique()
    n_rows_mw = len(mw)
    n_assign = len(assigns)

    # Basic aggregates
    total_volume = mw["approved_volume_usd"].sum()
    total_margin = mw["contribution_margin_usd"].sum()

    # Weekly active rate across merchant-weeks (simple, transparent)
    active_rate_weekly = mw["active_flag"].mean()

    # Join assignments to weekly data by cycle (cycle = week // 4)
    mw["cycle_id"] = (mw["week"] // 4).astype(int)
    mw2 = mw.merge(assigns[["merchant_id", "cycle_id", "assigned_group", "assigned_intervention_id"]],
                   on=["merchant_id", "cycle_id"],
                   how="left")

    # Restrict comparison to eligible merchants with a group label
    mw2 = mw2.dropna(subset=["assigned_group"])
    by_group = mw2.groupby("assigned_group").agg(
        merchant_weeks=("merchant_id", "count"),
        active_rate=("active_flag", "mean"),
        volume_usd=("approved_volume_usd", "sum"),
        margin_usd=("contribution_margin_usd", "sum"),
        avg_weekly_volume=("approved_volume_usd", "mean"),
        avg_weekly_margin=("contribution_margin_usd", "mean"),
    ).reset_index()

    # Format executive summary
    lines = []
    lines.append("# Executive Summary — Synthetic SSA Merchant Acceptance (v1)")
    lines.append("")
    lines.append(f"Generated (UTC): {datetime.now(timezone.utc).isoformat()}")
    lines.append("")
    lines.append("## Dataset scale")
    lines.append(f"- Merchants: {n_merchants:,}")
    lines.append(f"- Merchant-weeks: {n_rows_mw:,}")
    lines.append(f"- Assignment rows (eligible merchant-cycles): {n_assign:,}")
    lines.append("")
    lines.append("## Overall outcomes (all merchant-weeks)")
    lines.append(f"- Weekly active rate (share of merchant-weeks meeting activity threshold): {active_rate_weekly:.3f}")
    lines.append(f"- Total approved volume (USD): {total_volume:,.0f}")
    lines.append(f"- Total contribution margin (USD): {total_margin:,.0f}")
    lines.append("")
    lines.append("## Treatment vs control (eligible merchant-weeks, by assigned group)")
    lines.append("")
    lines.append(by_group.to_markdown(index=False))

    out = Path("reports/exec_summary.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    print(f"Wrote: {out}")

if __name__ == "__main__":
    main()
