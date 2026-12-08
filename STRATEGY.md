# Strategy: buy the alts once, hold them, guard the ledger

## The bet

The bot starts with 1.0 BTC and trades ETH, SOL and RAY quoted in BTC on
15-minute candles. The score is `final BTC × (1 − worst drawdown)`, so a
strategy must both finish ahead and avoid giving back along the way. Every
trade pays 0.3% and fills at the next candle's open, which punishes churn.

## What the development window showed

On the practice window (2026-12-01 → 12-04, 288 steps, replayed with the
house engine):

| approach | score | final BTC | worst DD | trades |
|---|---:|---:|---:|---:|
| hold everything (house baseline) | 1.000 | 1.000 | 0.0% | 0 |
| momentum baseline (house) | 0.621 | 0.788 | 21.2% | 440 |
| EMA-cross trend following | 0.90–0.94 | ~1.00 | 6–8% | 7–15 |
| Donchian breakout | 0.87–0.96 | 0.95–1.03 | 7–14% | 9–37 |
| momentum rotation | 0.71–0.83 | 0.86–0.92 | 10–18% | 35–68 |
| mean reversion (buy dips) | 1.010 | 1.019 | 0.9% | 5 |
| **buy & hold, ETH 40 / SOL 30 / RAY 30** | **1.058** | **1.081** | **2.2%** | **3** |

Active systems lose in this market: the alts trend up against BTC but with
choppy 15-minute pullbacks, so exits sell pullback bottoms, re-entries buy
back higher, and each round trip costs 0.6% in fees plus the open lag.
Holding captures the drift and pays almost nothing.

## The bot

1. **Buy once, at the open.** On each asset's first line it buys a fixed
   share of total holdings: ETH 40%, SOL 30%, RAY 30%. ETH carries the
   most because it is the least volatile of the three against BTC; the
   split keeps any single alt from sinking the ledger. All legs are above
   the 20% minimum trade size.
2. **Hold.** No exits on candles, crosses or pullbacks.
3. **Guard the ledger.** The bot tracks its own equity (BTC balance plus
   positions at latest closes) against its running peak. If equity falls
   **3.25%** below the peak it sells every position to BTC. The threshold
   sits just above the deepest normal pullback seen in the practice
   window (2.2–2.5%), so it never fires in a rally, but in a mirrored
   crash window (same volatility, alts down ~9%) it lifts the score from
   0.82 to 0.94 while leaving rally and chop windows untouched.
4. **Buy back only on a turned trend.** After a guard exit, an asset is
   bought again only when its close is back above its 48-step EMA, and
   the equity peak resets to the re-entry level so the guard measures the
   new leg rather than the old high.

## Bookkeeping

The bot keeps a shadow ledger in exact integer pBTC: BTC balance,
quantities, and pending orders, mirroring the house engine (fills at the
next candle's open, a buy's spend must fit the balance less pending buys).
A pending fill for another asset is valued at its latest close until that
asset's line arrives. No clock, no randomness, no network — the same
lines always give the same answers, and the bot is well inside the 300 s
wall budget (the whole 288-step replay takes well under a second).

## Scores (local replay of the house engine, practice window)

- Final BTC **1.0814**, worst drawdown **2.20%**, score **1.0577 BTC**,
  3 trades.
- House hold baseline: 1.0000. House momentum baseline: 0.6209.
- Stress checks (same engine): mirrored crash window 0.9404 (vs 0.8237
  without the guard), crash-then-rally 1.0504, rally-then-crash 0.9400,
  block-shuffled chop 1.065–1.067.
