# Pump.fun 6H Paper Sprint (Dec 24 Alpha)

[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/Mahgal/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/Mahgal/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-24-476f775b)

A reserve-velocity paper-trading bot for the make.fun pump.fun
6-hour replay. Free entry, verified from the official kit:
`competition.yaml` carries no `entry_fee` field and `RULES.txt`
has no entry-fee section.

## Idea

Price on a fresh bonding curve is cheap to paint; other people's
SOL staying in the curve is not. The bot samples every coin's real
reserve, buys only when that reserve has grown at least 35% over
roughly four minutes with trades printing and price still within
3x of first sight, stakes 0.04 SOL (never under the 0.011 SOL that
clears the 20-coin round-trip guardrail), and exits mechanically:
+60% take profit, -30% stop, 30% trailing exit in profit, a
16-minute time exit, and an immediate exit if the reserve
collapses under 0.4 SOL. One buy per mint, five positions at most,
so at most 0.2 of the 10 SOL bankroll is ever at risk.

## Run

`python3 -P -s main.py` speaks the kit protocol on stdin/stdout.
`python3 main.py --selftest` runs the built-in checks. Decisions
use only batch contents and slot numbers — no clock, no
randomness — so two runs produce byte-identical action logs.

## Files

- `main.py` — the entry, written for this competition.
- `vendor/makefun_bot.py` — the official kit SDK, unmodified.
- `.makefun/owner.json` — claim file naming the entrant's wallet.

MIT licensed; see `LICENSE`.
