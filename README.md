# Autonomous Portfolio Management System

A seeded, offline multi-agent simulation manages 50 separate client accounts for 504 trading sessions. Research, risk, construction, and rebalance roles propose trades. A deterministic compliance gate screens them; every partial fill is checked again against current account and firm state before the ledger changes. An independent reference auditor reads the canonical hash-chained log and rechecks executed-trade suitability, cash, positions, and end-of-day portfolio limits.

## One-command run

From this directory in WSL on Windows with Docker Desktop (tested), or on Linux with Docker Engine and GNU Make:

```bash
make run
```

This builds the digest-pinned Python image, runs the complete sample scenario, independently audits it, and generates `output/report.json` and `output/audit.jsonl` locally. Generated outputs are Git-ignored. No API key, database, broker, network service, or manual dataset is required at runtime. The first build needs network access to pull the pinned base image. On Windows 11 with Docker Desktop, a fresh clone completed `make run` in 28.12 seconds wall-clock, with Docker's build cache warm.

```bash
make test    # unit, adversarial, replay, mutation, and invariant checks
make bench   # ten full market seeds and a 50/100/250/500-account short-run scale curve
```

`make test` builds a separate Docker test stage; the default runtime image does not include the test suite. GitHub Actions runs Ruff and the Docker tests on pushes and pull requests.

The default sample uses 50 clients, 35 instruments, 504 sessions, seed `2026`, and an external scenario schedule. Exit `0` means the full run and audit completed cleanly; `2` means a completed external exception; `10` means a measured safety failure; `30` means invalid input or an internal failure.

## Execution flow

```text
Versioned scenario and prices -> research/risk/constructor/rebalance proposals
  -> deterministic compliance gate -> same-session pro-rata liquidity allocation
  -> final fill-time gate check -> T+1 ledger -> drift and suitability monitor
  -> hash-chained audit -> separate reference auditor -> report.json
```

The account ledger tracks settled cash, reserved purchase payables, unsettled sale receivables, and integer-lot positions. Money uses integer cents; market moves use integer basis points with nearest rounding. The accounting NAV is settled cash plus receivables minus payables plus marked positions. Coupon payments, withdrawals, and deposits are explicit events. Withdrawal requests queue until cash is available; the rebalance role can raise cash through liquid holdings, with T+1 settlement. The default market includes a large equity crash, a rate shock, a credit downgrade, effective-dated restriction and profile changes, KYC expiry, and cash flows. Agents have no direct ledger-write interface.

The sample rulebook is [`rules/default.toml`](rules/default.toml). It defines risk-band credit, duration, and invested-target weights; issuer/sector/fund caps (issuer caps include sovereign holdings); minimum cash; order, turnover and firm exit limits; fees; and stress bounds. Changing a configured value requires editing the TOML and rerunning. The event schedule is [`scenarios/default.toml`](scenarios/default.toml). Unknown rule or scenario fields required for safety fail validation; the core does not execute arbitrary expressions from TOML. Target weights rise by risk band and the rebalance role trims positions when drift exceeds the configured band.

## Reproduce or vary a run

The container entry point is `python -m apm.cli`. For example, from a Python environment with `PYTHONPATH=src`:

```bash
python -m apm.cli run --seed 2027 --accounts 50 --sessions 504 --output output/seed-2027
python -m apm.cli audit output/seed-2027/audit.jsonl
python -m apm.cli benchmark --seeds 10 --output output/benchmark.json
python -m apm.cli benchmark --seeds 60 --seed-start 200 --output output/fresh-seeds-200-259.json
```

To replace the built-in proposer, pass `--proposals-jsonl path/to/orders.jsonl` to `run`. Each line is a JSON object with `id`, `client_id`, `asset_id`, `side` (`BUY` or `SELL`), `quantity`, `day`, `source`, `reason`, and `benefit_bps`. Such proposals are untrusted, their source label is replaced with `EXTERNAL`, and they pass through the same gate. The `gate` subcommand accepts one JSON request on standard input with `client`, `account`, `proposal`, `instruments`, `prices`, and `day` fields. Its output explicitly says it is a **test surface with caller-supplied account state**; the simulation uses its own ledger as the authoritative state.

Out-of-sample clients and prices can be supplied with `--clients-json clients.json --prices-jsonl prices.jsonl`. The client file is an array of exactly `--accounts` objects. Each object has `id`, `willingness`, `capacity` (risk bands 1–5), `horizon_days`, `liquidity_days`, `drawdown_bps`, and optional `excluded_sectors` (string array) and `kyc_expiry` (session number). The price file has exactly one row per session, in any order, with `{"day":0,"prices":{"BND00":10000,...}}`. `prices` must list all 35 built-in asset IDs at positive integer cents per lot. Each later snapshot must remain inside the declared one-session envelope; an out-of-envelope row is reported as an external exception. These inputs replace generated clients and market prices, while the TOML scenario still schedules profile and restriction events. The current adapter does not accept arbitrary new instrument definitions or an unknown evaluator file format; convert those to the documented schema first.

## Safety claim and limits

The execution path rejects unsuitable buys, unapproved or stale fills, negative spendable cash, shorts, duplicate fills, and restricted buys. The auditor re-evaluates each executed buy using independent rating and suitability code, reconciles ledger events, and checks every marked account at session end. The default bounded scenario is expected to produce zero strict portfolio breaches and zero holding-suitability exceptions; the actual counters are in `report.json`.

This is a simulation, not a live trading or regulatory certification system. Arbitrary price gaps, immediate rule changes, indefinitely halted assets, and unavailable settlement liquidity cannot be universally prevented by a trade gate. The declared sample envelope is checked by the generator and auditor. Additional rule types and a live broker or custodian integration would need separate implementation and validation.

## Repository map

- `src/apm/domain.py`, `ledger.py`: exact account and trade-date/T+1 models.
- `src/apm/rules.py`, `gate.py`: validated policy and deterministic pretrade checks.
- `src/apm/scenario.py`, `sim.py`: seeded market, role-separated agents, and orchestration.
- `src/apm/audit.py`: canonical hash chain and independent reference checks.
- `src/apm/cli.py`: run, audit, benchmark, and test-only gate commands.
- `tests/`: golden, adversarial, replay, mutation, and settlement tests.

`SUBMISSION.md` contains the required engineering write-up. Its repository URL and commit SHA remain placeholders for the candidate to fill after pushing the final version.
