from pathlib import Path
from datetime import datetime

def main() -> None:
    reports_dir = Path("reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    out = reports_dir / "exec_summary.md"
    out.write_text(
        "# Executive Summary (Stub)\n\n"
        f"Generated: {datetime.utcnow().isoformat()}Z\n\n"
        "Status: Project scaffolding is complete. Next step is synthetic data specification and generator.\n"
    )
    print(f"Wrote: {out}")

if __name__ == "__main__":
    main()
