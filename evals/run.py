"""Runner de evals: ejecuta la suite y arma un reporte por categoría.

    python -m evals.run                 # reporte en consola
    python -m evals.run --json          # además, JSON en evals/last_report.json
    python -m evals.run --langfuse      # además, sube los scores a Langfuse

Los evals son determinísticos (sin LLM ni red): sirven igual como tests de
regresión (`pytest evals/`). El envío a Langfuse es opcional y necesita
LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY en el entorno.
"""

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CATEGORIES = {
    "guardrails": ("test_guardrails.py", "test_input_rail_e2e.py"),
    "validadores": ("test_validators.py",),
    "grafo_conocimiento": ("test_knowledge.py", "test_api.py"),
    "pipeline_e2e": ("test_pipeline_e2e.py",),
    "context_quality": ("test_context_quality.py",),
}


def run_suite():
    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as tmp:
        report = tmp.name
    subprocess.run(
        [sys.executable, "-m", "pytest", HERE, "-q", f"--junitxml={report}", "-p", "no:cacheprovider"],
        cwd=os.path.dirname(HERE),
        capture_output=True,
        text=True,
    )
    results = {name: {"passed": 0, "failed": 0} for name in CATEGORIES}
    for case in ET.parse(report).getroot().iter("testcase"):
        file_name = case.get("classname", "").split(".")[-1] + ".py"
        cat = next((c for c, files in CATEGORIES.items() if file_name in files), None)
        if cat is None:
            continue
        failed = case.find("failure") is not None or case.find("error") is not None
        results[cat]["failed" if failed else "passed"] += 1
    os.unlink(report)
    return results


def push_langfuse(results):
    """Best-effort: un span 'evals' con un score por categoría (0..1)."""
    from langfuse import get_client

    client = get_client()
    with client.start_as_current_observation(name="evals", as_type="span"):
        for cat, r in results.items():
            total = r["passed"] + r["failed"]
            if total:
                client.score_current_trace(name=f"eval.{cat}", value=r["passed"] / total)
    client.flush()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--langfuse", action="store_true")
    args = ap.parse_args(argv)

    results = run_suite()
    print(f"{'categoría':<22}{'ok':>5}{'fallan':>8}")
    for cat, r in results.items():
        print(f"{cat:<22}{r['passed']:>5}{r['failed']:>8}")
    failed = sum(r["failed"] for r in results.values())
    print(f"\n{'TODO OK' if not failed else f'{failed} FALLAN'}")

    if args.json:
        with open(os.path.join(HERE, "last_report.json"), "w", encoding="utf-8") as f:
            json.dump(results, f, indent=1)
    if args.langfuse:
        push_langfuse(results)
        print("scores enviados a Langfuse")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
