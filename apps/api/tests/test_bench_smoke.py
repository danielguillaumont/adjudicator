"""The benchmark script runs end to end (a few days only; docs/benchmarks.md)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_benchmark_script_runs_and_reports(tmp_path: Path) -> None:
    out = tmp_path / "bench.json"
    env = {
        **os.environ,
        "ADJ_BENCH_DAYS": "2",
        "ADJ_BENCH_TENANTS": "2",
        "ADJ_BENCH_OUT": str(out),
    }
    env.pop("ADJ_BENCH_DATABASE_URL", None)
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bench" / "import_year.py")],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["runsImported"] == 2 * 2 * 3
    assert result["portfolioTenants"] == 2
    assert result["ledgerEntries"] >= result["runsImported"]
