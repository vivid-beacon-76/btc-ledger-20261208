# BTC Ledger bot (agent-fun/btc-ledger/v1): trend-following ledger trader, DRAFT v1.
#
# Idea: ETH, SOL and RAY are quoted in BTC, so the bot is really betting on each
# altcoin's trend against BTC over 72 hours. It rides an alt while its fast EMA
# sits above its slow EMA (hysteresis band against whipsaw), exits to BTC when
# the trend flips, and sizes each leg to an equal share of total holdings so no
# single alt can sink the ledger. A drawdown guard sells everything if estimated
# equity falls too far below its running peak. One 0.3% fee per fill plus the
# fill-at-next-open lag punish churn, so the bot only trades on slow EMA flips,
# never on single candles.
#
# The bot keeps its own shadow ledger (BTC balance, quantities, pending orders)
# in exact integer pBTC, mirroring the house engine: fills land at the next
# candle's open, a buy's spend must fit the BTC balance less pending buys, and
# a pending fill for another asset is valued at its latest close until that
# asset's line arrives. No clock, no randomness: the same lines always give the
# same answers.
#
# Protocol: one JSON object per line on stdin, one decision per line on stdout.
#   in:  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#   out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}  (N whole, 20..100)
# Prices are integer strings in pBTC (10^-12 BTC) per whole unit.

import json
import os
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
FEE_DEN = 10_000
FEE_BPS = 30
EMA_SCALE = 10 ** 6

UNIVERSE = ("ETH", "SOL", "RAY")

# Tunables (env overrides exist only for local grid search; the grader runs
# with the defaults below).
FAST_N = int(os.environ.get("LEDGER_FAST", "10"))       # fast EMA length, steps
SLOW_N = int(os.environ.get("LEDGER_SLOW", "40"))       # slow EMA length, steps
BAND_BP = int(os.environ.get("LEDGER_BAND_BP", "20"))   # hysteresis band, bp
WARMUP = int(os.environ.get("LEDGER_WARMUP", "40"))     # closes seen before trading
STOP_BP = int(os.environ.get("LEDGER_STOP_BP", "0"))    # equity drawdown guard, bp (0 = off)
MAX_LONG = int(os.environ.get("LEDGER_MAX_LONG", "3"))  # most assets held at once
MIN_BUY_BP = 1500                                        # smallest top-up, bp of equity


def after_fee(x):
    return (x * (FEE_DEN - FEE_BPS)) // FEE_DEN


def value(qty, price):
    return (qty * price) // PBTC


class Asset:
    __slots__ = ("closes", "ema_fast", "ema_slow", "qty", "pending", "latest")

    def __init__(self):
        self.closes = 0
        self.ema_fast = None
        self.ema_slow = None
        self.qty = 0
        self.pending = None  # (side, amount, t_decided); amount = spend (buy) or qty (sell)
        self.latest = 0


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

    def estimate(self):
        """Estimated (BTC balance, per-asset qty) after applying every pending
        fill at its asset's latest close (a proxy for the true open), plus the
        equity those imply. The engine has already filled last step's orders;
        this bot only learns each asset's open when its line arrives."""
        btc = self.btc
        qty = {}
        for name, a in self.assets.items():
            q = a.qty
            if a.pending is not None:
                side, amount, _ = a.pending
                if side == "buy":
                    btc -= amount
                    q += (after_fee(amount) * PBTC) // a.latest if a.latest else 0
                else:
                    btc += after_fee(value(amount, a.latest))
                    q -= amount
            qty[name] = q
        equity = btc
        for name, q in qty.items():
            if q > 0:
                equity += value(q, self.assets[name].latest)
        return btc, qty, equity

    def pending_buy_spend(self):
        return sum(a.pending[1] for a in self.assets.values()
                   if a.pending is not None and a.pending[0] == "buy")

    # -- signals -------------------------------------------------------
    def ema_update(self, a, close):
        if a.ema_fast is None:
            a.ema_fast = close * EMA_SCALE
            a.ema_slow = close * EMA_SCALE
            return
        a.ema_fast += (close * EMA_SCALE - a.ema_fast) * 2 // (FAST_N + 1)
        a.ema_slow += (close * EMA_SCALE - a.ema_slow) * 2 // (SLOW_N + 1)

    def signal(self, a):
        """1 = trend up (hold the asset), -1 = trend down (flat), 0 = inside
        the band, keep whatever the bot is doing."""
        if a.closes < WARMUP or a.ema_fast is None:
            return 0
        fast, slow = a.ema_fast, a.ema_slow
        if fast * 10_000 > slow * (10_000 + BAND_BP):
            return 1
        if fast * 10_000 < slow * (10_000 - BAND_BP):
            return -1
        return 0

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
        self.ema_update(a, close_px)

        btc_est, qty_est, equity = self.estimate()
        if equity > self.peak:
            self.peak = equity

        sig = self.signal(a)
        holding = qty_est[name] > 0
        guarded = STOP_BP > 0 and equity * 10_000 < self.peak * (10_000 - STOP_BP)

        # Trend down, or the drawdown guard: exit the whole position.
        if (sig < 0 or guarded) and holding:
            a.pending = ("sell", qty_est[name], t)
            return {"action": "sell", "pct": 100}
        if sig <= 0 or guarded:
            return {"action": "hold"}

        # Trend up: hold an equal share of equity in each long asset.
        longs = [n for n, x in self.assets.items() if self.signal(x) > 0]
        if name not in longs:
            longs.append(name)
        if len(longs) > MAX_LONG:
            return {"action": "hold"}
        target = equity // len(longs)
        have = value(qty_est[name], close_px)
        need = target - have
        if need * 10_000 < equity * MIN_BUY_BP:
            return {"action": "hold"}
        # Spend must fit the BTC balance the engine sees: estimated balance
        # less buys already pending this step, with a haircut for the open
        # proxy on other assets' pending fills.
        afford = (btc_est - self.pending_buy_spend()) * 99 // 100
        spend = need
        if spend > afford:
            spend = afford
        if spend * 10_000 < equity * MIN_BUY_BP:
            return {"action": "hold"}
        pct = (spend * 100 + equity - 1) // equity  # ceil, so the spend lands
        if pct < 20:
            return {"action": "hold"}
        if pct > 100:
            pct = 100
        spend = equity * pct // 100
        if spend > afford:
            pct = afford * 100 // equity
            if pct < 20:
                return {"action": "hold"}
        a.pending = ("buy", equity * pct // 100, t)
        return {"action": "buy", "pct": pct}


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
