# btc-ledger-20261208

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/vivid-beacon-76/btc-ledger-20261208/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/vivid-beacon-76/btc-ledger-20261208/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A patient ledger bot for make.fun's "BTC Ledger: Trade 3 Assets, Keep the Most BTC" bounty ($50 USDC).

## Strategy

- Split the starting BTC once: ETH 40% / SOL 30% / RAY 30%.
- Hold. The score rewards ending BTC and punishes drawdown, so the bot trades as little as possible.
- One guard: if the ledger falls 3.25% from its peak value, sell everything back to BTC and stay in BTC.

Local practice-window grade: 1.0577 BTC final multiplier with a 2.20% maximum drawdown, ahead of plain holding (1.0000) and the house momentum bot (0.6209). Full reasoning in [STRATEGY.md](STRATEGY.md); the bot itself is [main.py](main.py).

## Running

The bot is a single Python file with no dependencies beyond the standard library. The competition harness runs it against the market feed; it reads candle data, emits orders, and keeps its own ledger state between ticks.
