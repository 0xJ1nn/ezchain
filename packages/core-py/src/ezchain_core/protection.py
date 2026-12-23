# SPDX-License-Identifier: AGPL-3.0-or-later
"""Position protection arms: pure evaluation for paper exits. No I/O, no ledger writes.

An arm protects one open position. The engine evaluates arms on ticks and fires the
same OrderExecutor a manual order uses, so the ledger journals the close exactly like
any other fill (CONTRACT I1/I2). This module only decides, from persisted inputs,
whether an arm should trigger. Unknown or stale marks never trigger (I3).

Kinds: ``stop_loss`` (price or percent below entry), ``trailing_stop`` (percent or
price distance below the peak, above-water only), ``take_profit`` (single or
laddered). Profiles carry reusable defaults; a per-chain profile overrides the
global one. A smart profile carries inspectable rule descriptions only: no magic,
no claims of alpha.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Literal

ArmKind = Literal["stop_loss", "trailing_stop", "take_profit"]
ArmStatus = Literal["armed", "triggered", "cancelled", "expired"]
ProfileKind = Literal["manual", "smart"]
ProfileAction = Literal["hold", "exit_stop", "exit_trailing", "exit_take_profit"]

DEFAULT_STOP_LOSS_PCT = Decimal("8")
DEFAULT_TRAILING_PCT = Decimal("5")
DEFAULT_TAKE_PROFIT_PCT = Decimal("20")

_PROFILE_KEYS = {
    "stop_loss_pct",
    "trailing_pct",
    "take_profit_pct",
    "targets",
    "match",
    "move_stop_to_entry",
}

# The vocabulary the auto profile speaks (apps/api .../profiles/derive.py). A match
# rule may only name a tag the derivation can actually produce, so a typo fails
# validation instead of silently never matching.
MATCH_TYPES = frozenset({"stablecoin", "major", "meme", "bridged"})
MATCH_AGES = frozenset({"new", "young", "established"})
MATCH_LIQUIDITY = frozenset({"burned", "locked", "unlocked"})
MATCH_RISK = frozenset({"low", "high"})
_MATCH_KEYS = {"chain", "type", "ages", "liquidity", "risk"}


class ProtectionValidationError(ValueError):
    """A user-supplied protection parameter is missing or outside its range."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _decimal(raw: Any, key: str) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str, Decimal)):
        raise ProtectionValidationError(
            "PROTECTION_PARAM_TYPE", f"{key} must be a number, got {type(raw).__name__}"
        )
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ProtectionValidationError("PROTECTION_PARAM_TYPE", f"{key} must be a number") from exc
    if not value.is_finite():
        raise ProtectionValidationError("PROTECTION_PARAM_TYPE", f"{key} must be finite")
    return value


def _optional_decimal(params: Mapping[str, Any], key: str) -> Decimal | None:
    if key not in params or params[key] is None:
        return None
    return _decimal(params[key], key)


def _reject_unknown(params: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(params) - allowed)
    if unknown:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_UNKNOWN", f"unknown parameter(s): {', '.join(unknown)}"
        )


def _positive(value: Decimal, key: str) -> Decimal:
    if value <= 0:
        raise ProtectionValidationError("PROTECTION_PARAM_RANGE", f"{key} must be > 0")
    return value


def _bounded_pct(
    value: Decimal, key: str, *, cap: Decimal | None, inclusive: bool = True
) -> Decimal:
    """Bounds shared by profile construction and profile evaluation.

    A stop may take the price to zero (100%); a trailing give-back must leave a
    positive trigger, so 100% is refused. Take profit has no upper bound: a
    200% gain is a valid expectation, finite and positive are the only limits.
    """
    if value <= 0 or not value.is_finite():
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", f"{key} must be > 0 and finite")
    if cap is not None and (value > cap or (not inclusive and value == cap)):
        operator = "<=" if inclusive else "<"
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", f"{key} must be {operator} {cap}")
    return value


def _profile_pct(
    value: Any, key: str, *, cap: Decimal | None, inclusive: bool = True
) -> Decimal | None:
    """Kernel-side check: a typed profile carries exact Decimals, not floats."""
    if value is None:
        return None
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ProtectionValidationError("PROFILE_PARAM_TYPE", f"{key} must be a finite Decimal")
    return _bounded_pct(value, key, cap=cap, inclusive=inclusive)


@dataclass(frozen=True)
class TakeProfitLevel:
    price_usd: Decimal | None
    gain_pct: Decimal | None
    fraction: Decimal

    def threshold(self, avg_cost_usd: Decimal) -> Decimal | None:
        if self.price_usd is not None:
            return self.price_usd
        if self.gain_pct is not None and avg_cost_usd > 0:
            return avg_cost_usd * (Decimal(1) + self.gain_pct / Decimal(100))
        return None


@dataclass(frozen=True)
class ArmParams:
    kind: ArmKind
    price_usd: Decimal | None
    loss_pct: Decimal | None
    gain_pct: Decimal | None
    trailing_pct: Decimal | None
    trailing_price_usd: Decimal | None
    sell_fraction: Decimal
    levels: tuple[TakeProfitLevel, ...]
    # Trailing stops only: until the recorded peak reaches this price the arm
    # holds and never triggers. None keeps the pre-activation behaviour.
    activation_price_usd: Decimal | None = None


def _parse_levels(raw: Any) -> tuple[TakeProfitLevel, ...]:
    if not isinstance(raw, (list, tuple)) or len(raw) == 0:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_MISSING", "levels must be a non-empty list for a ladder"
        )
    levels: list[TakeProfitLevel] = []
    total = Decimal(0)
    basis: str | None = None
    last_threshold: Decimal | None = None
    for index, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            raise ProtectionValidationError(
                "PROTECTION_PARAM_TYPE", f"levels[{index}] must be an object"
            )
        _reject_unknown(entry, {"price_usd", "gain_pct", "fraction"})
        if "fraction" not in entry:
            raise ProtectionValidationError(
                "PROTECTION_PARAM_MISSING", f"levels[{index}].fraction is required"
            )
        fraction = _positive(_decimal(entry["fraction"], f"levels[{index}].fraction"), "fraction")
        if fraction > 1:
            raise ProtectionValidationError(
                "PROTECTION_PARAM_RANGE", f"levels[{index}].fraction must be <= 1"
            )
        price = _optional_decimal(entry, "price_usd")
        gain = _optional_decimal(entry, "gain_pct")
        if (price is None) == (gain is None):
            raise ProtectionValidationError(
                "PROTECTION_PARAM_MISSING",
                f"levels[{index}] needs exactly one of price_usd, gain_pct",
            )
        key = "price" if price is not None else "gain"
        if basis is None:
            basis = key
        elif basis != key:
            raise ProtectionValidationError(
                "PROTECTION_PARAM_RANGE", "ladder levels must share one price basis"
            )
        threshold = price if price is not None else gain
        assert threshold is not None
        _positive(threshold, f"levels[{index}] threshold")
        if last_threshold is not None and threshold <= last_threshold:
            raise ProtectionValidationError(
                "PROTECTION_PARAM_RANGE", "ladder levels must be strictly increasing"
            )
        last_threshold = threshold
        total += fraction
        levels.append(TakeProfitLevel(price_usd=price, gain_pct=gain, fraction=fraction))
    if total > 1:
        raise ProtectionValidationError(
            "PROTECTION_PARAM_RANGE", "ladder fractions must sum to <= 1"
        )
    return tuple(levels)


def validate_arm(kind: str, params: Mapping[str, Any] | None) -> ArmParams:
    """Parse and validate arm parameters. Unknown keys are rejected, as in strategy."""
    if params is None:
        params = {}
    if not isinstance(params, Mapping):
        raise ProtectionValidationError("PROTECTION_PARAM_TYPE", "params must be an object")
    if kind not in ("stop_loss", "trailing_stop", "take_profit"):
        raise ProtectionValidationError("PROTECTION_KIND_UNSUPPORTED", f"unsupported kind: {kind}")

    sell_fraction = Decimal(1)
    if "sell_fraction" in params and params["sell_fraction"] is not None:
        sell_fraction = _positive(
            _decimal(params["sell_fraction"], "sell_fraction"), "sell_fraction"
        )
        if sell_fraction > 1:
            raise ProtectionValidationError("PROTECTION_PARAM_RANGE", "sell_fraction must be <= 1")

    if kind == "stop_loss":
        _reject_unknown(params, {"price_usd", "loss_pct", "sell_fraction"})
        price = _optional_decimal(params, "price_usd")
        loss = _optional_decimal(params, "loss_pct")
        if (price is None) == (loss is None):
            raise ProtectionValidationError(
                "PROTECTION_PARAM_MISSING",
                "stop-loss needs exactly one of price_usd, loss_pct",
            )
        if price is not None:
            _positive(price, "price_usd")
        if loss is not None:
            _positive(loss, "loss_pct")
            if loss > 100:
                raise ProtectionValidationError("PROTECTION_PARAM_RANGE", "loss_pct must be <= 100")
        return ArmParams("stop_loss", price, loss, None, None, None, sell_fraction, ())

    if kind == "trailing_stop":
        _reject_unknown(
            params,
            {"trailing_pct", "trailing_price_usd", "activation_price_usd", "sell_fraction"},
        )
        pct = _optional_decimal(params, "trailing_pct")
        distance = _optional_decimal(params, "trailing_price_usd")
        activation = _optional_decimal(params, "activation_price_usd")
        if activation is not None:
            _positive(activation, "activation_price_usd")
        if (pct is None) == (distance is None):
            raise ProtectionValidationError(
                "PROTECTION_PARAM_MISSING",
                "trailing stop needs exactly one of trailing_pct, trailing_price_usd",
            )
        if pct is not None:
            _positive(pct, "trailing_pct")
            if pct >= 100:
                raise ProtectionValidationError(
                    "PROTECTION_PARAM_RANGE", "trailing_pct must be < 100"
                )
        if distance is not None:
            _positive(distance, "trailing_price_usd")
        return ArmParams(
            "trailing_stop", None, None, None, pct, distance, sell_fraction, (), activation
        )

    # take_profit
    if "levels" in params and params["levels"] is not None:
        _reject_unknown(params, {"levels"})
        return ArmParams(
            "take_profit",
            None,
            None,
            None,
            None,
            None,
            Decimal(1),
            _parse_levels(params["levels"]),
        )
    _reject_unknown(params, {"price_usd", "gain_pct", "sell_fraction"})
    price = _optional_decimal(params, "price_usd")
    gain = _optional_decimal(params, "gain_pct")
    if (price is None) == (gain is None):
        raise ProtectionValidationError(
            "PROTECTION_PARAM_MISSING",
            "take-profit needs exactly one of price_usd, gain_pct (or levels)",
        )
    if price is not None:
        _positive(price, "price_usd")
    if gain is not None:
        _positive(gain, "gain_pct")
    return ArmParams("take_profit", price, None, gain, None, None, sell_fraction, ())


@dataclass(frozen=True)
class ProtectionArm:
    id: str
    chain: str
    token_address: str
    token_symbol: str
    kind: ArmKind
    status: ArmStatus
    params: ArmParams
    peak_usd: Decimal | None
    triggered_level_indexes: tuple[int, ...]
    triggered_at: datetime | None
    order_id: str | None
    expires_at: datetime | None
    profile_id: str | None
    created_at: datetime | None
    updated_at: datetime | None


@dataclass(frozen=True)
class ProfileTarget:
    """One take-profit rung: sell ``size_pct`` of the position at ``gain_pct`` above entry."""

    gain_pct: Decimal
    size_pct: Decimal


@dataclass(frozen=True)
class ProfileMatch:
    """The auto-profile tags a smart profile applies to. Empty matches everything.

    Tags are exact matches against the derivation: a profile with no condition is
    the fallback and must sit last in the built-in table.
    """

    chain: str | None = None
    coin_type: str | None = None
    ages: tuple[str, ...] = ()
    liquidity: str | None = None
    risk: str | None = None

    def matches(
        self,
        *,
        chain: str | None = None,
        coin_type: str | None = None,
        age: str | None = None,
        liquidity: str | None = None,
        risk: str | None = None,
    ) -> bool:
        if self.chain is not None and self.chain != chain:
            return False
        if self.coin_type is not None and self.coin_type != coin_type:
            return False
        if self.ages and age not in self.ages:
            return False
        if self.liquidity is not None and self.liquidity != liquidity:
            return False
        if self.risk is not None and self.risk != risk:
            return False
        return True


@dataclass(frozen=True)
class ProtectionProfile:
    id: str
    name: str
    chain: str | None
    kind: ProfileKind
    stop_loss_pct: Decimal | None
    trailing_pct: Decimal | None
    take_profit_pct: Decimal | None
    rules: tuple[str, ...]
    created_at: datetime | None
    updated_at: datetime | None
    targets: tuple[ProfileTarget, ...] = ()
    match: ProfileMatch = ProfileMatch()
    move_stop_to_entry: bool = False


@dataclass(frozen=True)
class ArmEvaluation:
    action: Literal["hold", "trigger"]
    reason: str
    sell_fraction: Decimal
    level_index: int | None
    peak_usd: Decimal | None
    inputs: dict[str, Any]


@dataclass(frozen=True)
class ProfileDecision:
    """Result of one profile evaluation. All prices are exact Decimals."""

    action: ProfileAction
    trigger_price_usd: Decimal | None
    peak_usd: Decimal
    # Caller-supplied and computed prices, stringified for replay like ArmEvaluation.
    inputs: dict[str, Any]
    # The ladder rung that is due, and how much of the position it sells, as a
    # 0..1 fraction exactly as ArmEvaluation carries it.
    target_index: int | None = None
    sell_fraction: Decimal | None = None


@dataclass(frozen=True)
class ProfileSettings:
    """One validated profile, before it is stored."""

    stop_loss_pct: Decimal | None
    trailing_pct: Decimal | None
    take_profit_pct: Decimal | None
    rules: tuple[str, ...]
    targets: tuple[ProfileTarget, ...] = ()
    match: ProfileMatch = ProfileMatch()
    move_stop_to_entry: bool = False

    def params(self) -> dict[str, Any]:
        """The JSON stored on the row. Percentages stay exact decimal strings."""
        stored: dict[str, Any] = {}
        for key, value in (
            ("stop_loss_pct", self.stop_loss_pct),
            ("trailing_pct", self.trailing_pct),
            ("take_profit_pct", self.take_profit_pct),
        ):
            if value is not None:
                stored[key] = str(value)
        if self.targets:
            stored["targets"] = [
                {"gain_pct": str(target.gain_pct), "size_pct": str(target.size_pct)}
                for target in self.targets
            ]
        if self.match != ProfileMatch():
            stored["match"] = {
                "chain": self.match.chain,
                "type": self.match.coin_type,
                "ages": list(self.match.ages),
                "liquidity": self.match.liquidity,
                "risk": self.match.risk,
            }
        if self.move_stop_to_entry:
            stored["move_stop_to_entry"] = True
        return stored


def parse_targets(raw: Any) -> tuple[ProfileTarget, ...]:
    """Validate a ladder of partial take-profits: increasing gains, sizes <= 100%."""
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ProtectionValidationError("PROFILE_PARAM_TYPE", "targets must be a non-empty list")
    targets: list[ProfileTarget] = []
    total = Decimal(0)
    last_gain: Decimal | None = None
    for index, entry in enumerate(raw):
        if not isinstance(entry, Mapping):
            raise ProtectionValidationError(
                "PROFILE_PARAM_TYPE", f"targets[{index}] must be an object"
            )
        _reject_unknown(entry, {"gain_pct", "size_pct"})
        if "gain_pct" not in entry or "size_pct" not in entry:
            raise ProtectionValidationError(
                "PROFILE_PARAM_MISSING", f"targets[{index}] needs gain_pct and size_pct"
            )
        gain = _positive(_decimal(entry["gain_pct"], f"targets[{index}].gain_pct"), "gain_pct")
        size = _positive(_decimal(entry["size_pct"], f"targets[{index}].size_pct"), "size_pct")
        if size > 100:
            raise ProtectionValidationError(
                "PROFILE_PARAM_RANGE", f"targets[{index}].size_pct must be <= 100"
            )
        if last_gain is not None and gain <= last_gain:
            raise ProtectionValidationError(
                "PROFILE_PARAM_RANGE", "target gains must be strictly increasing"
            )
        last_gain = gain
        total += size
        targets.append(ProfileTarget(gain_pct=gain, size_pct=size))
    if total > 100:
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", "target sizes must sum to <= 100")
    return tuple(targets)


def parse_match(raw: Any) -> ProfileMatch:
    """Validate the auto-profile tags a smart profile matches on."""
    if raw is None:
        return ProfileMatch()
    if not isinstance(raw, Mapping):
        raise ProtectionValidationError("PROFILE_PARAM_TYPE", "match must be an object")
    _reject_unknown(raw, _MATCH_KEYS)

    def one(key: str, allowed: frozenset[str] | None) -> str | None:
        value = raw.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip():
            raise ProtectionValidationError("PROFILE_PARAM_TYPE", f"match.{key} must be a string")
        text = value.strip()
        if allowed is not None and text not in allowed:
            raise ProtectionValidationError(
                "PROFILE_PARAM_RANGE", f"match.{key} must be one of {', '.join(sorted(allowed))}"
            )
        return text

    ages_raw = raw.get("ages")
    ages: tuple[str, ...] = ()
    if ages_raw is not None:
        # An empty list is the canonical stored form of "no ages condition"
        # (ProfileSettings.params writes it), so it round-trips as ().
        if not isinstance(ages_raw, (list, tuple)):
            raise ProtectionValidationError("PROFILE_PARAM_TYPE", "match.ages must be a list")
        if not all(isinstance(age, str) and age in MATCH_AGES for age in ages_raw):
            raise ProtectionValidationError(
                "PROFILE_PARAM_RANGE",
                f"match.ages must be among {', '.join(sorted(MATCH_AGES))}",
            )
        ages = tuple(dict.fromkeys(ages_raw))
    chain = one("chain", None)
    if chain is not None and (len(chain) < 2 or len(chain) > 40):
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", "match.chain must be 2-40 chars")
    return ProfileMatch(
        chain=chain,
        coin_type=one("type", MATCH_TYPES),
        ages=ages,
        liquidity=one("liquidity", MATCH_LIQUIDITY),
        risk=one("risk", MATCH_RISK),
    )


def validate_profile_full(
    name: str,
    chain: str | None,
    kind: str,
    params: Mapping[str, Any] | None,
    rules: Sequence[str] | None,
) -> ProfileSettings:
    """Validate every profile field, including the ladder, match rules and stop move."""
    if not name or not name.strip() or len(name) > 120:
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", "name is required (1-120 chars)")
    if chain is not None and (len(chain) < 2 or len(chain) > 40):
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", "chain must be 2-40 chars")
    if kind not in ("manual", "smart"):
        raise ProtectionValidationError("PROFILE_KIND_UNSUPPORTED", f"unsupported kind: {kind}")
    if params is None:
        params = {}
    if not isinstance(params, Mapping):
        raise ProtectionValidationError("PROFILE_PARAM_TYPE", "params must be an object")
    _reject_unknown(params, _PROFILE_KEYS)
    bounds: dict[str, tuple[Decimal | None, bool]] = {
        "stop_loss_pct": (Decimal(100), True),
        "trailing_pct": (Decimal(100), False),
        "take_profit_pct": (None, True),
    }
    parsed: dict[str, Decimal] = {}
    for key, (cap, inclusive) in bounds.items():
        value = _optional_decimal(params, key)
        if value is not None:
            parsed[key] = _bounded_pct(value, key, cap=cap, inclusive=inclusive)
    targets = parse_targets(params.get("targets"))
    if "take_profit_pct" in parsed and targets:
        # The kernel ignores the single take-profit when a ladder is present,
        # so an armed take-profit from this profile would sell everything the
        # ladder meant to sell in parts. Refuse the pair instead (#871).
        raise ProtectionValidationError(
            "PROFILE_TAKE_PROFIT_CONFLICT",
            "name take_profit_pct or targets, not both",
        )
    match = parse_match(params.get("match"))
    raw_move = params.get("move_stop_to_entry")
    if raw_move is not None and not isinstance(raw_move, bool):
        raise ProtectionValidationError(
            "PROFILE_PARAM_TYPE", "move_stop_to_entry must be true or false"
        )
    if not parsed and not targets:
        raise ProtectionValidationError(
            "PROFILE_PARAM_MISSING", "a profile needs at least one default"
        )
    clean_rules: tuple[str, ...] = ()
    if rules is not None:
        if not all(isinstance(rule, str) for rule in rules):
            raise ProtectionValidationError("PROFILE_PARAM_TYPE", "rules must be strings")
        clean_rules = tuple(rule.strip() for rule in rules if rule.strip())
    if kind == "smart" and not clean_rules:
        raise ProtectionValidationError(
            "PROFILE_RULES_REQUIRED", "a smart profile must carry inspectable rules"
        )
    if kind == "manual" and clean_rules:
        raise ProtectionValidationError(
            "PROFILE_RULES_NOT_ALLOWED", "a manual profile carries no rules"
        )
    if kind == "manual" and match != ProfileMatch():
        raise ProtectionValidationError(
            "PROFILE_RULES_NOT_ALLOWED", "only a smart profile carries match rules"
        )
    return ProfileSettings(
        stop_loss_pct=parsed.get("stop_loss_pct"),
        trailing_pct=parsed.get("trailing_pct"),
        take_profit_pct=parsed.get("take_profit_pct"),
        rules=clean_rules,
        targets=targets,
        match=match,
        move_stop_to_entry=bool(raw_move),
    )


def validate_profile(
    name: str,
    chain: str | None,
    kind: str,
    params: Mapping[str, Any] | None,
    rules: Sequence[str] | None,
) -> tuple[Decimal | None, Decimal | None, Decimal | None, tuple[str, ...]]:
    """Validate profile fields; returns (stop_loss_pct, trailing_pct, take_profit_pct, rules).

    Kept as the legacy four-value view for callers that only read the single-threshold
    fields; ``validate_profile_full`` is the complete result.
    """
    settings = validate_profile_full(name, chain, kind, params, rules)
    return (
        settings.stop_loss_pct,
        settings.trailing_pct,
        settings.take_profit_pct,
        settings.rules,
    )


def resolve_profile(profiles: Sequence[ProtectionProfile], chain: str) -> ProtectionProfile | None:
    """Per-chain profile wins; otherwise the newest global; otherwise none."""
    per_chain: list[ProtectionProfile] = []
    global_: list[ProtectionProfile] = []

    def _key(p: ProtectionProfile) -> datetime:
        stamp = p.updated_at or p.created_at
        return (
            stamp.replace(tzinfo=UTC)
            if stamp is not None and stamp.tzinfo is None
            else (stamp or datetime.min.replace(tzinfo=UTC))
        )

    for profile in profiles:
        if profile.chain is not None and profile.chain == chain:
            per_chain.append(profile)
        elif profile.chain is None:
            global_.append(profile)
    if per_chain:
        return max(per_chain, key=_key)
    if global_:
        return max(global_, key=_key)
    return None


def _profile_stamp(profile: ProtectionProfile) -> datetime:
    stamp = profile.updated_at or profile.created_at
    if stamp is None:
        return datetime.min.replace(tzinfo=UTC)
    return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp


def _newest(profiles: Sequence[ProtectionProfile]) -> ProtectionProfile:
    return max(profiles, key=_profile_stamp)


# The built-in smart table, in the board's picker order. Display order is not
# match order: smart_profile tries every specific profile before the fallback
# with no conditions, wherever it sits here. Values are the approved board's.
BUILTIN_PROFILES: tuple[ProtectionProfile, ...] = (
    ProtectionProfile(
        id="builtin-fast-meme",
        name="Fast meme",
        chain=None,
        kind="smart",
        stop_loss_pct=Decimal("25"),
        trailing_pct=Decimal("15"),
        take_profit_pct=None,
        targets=(
            ProfileTarget(Decimal("50"), Decimal("40")),
            ProfileTarget(Decimal("100"), Decimal("35")),
            ProfileTarget(Decimal("200"), Decimal("25")),
        ),
        match=ProfileMatch(chain="solana", coin_type="meme", ages=("new", "young")),
        rules=(
            "Matches young Solana meme coins.",
            "Stop 25% below entry.",
            "Sell 40% at +50%, 35% at +100%, 25% at +200%.",
            "Trail 15% below the peak.",
        ),
        created_at=None,
        updated_at=None,
    ),
    ProtectionProfile(
        id="builtin-standard",
        name="Standard",
        chain=None,
        kind="smart",
        stop_loss_pct=Decimal("8"),
        trailing_pct=Decimal("4"),
        take_profit_pct=None,
        targets=(
            ProfileTarget(Decimal("10"), Decimal("40")),
            ProfileTarget(Decimal("20"), Decimal("35")),
            ProfileTarget(Decimal("35"), Decimal("25")),
        ),
        match=ProfileMatch(),
        rules=(
            "Matches every coin no other profile claims.",
            "Stop 8% below entry.",
            "Sell 40% at +10%, 35% at +20%, 25% at +35%.",
            "Trail 4% below the peak.",
        ),
        created_at=None,
        updated_at=None,
    ),
    ProtectionProfile(
        id="builtin-majors-swing",
        name="Majors swing",
        chain=None,
        kind="smart",
        stop_loss_pct=Decimal("2.5"),
        trailing_pct=Decimal("0.7"),
        take_profit_pct=None,
        targets=(
            ProfileTarget(Decimal("2.5"), Decimal("40")),
            ProfileTarget(Decimal("4.5"), Decimal("35")),
            ProfileTarget(Decimal("6.5"), Decimal("25")),
        ),
        match=ProfileMatch(coin_type="major"),
        rules=(
            "Matches major coins.",
            "Stop 2.5% below entry.",
            "Sell 40% at +2.5%, 35% at +4.5%, 25% at +6.5%.",
            "Trail 0.7% below the peak.",
        ),
        created_at=None,
        updated_at=None,
    ),
    ProtectionProfile(
        id="builtin-stablecoin",
        name="Stablecoin",
        chain=None,
        kind="smart",
        stop_loss_pct=Decimal("0.5"),
        trailing_pct=None,
        take_profit_pct=None,
        match=ProfileMatch(coin_type="stablecoin"),
        rules=("Matches stablecoins.", "Depeg guard: exit 0.5% below entry."),
        created_at=None,
        updated_at=None,
    ),
)


@dataclass(frozen=True)
class ProfileSelection:
    """The profile that applies, the smart pick beside it, and why."""

    profile: ProtectionProfile | None
    smart: ProtectionProfile | None
    source: Literal["choice", "chain", "smart", "default"] | None


def smart_profile(
    profiles: Sequence[ProtectionProfile],
    *,
    chain: str | None = None,
    coin_type: str | None = None,
    age: str | None = None,
    liquidity: str | None = None,
    risk: str | None = None,
) -> ProtectionProfile | None:
    """The auto-profile pick: a matching user smart profile, else the built-in table.

    The user's own smart profiles are searched first, newest first, so a saved
    profile refines the built-ins instead of being shadowed by them.
    """
    tags = {
        "chain": chain,
        "coin_type": coin_type,
        "age": age,
        "liquidity": liquidity,
        "risk": risk,
    }
    mine = [
        profile for profile in profiles if profile.kind == "smart" and profile.match.matches(**tags)
    ]
    if mine:
        return _newest(mine)
    # Match order is not display order: the condition-less fallback matches every
    # coin, so every specific built-in is tried before it.
    specific = [p for p in BUILTIN_PROFILES if p.match != ProfileMatch()]
    fallback = [p for p in BUILTIN_PROFILES if p.match == ProfileMatch()]
    for profile in (*specific, *fallback):
        if profile.match.matches(**tags):
            return profile
    return None


def select_exit_profile(
    profiles: Sequence[ProtectionProfile],
    chain: str,
    *,
    coin_type: str | None = None,
    age: str | None = None,
    liquidity: str | None = None,
    risk: str | None = None,
    profile_id: str | None = None,
) -> ProfileSelection:
    """Resolve the exit profile, the person's choice first.

    Precedence: an explicit choice, the newest profile saved for this chain, a
    matching user smart profile, the newest global profile, then the built-in
    smart pick. Built-ins never override a profile the person saved. The smart
    pick is reported beside the result either way, so the UI can show its badge
    without guessing.
    """
    smart = smart_profile(
        profiles,
        chain=chain,
        coin_type=coin_type,
        age=age,
        liquidity=liquidity,
        risk=risk,
    )
    if profile_id is not None:
        chosen = next(
            (profile for profile in (*BUILTIN_PROFILES, *profiles) if profile.id == profile_id),
            None,
        )
        if chosen is not None:
            return ProfileSelection(chosen, smart, "choice")
    per_chain = [profile for profile in profiles if profile.chain == chain]
    if per_chain:
        return ProfileSelection(_newest(per_chain), smart, "chain")
    user_smart = [
        profile
        for profile in profiles
        if profile.kind == "smart"
        and profile.match.matches(
            chain=chain,
            coin_type=coin_type,
            age=age,
            liquidity=liquidity,
            risk=risk,
        )
    ]
    if user_smart:
        return ProfileSelection(_newest(user_smart), smart, "smart")
    global_ = [profile for profile in profiles if profile.chain is None]
    if global_:
        return ProfileSelection(_newest(global_), smart, "default")
    if smart is not None:
        return ProfileSelection(smart, smart, "smart")
    return ProfileSelection(None, smart, None)


def evaluate_arm(
    arm: ProtectionArm,
    *,
    price_usd: Decimal | None,
    position_quantity: Decimal,
    position_avg_cost_usd: Decimal,
    stale: bool = False,
    now: datetime | None = None,
) -> ArmEvaluation:
    """Pure trigger decision from persisted inputs. Never places an order."""
    inputs: dict[str, Any] = {
        "kind": arm.kind,
        "status": arm.status,
        "price_usd": None if price_usd is None else str(price_usd),
        "position_quantity": str(position_quantity),
        "position_avg_cost_usd": str(position_avg_cost_usd),
        "peak_usd": None if arm.peak_usd is None else str(arm.peak_usd),
    }
    if arm.status != "armed":
        return ArmEvaluation("hold", "NOT_ARMED", Decimal(0), None, arm.peak_usd, inputs)
    if arm.expires_at is not None and now is not None:
        expiry = arm.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        moment = now.replace(tzinfo=UTC) if now.tzinfo is None else now
        if moment >= expiry:
            return ArmEvaluation("hold", "EXPIRED", Decimal(0), None, arm.peak_usd, inputs)
    if price_usd is None:
        return ArmEvaluation("hold", "PRICE_UNKNOWN", Decimal(0), None, arm.peak_usd, inputs)
    if stale:
        return ArmEvaluation("hold", "MARK_STALE", Decimal(0), None, arm.peak_usd, inputs)
    if position_quantity <= 0:
        return ArmEvaluation("hold", "NO_POSITION", Decimal(0), None, arm.peak_usd, inputs)

    params = arm.params
    if params.kind == "stop_loss":
        if params.price_usd is not None:
            threshold = params.price_usd
        elif params.loss_pct is not None and position_avg_cost_usd > 0:
            threshold = position_avg_cost_usd * (Decimal(1) - params.loss_pct / Decimal(100))
        else:
            return ArmEvaluation("hold", "INVALID_ARM", Decimal(0), None, arm.peak_usd, inputs)
        inputs["trigger_price_usd"] = str(threshold)
        if price_usd <= threshold:
            return ArmEvaluation(
                "trigger", "STOP_LOSS", params.sell_fraction, None, arm.peak_usd, inputs
            )
        return ArmEvaluation("hold", "ARMED", Decimal(0), None, arm.peak_usd, inputs)

    if params.kind == "take_profit":
        if params.levels:
            for index, level in enumerate(params.levels):
                if index in arm.triggered_level_indexes:
                    continue
                level_threshold = level.threshold(position_avg_cost_usd)
                if level_threshold is None:
                    return ArmEvaluation(
                        "hold", "INVALID_ARM", Decimal(0), None, arm.peak_usd, inputs
                    )
                inputs[f"level_{index}_trigger_usd"] = str(level_threshold)
                if price_usd >= level_threshold:
                    # Fractions name shares of the position the ladder was armed on, not
                    # of what is left after earlier rungs: rung i sells its share of the
                    # remaining position, so a ladder summing to 1 exits it completely
                    # instead of compounding down to a remainder.
                    already = sum(
                        (params.levels[i].fraction for i in arm.triggered_level_indexes),
                        Decimal(0),
                    )
                    remaining = Decimal(1) - already
                    fraction = (
                        level.fraction
                        if remaining <= 0
                        else min(level.fraction / remaining, Decimal(1))
                    )
                    return ArmEvaluation(
                        "trigger",
                        "TAKE_PROFIT_LEVEL",
                        fraction,
                        index,
                        arm.peak_usd,
                        inputs,
                    )
            return ArmEvaluation("hold", "ARMED", Decimal(0), None, arm.peak_usd, inputs)
        if params.price_usd is not None:
            threshold = params.price_usd
        elif params.gain_pct is not None and position_avg_cost_usd > 0:
            threshold = position_avg_cost_usd * (Decimal(1) + params.gain_pct / Decimal(100))
        else:
            return ArmEvaluation("hold", "INVALID_ARM", Decimal(0), None, arm.peak_usd, inputs)
        inputs["trigger_price_usd"] = str(threshold)
        if price_usd >= threshold:
            return ArmEvaluation(
                "trigger", "TAKE_PROFIT", params.sell_fraction, None, arm.peak_usd, inputs
            )
        return ArmEvaluation("hold", "ARMED", Decimal(0), None, arm.peak_usd, inputs)

    # trailing_stop: track only the above-water peak. Never above water means
    # no peak and no trigger, however far the price then falls (fairness).
    peak = arm.peak_usd
    above_water = price_usd > position_avg_cost_usd if position_avg_cost_usd > 0 else True
    if above_water:
        peak = price_usd if peak is None else max(peak, price_usd)
    inputs["peak_usd"] = None if peak is None else str(peak)
    if peak is None:
        return ArmEvaluation("hold", "ARMED", Decimal(0), None, None, inputs)
    if params.activation_price_usd is not None and peak < params.activation_price_usd:
        # The recorded peak (this tick included) has not reached the activation
        # price yet: the trail is not live, so it holds however far the price
        # has fallen from that peak. The peak itself is still returned, so the
        # caller records it and a later tick can activate the trail.
        inputs["activation_price_usd"] = str(params.activation_price_usd)
        return ArmEvaluation("hold", "ACTIVATION_NOT_REACHED", Decimal(0), None, peak, inputs)
    if params.trailing_pct is not None:
        threshold = peak * (Decimal(1) - params.trailing_pct / Decimal(100))
    elif params.trailing_price_usd is not None:
        threshold = peak - params.trailing_price_usd
    else:
        return ArmEvaluation("hold", "INVALID_ARM", Decimal(0), None, peak, inputs)
    inputs["trigger_price_usd"] = str(threshold)
    if price_usd <= threshold:
        return ArmEvaluation("trigger", "TRAILING_STOP", params.sell_fraction, None, peak, inputs)
    return ArmEvaluation("hold", "ARMED", Decimal(0), None, peak, inputs)


def _profile_price(value: Any, key: str) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ProtectionValidationError(
            "PROFILE_PRICE_INVALID", f"{key} must be a positive finite Decimal"
        )
    return value


def _scaled(price: Decimal, pct: Decimal, *, down: bool) -> Decimal:
    """price * (1 +/- pct/100) with enough precision to stay exact decimal."""
    precision = max(28, len(price.as_tuple().digits) + len(pct.as_tuple().digits) + 6)
    with localcontext() as ctx:
        ctx.prec = precision
        rate = pct / Decimal(100)
        return price * (Decimal(1) - rate if down else Decimal(1) + rate)


def evaluate(
    profile: ProtectionProfile,
    entry: Decimal,
    peak: Decimal | None,
    current: Decimal,
    *,
    triggered_target_indexes: tuple[int, ...] = (),
) -> ProfileDecision:
    """Pure buy-only kernel over a whole protection profile.

    ``entry`` is the position's average cost, ``peak`` is the highest price the
    caller has observed so far (``None`` on the first tick) and ``current`` is
    this mark. The caller owns every read and write: no clock, market, ledger or
    order is touched here. Ratcheting uses ``max(peak, current)``, so a lower
    mark never lowers the trigger; feed ``decision.peak_usd`` back as the next
    ``peak`` to carry the ratchet across ticks. Trailing only arms above water:
    a peak at or below entry never produces a trailing exit.

    ``triggered_target_indexes`` names the ladder rungs already sold, the same
    persisted input ``evaluate_arm`` reads from ``triggered_level_indexes``.
    The lowest rung that is reached and not yet sold is due: a mark that gaps
    past two rungs reports the first today and the second on the next
    evaluation once the caller has recorded the first, and a repeated
    evaluation at the same mark never reports a rung twice. Its
    ``sell_fraction`` is a fraction of the position (0..1), exactly what
    ``evaluate_arm`` returns for a ladder level; the stored ``size_pct`` is a
    percent and is converted here, at the one boundary.

    When several exits are due the order is stop loss, trailing profit, then
    take profit: the downside exits win. Hold carries no trigger price; the
    computed thresholds are always recorded in ``inputs`` for replay.

    A sell-side mirror is deliberately absent: the position model is long-only
    (``replay_position`` refuses negative quantities), so this profile is
    buy-only. Shorts would need a new position model, not a mirrored branch.
    """
    stop = _profile_pct(profile.stop_loss_pct, "stop_loss_pct", cap=Decimal(100), inclusive=True)
    trailing = _profile_pct(profile.trailing_pct, "trailing_pct", cap=Decimal(100), inclusive=False)
    take_profit = _profile_pct(profile.take_profit_pct, "take_profit_pct", cap=None)
    targets: list[tuple[Decimal, Decimal]] = []
    for target in profile.targets:
        gain = _profile_price(target.gain_pct, "target gain")
        size = _profile_price(target.size_pct, "target size")
        targets.append((gain, size))
    if sum((size for _, size in targets), Decimal(0)) > 100:
        raise ProtectionValidationError("PROFILE_PARAM_RANGE", "target sizes must sum to <= 100")
    ladder = tuple(targets)
    if stop is None and trailing is None and take_profit is None and not ladder:
        raise ProtectionValidationError(
            "PROFILE_PARAM_MISSING", "a profile needs at least one threshold"
        )

    entry_usd = _profile_price(entry, "entry")
    current_usd = _profile_price(current, "current")
    observed_peak = entry_usd if peak is None else _profile_price(peak, "peak")
    effective_peak = max(observed_peak, current_usd)
    inputs: dict[str, Any] = {
        "entry_usd": str(entry_usd),
        "peak_usd": str(observed_peak),
        "effective_peak_usd": str(effective_peak),
        "current_usd": str(current_usd),
    }

    # A ladder's first rung is the point that lets the stop move up to entry: the
    # peak ratchet says whether it was ever reached, so the move is stateless.
    first_target = ladder[0][0] if ladder else take_profit
    breakeven_reached = (
        profile.move_stop_to_entry
        and first_target is not None
        and effective_peak >= _scaled(entry_usd, first_target, down=False)
    )
    inputs["move_stop_to_entry"] = "true" if profile.move_stop_to_entry else "false"
    if breakeven_reached:
        inputs["stop_moved_to_entry"] = "true"

    if stop is not None:
        trigger = _scaled(entry_usd, stop, down=True)
        if breakeven_reached:
            trigger = max(trigger, entry_usd)
        inputs["stop_trigger_usd"] = str(trigger)
        if current_usd <= trigger:
            return ProfileDecision("exit_stop", trigger, effective_peak, inputs)

    if trailing is not None and effective_peak > entry_usd:
        trigger = _scaled(effective_peak, trailing, down=True)
        inputs["trailing_trigger_usd"] = str(trigger)
        if current_usd <= trigger:
            return ProfileDecision("exit_trailing", trigger, effective_peak, inputs)

    if ladder:
        sold = set(triggered_target_indexes)
        inputs["triggered_target_indexes"] = ",".join(
            str(index) for index in triggered_target_indexes
        )
        for index, (gain, size) in enumerate(ladder):
            trigger = _scaled(entry_usd, gain, down=False)
            inputs[f"target_{index}_trigger_usd"] = str(trigger)
            if index in sold:
                continue
            if current_usd >= trigger:
                return ProfileDecision(
                    "exit_take_profit",
                    trigger,
                    effective_peak,
                    inputs,
                    target_index=index,
                    sell_fraction=size / Decimal(100),
                )
    elif take_profit is not None:
        trigger = _scaled(entry_usd, take_profit, down=False)
        inputs["take_profit_trigger_usd"] = str(trigger)
        if current_usd >= trigger:
            return ProfileDecision(
                "exit_take_profit",
                trigger,
                effective_peak,
                inputs,
                sell_fraction=Decimal(1),
            )

    return ProfileDecision("hold", None, effective_peak, inputs)


def exit_retry_wait(failures: int, *, longest: float = 900) -> float:
    """Seconds an exit waits after its latest failed try.

    The first retry is immediate: a stop is urgent. A failure that repeats is not fixed by
    asking faster, and each try leaves an order and may pay a network fee, so the wait then
    doubles from 15 seconds up to ``longest``.
    """
    return 0.0 if failures < 2 else float(min(15 * 2 ** min(failures - 2, 6), longest))
