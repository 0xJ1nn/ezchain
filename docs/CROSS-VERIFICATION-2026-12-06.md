# Cross-verification brief — why ezCHAIN is the first money focus

**Date:** 6 December 2026
**Status:** external audit memo, written for independent verification. Not legal, tax or investment advice.
**Decision under review:** for the next 90 days, focus on **ezCHAIN** as a paid services and licensing business around the paper product, and park **ezCORE**.
**How to use this file:** do not trust it. Re-run the commands in §9, open the cited files, and mark each claim **confirmed**, **stale**, or **false**. The verdict should change if the checks fail.

---

## 1. The decision in one paragraph

ezCORE has the larger audience but cannot legally or technically take a real payment for roughly 4–6 months: its Android APK has no cores, no game has played in-app on any target, iOS has no signed release path, and its GPL-3.0/App Store and ROM/BIOS posture is a red legal risk. ezCHAIN is a genuinely working paper-trading workstation with 4,057 tests, a real double-entry ledger, reconciliation and a 1–2 week path to a releasable paper alpha. Its first dollar is a services or licensing sale — deployment, support, a custom adapter, or an AGPL commercial licence — not a consumer subscription. One $500/month client is worth 100–200 emulator supporters.

---

## 2. Verdict and scores

| Dimension | Score | Meaning |
|---|---:|---|
| Monetization readiness | **3 / 10** | Sellable as an open-source paper tool plus services today; not as live or hosted SaaS |
| Paper product depth | 8 / 10 | Real ledger, quotes, scheduler, plugins, MCP, backtester, ops surface, Linux desktop |
| Live trading | 1 / 10 | No venue adapter, signing transport, live tables or fill derivation |
| Release readiness | 4 / 10 | Suite green, but no tag, no push/PR CI, stale Docker drill |
| Hosted / multi-tenant | 1 / 10 | One deployment = one paper workspace; one shared admin token |
| Data rights for a paid product | 3 / 10 | Self-hosted single-user is clean; proxying/resale is not |

**Time to first dollar:** 2–8 weeks **if there is a buyer**. The most likely first dollar is a paid support/setup or custom-adapter contract, or a commercial AGPL licence to a firm that wants to modify without publishing.
**Time to $10k/month:** 9–18 months, with live execution, a security review, and 10–20 design partners at $500–$1,000/month or $10k–$25k/year.
**Not credible:** a consumer SaaS launch, a strategy marketplace, or a “donations will fund it” plan.

---

## 3. What is verified today

| Claim | Evidence | Re-check |
|---|---|---|
| 4,057 Python tests collect; full run is green | `3,996 passed, 60 skipped, 1 xfailed` in 11m34s, exit 0 (audit run, 6 Dec 2026); log at `/tmp/opencode/research/pytest-out.txt` | `.venv/bin/python -m pytest --collect-only -q \| tail -1` and `.venv/bin/python -m pytest -q -p no:cacheprovider` |
| Paper orders use a live snapshot through real quote ladders | `apps/api/src/ezchain_api/services/paper.py:1940-2260`; `routers/paper.py:173` | Read `paper.py`; place a paper order against the testbench |
| Append-only ledger, atomic journal, reconciliation | `packages/core-py/src/ezchain_core/ledger.py`; `services/reconciliation.py`; `docs/CONTRACT.md:8-23`; `docs/PRODUCTION-READINESS.md:21` | Run the reconciliation test; inspect the journal transaction |
| 25-chain registry; 22/25 returning data; 18 executable quote ladders; 7 `paper_mark` | `packages/adapters/src/ezchain_adapters/registry.py`; `docs/CHAINS.md:464-487` | Read the registry and `CHAINS.md`; probe the adapters |
| Strategy scheduler, graph strategies, external plugins in a supervised worker | `services/engine/src/ezchain_engine/scheduler.py`; `plugin_host.py`; `docs/PRODUCTION-READINESS.md:22-23` | Run the plugin tests; inspect the sandbox limits |
| MCP server with scoped keys; paper mutations hidden by default | `apps/mcp/src/ezchain_mcp/server.py`; `docs/PRODUCTION-READINESS.md:29` | Start the MCP server; list tools |
| Auth is a shared deployment bearer plus scoped keys; no user model | `apps/api/src/ezchain_api/auth.py`; `services/api_keys.py`; `docs/SELF-HOSTING.md:52-58` | Read `auth.py`; grep for `users`/`tenants` |
| No live execution | `LIVE_EXECUTOR_SHIPPED = False`; live mode raises `GATE_NOT_MET` at `apps/api/src/ezchain_api/mode.py:27,254-255` | `grep -rn "LIVE_EXECUTOR_SHIPPED" apps packages services` |
| No release | `git tag` empty; `VERSION` is `0.1.0`; `docs/RELEASES.md` and installer require a published tag | `git tag`, `cat VERSION` |
| No billing, subscription, tenant or entitlement code | Repo-wide search for billing/Stripe/Paddle/subscription/tenant finds only model pricing and quote pricing | `grep -rniE "stripe\|paddle\|subscription\|entitlement\|tenant" apps packages services infra` |
| Licence is AGPL-3.0-or-later; SDK is Apache-2.0; CLA allows commercial relicensing | `LICENSE:1-3`; `README.md:79-82,404-412`; `CLA.md:20-24` | Read the three files |
| No push/PR CI | Only `.github/workflows/e2e-live.yml`, which says “This account has no Actions” at `:3-4` | `ls .github/workflows`, read the file |
| Public traction | GitHub API: 0 stars, 0 forks, 0 watchers, 0 releases, 187 open issues, created 19 Oct 2026 | `gh api repos/0xJ1nn/ezchain` |

---

## 4. Claims that are stale or not verified

These are the places where the repo’s own documents overstate the product. Treat them as defects to fix in the same change as any release.

| Claim | Reality | Where |
|---|---|---|
| “1,045 Python + 94 Playwright tests, green” | The tree collects 4,057 Python tests; 247 Playwright `test()` calls across 44 specs. The doc is at least one wave behind. | `docs/PRODUCTION-READINESS.md:16` |
| Migration head `0031_pair_address_width` | The tree contains 32 migrations through `0032_risk_limit_settings`. | `docs/PRODUCTION-READINESS.md:54`; `apps/api/alembic/versions/0032_risk_limit_settings.py:7` |
| Rust owns “the independently verifiable ledger seal and replay” | `architecture/language-map.json` lists `ezchain-seal`/`ezchain-replay` as `shipping_unwired`; `docs/LEDGER.md:147-149` says the seal is not persisted. | README vs `LEDGER.md` |
| Docker/Compose deployment works | The last drill is at an earlier head; the current-head container drill is explicitly not done. | `docs/PRODUCTION-READINESS.md:48-57` |
| “Executor is not built in main” | 20 executor files are tracked; the executor is a library, not a deployed service. | `docs/LIVE-EXECUTION.md:14-35` |
| “Multi-chain trading workstation” | Multi-chain **observation** is real; execution is Jupiter quotes only. Non-Solana paper fills are `paper_mark`, not executable venue routes. | `docs/CHAINS.md:246-266` |
| “Backtester” | Graph backtests exist; plugin backtesting, walk-forward, Monte Carlo and PBO/deflated Sharpe are missing. | `docs/STRATEGY-SDK.md`, `ROADMAP.md` |

The audit did **not** boot the full API/web stack and place a fresh paper order; it read the code, ran the test suite and relied on the repo’s recorded evidence. A clean-clone end-to-end paper trade is the first thing a reviewer should add.

---

## 5. Money math

| Path | What it takes | Time to first paying customer | Risk | Verdict |
|---|---|---|---|---|
| Free paper + donations/sponsors | Tag, signed assets, Docker drill at head, installer test, `.github/FUNDING.yml`, demo, launch post | 2–6 weeks to be technically ready; 3–12 months to meaningful donations, likely $0–low hundreds/month | Low legal, low/uncertain revenue | Bridge income, not a business |
| Hosted paper SaaS | Instance-per-user or multi-tenancy, auth proxy, billing, deploy automation, backups, support, provider data agreements | 3–6 months to a paid pilot; 6–12 months to a real business | High: data ToS, unit economics, support load, no per-user auth | Do not build first |
| Live trading with fees | All of §4 plus legal/regulatory, audit, insurance, venue relationships, support | 6–12+ months; likely longer to trust | Very high: money loss, security, regulatory, reputational | Not the first move; project policy forbids trade fees anyway |
| Services + commercial licence | Deployment/setup, support, custom adapters, paid readiness review, AGPL licence | **2–8 weeks if you have a buyer** | Medium: sales, scope creep, support | **First move** |

Anchors:

- One support client at **$500/month** = **$6,000/year** = 1,200 emulator supporters at $5 one-time.
- **$10,000/month** = 20 clients at $500, or 10 at $1,000, or ~345 hosted subscribers at $29 (the hosted path is not ready and is data-licence-exposed).
- **$10,000/year** commercial licences = 12 licensees.
- Infrastructure anchors: Hetzner from €5.49/month, Supabase $25/month, Helius $49/$499. The margin on a self-hosted support business is good; the constraint is demand.

The median cold, $0-audience launch is still **$0**. The plan is designed to create the 20% case, not to assume it.

---

## 6. Legal and data constraints

**Paper-only, self-hosted, non-custodial is AMBER.** FinCEN’s 2014-R001 and 2019-G001 guidance places pure software outside money transmission; MiCA Recital 83 places non-custodial wallet software outside CASP custody. Selling software, support and a licence does not make you a money transmitter.

**RED if you add live order routing, custody, signals, copy trading, performance fees or affiliate rebates without licences.** Those trigger broker/CTA/FCM/adviser/CASP analyses. Do not add them to chase revenue.

**Data terms are the sharpest commercial constraint:**

- **DexScreener:** commercial use allowed, but no proxying/redistribution to third parties and no product whose primary purpose competes with DexScreener. Self-hosted single-user is the clean case; hosted multi-tenant is a redistribution risk.
- **Jupiter:** API/SDK licence is fee-bearing, non-transferable and non-sublicensable; production users need a paid plan; do not resell raw Jupiter data.
- **pump.fun:** developer API forbids reselling/redistributing the data as a dataset, feed or substitute service; attribution required; cache limited to 24h.
- **GeckoTerminal:** keyless API is not recommended for production/commercial use; paid CoinGecko plans are the path.

**Commercial licence:** AGPL + CLA makes a proprietary licence legally possible, but there is **no licence text, price or purchase flow** today. That is a document-and-invoice task, not an engineering task.

---

## 7. The 90-day plan this memo recommends

### Days 1–7 — make the shop window honest

- Change the repo description to: “Audit-grade, self-hosted paper-trading desk: double-entry ledger, reconciliation, deterministic risk, agent-ready MCP. Your keys, your server.” Remove “wireframe” from the topics.
- Cut `0.1.0-alpha`: tag, signed checksums, one-command install, 5-minute demo, “what is verified / what is not” page.
- Add `.github/FUNDING.yml` and a sponsor page.
- Fix the licence inconsistency: `repos.json` says Apache-2.0; `LICENSE` is AGPL-3.0. Make every document agree.
- Refresh `PRODUCTION-READINESS.md` (4,057 tests, migration 0032) and mark the stale rows.
- Write three one-page offers with prices: deployment + onboarding; monthly support; commercial licence.

### Days 8–30 — sell the wedge

- Build a list of 50 targets: small crypto funds, DAOs with treasuries, trading agencies, prop desks, Freqtrade/Hummingbot power users, MCP/agent builders, people publicly complaining about paper-PnL journals.
- 20 personalised messages per week; offer a 30-minute demo of the ledger, replay and reconciliation. No mass DMs.
- Publish three technical posts: “Your paper PnL is probably wrong”; “A paper desk your agent can audit”; “Self-custody paper trading without a wallet.”
- **Goal:** 10 demos, 2 paid pilots at $1.5k–$3k setup + $500–$1k/month.

### Days 31–60 — deliver and prove

- Deliver the deployments/adapters; record one anonymised case study.
- Publish a public, replayable paper ledger with a sealed hash chain and a `replay` command.
- Apply to one grant (Solana, Base, OSS fund) using ledger/replay as the artifact.
- **Goal:** 3–5 paying partners, $3k–$8k cash.

### Days 61–90 — productise the service

- Turn repeated setup into a “deployment kit + support tier.”
- Only if a partner prepays, start the live executor for one venue behind the existing fail-closed gate.
- Do **not** build multi-tenancy, billing, a marketplace or a hosted SaaS.
- **Goal:** $5k–$10k cumulative, 5 partners, 10+ pipeline conversations.

### Kill criteria

- Fewer than **1 paid pilot after 60 qualified conversations**: the constraint is distribution, not product. Stop and reconsider ezCORE or a partner-led route.
- No named buyer list by day 14: the plan is already failing.
- A data-provider objection to a paid self-hosted use: stop and get written clarification before taking money.

---

## 8. What would change this verdict

| Signal | Effect |
|---|---|
| You can book 5 qualified buyer calls this week | Strengthens ezCHAIN; execute the services plan immediately |
| You will not do outbound sales | Flip to ezCORE, but expect $100–$500/month after 6–12 months, not a business |
| A live executor + independent security review + 3 live references exist | Raise prices to $1k–$2k/month and pursue $10k MRR |
| A handheld maker offers a preinstall/licensing deal | Flip to ezCORE; that is the only fast B2B money in the emulator project |
| DexScreener/Jupiter/pump.fun clarify that a paid hosted product is permitted | Hosted SaaS becomes viable; still 3–6 months of build |

---

## 9. Claude / reviewer checklist

Run these in order. Mark each **confirmed**, **stale**, or **false**. Do not accept a claim because this memo says it.

```bash
cd ~/Projects/ezchain
git status --short
git log -1 --oneline
git tag
cat VERSION
.venv/bin/python -m pytest --collect-only -q | tail -1
.venv/bin/python -m pytest -q -p no:cacheprovider
grep -rn "LIVE_EXECUTOR_SHIPPED" apps packages services
grep -n "GATE_NOT_MET" apps/api/src/ezchain_api/mode.py
grep -rniE "stripe|paddle|subscription|entitlement|tenant" apps packages services infra | head -50
gh api repos/0xJ1nn/ezchain --jq '{stars:.stargazers_count,releases:.releases_url,issues:.open_issues_count}'
```

Answer these questions:

1. From a clean clone, can a stranger install the stack and place a paper order in under 30 minutes? If not, the release is not ready.
2. Is there a tag, signed artifact and installer that works from the published archive?
3. Is live execution reachable by configuration, or does it fail closed?
4. Is there per-user auth, a tenant boundary, or billing? If no, hosted SaaS is not a near-term option.
5. Do DexScreener/Jupiter/pump.fun terms permit the exact paid use in the plan? Quote the clause.
6. Does the 90-day plan name 50 real buyers, or only a category?
7. Is the licence story consistent across `LICENSE`, `README`, `repos.json` and `FUNDING.md`?
8. Does the repo description still say “wireframe” or “blueprint”? If yes, the shop-window fix is undone.

If more than three answers are negative, the 90-day revenue plan is not credible; return to the verdict.

---

## 10. Sources

**Local reports (full detail):**

- `/tmp/opencode/research/ezchain-market.md` — market, competitors, monetization, unit economics
- `/tmp/opencode/research/ezchain-code.md` — code audit, tests, release readiness, data terms
- `/tmp/opencode/research/distribution.md` — channels, audience, 30/60/90 curves
- `/tmp/opencode/research/legal-risk.md` — GPL, emulator law, crypto regulation, data licences

**Primary sources cited:**

- GitHub API: <https://api.github.com/repos/0xJ1nn/ezchain>
- Repo: <https://github.com/0xJ1nn/ezchain>
- FinCEN 2019 guidance: <https://www.fincen.gov/sites/default/files/2019-05/FinCEN%20Guidance%20CVC%20FINAL%20508.pdf>
- DexScreener API terms: <https://docs.dexscreener.com/api/api-terms-and-conditions>
- Jupiter SDK/API licence: <https://developers.jup.ag/docs/legal/sdk-api-license-agreement>
- pump.fun terms: <https://docs.pump.fun/terms/>
- Freqtrade: <https://github.com/freqtrade/freqtrade>
- Hummingbot funding: <https://hummingbot.org/about/sponsors>
- 3Commas pricing: <https://3commas.io/pricing>
- TradingView plans: <https://www.tradingview.com/pricing/>
- Axiom / Photon / Trojan revenue: <https://defillama.com/protocol/axiom>, <https://defillama.com/protocol/photon>, <https://defillama.com/protocol/trojan>

---

## 11. Repo-policy note

This is a research memo, not a product document. If the repository’s rules treat it as a working note, move it to the private workspace and leave a pointer. The facts and commands above are the part that matters; the location is not.
