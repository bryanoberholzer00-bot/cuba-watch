"""Serve il sito e i titoli di Google News (che il browser non può leggere da solo). Uso: python server.py
Oppure: python server.py --build CARTELLA [URL del sito pubblicato]  prepara i file per l'hosting"""
import json, shutil, sys, time, threading, urllib.parse, urllib.request, webbrowser
import urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import controlli

PORT = 8711
FEEDS = {"it": ("cuba (invasione OR militare OR \"stati uniti\") when:3d", "hl=it&gl=IT&ceid=IT:it"),
         "en": ("cuba (invasion OR \"military action\" OR warship) when:3d", "hl=en-US&gl=US&ceid=US:en")}
# Testate principali: scelta fatta a mano, modificabile. Il confronto ignora le maiuscole.
MAIN = {x.casefold() for x in """ANSA|Agenzia ANSA|ANSA.it|RaiNews|Rai News|la Repubblica|Corriere della Sera|Corriere.it|Il Sole 24 ORE|Sky TG24|La Stampa|Il Post
Adnkronos|AGI|Avvenire|Avvenire.it|Il Messaggero|Tgcom24|TGLA7|TG La7|Internazionale|RSI|Euronews|Quotidiano Nazionale|Il Fatto Quotidiano|Il Giornale|Domani|Il Foglio|Open|Open Online
Reuters|AP News|Associated Press|BBC|BBC News|CNN|The New York Times|The Washington Post|WSJ|The Wall Street Journal|NBC News|CBS News|ABC News|NPR|PBS|Al Jazeera
The Guardian|Politico|Axios|Bloomberg|Bloomberg.com|Financial Times|The Hill|USA Today|Miami Herald|DW|DW.com|France 24|The Independent|Time Magazine|Fox News|USNI News|Military Times""".replace("\n", "|").split("|")}
cache, lock = {}, threading.Lock()

def news(lang):
    with lock:
        old = cache.get(lang)
        if old and time.time() - old["at"] / 1000 < 600:
            return old
        q, loc = FEEDS[lang]
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&" + loc
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as r:
                root = ET.fromstring(r.read(5_000_000))
            items = []
            for i in root.iter("item"):
                src = i.findtext("source") or ""
                title = (i.findtext("title") or "").removesuffix(" - " + src)
                items.append(dict(t=title, u=i.findtext("link") or "", d=src, m=src.casefold() in MAIN,
                                  s=int(parsedate_to_datetime(i.findtext("pubDate")).timestamp() * 1000)))
            items.sort(key=lambda x: -x["s"])
            cache[lang] = dict(at=int(time.time() * 1000), a=[x for i, x in enumerate(items) if i < 14 or x["m"]][:40])
        except Exception as e:
            print("Notizie non disponibili:", e, file=sys.stderr)
            if not old:
                raise
        return cache[lang]

def signals():
    with lock:
        old = cache.get("signals")
        if not old or time.time() - old[0] > 600:
            old = cache["signals"] = (time.time(), controlli.collect(old and old[1]))
        return old[1]

class H(SimpleHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        lang = {f"/news-{k}.json": k for k in FEEDS}.get(u.path)
        if not lang and u.path != "/signals.json":
            return super().do_GET()
        try:
            code, body = 200, news(lang) if lang else signals()
        except Exception:
            code, body = 502, {"error": "fonte non disponibile"}
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

def build(out, live=None):
    here, out = Path(__file__).parent, Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for f in ("index.html", "snapshot.js"):
        shutil.copy(here / f, out / f)
    prev = None
    if live:
        try:
            with urllib.request.urlopen(f"{live}/signals.json?t={int(time.time())}", timeout=12) as r:
                prev = json.load(r)
        except urllib.error.HTTPError as e:
            # 404 = prima pubblicazione. Con altri errori si ferma: il sito resta com'è e lo storico non si perde
            if e.code != 404:
                raise
    s = controlli.collect(prev)
    (out / "signals.json").write_text(json.dumps(s), encoding="utf-8")
    print("controlli:", {k: v and v["at"] for k, v in s.items()})
    for k in FEEDS:
        try:
            body = news(k)
        except Exception:
            if not live:
                raise
            # Google News non risponde: tiene i titoli già pubblicati, con la loro ora
            with urllib.request.urlopen(f"{live}/news-{k}.json", timeout=12) as r:
                body = json.load(r)
        (out / f"news-{k}.json").write_text(json.dumps(body), encoding="utf-8")
        print(k, len(body["a"]), "titoli")

if __name__ == "__main__":
    if "--build" in sys.argv:
        build(*sys.argv[sys.argv.index("--build") + 1:])
        sys.exit()
    here = str(Path(__file__).parent)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), lambda *a: H(*a, directory=here))
    print(f"Sito aperto su http://localhost:{PORT} (chiudi questa finestra per spegnerlo)")
    if "--apri" in sys.argv:
        webbrowser.open(f"http://localhost:{PORT}")
    srv.serve_forever()
