# Submission Header: Problem 5 – Autonomous Portfolio Management System

**Candidate Name:** Anshu Singh

**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI11210

**GitHub Repository Link:** https://github.com/anshuS1310/yubi_challenge

**Target Commit Hash:** `bdc5543299136ad8f89541d7f09e1da4c3564491`

## 1. Problem Definition

Manage 50 portfolios over 504 sessions, enforcing suitability and portfolio limits as markets, cash flows, credit, and client profiles change. Distinguish trade-caused breaches from passive exceptions.

## 2. Solution Approach with Use Case

1. Run `make run`, or edit the external TOML policy and rerun.
2. Load seeded clients, 35 instruments, shocks, profile changes, and cash flows.
3. Research and risk set targets; construction and rebalance agents propose orders.
4. The gate checks suitability and limits, allocates scarce lots pro rata, and rechecks fills before T+1 booking.
5. The auditor replays the chain and checks fills, balances, and daily limits; the CLI writes a report.

Trade-off: deterministic rules favor explainable replay over optimization, with more conservative cash holdings.

## 3. User Interface Design wherever applicable

No graphical UI applies. The CLI provides `run`, `audit`, `benchmark`, and a JSON `gate` test surface. `README.md` documents commands and exit codes.

## 4. System Architecture & Technical Approach

Python 3.13.5 runs in digest-pinned Docker without runtime packages. Integer money and lots use nearest rounding. NAV = cash + receivables − payables + marked holdings; sales settle T+1. ID maps provide keyed lookups; ordered lists preserve event order. TOML stores policies and events. The gate checks suitability, credit, duration, liquidity, cash, issuer (sovereigns included), sector, order, turnover, and firm exit. For hard weight h and adverse group/rest factors g=1.03, r=0.70, soft weight s=hr/[hr+(1−h)g] keeps post-shock weight at or below h. Pro-rata fills allocate floor(qᵢ×capacity/total demand), with residual lots assigned deterministically. Each audit hash covers the canonical sequence, prior hash, and payload, starting from zero. An independent auditor rechecks every fill and reconciles positions, cash, and daily limits.

## 5. Invariants, Concurrency & Edge Conditions

One commit path rechecks approval against current account and firm revisions. It rejects fractional lots, malformed or duplicate proposals, shorts, negative cash, stale approvals, and caller-assigned sources. Invalid external proposals fail closed. Execution is single-threaded; revision tests cover stale races. The default reports zero strict/event-time breaches, unsuitable fills, and holding exceptions. Guarantees are bounded by the shock envelope. Twenty-three tests cover rogue orders, replay, auditor mutations, and 20-seed safety.

## 6. Empirical Benchmarks & Performance Metrics

On Windows 11 Home (i5-1135G7, 8 GB RAM; Docker Desktop 4.101.0, Engine 29.10.1, Linux amd64), a fresh-clone `make run` took 28.12 seconds wall-clock, including build and simulation with Docker's build cache warm. Seed 2026 produced 1,239 fills, zero strict or event-time breaches, zero unsuitable fills or holding exceptions, and no unfilled withdrawals. Fees were 150,634 cents; invested NAV was 39.37%. Rejections: 190 horizon/liquidity, 161 issuer-buffer, and 210 sector-buffer. Gate p50/p95/p99 were 0.071/0.135/0.217 ms; simulation time was 4.41 seconds. Invested shares by initial band were 10.57%, 26.54%, 43.30%, 58.47%, and 60.62%; the low-risk target policy creates intentional cash drag.

Across seeds 2026–2035, mean time-weighted returns by initial band were −0.87%, −1.59%, −2.70%, −4.40%, and −3.77%; bootstrap 95% intervals were [−1.11,−0.63]%, [−2.00,−1.18]%, [−3.23,−2.11]%, [−5.03,−3.74]%, and [−4.53,−3.07]%. Coupon-aware buy-and-hold means were −3.77%, −6.28%, −10.64%, −11.53%, and −11.85%. The 29% equity shock and eleven 500,000-cent withdrawals per account (55% of initial capital) create a severe path; all managed returns remain negative and are not performance promises. Across 60 fresh seeds (200–259), strict breaches, event-time breaches, and holding exceptions were all zero. Clients within each seed are not independent samples.

Thirty-session scale timings for 50/100/250/500 accounts were 0.256/0.654/1.850/4.467 seconds. Environment and data are synthetic; reports include Sharpe, drawdown, and crash-window measures.

## 7. Trade-Off Analysis & Scalability Limits

Constrained rules favor auditability over optimization and hold cash under issuer limits. At 10× accounts, 30-session runtime rose 17.4× (0.256 to 4.467 seconds). Firm-holding scans and exposure recomputation dominate; incremental totals and cached groups are the first remedies. Proposals could then run in parallel before ordered commit.

## 8. AI Assistance Audit Log (Mandatory)

OpenAI Codex assisted with planning and implementation; Anthropic Claude (model versions not recorded) provided design review and adversarial testing. No LLM runs in the application. Python, Ruff, Make, Docker, and PowerShell were development tools. Floor rounding caused artificial downward price drift (about 2.5% over two years in a calm test); nearest rounding fixed it. Applying the issuer cap to sovereigns while the cure skipped them caused 9 failures in 60 seeds; cures now sell to the derived soft cap, guarded by a 20-seed test. Rogue orders could supply fractional lots or forge `CURE`; exact integer quantities are required and source is system-assigned. A crash-date lookahead was removed and covered by a future-data test.
