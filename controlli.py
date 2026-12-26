"""Tre controlli automatici su fonti pubbliche: avviso di viaggio USA, divieti di volo FAA, aerei militari in zona.
Se una fonte non risponde restano i dati precedenti, con la loro ora."""
import json, re, statistics, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import unescape

DAY = 86_400_000

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read(10_000_000))

def advisory(prev, now):
    x = next(x for x in get("https://cadataapi.state.gov/api/TravelAdvisories") if re.match(r"Cuba\b", x["Title"]))
    text = unescape(re.sub(r"<[^>]+>", " ", x["Summary"]))
    return dict(level=int(re.search(r"Level (\d)", x["Title"])[1]), updated=x["Updated"],
                departure=bool(re.search(r"\b(ordered|authorized)\b.{0,90}\b(leave|depart|departure)\b", text, re.I | re.S)))

def flights(prev, now):
    out = []
    for x in get("https://tfr.faa.gov/tfrapi/exportTfrList"):
        cuba = bool(re.search(r"cuba|florida strait|straits of florida|havana", x["description"], re.I))
        if cuba or x["state"] in ("FL", "PR") or x["facility"] in ("ZMA", "ZSU"):
            made = datetime.strptime(x["creation_date"], "%m/%d/%Y").timestamp() * 1000
            out.append(dict(id=x["notam_id"], type=x["type"], place=x["description"], made=int(made), cuba=cuba,
                            new=x["type"] != "VIP" and now - made < 7 * DAY))
    return dict(list=sorted(out, key=lambda x: (-x["cuba"], -x["new"], -x["made"])))

def aircraft(prev, now):
    # Raggio di 250 miglia nautiche: Cuba centrale e occidentale, stretto, Florida meridionale
    ac = get("https://api.adsb.lol/v2/point/22.5/-79.5/250")["ac"]
    mil = [x for x in ac if (x.get("dbFlags") or 0) & 1]
    hist = [h for h in (prev or {}).get("hist", []) if now - h[0] < 14 * DAY]
    before = [n for t, n in hist]
    if not hist or now - hist[-1][0] > 20 * 60_000:
        hist.append([now, len(mil)])
    ready = len(before) >= 24 and now - hist[0][0] > DAY
    return dict(n=len(mil), hist=hist, usual=statistics.median(before) if ready else None, peak=max(before) if ready else None,
                list=[dict(name=(x.get("flight") or x.get("r") or x["hex"]).strip(), type=x.get("t") or "") for x in mil][:12])

SOURCES = dict(advisory=advisory, flights=flights, aircraft=aircraft)

def collect(prev=None):
    prev, now = prev or {}, int(time.time() * 1000)
    def one(k):
        try:
            return k, dict(SOURCES[k](prev.get(k), now), at=now)
        except Exception as e:
            print(f"{k}: fonte non disponibile ({e!r})", file=sys.stderr)
            return k, prev.get(k)
    with ThreadPoolExecutor() as p:
        return dict(p.map(one, SOURCES))
