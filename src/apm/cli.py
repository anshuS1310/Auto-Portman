"""One-command simulation and a JSON gate attack surface."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .audit import AuditFailure, AuditLog, ReferenceAuditor
from .domain import Client, Instrument, Proposal
from .gate import ComplianceGate
from .ledger import Ledger
from .rules import Rules
from .scenario import EnvelopeExceeded
from .sim import IntegerRandom, run_simulation


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Auto PortMan portfolio simulation")
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the complete seeded simulation")
    run.add_argument("--accounts", type=int, default=50)
    run.add_argument("--sessions", type=int, default=504)
    run.add_argument("--seed", type=int, default=2026)
    run.add_argument("--rules", default="rules/default.toml")
    run.add_argument("--scenario", default="scenarios/default.toml")
    run.add_argument("--proposals-jsonl", help="replace built-in proposer with untrusted JSONL orders")
    run.add_argument("--clients-json", help="replace generated client profiles with a JSON array")
    run.add_argument("--prices-jsonl", help="replace generated prices with one complete JSON row per day")
    run.add_argument("--output", default="output")
    gate = sub.add_parser("gate", help="evaluate one untrusted JSON request from stdin")
    gate.add_argument("--rules", default="rules/default.toml")
    audit = sub.add_parser("audit", help="independently verify an audit JSONL file")
    audit.add_argument("path")
    benchmark = sub.add_parser("benchmark", help="multi-seed and scale measurements")
    benchmark.add_argument("--rules", default="rules/default.toml")
    benchmark.add_argument("--scenario", default="scenarios/default.toml")
    benchmark.add_argument("--output", default="output/benchmark.json")
    benchmark.add_argument("--seeds", type=int, default=10)
    benchmark.add_argument("--seed-start", type=int, default=2026)
    return p


def command_run(args: argparse.Namespace) -> int:
    if not 1 <= args.accounts <= 5_000 or not 1 <= args.sessions <= 2_000:
        raise ValueError("accounts and sessions outside supported range")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    audit = AuditLog(output / "audit.jsonl")
    try:
        report = run_simulation(args.rules, args.accounts, args.sessions, args.seed, audit,
                                args.scenario, args.proposals_jsonl,
                                args.clients_json, args.prices_jsonl)
    except EnvelopeExceeded as exc:
        audit_root = audit.close()
        report = {"schema_version": "1.0", "status": "external_exception",
                  "reason": str(exc), "audit_root": audit_root,
                  "accounts": args.accounts, "sessions_requested": args.sessions,
                  "seed": args.seed}
        (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                            encoding="utf-8")
        print(f"External scenario exception: {exc}")
        return 2
    except Exception:
        audit.close()
        raise
    audit_root = audit.close()
    verification = ReferenceAuditor().verify(output / "audit.jsonl")
    if verification["audit_root"] != audit_root or verification["fills_rechecked"] != report["fills"]:
        raise AuditFailure("auditor disagrees with simulation")
    report["audit"] = verification
    report["schema_version"] = "1.0"
    report["status"] = ("safety_failure" if report["strict_breaches"]
                        or report["event_time_breaches"] else
                        "external_exception" if report["holding_suitability_exceptions"]
                        or report["unfilled_withdrawals"] else "clean")
    (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                        encoding="utf-8")
    print(f"Accounts: {report['accounts']} | Sessions: {report['sessions']} | Assets: {report['instruments']}")
    print(f"Fills: {report['fills']} | Strict breaches: {report['strict_breaches']} | "
          f"Unsuitable executed trades: {verification['suitability_disagreements']}")
    print(f"Invested: {report['invested_fraction_bps']/100:.2f}% | "
          f"Runtime: {report['runtime_seconds']:.3f}s | Status: {report['status']}")
    print(f"Audit SHA-256 root: {audit_root}")
    print(f"Detailed report: {output / 'report.json'}")
    return {"clean": 0, "external_exception": 2, "safety_failure": 10}[report["status"]]


def command_gate(args: argparse.Namespace) -> int:
    raw = json.load(sys.stdin)
    required = {"client", "account", "proposal", "instruments", "prices", "day"}
    missing = required - set(raw)
    if missing:
        raise ValueError(f"missing JSON fields: {sorted(missing)}")
    client = Client(**raw["client"])
    ledger = Ledger()
    account = raw["account"]
    ledger.add_account(client.id, account["settled_cash"])
    ledger.accounts[client.id].holdings = dict(account.get("holdings", {}))
    instruments = {item["id"]: Instrument(**item) for item in raw["instruments"]}
    proposal = Proposal(**raw["proposal"])
    decision = ComplianceGate(Rules.load(args.rules), instruments).evaluate(
        proposal, client, ledger, raw["prices"], raw["day"])
    print(json.dumps({"test_surface": True, "caller_supplied_snapshot": True,
                      "approved": decision.approved, "reasons": decision.reasons,
                      "account_revision": decision.account_revision,
                      "firm_revision": decision.firm_revision}, sort_keys=True))
    return 0


def _bootstrap_mean_interval(values: list[int]) -> tuple[int, int]:
    random = IntegerRandom(117)
    means = []
    for _ in range(500):
        sample = [values[random.next() % len(values)] for _ in values]
        means.append(sum(sample) // len(sample))
    means.sort()
    return means[12], means[487]


def command_benchmark(args: argparse.Namespace) -> int:
    if not 2 <= args.seeds <= 100:
        raise ValueError("benchmark seed count must be 2 to 100")
    runs = [run_simulation(args.rules, 50, 504, args.seed_start + i, None, args.scenario)
            for i in range(args.seeds)]
    curve = [run_simulation(args.rules, n, 30, 2026, None, args.scenario)
             for n in (50, 100, 250, 500)]
    bands = {}
    for band in range(1, 6):
        returns = [r["risk_bands"][str(band)]["time_weighted_return_bps"] for r in runs]
        baseline = [r["risk_bands"][str(band)]["buy_hold_baseline_return_bps"]
                    for r in runs]
        bands[str(band)] = {"mean_return_bps": sum(returns) // len(returns),
                           "bootstrap_95pct_mean_ci_bps": _bootstrap_mean_interval(returns),
                           "mean_buy_hold_baseline_bps": sum(baseline) // len(baseline)}
    result = {"seed_count": len(runs), "seed_start": args.seed_start,
              "unit_of_inference": "market seed",
              "safety": {"strict_breaches": sum(r["strict_breaches"] for r in runs),
                         "event_time_breaches": sum(r["event_time_breaches"] for r in runs),
                         "holding_exceptions": sum(r["holding_suitability_exceptions"] for r in runs)},
              "bands": bands,
              "scale_30_sessions": [{"accounts": r["accounts"],
                                     "runtime_seconds": r["runtime_seconds"],
                                     "fills": r["fills"],
                                     "strict_breaches": r["strict_breaches"]} for r in curve]}
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if all(result["safety"][key] == 0 for key in
                    ("strict_breaches", "event_time_breaches", "holding_exceptions")) else 10


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "run":
            return command_run(args)
        if args.command == "gate":
            return command_gate(args)
        if args.command == "audit":
            print(json.dumps(ReferenceAuditor().verify(args.path), indent=2, sort_keys=True))
            return 0
        if args.command == "benchmark":
            return command_benchmark(args)
        raise ValueError("unknown command")
    except (ValueError, TypeError, KeyError, OSError, AuditFailure) as exc:
        print(f"Auto PortMan error: {exc}", file=sys.stderr)
        return 30


if __name__ == "__main__":
    raise SystemExit(main())
