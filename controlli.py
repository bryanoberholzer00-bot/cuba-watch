"""Controlli automatici su fonti pubbliche: avvisi di viaggio, voli FAA, aerei militari, flotta USA, comunicati ufficiali.
Se una fonte non risponde restano i dati precedenti, con la loro ora."""
import json, re, statistics, sys, time, urllib.error, urllib.request, zlib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape

DAY = 86_400_000

def raw(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for last in (False, True):  # un secondo tentativo se la connessione cade
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                b = r.read(10_000_000)
            # alcuni siti rispondono compressi anche se non richiesto
            return zlib.decompressobj(31).decompress(b, 20_000_000) if b[:2] == b"\x1f\x8b" else b
        except urllib.error.HTTPError:
            raise
        except OSError:
            if last:
                raise

def get(url):
    return json.loads(raw(url))

def rss(url):
    """Voci di un feed: titolo, link, data in millisecondi, testo con i tag"""
    out = []
    for i in ET.fromstring(raw(url).strip()).iter("item"):
        try:
            when = int(parsedate_to_datetime((i.findtext("pubDate") or "").strip()).timestamp() * 1000)
        except (ValueError, TypeError):
            continue
        body = i.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or i.findtext("description") or ""
        out.append(dict(t=unescape(i.findtext("title") or "").strip(), u=(i.findtext("link") or "").strip(), s=when, body=body))
    return out

# Formule usate negli avvisi veri quando il personale parte o l'ambasciata chiude (Arabia Saudita, Bielorussia, Niger, Sudan)
DEPART = re.compile(r"\b(ordered|authorized)\b.{0,90}\b(leave|depart|departure)\b|\bembassy\b.{0,40}\bsuspended (its )?operations\b"
                    r"|\bnon-emergency U\.S\. government (employees|personnel)\b.{0,90}\b(not assigned|leave|left|depart)|\bonly essential U\.S\. government employees\b", re.I)

def advisory(prev, now):
    x = next(x for x in get("https://cadataapi.state.gov/api/TravelAdvisories") if re.match(r"Cuba\b", x["Title"]))
    text = unescape(re.sub(r"<[^>]+>", " ", x["Summary"]))
    return dict(level=int(re.search(r"Level (\d)", x["Title"])[1]), updated=x["Updated"],
                departure=bool(DEPART.search(re.sub(r"\s+", " ", text))))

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
                list=[dict(name=(x.get("flight") or x.get("r") or x["hex"]).strip(), type=x.get("t") or "") for x in mil][:12],
                pos=[[round(x["lat"], 2), round(x["lon"], 2), round(x.get("track") or 0), (x.get("flight") or x.get("r") or x["hex"]).strip()]
                     for x in mil if "lat" in x and "lon" in x][:40])

def uk(prev, now):
    x = get("https://www.gov.uk/api/content/foreign-travel-advice/cuba")
    st = x["details"]["alert_status"]
    # 0 nessuno, 1 una parte del Paese, 2 solo viaggi essenziali, 3 nessun viaggio
    level = 3 if "avoid_all_travel_to_whole_country" in st else 2 if "avoid_all_but_essential_travel_to_whole_country" in st else 1 if st else 0
    return dict(level=level, updated=x["public_updated_at"])

def canada(prev, now):
    # 0 precauzioni normali, 1 molta cautela, 2 evitare i viaggi non essenziali, 3 evitare ogni viaggio
    x = get("https://data.international.gc.ca/travel-voyage/index-alpha-eng.json")["data"]["CU"]
    return dict(level=int(x["advisory-state"]), updated=x["date-published"]["timestamp"] * 1000)

def fleet(prev, now):
    """Bollettino settimanale USNI: dove sono portaerei e grandi navi da sbarco"""
    try:
        x = next(x for x in rss("https://news.usni.org/feed") if "Fleet and Marine Tracker" in x["t"])
    except StopIteration:  # il feed tiene solo gli ultimi articoli: il bollettino può esserne uscito
        if prev:
            return prev
        raise
    if "<h" not in x["body"]:
        raise ValueError("bollettino senza testo")
    place, ships = "", {}
    for part in re.split(r"(?=<h\d)", x["body"]):
        h = re.match(r"<h\d[^>]*>(.*?)</h\d>", part, re.S)
        title = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", h[1]))).strip() if h else ""
        if re.match(r"(In|Off|Near)\b", title):
            place = title
        text = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", part)))
        for name, hull in re.findall(r"USS ([A-Z][\w.' ]{2,30}?) \((CVN-\d+|LH[AD]-\d+)\)", text):
            if place:
                ships.setdefault(hull, dict(name=name, hull=hull, place=place))
    if not ships:
        raise ValueError("nessuna nave riconosciuta nel bollettino")
    near = [k for k, v in ships.items() if re.search(r"caribbean|cuba|guant|southern command|florida|st\. thomas|virgin islands|puerto rico|san juan|curacao|curaçao|jamaica|bahamas|gulf of (mexico|america)", v["place"], re.I)]
    return dict(url=x["u"], issued=x["s"], ships=list(ships.values()), near=near)

def notices(prev, now):
    """Paesi per cui la FAA ha in vigore avvisi di sicurezza internazionali: Cuba, di norma, non c'è"""
    b = raw("https://www.faa.gov/air_traffic/publications/us_restrictions").decode("utf-8", "replace")
    part = re.search(r"<h2[^>]*>\s*International Security.*?</h2>(.*?)<h2", b, re.S)
    names = [unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<li[^>]*>(.*?)</li>", part[1], re.S)] if part else []
    if len(names) < 5:
        raise ValueError("elenco FAA non riconosciuto")
    return dict(list=names[:60], cuba=any(re.search(r"cuba|havana", x, re.I) for x in names))

def route(prev, now):
    """Rotte obbligate verso Miami nel piano operativo della FAA"""
    x = get("https://nasstatus.faa.gov/api/operations-plan")
    if not any(k.startswith("enRoute") for k in x):
        raise ValueError("piano senza rotte")
    out = [dict(when=e.get("time") or "", name=e["event"].lstrip("-")) for k, v in x.items() if k.startswith("enRoute") for e in v or []]
    return dict(url=x.get("link") or "", list=[e for e in out if re.search(r"DEEP_?WATER|CUBA|HAVANA|MUFH", e["name"], re.I)])

OFFICIAL = {"Casa Bianca": ["https://www.whitehouse.gov/news/feed/", "https://www.whitehouse.gov/presidential-actions/feed/"],
            "Pentagono": ["https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945&max=30",
                          "https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=9&Site=945&max=30"],
            "ONU": ["https://news.un.org/feed/subscribe/en/news/region/americas/feed/rss.xml"],
            "Gazzetta federale": ["https://www.federalregister.gov/api/v1/documents.json?conditions[term]=cuba&order=newest&per_page=40"]}

def official(prev, now):
    """Comunicati degli ultimi 30 giorni che parlano di Cuba (nel titolo, o almeno tre volte nel testo)"""
    found, read = {}, []
    def one(q):
        name, url = q
        try:
            if "federalregister" in url:
                return name, [dict(t=r["title"], u=r["html_url"], body="", s=int(datetime.strptime(r["publication_date"], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc).timestamp() * 1000)) for r in get(url)["results"]]
            return name, rss(url)
        except Exception as e:
            print(f"official {name}: {e!r}", file=sys.stderr)
            return name, None
    with ThreadPoolExecutor() as p:
        res = list(p.map(one, [(k, u) for k, v in OFFICIAL.items() for u in v]))
    for name in OFFICIAL:
        # una fonte conta come letta solo se hanno risposto tutti i suoi feed
        if all(items for n, items in res if n == name):
            read.append(name)
    for name, items in res:
        for x in items or []:
            if now - x["s"] < 30 * DAY and (re.search(r"cuba|havana", x["t"], re.I) or len(re.findall("cuba", x["body"], re.I)) >= 3):
                found[x["u"]] = dict(t=x["t"], u=x["u"], s=x["s"], d=name)
    if not read:
        raise ValueError("nessuna fonte ufficiale leggibile")
    return dict(read=read, missing=[n for n in OFFICIAL if n not in read], list=sorted(found.values(), key=lambda x: -x["s"])[:12])

SOURCES = dict(advisory=advisory, flights=flights, aircraft=aircraft, uk=uk, canada=canada, fleet=fleet, route=route, notices=notices, official=official)

LEVELS = ["nessun avviso particolare", "attenzione o alcune zone sconsigliate", "solo viaggi essenziali", "nessun viaggio"]

def changes(prev, new, now):
    """Registro dei cambiamenti: confronta le ultime due letture di ogni fonte"""
    log = list((prev.get("log") or {}).get("list", []))
    def add(text, url=""):
        # lo stesso fatto non si ripete entro 24 ore (alcune fonti vanno e vengono)
        if not any(x["t"] == text and now - x["s"] < DAY for x in log):
            log.insert(0, dict(s=now, t=text, u=url))
    def pair(k):
        a, b = prev.get(k), new.get(k)
        return (a, b) if a and b and b["at"] > a["at"] else (None, None)
    a, b = pair("advisory")
    if a and a["level"] != b["level"]:
        add(f"L'avviso di viaggio americano passa dal livello {a['level']} al livello {b['level']} su 4.", "https://travel.state.gov/content/travel/en/traveladvisories/traveladvisories/cuba-travel-advisory.html")
    if a and b["departure"] and not a["departure"]:
        add("L'avviso di viaggio americano ora parla di partenza del personale.", "https://travel.state.gov/content/travel/en/traveladvisories/traveladvisories/cuba-travel-advisory.html")
    for k, name, url in (("uk", "Regno Unito", "https://www.gov.uk/foreign-travel-advice/cuba"), ("canada", "Canada", "https://travel.gc.ca/destinations/cuba")):
        a, b = pair(k)
        if a and a["level"] != b["level"]:
            add(f"{name}, avviso di viaggio: da \"{LEVELS[a['level']]}\" a \"{LEVELS[b['level']]}\".", url)
    a, b = pair("flights")
    if a:
        old = {x["id"] for x in a["list"]}
        for x in b["list"]:
            if x["id"] not in old and (x["cuba"] or x["new"]):
                add(("Nuovo divieto di volo che nomina Cuba: " if x["cuba"] else "Nuovo divieto di volo in Florida o Porto Rico: ") + x["place"][:90] + ".", "https://tfr.faa.gov/")
    a, b = pair("route")
    if a and bool(a["list"]) != bool(b["list"]):
        add("La FAA mette in programma rotte obbligate per Miami." if b["list"] else "Le rotte obbligate per Miami escono dal piano della FAA.", "https://nasstatus.faa.gov/")
    a, b = pair("notices")
    if a and a["cuba"] != b["cuba"]:
        add("La FAA pubblica un avviso di sicurezza per i voli su Cuba." if b["cuba"] else "La FAA toglie l'avviso di sicurezza per i voli su Cuba.", "https://www.faa.gov/air_traffic/publications/us_restrictions")
    a, b = pair("fleet")
    if a and b["issued"] > a["issued"]:
        near = [x["name"] for x in b["ships"] if x["hull"] in b["near"]]
        add("Nuovo bollettino della flotta americana: " + ("vicino a Cuba " + ", ".join("USS " + n for n in near) if near else "nessuna portaerei o grande nave da sbarco nei Caraibi") + ".", b["url"])
    a, b = pair("aircraft")
    if a and b["usual"] is not None and b["n"] > b["peak"] and b["n"] >= b["usual"] + 5:
        add("Più aerei militari del solito tra Cuba e il sud della Florida.", "https://adsb.lol/")
    a, b = pair("official")
    if a:
        old = {x["u"] for x in a["list"]}
        for x in b["list"]:
            if x["u"] not in old and now - x["s"] < 3 * DAY:
                add(f"{x['d']}, nuovo comunicato: {x['t']}", x["u"])
    return dict(at=now, since=(prev.get("log") or {}).get("since", now), list=[x for x in log if now - x["s"] < 60 * DAY][:60])

def collect(prev=None):
    prev, now = prev or {}, int(time.time() * 1000)
    def one(k):
        try:
            return k, dict(SOURCES[k](prev.get(k), now), at=now)
        except Exception as e:
            print(f"{k}: fonte non disponibile ({e!r})", file=sys.stderr)
            return k, prev.get(k)
    with ThreadPoolExecutor() as p:
        new = dict(p.map(one, SOURCES))
    return dict(new, log=changes(prev, new, now))
