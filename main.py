# BTC Ledger bot (agent-fun/btc-ledger/v1): buy, hold, and guard the ledger.
#
# What the dev window taught (288 steps, 2026-12-01..04, ETH/SOL/RAY quoted
# in BTC; every number below is a local replay of the house engine):
#   - The alts drifted up against BTC (+7 to +10% over the window) but with
#     choppy 15-minute pullbacks. Every active system tried — EMA crosses,
#     Donchian breakouts, momentum rotation, fast exits — lost money (scores
#     0.62-0.96) because the 0.3% fee plus the fill-at-next-open lag eats
#     each round trip and exits sell pullback bottoms.
#   - Simply holding the alts scored 1.05-1.07 (final BTC ~1.08, worst
#     drawdown ~2%). Holding beats the hold-everything baseline (1.000) and
#     crushes the house momentum baseline (0.621).
#   - So this bot barely trades. It buys once, at the open, and then only
#     moves to protect the ledger: if estimated equity falls 3.25% below its
#     running peak it sells everything to BTC. A mirrored crash window
#     (same volatility, alts down ~9%) scores 0.94 with the guard against
#     0.82 without it, while rally and chop windows are untouched (the guard
#     never fires there). After an exit it buys back only when the asset's
#     close is back above its 48-step EMA, and the peak resets to the
#     re-entry equity so the guard measures the new leg, not the old high.
#
# Weights: ETH 40 / SOL 30 / RAY 30 of total holdings. ETH is the least
# volatile of the three against BTC, so it carries the most; the split keeps
# no single alt able to sink the ledger. The 20%-of-holdings minimum trade
# size is respected everywhere (the smallest leg is 30%).
#
# The bot keeps its own shadow ledger in exact integer pBTC, mirroring the
# house engine: a buy's spend must fit the BTC balance less pending buys, an
# order fills at the next candle's open, and a pending fill for another
# asset is valued at its latest close until that asset's line arrives.
# No clock, no randomness: the same lines always give the same answers.
#
# Protocol: one JSON object per line on stdin, one decision per line on stdout.
#   in:  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#   out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}  (N whole, 20..100)
# Prices are integer strings in pBTC (10^-12 BTC) per whole unit.

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
FEE_DEN = 10_000
FEE_BPS = 30
EMA_SCALE = 10 ** 6

UNIVERSE = ("ETH", "SOL", "RAY")
WEIGHTS = {"ETH": 40, "SOL": 30, "RAY": 30}   # percent of total holdings
GUARD_BP = 325                                # equity drawdown guard, bp
REENTER_N = 48                                # re-entry EMA length, steps


def after_fee(x):
    return (x * (FEE_DEN - FEE_BPS)) // FEE_DEN


def value(qty, price):
    return (qty * price) // PBTC


class Asset:
    __slots__ = ("closes", "ema", "qty", "pending", "latest", "entry_peak")

    def __init__(self):
        self.closes = 0
        self.ema = None       # 48-step EMA of closes, fixed point (x EMA_SCALE)
        self.qty = 0
        self.pending = None   # (side, amount, t_decided); amount = spend or qty
        self.latest = 0
        self.entry_peak = 0


class Bot:
    def __init__(self):
        self.btc = PBTC  # 1.0 BTC of paper money
        self.assets = {a: Asset() for a in UNIVERSE}
        self.peak = PBTC

    # -- shadow ledger -------------------------------------------------
    def apply_pending(self, name, t, open_px):
        """Apply this asset's pending order if it was decided on the step just
        closed (it filled at this candle's open); otherwise it was rejected
        (no candle at the next step) and simply drops."""
        a = self.assets[name]
        if a.pending is None:
            return
        side, amount, t_dec = a.pending
        a.pending = None
        if t != t_dec + STEP_MS:
            return
        if side == "buy":
            q = (after_fee(amount) * PBTC) // open_px
            if q > 0:
                self.btc -= amount
                a.qty += q
        else:
            gross = value(amount, open_px)
            self.btc += after_fee(gross)
            a.qty = max(0, a.qty - amount)

    def estimate(self, t):
        """Estimated (BTC balance, per-asset qty, equity) after applying every
        settled (last-step) pending fill at its asset's latest close, a proxy
        for the true open. Same-step pendings are untouched: their spend is
        still BTC and their quantity unchanged, exactly as the engine sees
        them at decision time."""
        btc = self.btc
        qty = {}
        for name, a in self.assets.items():
            q = a.qty
            p = a.pending
            if p is not None and p[2] == t - STEP_MS:
                side, amount, _ = p
                if side == "buy":
                    btc -= amount
                    if a.latest:
                        q += (after_fee(amount) * PBTC) // a.latest
                else:
                    btc += after_fee(value(amount, a.latest))
                    q -= amount
            qty[name] = q
        equity = btc
        for name, q in qty.items():
            if q > 0:
                equity += value(q, self.assets[name].latest)
        return btc, qty, equity

    def afford(self, t):
        """Largest new-buy spend the engine will accept: estimated BTC less
        the spends of buys already pending this step, with a 1% haircut for
        the open proxy on other assets' pending fills."""
        btc, _, _ = self.estimate(t)
        waiting = sum(a.pending[1] for a in self.assets.values()
                      if a.pending is not None and a.pending[0] == "buy"
                      and a.pending[2] == t)
        return max(0, (btc - waiting) * 99 // 100)

    # -- one line ------------------------------------------------------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return {"action": "hold"}
        if not isinstance(c, dict):
            return {"action": "hold"}
        name, t = c.get("asset"), c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if name not in self.assets or type(t) is not int:
            return {"action": "hold"}
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return {"action": "hold"}
        if len(open_s) > 20 or len(close_s) > 20:
            return {"action": "hold"}
        open_px, close_px = int(open_s), int(close_s)
        if open_px <= 0 or close_px <= 0:
            return {"action": "hold"}
        a = self.assets[name]

        self.apply_pending(name, t, open_px)
        a.latest = close_px
        a.closes += 1
        if a.ema is None:
            a.ema = close_px * EMA_SCALE
        else:
            a.ema += (close_px * EMA_SCALE - a.ema) * 2 // (REENTER_N + 1)

        _, qty, equity = self.estimate(t)
        if equity > self.peak:
            self.peak = equity
        holding = qty[name] > 0
        if holding and close_px > a.entry_peak:
            a.entry_peak = close_px

        # The guard: equity 3.25% below its running peak sells everything.
        guarded = equity * 10_000 < self.peak * (10_000 - GUARD_BP)
        if guarded and holding:
            a.pending = ("sell", qty[name], t)
            a.entry_peak = 0
            return {"action": "sell", "pct": 100}

        # Not holding: buy the leg once, at the open; buy back after a guard
        # exit only when the trend has turned back up (close over the
        # 48-step EMA). Re-entering from flat resets the peak so the guard
        # measures the new leg.
        if not holding:
            first = a.closes == 1
            turned_up = (a.closes >= REENTER_N and a.ema is not None
                         and close_px * EMA_SCALE > a.ema)
            if first or turned_up:
                if not first:
                    self.peak = equity
                spend = min(equity * WEIGHTS[name] // 100, self.afford(t))
                if spend * 100 >= equity * 20:
                    pct = spend * 100 // equity
                    if pct > 100:
                        pct = 100
                    a.pending = ("buy", equity * pct // 100, t)
                    a.entry_peak = close_px
                    return {"action": "buy", "pct": pct}
        return {"action": "hold"}


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
