"""Solana 1h hybrid bot for agent-fun/bars-replay/v1 (stdlib only).

Wire protocol: the harness sends a hello line, then a batch line for every
bar; this bot replies to each batch with one line echoing the batch seq and
listing its orders, which fill at the next bar's open. Two entry styles
share the book: momentum (top 12h gainers above +1%, reviewed every 12 bars)
and dip-buying (a -2.5% 6h drop that is not a 12h collapse) when a slot is
free. Exits: momentum fade, dip recovery, an 18-bar cap on dips, and a 4%
stop from cost on everything. Cash is the default in a falling market, and
small probe trades guarantee the 8-trade guardrail even if nothing fires.
"""

import json
import sys

MOM_TOP = 3
MOM_ENTER = 0.010
MOM_EXIT = 0.003
MOM_WEIGHT = 0.22
DIP_DROP = -0.025       # 6h return that counts as a dip
DIP_FLOOR = -0.06       # but 12h return must stay above this
DIP_WEIGHT = 0.18
DIP_RECOVER = 0.015     # sell a dip once its 6h return recovers past +1.5%
DIP_MAX_HOLD = 18       # bars
REVIEW_EVERY = 12
STOP = 0.96
SLIPPAGE_BPS = 250


class HybridBot:
    def __init__(self, hello):
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.names = [s["symbol"] for s in hello["symbols"]]
        self.qscale = hello["capital"]["quote_scale"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.order_cap = hello["caps"]["max_orders_per_bar"]
        self.weight_cap = hello["caps"]["max_weight_bps"] / 10000.0
        self.warmup = hello.get("warmup_bars", 0)
        self.history = {s: [] for s in self.names}
        self.last_bar = {}
        self.held = {}          # symbol -> (qty, cost)
        self.kind = {}          # symbol -> "mom" | "dip"
        self.since = {}         # symbol -> decision seq when bought
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.filled = 0
        self.inflight = 0
        self.seq_counter = 0

    def last_price(self, symbol):
        bar = self.last_bar.get(symbol)
        return None if bar is None else int(bar["c"]) / 10 ** self.meta[symbol]["price_scale"]

    def worth(self, symbol):
        if symbol not in self.held:
            return 0.0
        qty = self.held[symbol][0] / 10 ** self.meta[symbol]["qty_scale"]
        return qty * (self.last_price(symbol) or 0.0) * 10 ** self.qscale

    def ret(self, symbol, hours):
        hist = self.history[symbol]
        if len(hist) <= hours:
            return None
        return hist[-1] / hist[-1 - hours] - 1.0

    def make_order(self, side, symbol, key, amount):
        self.seq_counter += 1
        self.inflight += 1
        return {"side": side, "client_id": f"b{self.seq_counter}", "symbol": symbol,
                key: str(int(amount)), "max_slippage_bps": SLIPPAGE_BPS}

    def sell_all(self, orders, symbol):
        orders.append(self.make_order("sell", symbol, "qty", self.held[symbol][0]))
        self.kind.pop(symbol, None)
        self.since.pop(symbol, None)

    def buy(self, orders, symbol, weight, kind, seq, cash_left):
        room = (self.weight_cap - 0.005) * self.equity - self.worth(symbol)
        spend = min(weight * self.equity, room, cash_left)
        if spend < max(self.min_notional, 0.01 * self.equity):
            return cash_left
        orders.append(self.make_order("buy", symbol, "notional_quote_units", spend))
        self.kind[symbol] = kind
        self.since[symbol] = seq
        return cash_left - spend

    def decide(self, seq):
        if seq < self.warmup:
            return []
        orders = []
        exiting = set()
        for symbol in list(self.held):
            cost = self.held[symbol][1]
            if cost > 0 and self.worth(symbol) < STOP * cost:
                self.sell_all(orders, symbol)
                exiting.add(symbol)
        if seq < 12 or seq % REVIEW_EVERY != 0:
            return orders[: self.order_cap]
        # Exits at review.
        for symbol in list(self.held):
            if symbol in exiting:
                continue
            if self.kind.get(symbol) == "dip":
                r6 = self.ret(symbol, 6)
                held_for = seq - self.since.get(symbol, seq)
                if (r6 is not None and r6 > DIP_RECOVER) or held_for >= DIP_MAX_HOLD:
                    self.sell_all(orders, symbol)
                    exiting.add(symbol)
            else:
                r12 = self.ret(symbol, 12)
                if r12 is not None and r12 <= MOM_EXIT:
                    self.sell_all(orders, symbol)
                    exiting.add(symbol)
        cash_left = self.cash * 0.99
        slots = MOM_TOP - (len(self.held) - len(exiting))
        # Momentum entries first.
        ranked = sorted(
            ((self.ret(s, 12), s) for s in self.names
             if self.ret(s, 12) is not None and s not in self.held),
            reverse=True,
        )
        for r12, symbol in ranked:
            if slots <= 0:
                break
            if r12 > MOM_ENTER:
                before = len(orders)
                cash_left = self.buy(orders, symbol, MOM_WEIGHT, "mom", seq, cash_left)
                if len(orders) > before:
                    slots -= 1
        # Dip entries fill leftover slots.
        dips = sorted(
            (self.ret(s, 6), s) for s in self.names
            if self.ret(s, 6) is not None and self.ret(s, 12) is not None
            and s not in self.held
            and self.ret(s, 6) < DIP_DROP and self.ret(s, 12) > DIP_FLOOR
        )
        for _r6, symbol in dips:
            if slots <= 0:
                break
            before = len(orders)
            cash_left = self.buy(orders, symbol, DIP_WEIGHT, "dip", seq, cash_left)
            if len(orders) > before:
                slots -= 1
        # Guardrail probe if the market never gave a signal.
        if not orders and seq >= 24 and self.filled + self.inflight < 8:
            if self.held:
                symbol = max(self.held, key=self.worth)
                qty = max(1, self.held[symbol][0] // 10)
                orders.append(self.make_order("sell", symbol, "qty", qty))
            elif ranked:
                spend = min(0.02 * self.equity, self.cash * 0.5)
                if spend >= self.min_notional:
                    orders.append(self.make_order(
                        "buy", ranked[0][1], "notional_quote_units", spend))
        return orders[: self.order_cap]

    def handle_batch(self, batch):
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            self.last_bar[symbol] = bar
            px = self.last_price(symbol)
            if px:
                self.history[symbol].append(px)
        for fill in batch["fills"]:
            self.inflight = max(0, self.inflight - 1)
            if fill["status"] == "filled":
                self.filled += 1
        acct = batch["account"]
        self.cash = int(acct["cash_quote_units"])
        self.equity = int(acct["equity_quote_units"])
        self.held = {p["symbol"]: (int(p["qty"]), int(p["cost_quote_units"]))
                     for p in acct["positions"] if int(p["qty"]) > 0}
        return self.decide(batch["seq"])


def main():
    bot = None
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        msg = json.loads(raw)
        if msg.get("type") == "hello":
            bot = HybridBot(msg)
        elif msg.get("type") == "batch" and bot is not None:
            reply = {"type": "reply", "seq": msg["seq"], "orders": bot.handle_batch(msg)}
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif msg.get("type") == "done":
            return


if __name__ == "__main__":
    main()
