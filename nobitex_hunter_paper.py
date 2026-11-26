import json, csv, os, time, urllib.request, urllib.parse
from datetime import datetime, timezone

BASE = "https://apiv2.nobitex.ir"
DIR = os.path.expanduser("~/nobitex_hunter")
os.makedirs(DIR, exist_ok=True)
STATE = DIR + "/state.json"
TRADES = DIR + "/trades.csv"

START_BALANCE = 100_000_000  # ریال؛ معادل ۱۰ میلیون تومان فرضی
TRADE_SIZE = 10_000_000     # یک میلیون تومان فرضی
MAX_OPEN = 5
FEE = 0.0025
TAKE = 0.012
STOP = 0.008
INTERVAL = 300

def api(path, params=None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())

def load_state():
    if os.path.exists(STATE):
        with open(STATE) as f:
            return json.load(f)
    return {"balance": START_BALANCE, "positions": [], "profit": 0}

def save_state(s):
    with open(STATE, "w") as f:
        json.dump(s, f, indent=2)

def ema(values, period):
    k = 2 / (period + 1)
    result = values[0]
    for x in values[1:]:
        result = x * k + result * (1-k)
    return result

def rsi(values, period=14):
    changes = [values[i]-values[i-1] for i in range(1,len(values))]
    gains = [max(x,0) for x in changes[-period:]]
    losses = [max(-x,0) for x in changes[-period:]]
    avg_g = sum(gains)/period
    avg_l = sum(losses)/period
    if avg_l == 0:
        return 100
    return 100 - 100/(1+avg_g/avg_l)

def candles(market):
    coin = market.split("-")[0].upper()
    now = int(time.time())
    data = api("/market/udf/history", {
        "symbol": coin + "IRT",
        "resolution": "5",
        "from": now - 86400,
        "to": now
    })
    if data.get("s") != "ok":
        raise ValueError("کندل نامعتبر برای " + market + ": " + str(data))
    return [float(x) for x in data.get("c", [])]

def log_trade(row):
    exists = os.path.exists(TRADES)
    with open(TRADES, "a", newline="") as f:
        w = csv.writer(f)
        if not exists:
            w.writerow(["time","market","action","price","amount","net_profit","reason"])
        w.writerow(row)

def main():
    print("\nشکارچی نوسان نوبیتکس | فقط معاملات فرضی")
    print("موجودی فرضی: ۱۰ میلیون تومان")
    print("برای توقف: Ctrl+C\n")
    state = load_state()

    while True:
        try:
            result = api("/market/stats", {"dstCurrency":"rls"})
            stats = result.get("stats", {})
            if result.get("status") != "ok" or not stats:
                raise ValueError("پاسخ آمار بازار معتبر نیست")

            markets = []
            for name, d in stats.items():
                if not name.endswith("-rls") or name == "usdt-rls":
                    continue
                try:
                    bid = float(d.get("bestBuy") or 0)
                    ask = float(d.get("bestSell") or 0)
                    vol = float(d.get("volumeDst") or 0)
                    if bid > 0 and ask >= bid and vol > 0:
                        spread = (ask-bid)/ask
                        if spread <= 0.004:
                            markets.append((vol,name,bid,ask,spread))
                except (TypeError, ValueError):
                    pass

            markets.sort(reverse=True)
            markets = markets[:15]
            prices = {}
            opened_markets = {p["market"] for p in state["positions"]}
            candle_cache = {}

            print("\n", datetime.now().strftime("%H:%M:%S"),
                  "| بازارهای بررسی:", len(markets))

            for vol, name, bid, ask, spread in markets:
                prices[name] = (bid, ask)
                try:
                    c = candles(name)
                    candle_cache[name] = c
                    if len(c) < 55:
                        continue
                    e20, e50 = ema(c,20), ema(c,50)
                    strength = rsi(c)
                    signal = e20 > e50 and c[-1] > e20 and 50 <= strength <= 68 and spread <= 0.003
                    if signal:
                        print("سیگنال خرید فرضی:", name,
                              "| RSI:", round(strength,1),
                              "| قیمت:", int(ask))
                except Exception as e:
                    print("خطای کندل", name, ":", str(e)[:130])

            # بررسی خروج از معاملات باز
            still_open = []
            for p in state["positions"]:
                market = p["market"]
                if market not in prices:
                    still_open.append(p)
                    continue
                bid, ask = prices[market]
                change = (bid-p["entry"])/p["entry"]
                age = (time.time()-p["opened"])/300
                reason = None
                if change >= TAKE:
                    reason = "حد سود"
                elif change <= -STOP:
                    reason = "حد ضرر"
                elif age >= 36:
                    reason = "پایان زمان نگهداری"
                if reason:
                    gross = p["amount"] * change
                    fee = p["amount"] * FEE + (p["amount"]+gross) * FEE
                    net = gross-fee
                    state["balance"] += p["amount"] + net
                    state["profit"] += net
                    log_trade([datetime.now().isoformat(),market,"SELL",bid,
                               p["amount"],round(net),reason])
                    print("بستن فرضی:",market,reason,
                          "| سود/زیان خالص ریال:",round(net))
                else:
                    still_open.append(p)
            state["positions"] = still_open

            # ورود فرضی
            if len(state["positions"]) < MAX_OPEN:
                opened = {p["market"] for p in state["positions"]}
                for vol,name,bid,ask,spread in markets:
                    if len(state["positions"]) >= MAX_OPEN:
                        break
                    if name in opened or state["balance"] < TRADE_SIZE:
                        continue
                    try:
                        c = candle_cache.get(name)
                        if c is None or len(c) < 55:
                            continue
                        e20, e50 = ema(c,20), ema(c,50)
                        strength = rsi(c)
                        if e20 > e50 and c[-1] > e20 and 50 <= strength <= 68 and spread <= 0.003:
                            state["balance"] -= TRADE_SIZE
                            state["positions"].append({
                                "market":name, "entry":ask,
                                "amount":TRADE_SIZE, "opened":time.time()
                            })
                            log_trade([datetime.now().isoformat(),name,"BUY",
                                       ask,TRADE_SIZE,0,"سیگنال EMA/RSI"])
                            opened.add(name)
                            print("خرید فرضی ثبت شد:",name,"قیمت:",int(ask))
                    except Exception:
                        pass

            floating = 0
            covered = 0
            for p in state["positions"]:
                if p["market"] in prices:
                    bid, ask = prices[p["market"]]
                    gross = p["amount"] * ((bid-p["entry"])/p["entry"])
                    fees = p["amount"]*FEE + (p["amount"]+gross)*FEE
                    floating += gross-fees
                    covered += 1
            print("سود/زیان شناور خالص:", round(floating/10), "تومان | پوشش قیمت:", covered, "/", len(state["positions"]))
            save_state(state)
            print("موجودی آزاد فرضی:",round(state["balance"]/10,0),"تومان")
            print("معاملات باز:",len(state["positions"]),
                  "| سود/زیان ثبت‌شده:",round(state["profit"]/10,0),"تومان")
            print("دور بعدی بررسی: ۵ دقیقه دیگر")
            time.sleep(INTERVAL)

        except KeyboardInterrupt:
            save_state(state)
            print("\nربات متوقف شد؛ اطلاعات ذخیره شد.")
            break
        except Exception as e:
            print("\nخطا:",str(e)[:250])
            print("۶۰ ثانیه دیگر دوباره تلاش می‌کنم.")
            time.sleep(60)

if __name__ == "__main__":
    main()
