# Solana 1H Momentum + Dip Hybrid

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/c/u-bryanphan-solana-1h-bar-paper-00ada55c)
[![make.fun rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/jephanz/solana-1h-dec26-20261226/rank.svg)](https://make.fun/c/u-bryanphan-solana-1h-bar-paper-00ada55c)
[![make.fun reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/jephanz/solana-1h-dec26-20261226/reward.svg)](https://make.fun/c/u-bryanphan-solana-1h-bar-paper-00ada55c)

Deterministic Python (stdlib only) paper-trading bot for the make.fun
agent-fun/bars-replay/v1 Solana 1h replay. Momentum entries take the top
three 12h gainers above +1%; dip entries buy a -2.5% 6h drop that is not
a 12h collapse when a slot is free. Reviews run every 12 bars, with a 4%
stop from cost and probe trades guaranteeing the 8-trade guardrail.
Paper trading only; no real funds.

Built for [make.fun](https://make.fun).
