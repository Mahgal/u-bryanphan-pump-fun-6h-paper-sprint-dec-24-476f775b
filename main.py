"""Pump.fun 6H Paper Sprint (Dec 24 Alpha) — reserve-velocity bot.

What the kit says, in the numbers that matter here:
- 10 SOL of paper capital on a frozen 6-hour pump.fun replay,
  at most 5 open positions, one buy capped at 1% of a coin's
  real SOL reserve, about 1.25% of curve fees per side plus a
  fixed per-order fee, and 2 slots of latency on every order.
- A prize needs net PnL above zero after fees, a round trip of
  at least 0.01 SOL on at least 20 distinct coins, and maximum
  drawdown of 50% or less. Sitting in cash scores zero and
  takes nothing; marrying one coin fails the breadth rail.
- The window is collected after entries close, so nothing here
  can be tuned to the answer. The edge has to be structural.

The structural read: on pump.fun, price alone lies. A creator
can paint a green candle with their own SOL and pull it back.
What is harder to fake cheaply is *other people's* SOL staying
in the curve while trades keep printing. So this bot watches
the real reserve, not the candle:

- Every mint gets a short reserve history: (slot, real reserve)
  samples, thinned so a busy coin cannot grow the table without
  bound. A coin is buyable only when its reserve has grown at
  least 35% across roughly the last 600 slots (~4 minutes),
  the reserve itself sits between 1.5 and 60 SOL, at least 8
  trades have printed, and price is no more than 3x its first
  sight — demand arriving, not demand already exhausted.
- Stake is 0.04 SOL, clipped by the 1%-of-reserve cap, and
  never under 0.011 SOL, so each round trip clears the
  0.01 SOL guardrail with room for fees. Five concurrent
  stakes put at most 0.2 SOL at risk out of 10, which keeps
  the 50% drawdown rail out of reach by construction.
- Exits are mechanical and checked before entries every batch:
  take profit at +60% over cost, stop at -30%, a trailing exit
  30% under the peak once in profit, a time exit after about
  16 minutes, and an immediate exit if the reserve collapses
  under 0.4 SOL — the crowd leaving is the loudest signal on
  a bonding curve, louder than any candle.
- One buy per mint, ever. The guardrail pays for distinct
  coins, and re-entering a coin we just exited mostly means
  buying back our own exit liquidity at a worse price.

Determinism: every decision is a function of batch contents
and slot numbers. No clock, no randomness, no environment,
and all comparisons are integer arithmetic, so the two graded
executions produce byte-identical action logs.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# Entry window: proven inflow, not yet a finished move.
MIN_RESERVE = 3 * SOL // 2        # 1.5 SOL of strangers' money
MAX_RESERVE = 60 * SOL            # beyond this the move is mature
MIN_TRADES = 8                    # printed trades before trusting it
VELOCITY_SLOTS = 600              # look-back for reserve growth
VELOCITY_NUM = 135                # reserve must be >= 135% of look-back
VELOCITY_DEN = 100
MAX_PRICE_MULTIPLE = 3            # vs first sight; later is chasing
MAX_AGE_SLOTS = 6000              # ~40 min: old coins rarely revive

STAKE = SOL // 25                 # 0.04 SOL per coin
MIN_STAKE = 11_000_000            # 0.011 SOL, clears the round-trip rail

# Exit rails, as integer percents of cost so no float can flip a call.
TAKE_PROFIT_PCT = 160
STOP_LOSS_PCT = 70
TRAIL_PCT = 70                    # of peak value, only while in profit
MAX_HOLD_SLOTS = 2400             # ~16 minutes
COLLAPSE_RESERVE = 2 * SOL // 5   # 0.4 SOL: the crowd has left

SLIPPAGE_BPS = 3000               # wide: small stakes, fast curves

reserve_history = {}   # mint -> list of (slot, real_quote_reserves)
first_price = {}       # mint -> scaled price at first sight
peak_value = {}        # mint -> best position value seen, lamports
held_since = {}        # mint -> slot its position was first seen
traded = set()         # mints already bought; never rebuy
exiting = set()        # mints with a sell already sent


def scaled_price(curve):
    """Quote-per-token scaled by 1e12; integers only, no float drift."""
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves * 10**12 // curve.virtual_token_reserves


def observe(state, batch):
    """Sample reserve and price for every mint touched this batch."""
    for event in batch["events"]:
        mint = event["mint"]
        curve = state.curves.get(mint)
        if curve is None:
            continue
        price = scaled_price(curve)
        if price is not None and mint not in first_price:
            first_price[mint] = price
        history = reserve_history.setdefault(mint, [])
        # Thin samples to one per 50 slots; keep the look-back covered.
        if not history or state.slot - history[-1][0] >= 50:
            history.append((state.slot, curve.real_quote_reserves))
            cutoff = state.slot - VELOCITY_SLOTS - 200
            while len(history) > 2 and history[1][0] <= cutoff:
                history.pop(0)


def reserve_grew(mint, slot, reserve_now):
    """True when the reserve is up >=35% versus ~600 slots ago.

    The baseline sample must itself be recent (within the same
    look-back window observe() retains): without that, a coin not
    seen for a long stretch could pass on growth spread over far
    more than VELOCITY_SLOTS, which is not the velocity signal
    this entry is meant to buy.
    """
    history = reserve_history.get(mint) or []
    baseline = None
    baseline_slot = None
    for sample_slot, sample_reserve in history:
        if sample_slot <= slot - VELOCITY_SLOTS + 100:
            baseline_slot, baseline = sample_slot, sample_reserve
        else:
            break
    if not baseline or baseline_slot < slot - VELOCITY_SLOTS - 200:
        return False
    return reserve_now * VELOCITY_DEN >= baseline * VELOCITY_NUM


def exit_orders(state):
    """Mechanical exits first: freeing slots beats finding entries."""
    orders = []
    for mint in sorted(state.positions):
        if mint in exiting:
            continue
        held = state.positions[mint]
        curve = state.curves.get(mint)
        price = scaled_price(curve)
        if held.token_amount <= 0 or price is None or curve.complete:
            continue
        if mint not in held_since:
            held_since[mint] = state.slot
        value = held.token_amount * price // 10**12
        if value > peak_value.get(mint, 0):
            peak_value[mint] = value
        cost = held.cost_lamports
        peak = peak_value[mint]
        should_exit = (
            value * 100 >= cost * TAKE_PROFIT_PCT
            or value * 100 <= cost * STOP_LOSS_PCT
            or (value > cost and value * 100 <= peak * TRAIL_PCT)
            or state.slot - held_since[mint] >= MAX_HOLD_SLOTS
            or curve.real_quote_reserves < COLLAPSE_RESERVE
        )
        if should_exit:
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": held.token_amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            exiting.add(mint)
    return orders


def entry_orders(state, batch, room):
    """Buy reserve velocity, fastest inflow first, while slots allow."""
    if room <= 0:
        return []
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    scored = []
    seen = set()
    for event in batch["events"]:
        mint = event["mint"]
        if mint in seen or mint in traded or mint in state.positions:
            continue
        seen.add(mint)
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        reserve = curve.real_quote_reserves
        if not (MIN_RESERVE <= reserve <= MAX_RESERVE):
            continue
        if curve.trades < MIN_TRADES:
            continue
        if curve.created_slot is not None and state.slot - curve.created_slot > MAX_AGE_SLOTS:
            continue
        price = scaled_price(curve)
        first = first_price.get(mint)
        if price is None or not first or price > first * MAX_PRICE_MULTIPLE:
            continue
        if not reserve_grew(mint, state.slot, reserve):
            continue
        # Rank by reserve: the deepest proven inflow first.
        scored.append((reserve, mint))
    scored.sort(key=lambda item: (-item[0], item[1]))
    orders = []
    for _reserve, mint in scored:
        if len(orders) >= room or len(orders) >= caps["max_orders_per_batch"]:
            break
        amount = min(STAKE, state.max_buy_lamports(mint))
        if amount < MIN_STAKE or free < amount + tx:
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        traded.add(mint)
        free -= amount + tx
    return orders


def on_batch(state, batch):
    observe(state, batch)
    orders = exit_orders(state)
    caps = state.hello["caps"]
    # Sells sent now free their slot only when they fill, so entries
    # may use only the slots already free before this batch.
    room = caps["max_open_positions"] - state.committed_position_count()
    orders.extend(entry_orders(state, batch, room))
    return orders[: caps["max_orders_per_batch"]]


def selftest():
    assert MIN_STAKE > 10_000_000, "stake must clear the 0.01 SOL rail"
    assert STAKE * 5 <= SOL // 5, "five stakes risk at most 0.2 SOL"
    assert MIN_RESERVE < MAX_RESERVE
    # Velocity check on a synthetic history: +40% passes, +10% fails.
    reserve_history["probe"] = [(0, 2 * SOL), (300, 22 * SOL // 10)]
    assert reserve_grew("probe", 600, 28 * SOL // 10)
    assert not reserve_grew("probe", 600, 22 * SOL // 10)
    assert not reserve_grew("never-seen", 600, 5 * SOL)
    # A stale baseline must not pass: +40% spread over 10,000 slots
    # is drift, not the ~600-slot inflow the entry buys.
    reserve_history["stale"] = [(0, 2 * SOL)]
    assert not reserve_grew("stale", 10_000, 28 * SOL // 10)
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        makefun_bot.run(on_batch)
