# apps/web — ezCHAIN UI

Next.js 15 App Router UI for the ezCHAIN workstation. Every route in the sidebar is a
real surface: it either reads a live API view model, renders an explicit FIXTURE
preview, or states the exact missing backend instead of showing a dead placeholder.
The shell, dashboard, positions, markets, token, strategy and system pages share the
same primitives and formatting rules.

## Run

```bash
pnpm install
pnpm --filter @ezchain/web dev
```

Open <http://localhost:3000>.

## Verify

```bash
pnpm --filter @ezchain/web lint
pnpm --filter @ezchain/web typecheck
pnpm --filter @ezchain/web test       # Playwright smoke + screenshots
```

Playwright uses the installed Chrome channel (`channel: "chrome"`). Screenshots are
written to `apps/web/.shots/` and are gitignored; a reviewed subset may be committed as
release evidence under `docs/evidence/`.

The parity spec in `e2e/brand-shell.spec.ts` captures the private board and the built
shell at the same 1440 × 900 viewport. It is skipped unless `EZCHAIN_BOARD_DIR` points at
that checked-out board; no board source or private path is committed in the app. The
worker copies the two images and their side-by-side composite into the private run
evidence folder before reporting.

## Visual strategy builder

`/strategies/builder` (new) and `/strategies/[id]/builder` (edit) are the graph editor for
`kind: "graph"` strategies — see `docs/STRATEGY-GRAPH.md`. It edits one typed JSON document
(`ezchain.graph/1`) and never evaluates it:

- `lib/graph-doc.ts` — pure `toDocument` / `fromDocument` for the §1 shape (no React);
- `lib/graph-catalogue.ts` — catalogue lookups and the §2 pin rules;
- `lib/graph-fixtures.ts` — the §5 catalogue, the §6 local validator and deterministic
  FIXTURE dry-run/backtest results;
- `lib/graph-api.ts` — the §9 client. Reads switch on `EZCHAIN_WEB_MODE`; **writes never
  do** (`POST/PATCH /api/v1/strategies` always reaches the API).

The only new dependency is `@xyflow/react` (MIT, pinned exactly, imported locally — no CDN
and no external requests; a Playwright test asserts that). Below 1024 px the page shows a
read-only graph summary instead of a squeezed canvas.

## Token metadata and section fields

- `getTokenMetadata` in `lib/api.ts` reads `/api/v1/tokens/{chain}/{address}/metadata`:
  market, liquidity, holders, the 5m/1h/6h/24h activity windows and the seven safety
  checks, each value with its source and observation time. The Trade strip and the
  Market/Safety cards render only what the read answered; an unknown is an em dash with
  its reason, never zero.
- `lib/section-fields.ts` is the board's field registry: one entry per data section,
  its fields in board order and its defaults. A section's Customize popover and
  Settings → Display read the same registry and the same browser-local keys
  (`ez-fields:<section>`), so the two views cannot disagree. Nothing is stored on the
  server.

## Rules

- The UI formats; it never computes PnL, exposure or ledger math. Live pages read server
  view models; fixture pages are labelled `FIXTURE` on every panel, and fixture mode is
  compiled in only with `EZCHAIN_WEB_FIXTURES=1` at build time.
- No silent fixture fallback: a failed live read renders its API reason code.
- Pages whose backend does not exist yet (live wallets/custody, notification delivery,
  team features) say so and link to the contract that will define them. Backtests are
  served by `/api/v1/backtests` and render only immutable `BACKTEST` rows.
- `design/wireframe/` is the structural source of truth. Visual deviations are recorded
  in `design/OWNER-APPROVED-DELTAS.md`.
- No external runtime or build-time font requests. Geist and Geist Mono are
  vendored in `app/fonts/` with their SIL OFL 1.1 licenses and loaded with `next/font/local`.
- The shell follows the brand app map: a side menu with Trade folds to a 64 px rail while
  the agent panel is open, a top bar with the mode chip, kill switch, Agent and Donate, and
  a phone drawer with five tabs. Every displayed number carries its mode, source and age;
  an unknown is `—`, never `0`. The brand token stylesheet is generated from `design/tokens.json`
  by `tools/build-tokens.mjs` and checked for AA contrast by `tools/check-contrast.mjs`.
- New surfaces: `/portfolio`, `/exits`, `/automate`, `/sign-in`, `/onboarding` and
  `/gallery`. Reference galleries stay reachable from Settings → Developer only.
- `NEXT_TELEMETRY_DISABLED=1` is set in the scripts; do not re-enable telemetry.

## Layout

```
app/            routes, layout, global CSS
components/     shell, primitives, chart frames
lib/            typed fixtures (server view models)
e2e/            Playwright smoke and screenshot checks
```
