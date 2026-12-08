# Owner-approved design deltas

Every deliberate deviation from `design/wireframe/` in the visual pass is recorded here
with a reason. Format:

| Date | Screen | Delta | Why | Approved by |
|---|---|---|---|---|
| 2026-10-22 | All | Wireframe banner replaced by a `Fixture preview` banner; topbar tag reads `Workstation` | This is the app, not the wireframe. The fixture banner is the honest label for sample data with no API (CONTRACT I12). | owner-approved |
| 2026-10-22 | All | Provisional light tokens derived from the wireframe palette | M1 implements structure first; the dark `Instrument` visual pass in `design/BRIEF.md` is still pending. | owner-approved |
| 2026-10-22 | Dashboard | KPI totals reconciled to the position rows; Scamcoin shows the last executable value; attribution shares are net-PnL shares | The wireframe sample numbers contradicted each other. One model per number (CONTRACT I10) wins over copying the sample. | owner-approved |
| 2026-10-22 | Positions | KPI band uses the tile sums: executable $220.50, unrealized −$129.20 | The wireframe KPI band ($1,284.20 / +$86.40) did not match its own four tiles. One model per number wins. | owner-approved |
| 2026-10-22 | Markets | Secondary columns are hidden and the table scrolls horizontally at 390 px | Preserves column meaning and scannability; a card rewrite is a later design decision. | owner-approved |
| 2026-10-22 | Markets | Filter, sort, search and watchlist controls are rendered disabled with "not wired in M1" | No fake interactivity and no client-side filtering of fixture data. Real wiring is tracked in the watchlist item. | owner-approved |
| 2026-10-22 | Markets | Table footer says "Fixture order · page 1/1" and the page carries a fixture banner | The page must not imply a live feed or server-side pagination before the API exists. | owner-approved |
| 2026-10-22 | Token | Bonk quote panel uses $164.20 · 4.7% after fill; banked $46.20; safety count 7; RUNG +200% | The wireframe contradicted itself ($118.00/$125.69, $46.28, safety 6, +125%). One model per number (I10). | owner-approved |
| 2026-10-22 | Token | SCAM is a new fail-closed variant with NO SELL ROUTE, last exact quote $0.0041 retained, mark-based PnL labelled not executable | Demonstrates I3 without fabricating a route or a zero. | owner-approved |
| 2026-10-22 | Dashboard | Every fixture-driven panel carries a `FIXTURE` badge; the Risk subheading reads "fixture preview" | The KPI band is live, so an unlabelled fixture panel implied live data (CONTRACT I12). Badges are honesty labels, not a structural change. | owner-approved |
| 2026-10-23 | All | Sidebar ships at 240px expanded with 20px glyphs and an explicit user toggle to a 72px labelled rail; there is no automatic glyph rail at 1100px | The wireframe's automatic 64px rail hid labels and made discovery targets unreadable at common desktop widths. An explicit, persisted control keeps the expanded shell readable while preserving a compact option; the rail is 72px to keep 20px icons and 30px rows usable. | owner-approved |
| 2026-10-23 | All | Discovery-first navigation: Browse and Signals lead in Discovery, Signals is no longer under Automate, reference galleries move from the sidebar to `/more`, and mobile nav is Home / Browse / Signals / Positions / More | The product path is discover → understand → quote → trade; portfolio bookkeeping should not lead. The wireframe `assets/shell.js` is a static structural artifact: it has no persisted toggle and keeps its reference-gallery footer, while the production Next shell is the source of truth for navigation. | owner-approved |
| 2026-11-09 | Token | Quick-trade bar above the paper ticket (presets 50/100/250/custom, buy/sell toggle, explicit preview, single submit, landed cost sheet, protect-after-fill stop-loss form) | Adds a compact preset-driven path without a new API surface; presets are browser-local USD notionals; arming stays explicit. | owner-approved |

## Parity exceptions (sub-AA text pairs)

The board-vs-build parity gate (`apps/web/e2e/parity`) records the sub-AA text pairs it
finds in `design/parity-a11y-baseline.json` (18 entries: badges, delta pills, the
`PAPER` mode chip and the `Kill switch` label). Each is a pair of the board's own token
values (`packages/ui/src/tokens.css` matches `design/brand/tokens.css` at `9fb2b400`),
so changing them is a design decision, tracked by #344. A pair not in the baseline fails
the gate. Approved by: pending owner.

Rules:

- Structural changes (removed field, merged screen, new page) require a wireframe + docs
  update, not just a delta row.
- Visual changes (spacing, type, colour, elevation) do not need a row unless they change
  hierarchy or legibility.
