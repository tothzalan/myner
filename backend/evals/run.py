"""Run the scenario evals against the real model and write a report you can compare between runs.

    uv run --extra machine python -m evals.run                    # every scenario, 3 trials each
    uv run --extra machine python -m evals.run --smoke --trials 1 # the 3 demo-critical ones, once
    uv run --extra machine python -m evals.run -s spotify_background -k 5 --tag prompt-v2
    uv run --extra machine python -m evals.run --set deepseek_model=deepseek-reasoner --tag reasoner
    uv run python -m evals.run compare evals/results/<run A> evals/results/<run B>
    uv run python -m evals.run list

A scenario passes a trial when every required check passes; it passes the run (pass^k) only if it passes
every trial. Results go to evals/results/<time>-<tag>/: report.json (everything, traces included, to debug
a failure) and summary.md. The data is the synthetic eval user or the anonymised demo account, so results are
safe to keep and share.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from evals import graders
from evals.scenarios import BY_NAME, SCENARIOS, Scenario
from evals.world import new_world, run_first_look, run_trial, settings

CARD_FIELDS = ("title", "because", "action", "effect", "amount", "evidence")
RESULTS = Path(__file__).resolve().parent / "results"


def trial(s: Scenario, i: int, overrides: dict[str, str], models: Any = None) -> dict[str, Any]:
    t0 = time.monotonic()
    if s.trigger == "first_look":
        c, o = run_first_look(models, overrides)
        checks = graders.grade_first_look(o)
    else:
        c = new_world(models, overrides)
        o = run_trial(c, s.use_case, s.trigger, s.message)
        checks = graders.grade(c, o, s.use_case)
    usage: Counter[str] = Counter()
    for t in o.traces:
        for k, v in ((t.get("result") or {}).get("usage") or {}).items():
            if isinstance(v, int | float):
                usage[k] += v
    passed = all(ch.passed for ch in checks if ch.required)
    print(f"  {s.name} #{i + 1}: {'PASS' if passed else 'FAIL'} in {time.monotonic() - t0:.0f}s", flush=True)
    return {
        "trial": i + 1,
        "passed": passed,
        "checks": graders.as_dicts(checks),
        "metrics": {
            "seconds": o.seconds,
            "agent_runs": len(o.traces),
            "turns": sum((t.get("result") or {}).get("turns", 0) for t in o.traces),
            "tool_calls": len(o.tool_events()),
            "tool_errors": sum(1 for e in o.tool_events() if e.get("status") == "error"),
            "cards": len(o.proposals),
            "usage": dict(usage),
        },
        "reply": o.reply,
        "cards": [{k: p.get(k) for k in CARD_FIELDS} for p in o.proposals],
        "tools": o.tools_called(),
        "wakes": o.wakes,
        "outcome": {"traces": o.traces, "inbox": o.inbox, "error": o.error},
    }


def run(scenarios: list[Scenario], trials: int, jobs: int, overrides: dict[str, str], tag: str) -> Path:
    s = settings(overrides)
    if not s.deepseek_api_key and not s.fallback_api_key:
        sys.exit("No LLM key: set DEEPSEEK_API_KEY (or MYNER_EVAL_ENV_FILE=/path/to/backend/.env).")
    print(f"Running {len(scenarios)} scenarios x {trials} trials on {s.deepseek_model} ({jobs} at a time)")
    work = [(sc, i) for sc in scenarios for i in range(trials)]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(lambda w: trial(w[0], w[1], overrides), work))
    report = {
        "meta": {
            "started": datetime.now().isoformat(timespec="seconds"),
            "tag": tag,
            "model": s.deepseek_model,
            "fallback_model": s.fallback_model,
            "overrides": overrides,
            "git": _git(),
            "trials": trials,
        },
        "scenarios": {},
    }
    for sc in scenarios:
        rs = [r for (w, _), r in zip(work, results, strict=True) if w is sc]
        report["scenarios"][sc.name] = {"note": sc.note, "pass_k": all(r["passed"] for r in rs), "trials": rs}
    out = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}{'-' + tag if tag else ''}"
    out.mkdir(parents=True)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=str))
    summary = render(report)
    (out / "summary.md").write_text(summary)
    print("\n" + summary)
    print(f"Report: {out}")
    return out


def _git() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "src"], capture_output=True, text=True).stdout.strip()
        return sha + ("+dirty" if dirty else "")
    except OSError:
        return ""


def check_rates(sc: dict[str, Any]) -> dict[str, tuple[int, int, bool]]:
    """check name -> (passed, total, required)."""
    rates: dict[str, tuple[int, int, bool]] = {}
    for r in sc["trials"]:
        for ch in r["checks"]:
            p, n, _ = rates.get(ch["name"], (0, 0, ch["required"]))
            rates[ch["name"]] = (p + ch["passed"], n + 1, ch["required"])
    return rates


def _avg(rs: list[dict[str, Any]], key: str) -> float:
    return sum(r["metrics"][key] for r in rs) / max(1, len(rs))


def render(report: dict[str, Any]) -> str:
    m = report["meta"]
    lines = [
        f"# Otis evals: {m['tag'] or 'untagged'} ({m['started']})",
        "",
        f"Model `{m['model']}`, git `{m['git']}`, {m['trials']} trials, overrides {m['overrides'] or 'none'}.",
        "",
        "| Scenario | pass^k | trials passed | avg s | avg turns | avg tool errors | avg cards |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, sc in report["scenarios"].items():
        rs = sc["trials"]
        lines.append(
            f"| {name} | {'PASS' if sc['pass_k'] else 'FAIL'} | {sum(r['passed'] for r in rs)}/{len(rs)} "
            f"| {_avg(rs, 'seconds'):.0f} | {_avg(rs, 'turns'):.1f} | {_avg(rs, 'tool_errors'):.1f} "
            f"| {_avg(rs, 'cards'):.1f} |"
        )
    total = sum(sc["pass_k"] for sc in report["scenarios"].values())
    lines += ["", f"**{total}/{len(report['scenarios'])} scenarios pass every trial.**", ""]
    for name, sc in report["scenarios"].items():
        failing = [(c, p, n, req) for c, (p, n, req) in check_rates(sc).items() if p < n]
        if not failing:
            continue
        lines.append(f"## {name}")
        for c, p, n, req in failing:
            details = {ch["detail"] for r in sc["trials"] for ch in r["checks"] if ch["name"] == c and not ch["passed"]}
            kind = "required" if req else "soft"
            lines.append(f"- {c} ({kind}): {p}/{n}. {'; '.join(sorted(details))[:300]}")
        lines.append("")
    return "\n".join(lines)


def compare(a: Path, b: Path) -> None:
    ra, rb = (json.loads((p / "report.json").read_text()) for p in (a, b))
    for label, path, r in (("A", a, ra), ("B", b, rb)):
        print(f"{label}: {path.name} ({r['meta']['model']}, git {r['meta']['git']})")
    print(f"\n{'scenario / check':48} {'A':>7} {'B':>7}")
    for name in sorted(set(ra["scenarios"]) | set(rb["scenarios"])):
        sa, sb = ra["scenarios"].get(name), rb["scenarios"].get(name)
        pa = "PASS" if sa and sa["pass_k"] else ("FAIL" if sa else "-")
        pb = "PASS" if sb and sb["pass_k"] else ("FAIL" if sb else "-")
        print(f"{name:48} {pa:>7} {pb:>7}")
        ca, cb = (check_rates(s) if s else {} for s in (sa, sb))
        for c in sorted(set(ca) | set(cb)):
            fa = f"{ca[c][0]}/{ca[c][1]}" if c in ca else "-"
            fb = f"{cb[c][0]}/{cb[c][1]}" if c in cb else "-"
            if fa != fb or (c in ca and ca[c][0] < ca[c][1]):
                print(f"  {c:46} {fa:>7} {fb:>7}")
        for key in ("seconds", "turns", "tool_errors"):
            va = _avg(sa["trials"], key) if sa else 0
            vb = _avg(sb["trials"], key) if sb else 0
            print(f"  avg {key:42} {va:>7.1f} {vb:>7.1f}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    cmp_ = sub.add_parser("compare", help="compare two result folders")
    cmp_.add_argument("a", type=Path)
    cmp_.add_argument("b", type=Path)
    sub.add_parser("list", help="list scenarios")
    ap.add_argument("-s", "--scenario", action="append", choices=sorted(BY_NAME), help="repeatable; default all")
    ap.add_argument("--smoke", action="store_true", help="only the demo-critical scenarios")
    ap.add_argument("-k", "--trials", type=int, default=3)
    ap.add_argument("-j", "--jobs", type=int, default=3, help="trials run in parallel")
    ap.add_argument("--tag", default="", help="a name for this run, e.g. prompt-v2")
    ap.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE")
    a = ap.parse_args(argv)
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    if a.cmd == "compare":
        compare(a.a, a.b)
        return
    if a.cmd == "list":
        for s in SCENARIOS:
            print(f"{s.name:22} {'smoke' if s.smoke else '':6} {s.note}")
        return
    chosen = [BY_NAME[n] for n in a.scenario] if a.scenario else [s for s in SCENARIOS if s.smoke or not a.smoke]
    overrides = dict(kv.split("=", 1) for kv in a.overrides)
    run(chosen, a.trials, a.jobs, overrides, a.tag)


if __name__ == "__main__":
    main()
