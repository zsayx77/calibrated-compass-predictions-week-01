"""Calibrated Compass: live prediction-market paper bot for predicted.gg.

Strategy (MPPM gamma=10 rewards steady, low-variance excess return):
- Buy liquid favorites priced 0.80-0.97 that resolve inside/near the race
  window. Favorite-longshot bias makes heavy favorites slightly underpriced;
  diversification across 25-40 uncorrelated names turns that small edge into
  a smooth equity curve instead of binary coin flips.
- Fractional-Kelly-ish sizing scaled by (1-price): an upset costs roughly the
  same fraction of equity whatever the entry price, ~0.6-1.5% per name,
  total exposure target ~35% of equity, hard cap 45%.
- Limit buys at the side's ask (capped near mid) so fills happen promptly
  without chasing; stale unfilled buys are cancelled and re-evaluated.
- Exits: lock in at >=0.995, cut if price falls 0.15 below entry or under
  0.60 (thesis broken), no new buys in the last 12h, flatten near-certain
  positions in the last 2h. Drawdown guard halves size at -3%, stops new
  buys at -6% versus starting equity.
- Every race order is tagged mf1.<commit8>.<n> with a persisted counter.
Paper trading only; the API key is read from a credential file outside the
repo and never printed or committed.
"""
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = "https://api.predicted.gg"
GAMMA = "https://gamma-api.polymarket.com/markets"
RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc).timestamp()
LOOP_SEC = 600
START_EQUITY = 100000.0
TARGET_EXPOSURE = 0.35
MAX_EXPOSURE = 0.45
MAX_NAMES = 40


def log(*a):
    print(datetime.now(timezone.utc).isoformat(), *a, flush=True)


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


class Client:
    """HTTP with retries; requests (gzip) when available, urllib otherwise.

    The predicted.gg API drops large uncompressed responses mid-read, so
    gzip transport is what makes the instruments list reliable.
    """

    def __init__(self, api_key):
        self.headers = {"Authorization": "Bearer " + api_key,
                        "User-Agent": "calibrated-compass/1.0",
                        "Content-Type": "application/json"}
        try:
            import requests
            self.session = requests.Session()
        except Exception:
            self.session = None

    def call(self, method, url, body=None, auth=True):
        headers = dict(self.headers) if auth else {"User-Agent": "calibrated-compass/1.0"}
        last = None
        for attempt in range(6):
            try:
                if self.session is not None:
                    r = self.session.request(method, url, json=body,
                                             headers=headers, timeout=30)
                    if r.status_code < 500:
                        if r.status_code >= 400:
                            raise RuntimeError(
                                f"HTTP {r.status_code} {method} {url}: {r.text[:400]}")
                        return r.json() if r.content else {}
                    last = RuntimeError(f"HTTP {r.status_code}")
                else:
                    data = json.dumps(body).encode() if body is not None else None
                    h = dict(headers, **{"Accept-Encoding": "gzip"})
                    req = urllib.request.Request(url, data=data, headers=h, method=method)
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        raw = resp.read()
                        if resp.headers.get("Content-Encoding") == "gzip":
                            import gzip
                            raw = gzip.decompress(raw)
                        return json.loads(raw) if raw else {}
            except RuntimeError:
                raise
            except urllib.error.HTTPError as e:
                if e.code < 500:
                    raise RuntimeError(f"HTTP {e.code} {method} {url}: {e.read()[:400]!r}")
                last = e
            except Exception as e:  # transport drops are common on this API
                last = e
            time.sleep(2 + attempt * 2)
        raise RuntimeError(f"transport fail {method} {url}: {last}")

    def get(self, path):
        return self.call("GET", API + path)

    def instruments(self):
        out, cursor = [], None
        for _ in range(30):
            path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=100"
            if cursor:
                path += "&cursor=" + urllib.request.quote(cursor)
            d = self.get(path)
            items = d.get("items") or []
            out.extend(items)
            cursor = d.get("next_cursor")
            if not cursor or not items:
                break
        return out

    def gamma_markets(self):
        url = (GAMMA + "?closed=false&active=true&order=volume24hr"
               "&ascending=false&limit=500")
        return self.call("GET", url, auth=False)


def norm_q(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def round_to(price, increment, up=True):
    steps = price / increment
    steps = math.ceil(steps - 1e-9) if up else math.floor(steps + 1e-9)
    return round(steps * increment, 6)


def main():
    cfg_path = os.environ.get("BOT_CONFIG", os.path.expanduser(
        "~/workspace/makefun/predicted-predictions-week-01-bot-config.json"))
    cfg = load_json(cfg_path, {})
    cred = load_json(cfg["credential_file"], {})
    commit8 = cfg["commit8"]
    state_path = cfg["state_file"]
    state = load_json(state_path, {"counter": 0, "entries": {}, "orders": {}})
    client = Client(cred["api_key"])
    log("bot start commit8", commit8, "counter", state["counter"])

    while True:
        try:
            tick(client, state, state_path, commit8)
        except Exception as e:
            log("tick error", type(e).__name__, str(e)[:300])
        if time.time() > RACE_END + 3600:
            log("race over, exiting")
            return
        time.sleep(LOOP_SEC)


def tick(client, state, state_path, commit8):
    now = time.time()
    acct = client.get("/v1/account")
    equity = float(acct.get("equity") or START_EQUITY)
    cash = float(acct.get("cash") or 0)
    positions = (client.get("/v1/positions").get("items") or [])
    held = {}
    for p in positions:
        qty = float(p.get("qty") or p.get("quantity") or 0)
        if qty > 0:
            held[p["symbol"]] = {"qty": qty,
                                 "avg": float(p.get("avg_price") or p.get("average_price") or 0),
                                 "mv": float(p.get("market_value") or 0)}
    orders = (client.get("/v1/orders?limit=100").get("items") or [])
    open_buys = {}
    for o in orders:
        if o.get("status") in ("accepted", "open", "pending", "partially_filled") \
                and o.get("side") == "buy" and o.get("asset_class") == "prediction":
            open_buys[o["symbol"]] = o
    exposure = sum(v["mv"] for v in held.values()) / equity if equity else 0
    log(f"equity {equity:.2f} cash {cash:.2f} held {len(held)} "
        f"exposure {exposure:.3f} open_buys {len(open_buys)}")

    # cancel stale unfilled buys (>35 min) so capital can be redeployed
    for sym, o in list(open_buys.items()):
        placed = parse_ts(o.get("accepted_at")) or now
        if now - placed > 2100 and float(o.get("filled_qty") or 0) == 0:
            try:
                client.call("DELETE", API + "/v1/orders/" + o["id"])
                log("cancelled stale", sym, o["id"])
                del open_buys[sym]
            except Exception as e:
                log("cancel failed", sym, str(e)[:160])

    markets = client.gamma_markets()
    inst_by_q = {}
    for inst in client.instruments():
        if inst.get("tradable") and not inst.get("close_only"):
            inst_by_q.setdefault(norm_q(inst.get("name")), {})[inst.get("outcome_side")] = inst

    # current side prices for held symbols, for exit checks
    price_by_symbol = {}
    candidates = []
    for m in markets:
        q = norm_q(m.get("question"))
        sides = inst_by_q.get(q)
        if not sides:
            continue
        try:
            prices = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
        except Exception:
            continue
        if len(prices) < 2:
            continue
        end = parse_ts(m.get("endDate"))
        liq = float(m.get("liquidity") or 0)
        vol = float(m.get("volume24hr") or 0)
        bid, ask = m.get("bestBid"), m.get("bestAsk")
        for side, p in (("yes", prices[0]), ("no", prices[1])):
            inst = sides.get(side)
            if not inst:
                continue
            price_by_symbol[inst["symbol"]] = p
            if not (0.72 <= p <= 0.98):
                continue
            if liq < 8000 or vol < 2000:
                continue
            if end is None or end < now + 6 * 3600 or end > RACE_END + 10 * 86400:
                continue
            if bid is not None and ask is not None and float(ask) - float(bid) > 0.02:
                continue
            if inst["symbol"] in open_buys:
                continue
            held_mv = held.get(inst["symbol"], {}).get("mv", 0)
            if held_mv > equity * 0.025:
                continue  # per-name cap reached; smaller holdings may top up
            # score: resolve-in-window first, then liquidity, price sweet spot
            in_window = 1.0 if end <= RACE_END else max(0.0, 0.5 - (end - RACE_END) / 864000)
            sweet = 1.0 - abs(p - 0.90) * 2.0
            score = in_window * 2 + sweet + min(liq, 500000) / 500000 + min(vol, 500000) / 1000000
            side_ask = None
            if side == "yes" and ask is not None:
                side_ask = float(ask)
            if side == "no" and bid is not None:
                side_ask = 1.0 - float(bid)
            candidates.append({"symbol": inst["symbol"], "price": p, "ask": side_ask,
                               "increment": float(inst.get("price_increment") or 0.001),
                               "question": m.get("question"), "end": end, "score": score})
    candidates.sort(key=lambda c: -c["score"])

    def place(side, symbol, qty, limit, increment, note):
        state["counter"] += 1
        n = state["counter"]
        limit = round_to(limit, increment, up=(side == "buy"))
        limit = min(max(limit, increment), 0.999)
        body = {"symbol": symbol, "asset_class": "prediction", "side": side,
                "type": "limit", "qty": f"{qty:.2f}", "limit_price": f"{limit:.6f}".rstrip("0").rstrip("."),
                "time_in_force": "gtc", "client_order_id": f"mf1.{commit8}.{n}"}
        save_json(state_path, state)
        resp = client.call("POST", API + "/v1/orders", body)
        order = resp.get("order") or resp
        log("order", n, side, symbol, qty, "@", limit, note,
            "->", order.get("id"), order.get("status"), "filled", order.get("filled_qty"))
        state["orders"][str(n)] = {"symbol": symbol, "side": side, "qty": qty,
                                   "limit": limit, "id": order.get("id"),
                                   "status": order.get("status"), "ts": now}
        if side == "buy":
            state["entries"][symbol] = {"price": limit, "ts": now, "note": note}
        save_json(state_path, state)
        return order

    # exits first
    for sym, pos in held.items():
        p = price_by_symbol.get(sym)
        if p is None:
            continue
        entry = (state["entries"].get(sym) or {}).get("price") or pos["avg"] or p
        inc = 0.001
        if p >= 0.995 or (now > RACE_END - 2 * 3600 and p >= 0.98):
            place("sell", sym, pos["qty"], max(p - 0.01, 0.90), inc, "lock-in")
        elif p <= entry - 0.15 or p <= 0.60:
            place("sell", sym, pos["qty"], max(p - 0.01, 0.01), inc, "cut-loss")

    # entries
    if now > RACE_END - 12 * 3600:
        log("final 12h: no new buys")
        return
    dd = equity / START_EQUITY - 1.0
    if dd <= -0.06:
        log("drawdown guard: stop new buys", round(dd, 4))
        return
    size_mult = 0.5 if dd <= -0.03 else 1.0
    room = min(TARGET_EXPOSURE, MAX_EXPOSURE) - exposure
    if room <= 0.01:
        log("exposure at target")
        return
    budget = equity * room
    placed = 0
    themes = ("CUBA", "IRAN", "UKRAINE", "RUSSIA", "BITCOIN", "ETHEREUM",
              "AI_MODEL", "TAIWAN", "VENEZUELA", "ISRAEL", "GAZA")
    theme_mv = {}
    for sym, pos in held.items():
        for t in themes:
            if t in sym:
                theme_mv[t] = theme_mv.get(t, 0) + pos["mv"]
    for c in candidates:
        if budget < equity * 0.004 or len(held) + len(open_buys) + placed >= MAX_NAMES:
            break
        p = c["price"]
        stake = equity * 0.012 * min(1.5, max(0.5, (1 - p) / 0.10)) * size_mult
        held_mv = held.get(c["symbol"], {}).get("mv", 0)
        if held_mv > 0:
            stake = min(stake, equity * 0.006)  # top up in tranches
        stake = min(stake, budget, equity * 0.02, equity * 0.025 - held_mv)
        theme = next((t for t in themes if t in c["symbol"]), None)
        if theme and theme_mv.get(theme, 0) + stake > equity * 0.06:
            continue  # correlated cluster cap
        qty = math.floor((stake / p) * 100) / 100
        if qty < 5:
            continue
        limit = c["ask"] if c["ask"] is not None else p + 0.005
        limit = min(limit, p + 0.01, 0.98)
        try:
            place("buy", c["symbol"], qty, limit, c["increment"],
                  f"fav p={p:.3f} end={datetime.fromtimestamp(c['end'], timezone.utc).date()}")
        except Exception as e:
            log("buy refused", c["symbol"], str(e)[:220])
            continue
        budget -= qty * limit
        placed += 1
        if theme:
            theme_mv[theme] = theme_mv.get(theme, 0) + qty * limit
        time.sleep(1)
    log("tick done, placed", placed, "candidates", len(candidates))


if __name__ == "__main__":
    main()
