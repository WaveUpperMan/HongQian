"""One reproducible local validation run with explicit, non-device status."""
from datetime import datetime, timezone
from pathlib import Path
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hongqian.cli import migrate, doctor


def main():
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = ROOT / "output" / ("validation-" + timestamp)
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "environment.json").write_text(json.dumps(doctor(), ensure_ascii=False, indent=2), encoding="utf-8")
    reports = {}
    for name in ["counter", "echo", "sum", "counter_variant", "unsupported_service"]:
        reports[name] = migrate(ROOT / "artifacts/apks" / (name + ".apk"), dest / name, convert=True)
    checks = {"four_supported_inputs_generate_projects": all(reports[n]["native_project_generated"] for n in ["counter", "echo", "sum", "counter_variant"]),
              "service_is_blocked_without_project": reports["unsupported_service"]["apk_analysis"] == "blocked" and not reports["unsupported_service"]["native_project_generated"]}
    tests = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    (dest / "pytest.log").write_text(tests.stdout + tests.stderr, encoding="utf-8")
    checks["pytest"] = tests.returncode == 0
    host = subprocess.run([sys.executable, "scripts/verify_host_semantics.py"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    (dest / "host-comparison.log").write_text(host.stdout + host.stderr, encoding="utf-8")
    checks["independent_host_comparison"] = host.returncode == 0
    summary = {"run_utc": timestamp, "checks": checks, "passed": all(checks.values()),
               "independent_fixture_families": 3, "fixture_variants": 1, "negative_service_fixture": 1,
               "harmony_build": "not_run", "hap_signing": "not_run", "device_comparison": "not_run",
               "interpretation": "APK-only analysis and native project generation with host checks; no mobile device validation"}
    (dest / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "output/latest-validation.txt").write_text(str(dest), encoding="utf-8")
    print(json.dumps({"output": str(dest), **summary}, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__": raise SystemExit(main())
