import html
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

import requests
from defusedxml import ElementTree

log = logging.getLogger("collector")
UA = {"User-Agent": "TenisNewsBot/1.0 (leitor RSS)"}
ATOM = "{http://www.w3.org/2005/Atom}"
LANGS = {"en": ("en-US", "US", "US:en"), "pt": ("pt-BR", "BR", "BR:pt-419"),
         "fr": ("fr", "FR", "FR:fr")}


def normalize_url(url):
    p = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query)
             if not (k.startswith(("utm_", "at_")) or k in {"ocid", "cid", "oc", "fbclid", "gclid"})]
    return urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(query), ""))


def feed_url(src):
    if src["type"] == "rss":
        return src["url"]
    hl, gl, ceid = LANGS[src.get("lang", "en")]
    return (f"https://news.google.com/rss/search?q={quote_plus(src['query'] + ' when:1d')}"
            f"&hl={hl}&gl={gl}&ceid={ceid}")


def clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def parse_date(text):
    if not text:
        return None
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def parse_feed(content, src, trusted):
    root = ElementTree.fromstring(content)
    out = []
    for e in root.findall(".//item") or root.findall(f".//{ATOM}entry"):
        def text(*tags):
            for t in tags:
                v = e.findtext(t)
                if v:
                    return v.strip()
            return ""
        title = clean(text("title", f"{ATOM}title"))
        link = text("link")
        if not link:
            node = e.find(f"{ATOM}link")
            link = node.get("href", "") if node is not None else ""
        published = parse_date(text("pubDate", f"{ATOM}published", f"{ATOM}updated"))
        summary = clean(text("description", f"{ATOM}summary"))[:700]
        source = src["name"]
        if src["type"] == "google":
            node = e.find("source")
            if node is None:
                continue
            host = urlsplit(node.get("url", "")).netloc.lower()
            if not any(host == d or host.endswith("." + d) for d in trusted):
                continue
            source = (node.text or host).strip()
            title = title.removesuffix(f" - {source}")
            summary = ""  # o Google só repete o título
        # sem título, link http ou data verificável: descarta
        if title and link.startswith("http") and published:
            out.append({"title": title, "url": normalize_url(link), "summary": summary,
                        "source": source, "published": published})
    return out


def fetch(url, tries=3, pause=2):
    for n in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=20)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            if r.status_code >= 400:
                raise ValueError(f"HTTP {r.status_code}")  # não adianta repetir
            return r.content
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
            if n == tries - 1:
                raise
            time.sleep(pause * 2 ** n)


def collect(cfg, db, alert):
    now, new, ok = time.time(), 0, 0
    for src in cfg.sources:
        try:
            items = parse_feed(fetch(feed_url(src)), src, cfg.trusted)
            db.source_result(src["name"])
            ok += 1
        except Exception as exc:  # uma fonte fora do ar não derruba as outras
            log.warning("fonte %s falhou: %s", src["name"], exc)
            if db.source_result(src["name"], str(exc)[:200]) == 6:
                alert(f"source:{src['name']}", f"Fonte {src['name']} falhou 6 vezes: {exc}")
            continue
        for it in items:
            if -3600 < now - it["published"] <= cfg.max_age_h * 3600:
                new += db.add(it)
        time.sleep(1 if src["type"] == "google" else 0)
    if not ok:
        alert("allsources", "Nenhuma fonte respondeu neste ciclo.")
    log.info("coleta: %d fontes ok, %d itens novos", ok, new)
    return ok
