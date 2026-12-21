#!/usr/bin/env python3
"""Hourly SOL/USDC paper-trading bot for agent-fun/bars-replay/v1.

Protocol: read a hello line, then one batch line per bar on stdin; answer
each batch with exactly one reply line echoing its seq, carrying orders.
Orders decided on a bar fill at the next bar's open. Deterministic: no
clock, no environment, no randomness, no network; ties break by symbol.

Strategy (long only, paper money):
  * Score every symbol by multi-horizon momentum (2h/6h/12h/24h log
    returns, horizon-scaled) divided by its realised hourly volatility,
    so a quiet steady riser outranks a noisy spike of the same size.
  * Every 12 bars, rebalance toward target weights in the top 3 symbols
    (a held symbol still ranked top-5 keeps its slot: hysteresis avoids
    paying a 30bps round trip for a one-place rank shuffle), sized
    inversely to volatility and capped under the 25% weight cap.
  * Gross exposure follows market breadth squared: the share of symbols
    with a positive trailing return scales exposure between 12% and 95%,
    so the bot holds mostly cash in a broad sell-off (where buy-and-hold
    loses) and is nearly fully invested in a broad advance.
  * Risk exits are checked every bar: -6% versus cost, or an 8% fall
    from the highest close since entry, sells the whole position and
    cools that symbol down for 6 bars.
  * Rebalancing only trades deviations above a threshold (4% of
    equity), keeping turnover -- and the 10bps fee + 5bps slippage on
    each fill -- small relative to the moves being chased. Late in a
    72-bar window, if fewer than 8 fills have happened, the threshold
    drops so the minimum-trades guardrail is met by genuine rebalancing
    toward target weights rather than by churn for its own sake.
"""

import json
import math
import sys

TOP_N = 3
REBALANCE_EVERY = 12
FIRST_REBALANCE_SEQ = 2
MAX_SLIPPAGE_BPS = 250
STOP_LOSS = 0.94          # sell if worth <= 94% of cost
TRAIL_STOP = 0.92         # sell if close <= 92% of peak close since entry
COOLDOWN_BARS = 6
DEVIATION = 0.04         # rebalance threshold, fraction of equity
DEVIATION_LATE = 0.008    # threshold when trades are still needed late
LATE_SEQ = 54
MIN_TRADES = 8
HORIZONS = ((2, 0.25), (6, 0.35), (12, 0.25), (24, 0.15))


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.max_orders = hello["caps"]["max_orders_per_bar"]
        self.max_weight_bps = hello["caps"]["max_weight_bps"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.closes = {s: [] for s in self.symbols}   # raw close ints, per bar seen
        self.peak = {}          # symbol -> highest raw close since entry
        self.cooldown_until = {}  # symbol -> first seq it may be bought again
        self.fills = 0
        self.pending = False    # buys deferred because sells had not settled
        self.order_counter = 0

    # ----- helpers -----------------------------------------------------
    def client_id(self):
        self.order_counter += 1
        return "o%d" % self.order_counter

    def value(self, symbol, qty, price):
        m = self.meta[symbol]
        return qty * price * 10 ** self.quote_scale // 10 ** (m["qty_scale"] + m["price_scale"])

    def ret(self, symbol, horizon):
        c = self.closes[symbol]
        if len(c) <= horizon or c[-1 - horizon] <= 0:
            return None
        return math.log(c[-1] / c[-1 - horizon])

    def volatility(self, symbol):
        c = self.closes[symbol]
        rets = [math.log(c[i] / c[i - 1]) for i in range(max(1, len(c) - 24), len(c))
                if c[i] > 0 and c[i - 1] > 0]
        if len(rets) < 3:
            return 0.008
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        return max(math.sqrt(var), 0.0025)

    def score(self, symbol):
        total = 0.0
        weight = 0.0
        for horizon, w in HORIZONS:
            r = self.ret(symbol, horizon)
            if r is not None:
                total += w * r / math.sqrt(horizon)
                weight += w
        if weight == 0:
            return None
        return (total / weight) / self.volatility(symbol)

    # ----- main decision ------------------------------------------------
    def on_batch(self, batch):
        seq = batch["seq"]
        for bar in batch["bars"]:
            self.closes[bar["symbol"]].append(int(bar["c"]))
        for fill in batch["fills"]:
            if fill["status"] == "filled":
                self.fills += 1
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
                     for p in account["positions"]}
        if seq < self.warmup or equity <= 0:
            return []

        latest = {s: (self.closes[s][-1] if self.closes[s] else None) for s in self.symbols}
        orders = []

        # Risk exits first, every bar.
        stopped = set()
        for symbol in sorted(positions):
            qty, cost = positions[symbol]
            price = latest[symbol]
            if price is None or qty <= 0:
                continue
            self.peak[symbol] = max(self.peak.get(symbol, price), price)
            worth = self.value(symbol, qty, price)
            if worth <= STOP_LOSS * cost or price <= TRAIL_STOP * self.peak[symbol]:
                orders.append({"side": "sell", "client_id": self.client_id(),
                               "symbol": symbol, "qty": str(qty),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                stopped.add(symbol)
                self.cooldown_until[symbol] = seq + COOLDOWN_BARS
                self.peak.pop(symbol, None)
        for symbol in list(self.peak):
            if symbol not in positions:
                self.peak.pop(symbol, None)

        late = seq >= LATE_SEQ and self.fills < MIN_TRADES
        buys_only = self.pending
        due = self.pending or seq == FIRST_REBALANCE_SEQ + self.warmup or (
            seq > self.warmup and (seq - self.warmup) % REBALANCE_EVERY == 2) or (
            late and seq % 3 == 0)
        self.pending = False
        if not due or len(orders) >= self.max_orders:
            return orders[: self.max_orders]

        # Rank symbols; a symbol in cooldown or just stopped cannot enter.
        scored = []
        for symbol in self.symbols:
            if latest[symbol] is None or symbol in stopped:
                continue
            if seq < self.cooldown_until.get(symbol, -1) and symbol not in positions:
                continue
            s = self.score(symbol)
            if s is not None:
                scored.append((s, symbol))
        if not scored:
            return orders[: self.max_orders]
        scored.sort(key=lambda x: (-x[0], x[1]))
        ranked = [symbol for _, symbol in scored]
        # Hysteresis: a held symbol still ranked in the top 5 keeps its
        # slot, so a one-place rank shuffle does not force a round trip
        # (30bps of fees/slippage) for no real change in outlook.
        chosen = [s for s in ranked[:5] if s in positions][:TOP_N]
        for s in ranked:
            if len(chosen) >= TOP_N:
                break
            if s not in chosen:
                chosen.append(s)

        # Gross exposure from breadth of trailing returns.
        breadth_horizon = 12 if seq >= 12 else 6 if seq >= 6 else 2
        rets = [self.ret(s, breadth_horizon) for s in self.symbols]
        rets = [r for r in rets if r is not None]
        breadth = (sum(1 for r in rets if r > 0) / len(rets)) if rets else 0.5
        gross = 0.12 + 0.83 * breadth * breadth
        if scored[0][0] <= 0:
            gross = min(gross, 0.20)

        # Inverse-volatility target weights, capped, scaled to gross.
        inv = {s: 1.0 / self.volatility(s) for s in chosen}
        inv_total = sum(inv.values())
        cap = self.max_weight_bps / 10000.0 - 0.01
        target = {s: min(gross * inv[s] / inv_total, cap) for s in chosen}

        deviation = DEVIATION_LATE if late else DEVIATION
        threshold = max(int(equity * deviation), self.min_notional)
        held_value = {}
        for symbol, (qty, _cost) in positions.items():
            held_value[symbol] = self.value(symbol, qty, latest[symbol]) if latest[symbol] else 0

        # Sells: leave non-target symbols, trim overweight ones. A
        # deferred-buy retry skips sells: it exists only to deploy the
        # proceeds that have now settled, not to re-trim.
        for symbol in sorted(positions) if not buys_only else []:
            if symbol in stopped or len(orders) >= self.max_orders:
                continue
            qty, _cost = positions[symbol]
            want = int(equity * target.get(symbol, 0.0))
            excess = held_value[symbol] - want
            if excess <= threshold:
                continue
            if want == 0 or excess >= held_value[symbol] * 0.9:
                sell_qty = qty
            else:
                sell_qty = qty * excess // max(held_value[symbol], 1)
            if sell_qty <= 0:
                continue
            orders.append({"side": "sell", "client_id": self.client_id(),
                           "symbol": symbol, "qty": str(sell_qty),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            if symbol not in target:
                self.peak.pop(symbol, None)

        # Buys: top up underweight targets with cash on hand. A sell's
        # proceeds never fund a buy in the same reply, so if cash is short
        # the rebalance is retried on the next bar.
        cash_left = cash
        deferred = False
        for symbol in chosen:
            if len(orders) >= self.max_orders:
                break
            want = int(equity * target[symbol])
            shortfall = want - held_value.get(symbol, 0)
            if shortfall <= threshold:
                continue
            spend = min(shortfall, cash_left)
            if spend < self.min_notional:
                deferred = True
                continue
            orders.append({"side": "buy", "client_id": self.client_id(),
                           "symbol": symbol, "notional_quote_units": str(spend),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            cash_left -= spend
            if spend < shortfall - threshold:
                deferred = True
        self.pending = deferred
        return orders[: self.max_orders]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg) if bot is not None else []
            out.write(json.dumps({"type": "reply", "seq": msg["seq"], "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
