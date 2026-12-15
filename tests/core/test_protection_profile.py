# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden vectors for the pure whole-profile protection kernel.

One profile can carry a stop loss, a trailing profit and a take profit at once;
``evaluate`` decides from caller-supplied prices only. Every case here is pure:
no market read, clock, ledger, order or database is touched.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from ezchain_core.protection import (
    BUILTIN_PROFILES,
    ProfileMatch,
    ProfileTarget,
    ProtectionProfile,
    ProtectionValidationError,
    evaluate,
    select_exit_profile,
    smart_profile,
    validate_arm,
    validate_profile,
    validate_profile_full,
)


def make_profile(**thresholds: Any) -> ProtectionProfile:
    values: dict[str, Any] = {
        "stop_loss_pct": None,
        "trailing_pct": None,
        "take_profit_pct": None,
    }
    values.update(thresholds)
    return ProtectionProfile(
        id="profile-1",
        name="guarded",
        chain=None,
        kind="manual",
        rules=(),
        created_at=None,
        updated_at=None,
        **values,
    )


def test_hold_when_mark_is_inside_every_band() -> None:
    decision = evaluate(
        make_profile(
            stop_loss_pct=Decimal(8), trailing_pct=Decimal(5), take_profit_pct=Decimal(20)
        ),
        Decimal(100),
        Decimal(105),
        Decimal(100),
    )
    assert decision.action == "hold"
    assert decision.trigger_price_usd is None
    assert decision.peak_usd == Decimal(105)
    assert decision.inputs["stop_trigger_usd"] == str(Decimal("92.00"))
    assert decision.inputs["trailing_trigger_usd"] == str(Decimal("99.75"))
    assert decision.inputs["take_profit_trigger_usd"] == str(Decimal("120.0"))


def test_stop_exactly_at_trigger_exits() -> None:
    decision = evaluate(make_profile(stop_loss_pct=Decimal(8)), Decimal(100), None, Decimal(92))
    assert decision.action == "exit_stop"
    assert decision.trigger_price_usd == Decimal(92)


def test_stop_one_tick_above_trigger_holds() -> None:
    decision = evaluate(
        make_profile(stop_loss_pct=Decimal(8)), Decimal(100), None, Decimal("92.01")
    )
    assert decision.action == "hold"
    assert decision.trigger_price_usd is None


def test_stop_one_tick_below_trigger_exits() -> None:
    decision = evaluate(
        make_profile(stop_loss_pct=Decimal(8)), Decimal(100), None, Decimal("91.99")
    )
    assert decision.action == "exit_stop"
    assert decision.trigger_price_usd == Decimal(92)


def test_stop_threshold_uses_exact_decimal_arithmetic() -> None:
    entry, pct = Decimal("100.125"), Decimal("8.5")
    decision = evaluate(make_profile(stop_loss_pct=pct), entry, None, Decimal("91.614375"))
    assert decision.trigger_price_usd == Decimal("91.614375")
    assert decision.action == "exit_stop"


def test_trailing_exactly_at_trigger_exits() -> None:
    decision = evaluate(
        make_profile(trailing_pct=Decimal(5)), Decimal(100), Decimal(110), Decimal("104.5")
    )
    assert decision.action == "exit_trailing"
    assert decision.trigger_price_usd == Decimal("104.50")


def test_trailing_one_tick_above_trigger_holds() -> None:
    decision = evaluate(
        make_profile(trailing_pct=Decimal(5)), Decimal(100), Decimal(110), Decimal("104.51")
    )
    assert decision.action == "hold"


def test_trailing_one_tick_below_trigger_exits() -> None:
    decision = evaluate(
        make_profile(trailing_pct=Decimal(5)), Decimal(100), Decimal(110), Decimal("104.49")
    )
    assert decision.action == "exit_trailing"


def test_trailing_ratchets_up_when_current_exceeds_peak() -> None:
    profile = make_profile(trailing_pct=Decimal(5))
    rising = evaluate(profile, Decimal(100), Decimal(105), Decimal(110))
    assert rising.action == "hold"
    assert rising.peak_usd == Decimal(110)
    assert rising.inputs["trailing_trigger_usd"] == str(Decimal("104.50"))
    # Feeding the returned peak forward keeps the higher trigger on the next tick.
    falling = evaluate(profile, Decimal(100), rising.peak_usd, Decimal("104.5"))
    assert falling.action == "exit_trailing"
    assert falling.trigger_price_usd == Decimal("104.50")
    assert str(falling.trigger_price_usd) == rising.inputs["trailing_trigger_usd"]


def test_a_lower_mark_never_lowers_the_trigger() -> None:
    profile = make_profile(trailing_pct=Decimal(5))
    top = evaluate(profile, Decimal(100), Decimal(110), Decimal(110))
    lower = evaluate(profile, Decimal(100), top.peak_usd, Decimal(105))
    assert lower.action == "hold"
    assert lower.inputs["trailing_trigger_usd"] == top.inputs["trailing_trigger_usd"]
    assert lower.peak_usd == Decimal(110)


def test_peak_at_or_below_entry_never_arms_trailing() -> None:
    profile = make_profile(trailing_pct=Decimal(5))
    decision = evaluate(profile, Decimal(100), Decimal(100), Decimal(80))
    assert decision.action == "hold"
    assert "trailing_trigger_usd" not in decision.inputs
    underwater = evaluate(profile, Decimal(100), Decimal(95), Decimal(90))
    assert underwater.action == "hold"
    assert "trailing_trigger_usd" not in underwater.inputs


def test_first_tick_without_peak_uses_current_as_peak() -> None:
    decision = evaluate(make_profile(trailing_pct=Decimal(5)), Decimal(100), None, Decimal(120))
    assert decision.action == "hold"
    assert decision.peak_usd == Decimal(120)
    assert decision.inputs["peak_usd"] == str(Decimal(100))


def test_stop_loss_wins_over_trailing_when_both_are_due() -> None:
    decision = evaluate(
        make_profile(stop_loss_pct=Decimal(8), trailing_pct=Decimal(20)),
        Decimal(100),
        Decimal(110),
        Decimal(88),
    )
    assert decision.action == "exit_stop"
    assert decision.trigger_price_usd == Decimal(92)


def test_trailing_wins_over_take_profit_when_both_are_due() -> None:
    decision = evaluate(
        make_profile(trailing_pct=Decimal(30), take_profit_pct=Decimal(20)),
        Decimal(100),
        Decimal(140),
        Decimal(98),
    )
    assert decision.action == "exit_trailing"
    assert decision.trigger_price_usd == Decimal(98)


def test_take_profit_exactly_at_trigger_exits() -> None:
    decision = evaluate(make_profile(take_profit_pct=Decimal(20)), Decimal(100), None, Decimal(120))
    assert decision.action == "exit_take_profit"
    assert decision.trigger_price_usd == Decimal(120)
    # A single take-profit sells the whole position: the 0..1 fraction evaluate_arm uses.
    assert decision.sell_fraction == Decimal(1)


def test_take_profit_one_tick_below_trigger_holds() -> None:
    decision = evaluate(
        make_profile(take_profit_pct=Decimal(20)), Decimal(100), None, Decimal("119.99")
    )
    assert decision.action == "hold"


def test_take_profit_one_tick_above_trigger_exits() -> None:
    decision = evaluate(
        make_profile(take_profit_pct=Decimal(20)), Decimal(100), None, Decimal("120.01")
    )
    assert decision.action == "exit_take_profit"


def test_stop_only_profile_ignores_absent_thresholds() -> None:
    decision = evaluate(make_profile(stop_loss_pct=Decimal(8)), Decimal(100), None, Decimal(93))
    assert decision.action == "hold"
    assert "trailing_trigger_usd" not in decision.inputs
    assert "take_profit_trigger_usd" not in decision.inputs


def test_trailing_only_profile_ignores_absent_thresholds() -> None:
    decision = evaluate(
        make_profile(trailing_pct=Decimal(5)), Decimal(100), Decimal(110), Decimal(106)
    )
    assert decision.action == "hold"
    assert "stop_trigger_usd" not in decision.inputs
    assert "take_profit_trigger_usd" not in decision.inputs


def test_take_profit_only_profile_ignores_absent_thresholds() -> None:
    decision = evaluate(
        make_profile(take_profit_pct=Decimal(20)), Decimal(100), Decimal(110), Decimal(99)
    )
    assert decision.action == "hold"
    assert "stop_trigger_usd" not in decision.inputs
    assert "trailing_trigger_usd" not in decision.inputs


def test_empty_profile_is_refused() -> None:
    with pytest.raises(ProtectionValidationError) as caught:
        evaluate(make_profile(), Decimal(100), None, Decimal(100))
    assert caught.value.code == "PROFILE_PARAM_MISSING"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("stop_loss_pct", Decimal(0)),
        ("stop_loss_pct", Decimal(-1)),
        ("stop_loss_pct", Decimal("100.0001")),
        ("trailing_pct", Decimal(0)),
        ("trailing_pct", Decimal(-1)),
        ("trailing_pct", Decimal(100)),
        ("trailing_pct", Decimal("100.1")),
        ("take_profit_pct", Decimal(0)),
        ("take_profit_pct", Decimal(-5)),
        ("stop_loss_pct", 5.5),
        ("trailing_pct", "5"),
        ("take_profit_pct", True),
        ("stop_loss_pct", Decimal("NaN")),
        ("trailing_pct", Decimal("Infinity")),
    ],
)
def test_profile_percentage_refusals(key: str, value: Any) -> None:
    with pytest.raises(ProtectionValidationError) as caught:
        evaluate(make_profile(**{key: value}), Decimal(100), None, Decimal(100))
    assert caught.value.code in {"PROFILE_PARAM_TYPE", "PROFILE_PARAM_RANGE"}


@pytest.mark.parametrize(
    ("entry", "peak", "current"),
    [
        (0, None, Decimal(100)),
        (Decimal("NaN"), None, Decimal(100)),
        (Decimal(100), None, 0),
        (Decimal(100), None, "99"),
        (Decimal(100), Decimal(-1), Decimal(100)),
        (Decimal(100), Decimal("Infinity"), Decimal(100)),
        (5.0, None, Decimal(100)),
    ],
)
def test_price_inputs_are_refused(entry: Any, peak: Any, current: Any) -> None:
    with pytest.raises(ProtectionValidationError) as caught:
        evaluate(make_profile(stop_loss_pct=Decimal(8)), entry, peak, current)
    assert caught.value.code == "PROFILE_PRICE_INVALID"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("stop_loss_pct", "0"),
        ("stop_loss_pct", "101"),
        ("trailing_pct", "100"),
        ("trailing_pct", "-1"),
        ("take_profit_pct", "-2"),
    ],
)
def test_validate_profile_enforces_the_same_bounds(key: str, value: str) -> None:
    params = {key: value}
    with pytest.raises(ProtectionValidationError) as caught:
        validate_profile("guarded", None, "manual", params, None)
    assert caught.value.code == "PROFILE_PARAM_RANGE"


def test_validate_profile_keeps_exact_decimal_strings() -> None:
    stop, trailing, take, rules = validate_profile(
        "guarded", "solana", "manual", {"stop_loss_pct": "8.125", "take_profit_pct": "20"}, None
    )
    assert stop == Decimal("8.125")
    assert trailing is None
    assert take == Decimal(20)
    assert rules == ()


def test_decision_contains_no_float_anywhere() -> None:
    decision = evaluate(
        make_profile(stop_loss_pct=Decimal("8.5"), trailing_pct=Decimal(5)),
        Decimal("100.125"),
        Decimal(110),
        Decimal("91.6"),
    )
    values: list[Any] = [
        decision.action,
        decision.trigger_price_usd,
        decision.peak_usd,
        *decision.inputs.values(),
    ]
    assert not any(isinstance(value, float) for value in values)
    assert all(isinstance(value, (Decimal, str)) for value in values[1:])


# --- the extended profile model: ladder, match rules, smart table (issue #357) ---


def user_profile(name: str, **fields: Any) -> ProtectionProfile:
    values: dict[str, Any] = {
        "id": f"user-{name.lower().replace(' ', '-')}",
        "name": name,
        "chain": None,
        "kind": "manual",
        "stop_loss_pct": Decimal(8),
        "trailing_pct": None,
        "take_profit_pct": None,
        "rules": (),
        "created_at": None,
        "updated_at": None,
    }
    values.update(fields)
    return ProtectionProfile(**values)


def test_the_builtin_smart_table_carries_the_approved_board_values() -> None:
    table = {profile.name: profile for profile in BUILTIN_PROFILES}
    # The board's picker order (app.html xpick): display order, not match order.
    assert list(table) == ["Fast meme", "Standard", "Majors swing", "Stablecoin"]

    fast = table["Fast meme"]
    assert fast.stop_loss_pct == Decimal(25)
    assert fast.trailing_pct == Decimal(15)
    assert [(t.gain_pct, t.size_pct) for t in fast.targets] == [
        (Decimal(50), Decimal(40)),
        (Decimal(100), Decimal(35)),
        (Decimal(200), Decimal(25)),
    ]

    standard = table["Standard"]
    assert standard.stop_loss_pct == Decimal(8)
    assert standard.trailing_pct == Decimal(4)
    assert [t.gain_pct for t in standard.targets] == [Decimal(10), Decimal(20), Decimal(35)]

    swing = table["Majors swing"]
    assert swing.stop_loss_pct == Decimal("2.5")
    assert swing.trailing_pct == Decimal("0.7")
    assert [t.gain_pct for t in swing.targets] == [Decimal("2.5"), Decimal("4.5"), Decimal("6.5")]

    stable = table["Stablecoin"]
    assert stable.stop_loss_pct == Decimal("0.5")
    assert stable.targets == ()

    # Every built-in is inspectable: no rule is magic and each says what it matches.
    assert all(profile.rules for profile in BUILTIN_PROFILES)
    assert all(profile.kind == "smart" for profile in BUILTIN_PROFILES)


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"chain": "solana", "coin_type": "meme", "age": "young"}, "Fast meme"),
        ({"chain": "solana", "coin_type": "meme", "age": "new"}, "Fast meme"),
        # A meme older than a day is no longer the fast-meme case.
        ({"chain": "solana", "coin_type": "meme", "age": "established"}, "Standard"),
        # The chain is part of the match: a Base meme is not the Solana case.
        ({"chain": "base", "coin_type": "meme", "age": "young"}, "Standard"),
        ({"chain": "ethereum", "coin_type": "major"}, "Majors swing"),
        ({"chain": "solana", "coin_type": "stablecoin"}, "Stablecoin"),
        ({"chain": "solana", "coin_type": "bridged"}, "Standard"),
        ({"chain": "solana"}, "Standard"),
    ],
)
def test_the_smart_pick_follows_the_auto_profile_tags(tags: dict[str, Any], expected: str) -> None:
    picked = smart_profile((), **tags)
    assert picked is not None
    assert picked.name == expected


def test_a_saved_smart_profile_refines_the_builtin_table() -> None:
    mine = user_profile(
        "My memes",
        kind="smart",
        rules=("Matches memes.",),
        match=ProfileMatch(coin_type="meme"),
    )
    picked = smart_profile((mine,), chain="solana", coin_type="meme", age="young")
    assert picked is not None
    assert picked.name == "My memes"


def test_the_persons_choice_wins_over_the_smart_pick() -> None:
    per_chain = user_profile("Tight", chain="solana", stop_loss_pct=Decimal(5))
    selection = select_exit_profile(
        (per_chain,),
        "solana",
        coin_type="meme",
        age="young",
        profile_id="builtin-majors-swing",
    )
    assert selection.profile is not None
    assert selection.profile.name == "Majors swing"
    assert selection.source == "choice"
    # The smart pick is still reported, so the badge never guesses.
    assert selection.smart is not None
    assert selection.smart.name == "Fast meme"


def test_a_chain_profile_wins_over_the_smart_pick() -> None:
    per_chain = user_profile("Tight", chain="solana", stop_loss_pct=Decimal(5))
    selection = select_exit_profile((per_chain,), "solana", coin_type="meme", age="young")
    assert selection.profile is not None
    assert selection.profile.name == "Tight"
    assert selection.source == "chain"


def test_a_global_profile_is_the_last_user_choice_before_the_builtins() -> None:
    global_ = user_profile("Guarded")
    selection = select_exit_profile((global_,), "solana", coin_type="meme", age="young")
    assert selection.profile is not None
    assert selection.profile.name == "Guarded"
    assert selection.source == "default"
    assert selection.smart is not None
    assert selection.smart.name == "Fast meme"


def test_smart_mode_is_the_only_source_when_the_person_saved_nothing() -> None:
    selection = select_exit_profile((), "solana", coin_type="major")
    assert selection.profile is not None
    assert selection.profile.name == "Majors swing"
    assert selection.smart == selection.profile
    assert selection.source == "smart"


@pytest.mark.parametrize(
    "params",
    [
        # Sizes may not promise more than the whole position.
        {
            "stop_loss_pct": "8",
            "targets": [{"gain_pct": "10", "size_pct": "60"}, {"gain_pct": "20", "size_pct": "50"}],
        },
        # Rungs are ordered, like every other ladder in the kernel.
        {"targets": [{"gain_pct": "20", "size_pct": "10"}, {"gain_pct": "10", "size_pct": "10"}]},
        {"targets": [{"gain_pct": "10"}]},
        {"targets": [{"gain_pct": "10", "size_pct": "10", "price_usd": "5"}]},
        # A match tag comes from the derivation's vocabulary, never a typo.
        {"stop_loss_pct": "8", "match": {"type": "dogecoin"}},
        {"stop_loss_pct": "8", "match": {"ages": ["ancient"]}},
        {"stop_loss_pct": "8", "move_stop_to_entry": "yes"},
    ],
)
def test_validate_profile_full_refuses_bad_extensions(params: dict[str, Any]) -> None:
    with pytest.raises(ProtectionValidationError):
        validate_profile_full("extended", None, "smart", params, ["A rule."])


def test_validate_profile_full_keeps_the_ladder_and_match_exact() -> None:
    settings = validate_profile_full(
        "Young Solana coins",
        None,
        "smart",
        {
            "stop_loss_pct": "20",
            "targets": [
                {"gain_pct": "40", "size_pct": "50"},
                {"gain_pct": "120", "size_pct": "30"},
            ],
            "match": {"chain": "solana", "type": "meme", "ages": ["young"], "risk": "high"},
            "move_stop_to_entry": True,
        },
        ["Solana memes under a day."],
    )
    assert [(t.gain_pct, t.size_pct) for t in settings.targets] == [
        (Decimal(40), Decimal(50)),
        (Decimal(120), Decimal(30)),
    ]
    assert settings.match == ProfileMatch(
        chain="solana", coin_type="meme", ages=("young",), risk="high"
    )
    assert settings.move_stop_to_entry is True
    assert settings.params()["targets"] == [
        {"gain_pct": "40", "size_pct": "50"},
        {"gain_pct": "120", "size_pct": "30"},
    ]


def test_an_empty_ages_list_is_the_canonical_no_ages_form() -> None:
    # params() writes ages [] for a profile with no ages condition; merging a
    # PATCH into those stored params revalidates them, so [] reads back as ().
    settings = validate_profile_full(
        "extended",
        None,
        "smart",
        {"stop_loss_pct": "8", "match": {"type": "meme", "ages": []}},
        ["A rule."],
    )
    assert settings.match == ProfileMatch(coin_type="meme")


def test_a_manual_profile_carries_no_match_rules() -> None:
    with pytest.raises(ProtectionValidationError) as caught:
        validate_profile_full(
            "mine", None, "manual", {"stop_loss_pct": "8", "match": {"type": "meme"}}, None
        )
    assert caught.value.code == "PROFILE_RULES_NOT_ALLOWED"


def test_the_ladder_decides_one_rung_with_its_partial_size() -> None:
    profile = make_profile(
        targets=(ProfileTarget(Decimal(10), Decimal(40)), ProfileTarget(Decimal(20), Decimal(35)))
    )
    decision = evaluate(profile, Decimal(100), None, Decimal("119"))
    assert decision.action == "exit_take_profit"
    assert decision.target_index == 0
    # sell_fraction is a 0..1 fraction of the position, never the stored percent.
    assert decision.sell_fraction == Decimal("0.4")
    assert decision.trigger_price_usd == Decimal("110.0")

    # A mark that gaps past two rungs reports the lowest rung not yet sold, so
    # the first sale is never skipped; the caller journals it and passes the
    # rung back as triggered.
    gapped = evaluate(profile, Decimal(100), None, Decimal("121"))
    assert gapped.target_index == 0
    assert gapped.sell_fraction == Decimal("0.4")
    assert gapped.trigger_price_usd == Decimal("110.0")

    # A repeated evaluation at the same mark, with rung 0 recorded as sold,
    # reports rung 1 — never rung 0 again.
    repeated = evaluate(profile, Decimal(100), None, Decimal("121"), triggered_target_indexes=(0,))
    assert repeated.target_index == 1
    assert repeated.sell_fraction == Decimal("0.35")
    assert repeated.trigger_price_usd == Decimal("120.0")
    assert repeated.inputs["triggered_target_indexes"] == "0"

    # With every rung sold, the same mark holds instead of selling a rung twice.
    done = evaluate(profile, Decimal(100), None, Decimal("121"), triggered_target_indexes=(0, 1))
    assert done.action == "hold"
    assert done.target_index is None
    assert done.sell_fraction is None


def test_the_ladder_fraction_matches_evaluate_arm_meaning() -> None:
    # The same rung through the arm kernel: one fraction, one meaning (0..1).
    arm = validate_arm(
        "take_profit",
        {
            "levels": [
                {"gain_pct": "10", "fraction": "0.4"},
                {"gain_pct": "20", "fraction": "0.35"},
            ]
        },
    )
    profile = make_profile(
        targets=(ProfileTarget(Decimal(10), Decimal(40)), ProfileTarget(Decimal(20), Decimal(35)))
    )
    decision = evaluate(profile, Decimal(100), None, Decimal("119"))
    assert decision.sell_fraction == arm.levels[0].fraction == Decimal("0.4")


def test_move_stop_to_entry_after_the_first_target() -> None:
    profile = make_profile(
        stop_loss_pct=Decimal(20),
        targets=(ProfileTarget(Decimal(10), Decimal(40)),),
        move_stop_to_entry=True,
    )
    # The first target was reached on an earlier tick (its high is the peak), so the
    # stop is now entry, not 20% below it.
    moved = evaluate(profile, Decimal(100), Decimal(112), Decimal(100))
    assert moved.action == "exit_stop"
    assert moved.trigger_price_usd == Decimal(100)
    assert moved.inputs["stop_moved_to_entry"] == "true"

    # Before the target, the stop stays where it was.
    early = evaluate(profile, Decimal(100), Decimal(105), Decimal(100))
    assert early.action == "hold"
    assert early.inputs["stop_trigger_usd"] == "80.0"


def test_a_profile_with_both_single_take_profit_and_a_ladder_is_refused() -> None:
    # The kernel ignores the single take-profit when a ladder is present, so a
    # profile naming both would promise one exit and arm another (#871).
    with pytest.raises(ProtectionValidationError) as caught:
        validate_profile_full(
            "Ambiguous",
            None,
            "manual",
            {
                "take_profit_pct": "20",
                "targets": [{"gain_pct": "10", "size_pct": "40"}],
            },
            [],
        )
    assert caught.value.code == "PROFILE_TAKE_PROFIT_CONFLICT"
