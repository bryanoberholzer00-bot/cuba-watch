"""Riscrive snapshot.js, la copia di riserva dei prezzi usata quando Polymarket non risponde."""
import json, pathlib, time, urllib.request

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)

KINDS = [("strike", "us-strike-on-cuba-by", "Attacco aereo, missili o droni"),
         ("invade", "will-the-us-invade-cuba-in-2026", "Invasione di terra"),
         ("clash", "us-x-cuba-military-clash-in-2026", "Scontro armato tra le due forze")]
markets, history = [], {}
for k, slug, title in KINDS:
    m = [m for m in get(f"https://gamma-api.polymarket.com/events?slug={slug}")[0]["markets"] if not m["closed"]][0]
    token = json.loads(m["clobTokenIds"])[0]
    markets.append(dict(k=k, t=title, p=float(json.loads(m["outcomePrices"])[0]), end=m["endDate"],
                        day=m.get("oneDayPriceChange"), slug=slug, token=token))
    if k != "clash":
        d = get(f"https://data-api.polymarket.com/v2/prices-history?token_id={token}&interval=1m&bucket_seconds=10800&limit=1000")
        history[k] = [[x["timestamp"], x["price"]] for x in d["data"]]
out = dict(at=int(time.time() * 1000), markets=markets, history=history)
pathlib.Path(__file__).with_name("snapshot.js").write_text("const SNAPSHOT=" + json.dumps(out) + ";\n", encoding="utf-8")
print([(m["k"], m["p"], m["day"]) for m in markets], {k: len(v) for k, v in history.items()})
