# Auto PortMan

Auto PortMan is a personal project exploring how a deterministic portfolio-management simulation can coordinate research, risk, construction, rebalancing, and compliance. It manages synthetic client accounts through seeded market paths. It does not connect to a broker or place real trades.

## What it does

- Simulates 50 client profiles and 35 instruments across configurable trading sessions.
- Runs research, risk, construction, and rebalance agents through one deterministic order gate.
- Checks client suitability, credit and duration limits, liquidity, cash, issuer and sector exposure, order size, turnover, and firm constraints.
- Models deposits, withdrawals, coupons, unsettled sale proceeds, and T+1 settlement using integer cents and lots.
- Rechecks every proposed fill against current account and firm state before recording it.
- Writes a SHA-256 hash-chained audit log and independently reconstructs trades, cash, positions, and portfolio limits.

The default scenario includes an equity crash, rate shock, credit downgrade, restrictions, client-profile changes, KYC expiry, and recurring cash flows. The default rulebook and schedule are editable TOML files in `rules/` and `scenarios/`.

## Run it

Requirements: Docker Desktop with WSL 2 integration on Windows, or Docker Engine and GNU Make on Linux. No API key, database, broker account, or external dataset is required. The first image build needs network access to pull the pinned Python base image.

```bash
git clone https://github.com/anshuS1310/auto-portman.git
cd auto-portman
make run
```

The run builds the pinned runtime image, simulates the default scenario, and runs the independent audit. It writes `output/report.json` and `output/audit.jsonl`; generated output is Git-ignored.

```bash
make test    # unit, adversarial, replay, mutation, and invariant checks
make bench   # multi-seed returns and an account-scaling curve
```

The default run uses seed `2026`, 50 accounts, 35 instruments, and 504 sessions. Exit `0` means the run and audit are clean; `2` reports an external exception; `10` reports a safety failure; `30` reports invalid input or an internal error.

## Configuration and inputs

Edit [`rules/default.toml`](rules/default.toml) for suitability bands, target investments, exposure caps, cash floor, fees, and turnover limits. Edit [`scenarios/default.toml`](scenarios/default.toml) for market events, profile changes, and cash-flow schedules. The startup validators reject unknown or unsafe configuration fields.

The CLI also accepts replacement client profiles (`--clients-json`), daily price snapshots (`--prices-jsonl`), and external order proposals (`--proposals-jsonl`). Inputs are validated against the built-in instrument and risk rules. Price snapshots outside the configured daily envelope are reported as external exceptions. The `gate` command accepts caller-provided JSON snapshots for testing only; it is not the simulation's execution ledger.

For example, with Python 3.13 available:

```bash
PYTHONPATH=src python -m apm.cli run --seed 2027 --accounts 50 --sessions 504 --output output/seed-2027
PYTHONPATH=src python -m apm.cli audit output/seed-2027/audit.jsonl
PYTHONPATH=src python -m apm.cli benchmark --seeds 60 --seed-start 200 --output output/benchmark-200.json
```

## Design and scope

Money, lot quantities, and market moves use integer arithmetic. NAV is settled cash plus sale receivables minus purchase payables plus marked holdings. A sole commit path revalidates each fill; agents cannot write to the ledger directly. Simulation is single-threaded for reproducible replay. A separate auditor does not import the gate's policy implementation.

This is a synthetic research and engineering project, not investment advice or a live trading system. Client data, returns, instruments, prices, and shocks are generated for simulation; benchmark results do not predict real-world performance. The declared shock envelope bounds portfolio-safety claims.

## Repository layout

```text
Dockerfile                 pinned runtime and test images
Makefile                   run, test, and benchmark commands
rules/                     editable portfolio policies
scenarios/                 seeded events and cash-flow schedule
src/apm/                   domain, ledger, agents, gate, audit, and CLI
tests/                     unit, adversarial, replay, and safety tests
```

## Development acknowledgment

OpenAI Codex assisted with planning and implementation; Anthropic Claude provided design review and adversarial testing. Neither model is used at runtime. The software was developed and verified with Python, Ruff, Docker, Make, Git, and GitHub Actions.
