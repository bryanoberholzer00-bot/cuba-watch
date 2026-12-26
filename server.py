"""Serve il sito e i titoli di Google News (che il browser non può leggere da solo). Uso: python server.py
Oppure: python server.py --build CARTELLA [URL del sito pubblicato]  prepara i file per l'hosting"""
import json, shutil, sys, time, threading, urllib.parse, urllib.request, webbrowser
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8711
FEEDS = {"it": ("cuba (invasione OR militare OR \"stati uniti\") when:3d", "hl=it&gl=IT&ceid=IT:it"),
         "en": ("cuba (invasion OR \"military action\" OR warship) when:3d", "hl=en-US&gl=US&ceid=US:en")}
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
                items.append(dict(t=title, u=i.findtext("link") or "", d=src,
                                  s=int(parsedate_to_datetime(i.findtext("pubDate")).timestamp() * 1000)))
            items.sort(key=lambda x: -x["s"])
            cache[lang] = dict(at=int(time.time() * 1000), a=items[:14])
        except Exception as e:
            print("Notizie non disponibili:", e, file=sys.stderr)
            if not old:
                raise
        return cache[lang]

class H(SimpleHTTPRequestHandler):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        lang = {f"/news-{k}.json": k for k in FEEDS}.get(u.path)
        if not lang:
            return super().do_GET()
        try:
            code, body = 200, news(lang)
        except Exception:
            code, body = 502, {"error": "Google News non risponde"}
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
