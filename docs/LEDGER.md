# LEDGER — rounding policy and bank-grade controls

The append-only ledger is the only accountant (CONTRACT I1). This document is normative
for every money value the ledger writes or compares, and it maps the bank-style controls
this change implements and the ones that remain open under GH-155.

## 1. Money and units

- The ledger's settlement asset is USD. Money is an **integer number of minor units** at
  scale 8: `MONEY_QUANTUM` = `0.00000001` USD (`MONEY_SCALE = 8`). This is finer than
  the fiat cent so sub-cent fees and long-tail notionals stay exact; "to the cent" is a
  floor on precision, not a licence to round early.
- A token quantity (`amount`) is an exact `Decimal` at the storage scale (18). It is a
  quantity, not money: it is validated finite and exact, and it is never compared as if it
  were USD.
- Storage is exact on both supported databases: `NUMERIC(38, 8)` on Postgres and an exact
  decimal string on SQLite. No column is a float, and no float crosses a read path.
- Serialization keeps money as a decimal string. A JSON number is never money.

## 2. Rounding policy

1. **Half-even, once.** A value that has to be rounded is rounded at the ledger boundary
   with `ROUND_HALF_EVEN` ("banker's rounding"), the SQL and IEEE-754 default. Never round
   inside a loop; round the value you are about to journal.
2. **Computed values are quantized.** The boundary function is
   `ezchain_core.money.quantize_money`. It is applied to a notional derived from
   `quantity * price`, a bps fee (`notional * fee_bps / 10_000`), a derived cost basis, a
   partial sell's derived proceeds, the paper service's notional, fee and basis, the cost
   preview's `worst_case_out`, and — once, at `journal_from_fill` — the venue receipt's
   own `notional_usd` and `fee_usd`. A receipt is a *computed* value, not an explicit one:
   a partial fill's notional is `quantity * price` at the venue's precision, so it is
   rounded half-even here rather than refused as sub-quantum.
3. **Precision is derived, never ambient.** Every conversion and computation here sizes a
   `localcontext` from its operands' digit count (`exact_precision`), multiplies with
   `exact_product` and sums with `exact_sum`. Python's ambient context is 28 significant
   digits, and a notional may carry more: `to_minor_units`/`quantize_money`/`bps_fee` under
   that default silently round, and a balance check built on them would accept a group
   that is a whole minor unit out. A bare `quantity * price` is itself a rounding
   operation at ambient precision — quantizing its result afterwards cannot recover the
   dropped digits, which is a double round — so no money path multiplies without
   `exact_product`. A value that does not fit the derived precision **fails closed**
   (`SubQuantumError`); nothing is rounded "because it did not fit".
4. **Explicit values must be exact.** A value that is already on the quantum is written
   unchanged. A value with more than eight decimal places raises `SubQuantumError`; the
   ledger never absorbs, invents or silently rounds an explicit amount. Fail closed.
5. **Floats are refused.** A Python `float` at any money boundary raises
   `FloatMoneyError`. `Decimal(str(float))` is not an escape hatch: the exact value is
   already gone. Time budgets and ages may be floats; money may not.
6. **Comparisons are exact integer comparisons.** `to_minor_units()` converts an aligned
   `Decimal` to an integer; balance checks and the reconciliation read model sum integers
   and require exactly zero. There is no tolerance and no `abs(a - b) <= epsilon` anywhere
   in the ledger path: a persisted row that is not a whole number of minor units is
   *reported*, never quietly compared at a coarser scale. Token *quantities* are compared
   with a 1e-8 dust bound because they are 18-decimal quantities, not money; that bound is
   named `QUANTITY_TOLERANCE` and it is never applied to a USD figure.
7. **Presentation rounds only for display.** A formatted or rounded value is never fed
   back into the ledger.

| Case | Policy | Result |
|---|---|---|
| Buy notional from `quantity * price` | half-even, 8 dp | one journaled minor-unit amount |
| 30 bps fee on `0.0000033333` (exactly `9.9999e-9`) | half-even, 8 dp | `0.00000001` |
| 30 bps fee on `0.0000003333` (exactly `9.999e-10`) | half-even, 8 dp | `0` |
| `to_minor_units` of `1234567890123456789012.00000001`, ambient precision 28 | derived precision, exact | `123456789012345678901200000001` minor units, no rounding |
| `1234567890123456789012 * 1.000000010666666666666666666666`, ambient precision 28 | `exact_product`, then half-even | `1234567903292180950328.87241613`; the ambient product quantizes to `...87241600`, thirteen minor units short |
| `3 * 1.000000001666666666666666666667` | `exact_product`, then half-even | `3.00000001`; the ambient product rounds to `3.000000005000000000000000000` and quantizes to `3.00000000` |
| Partial fill receipt `notional_usd=33.33333333333333333333333332` | computed, quantized at `journal_from_fill` | journaled as `33.33333333` |
| Cost preview with `venue_fee_usd=0.500000001` | venue leg quantized before the max | `fill_fee_usd=0.50000000` (the journaled fee) |
| Explicit `notional_usd=1.000000001` | fail closed | `SubQuantumError` |
| `usd_value=0.1` (float) | fail closed | `FloatMoneyError` |
| Group sums to `0.00000001` | fail closed | `LedgerError` |
| Group sums to `0` | accepted | exact double entry |

### 2.1 This change moves the fee quantum from 1e-6 to 1e-8

The bps fee used to be quantized to `0.000001`; it is now quantized to `MONEY_QUANTUM`
(`0.00000001`). **Fees that were previously journaled correctly under the old rule change
under the new one, and not only dust:** the old rule discarded every digit past the sixth;
the new rule keeps them down to the ledger's own unit, so any fee whose exact
`notional * fee_bps / 10_000` has more than six decimals moves. A fee that is already a
whole micro-dollar is unchanged.

| Notional | Fee bps | Exact fee | Old journaled (1e-6) | New journaled (1e-8) |
|---|---|---|---|---|
| `0.0000033333` | 30 | `0.0000000099999` | `0.000000` | `0.00000001` |
| `0.00000101` | 50 | `0.00000000505` | `0.000000` | `0.00000001` |
| `0.000412` | 30 | `0.000001236` | `0.000001` | `0.00000124` |
| `1234.5678` | 30 | `3.7037034` | `3.703703` | `3.70370340` |
| `100` | 30 | `0.3` | `0.300000` | `0.30000000` (same value) |
| `0.0000003333` | 30 | `0.0000000009999` | `0.000000` | `0` (same value) |

No published row is rewritten: the ledger is append-only, so a fee journaled under the old
rule keeps its old value and its group still balances exactly. Nothing recomputes a
historical fee at the new scale — a read model compares a fee to the journal that recorded
it — so an old row is reported only when it disagrees with its own legs, never for being a
micro-dollar coarse.

## 3. Accounts and the journal paths that exist

Every entry belongs to exactly one **book**: `paper` or `live`. The account names are the
same in both books; the `book` column is the partition (`docs/DECISIONS.md` ADR-0056), so a
paper read filters `book = 'paper'` and can never sum a live row. `book_for_mode` in
`ezchain_core.ledger` is the only mapping from the server's execution mode; no caller and
no request names a book. Today only the paper book is written.

- `cash:USD` — settlement cash. Its balance is the sum of its legs; no scalar caches it.
- `position:{chain}:{token}` — a held token quantity and its USD cost basis.
- `fees:USD` — fees paid, expensed from cash.
- `pnl:realized:USD` — gross realized PnL on sells (the fee is its own leg).
- `equity:genesis` — the single starting-capital contra leg.
- `funding:USD` — the contra leg of a no-risk paper top-up (`funding_entries`, group
  `funding:{order.id}`). It is neither equity nor PnL: funded capital stays
  distinguishable from trading results.

The ledger has exactly these credit paths: **genesis** once per deployment, and
**funding** top-ups. **There is no withdrawal or transfer journal in this slice.** Paper
cash leaves the book only by being spent on a fill's notional or fee; nothing credits it
back out to an external account. The mixed-tape property says this explicitly instead of
implying an exit path that does not exist.

## 4. Controls

Implemented by this change:

| Control | Evidence |
|---|---|
| Double-entry completeness | `assert_balanced` requires an exact zero minor-unit sum; the buy/sell/genesis/funding factories assert it before returning. `tests/paper/test_ledger_hardening.py`, `tests/paper/test_accounting.py`. |
| Exact minor-unit accounting | `packages/core-py/src/ezchain_core/money.py` (`exact_precision`, `exact_product`, `exact_sum`, `to_minor_units`); zero-drift property test over eight seeded 250-operation **mixed** tapes (funding, explicit and derived notionals, full exits, derived partial sells). |
| Reconciliation | `apps/api/src/ezchain_api/services/reconciliation.py` re-derives every journal group, fill, position and cash figure from persisted rows and compares money as exact integer minor units. `tests/paper/test_reconciliation.py`, `tests/paper/test_property.py`. |
| Immutability evidence | `ledger_digest` / `seal_entries` / `verify_seal`: a chained SHA-256 over the ordered tape. Each link is canonical JSON (`ezchain.ledger/v3`) covering the index, account, asset, amount, USD value, kind, `group_id`, `created_at`, `wallet_id`, the agent bucket (`bucket_id`), the actor (`actor_kind`, `actor_id`) and the book. Any changed field changes the head, and no two distinct entries can serialize to the same payload. `tests/paper/test_ledger_hardening.py`. |
| Book separation | `ledger_entries.book` is `paper` or `live`, NOT NULL with a `paper` default; `ledger_read.ledger_query` scopes every read model to one book; the genesis single-writer index is per book. A paper read cannot sum a live row even when both share an account name. `tests/property/test_ledger_properties.py`, `tests/api/test_ledger_book_split.py`. |
| Replay determinism | `replay_balances` / `replay_position` project one ordered tape to canonical, account-sorted amounts and USD minor units, summing with `exact_sum`; the same tape always produces the same balances and seal. |
| Period lock | `ledger_periods.lock_period` records a book, a time range, the entry count and the chained head of that range; `assert_unlocked` refuses a journal leg dated inside it with `PERIOD_LOCKED`. Locks cannot overlap per book. `tests/api/test_ledger_periods.py`. |
| Forensic verification | `ezchain-ledger verify --from --to [--book]` re-derives a period's seal, every group's balance and the book's end balances from the persisted rows, and compares the digest with the lock's record. Canonical JSON, same tape prints the same bytes; a difference exits non-zero. `tests/api/test_ledger_cli.py`. |

The seal commits to `group_id`, `created_at`, `wallet_id`, `bucket_id` and the actor, so a
tape whose attribution — including which agent bucket a cash leg charged — was edited is a
different tape. `entry_from_row` projects a persisted
`ledger_entries` row into the sealed entry, which is what a forensic export re-verifies.

A seal mismatch does not name the entry that changed. The seal row stores only the tape's
count and chained head, so a refusal can say the tape no longer matches that head but not
which leg was edited, added or removed: locating one needs per-entry links recorded at seal
time, which the seal row does not keep. What is guaranteed is the refusal itself: every
field of an entry is covered (`tests/paper/test_ledger_hardening.py::test_a_single_mutated_field_anywhere_fails_verification`
mutates each dataclass field in turn), so no single-field edit anywhere in the tape verifies.

Delivered and still partial:

- **On-chain verification service** — delivered by `services/onchain.py`: an async pass
  over one book's held positions against an injected chain capability, with
  `RECONCILE_DRIFT`/`RECONCILE_UNVERIFIED`, an alert-feed entry, a `ledger_quarantine` row
  that blocks new risk on that chain, and no ledger write. It has no shipped chain reader
  and no boot hook yet, so nothing runs it in a deployment.
- **Withdrawal / transfer journal** — no path exists, so there is nothing to harden yet.
  When one is added it needs its own contra account and the same exactness.

The seal is computed over a tape supplied by the caller. A locked period persists its
count and head, so verification compares against a stored record; anchoring that head
outside the database is still the next immutability step. Until then the seal is
tamper-evidence within one process, export or locked period.

## 5. Using the seal and replay

```python
from ezchain_core.ledger import replay_balances, seal_entries, verify_seal

seal = seal_entries(tape)          # LedgerSeal(count=..., head=...)
verify_seal(tape, seal)            # raises LedgerTamperedError on any difference
for row in replay_balances(tape):  # canonical, account-sorted
    print(row.account, row.amount, row.usd_minor)
```

A forensic export is the ordered tape plus its seal. Re-verifying the export re-runs
`verify_seal` and the reconciliation report; a mismatch is evidence, never something the
reader repairs in place.

The product does not run these Python functions: `apps/api` serves the same seal,
verification order and replay projection from the Rust kernels through the compiled bridge
(`ezchain_api.native`), and a missing bridge refuses the journal rather than falling back.
The Python functions above stay as the oracle the recorded parity corpus is generated from
(ADR-0062).

The shipped command is `ezchain-ledger verify`:

```bash
ezchain-ledger verify --from 2026-11-01T00:00:00Z --to 2026-12-01T00:00:00Z --book paper
```

It prints one canonical JSON object: the period's `entries` and `head`, its `groups`, any
`interleaved_groups`, the book's `balances` at the period end, the `locked` record it
compared with, and `ok`/`differences`. Exit `0` is a clean re-derivation, `1` is a
difference, `2` is a malformed period.

## 6. Verification

```bash
env -u PYTHONPATH .venv/bin/pytest tests/paper -q -k "ledger or rounding or drift or minor"
```

`tests/paper/test_ledger_hardening.py` proves the policy on the arithmetic itself:
floats and sub-minor values fail closed, a one-minor-unit imbalance at a 22-integer-digit
notional is rejected, a product under the ambient 28-digit context is shown to be a
different number from `exact_product` (thirteen minor units at 22 integer digits, one at
three), the v1 `"|"` payload is forged to produce one head for two different
entries and the shipped seal is shown to split them, a tape whose group/time/wallet/actor
changed is a different head, the same tape produces the same seal and replay, a changed
entry is detected, the §2.1 fee table is pinned row by row against both quanta, and eight
seeded 250-operation mixed tapes (funding top-ups, explicit and derived notionals, full
exits, derived partial sells) conserve every minor unit with zero drift.

`tests/executor/test_pipeline.py` covers the receipt boundary: a partial fill whose notional
is a repeating-decimal division result is journaled from the quantized receipt with no
exception, and a receipt the journal cannot book surfaces as `journal_error` with the fill
attached rather than as a traceback.

Any change to a money formula needs an exact-conservation test and an entry in
`docs/DECISIONS.md` when it moves a boundary.
