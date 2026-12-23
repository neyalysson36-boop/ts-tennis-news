import html
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

ICONS = {"resultado": "🏆 RESULTADO", "lesao": "🩺 LESÕES E RETORNOS", "treinador": "🧢 TREINADORES",
         "ranking": "📈 RANKING", "declaracao": "🗣 DECLARAÇÕES", "bastidores": "🎬 BASTIDORES",
         "calendario": "🗓 CALENDÁRIO", "sorteio": "🎲 SORTEIO", "recorde": "📚 RECORDES",
         "aposentadoria": "👋 ANÚNCIO", "outro": "📰 NOTÍCIA"}


class Uncertain(Exception):
    """A mensagem pode ou não ter chegado: não reenviar."""


def esc(value):
    return html.escape(str(value or ""), quote=True)


def tag(text):
    word = "".join(c for c in str(text or "").title() if c.isalnum())
    return f"#{word}" if word else ""


def render(item, d, sources, update=False):
    head = ("🚨 <b>URGENTE</b> · " if d.get("urgent") else "") + ICONS.get(d.get("category"), ICONS["outro"])
    if update:
        head += " · ATUALIZAÇÃO"
    date = datetime.fromtimestamp(item["published"], ZoneInfo("America/Sao_Paulo"))
    players = ", ".join(map(str, d.get("players") or []))
    lines = [head, "", f"🎾 <b>{esc(d['title'][:200])}</b>", "", esc(d["summary"][:900]), ""]
    if not d.get("confirmed", False):
        lines += ["⚠️ <i>Informação ainda não confirmada oficialmente.</i>", ""]
    lines += ["📊 <b>INFORMAÇÕES IMPORTANTES</b>",
              f"• Jogadores: {esc(players[:200]) or 'não informado'}",
              f"• Torneio: {esc(d.get('tournament')) or 'não informado'}",
              f"• Resultado ou situação: {esc(d.get('result')) or 'não informado'}",
              f"• Data da publicação: {date:%d/%m/%Y %H:%M} (Brasília)", "",
              f"📰 Fonte: {esc(', '.join(sources))}"
              + (" (relatado por mais de um veículo)" if len(sources) > 1 else ""),
              "", f'🔗 <a href="{esc(item["url"])}">Leia mais</a>']
    tags = [tag(d.get("tournament")), "#Brasil" if d.get("brazil") else ""]
    if any(tags):
        lines += ["", " ".join(t for t in tags if t)]
    return "\n".join(lines)


class _ImageMeta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        values = {k.lower(): v for k, v in attrs if k and v}
        key = (values.get("property") or values.get("name") or "").lower()
        if key in {"og:image", "og:image:url", "twitter:image", "twitter:image:src"}:
            self.images.append(values.get("content", ""))


def find_image(article_url):
    """Busca a imagem editorial indicada pela própria página da notícia."""
    try:
        if urlsplit(article_url).scheme not in ("http", "https"):
            return None
        response = requests.get(article_url, headers={
            "User-Agent": "Mozilla/5.0 (compatible; TS-Tennis-News/1.0)"
        }, timeout=12, allow_redirects=True, stream=True)
        if response.status_code != 200:
            return None
        content_type = response.headers.get("Content-Type", "").lower()
        if "html" not in content_type:
            return None
        chunks, size = [], 0
        for chunk in response.iter_content(16384):
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size >= 512_000:
                break
        parser = _ImageMeta()
        parser.feed(b"".join(chunks).decode(response.encoding or "utf-8", errors="replace"))
        for candidate in parser.images:
            image_url = urljoin(response.url, candidate.strip())
            if urlsplit(image_url).scheme in ("http", "https"):
                return image_url
    except (requests.RequestException, ValueError, UnicodeError):
        pass
    return None


def render_caption(item, d, sources, update=False):
    """Legenda curta para foto (limite do Telegram: 1024 caracteres)."""
    head = ("🚨 <b>URGENTE</b> · " if d.get("urgent") else "") + ICONS.get(d.get("category"), ICONS["outro"])
    if update:
        head += " · ATUALIZAÇÃO"
    date = datetime.fromtimestamp(item["published"], ZoneInfo("America/Sao_Paulo"))
    players = ", ".join(map(str, d.get("players") or []))[:70] or "não informado"
    tournament = str(d.get("tournament") or "não informado")[:70]
    result = str(d.get("result") or "não informado")[:70]
    summary = str(d.get("summary") or "")[:300]
    link = item["url"] if len(item["url"]) <= 300 else ""
    while True:
        lines = [head, "", f"🎾 <b>{esc(d['title'][:140])}</b>", "", esc(summary)]
        if not d.get("confirmed", False):
            lines += ["", "⚠️ <i>Informação ainda não confirmada oficialmente.</i>"]
        lines += ["", f"👤 {esc(players)}", f"🏟 {esc(tournament)}", f"📊 {esc(result)}",
                  f"🕒 {date:%d/%m/%Y %H:%M} (Brasília)", f"📰 {esc(', '.join(sources)[:100])}"]
        if link:
            lines.append(f'🔗 <a href="{esc(link)}">Leia a notícia completa</a>')
        caption = "\n".join(lines)
        if len(caption) <= 980:
            return caption
        if len(summary) > 80:
            summary = summary[:max(80, len(summary) - 80)]
        elif link:
            link = ""
        else:
            return "\n".join([head, "", f"🎾 <b>{esc(d['title'][:140])}</b>", "", esc(summary[:100])])


def send(cfg, chat, text, tries=4):
    url = f"{cfg.telegram_api}/bot{cfg.token}/sendMessage"
    body = {"chat_id": chat, "text": text, "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": False}}
    for n in range(tries):
        try:
            r = requests.post(url, json=body, timeout=30)
        except requests.ConnectTimeout:
            time.sleep(2 ** n)
            continue
        except requests.RequestException as exc:
            # não incluir a exceção: ela contém o token na URL
            raise Uncertain(type(exc).__name__) from None
        try:
            data = r.json()
        except ValueError:
            data = {}
        if data.get("ok"):
            return data["result"]["message_id"]
        if r.status_code == 429:
            time.sleep(min(data.get("parameters", {}).get("retry_after", 30), 120))
            continue
        if r.status_code >= 500:
            raise Uncertain(f"HTTP {r.status_code}")
        raise RuntimeError(f"Telegram {r.status_code}: {data.get('description', 'erro')}")
    raise RuntimeError("Telegram indisponível após várias tentativas")


def send_news(cfg, chat, item, decision, sources, update=False):
    """Publica com foto editorial quando a página oferece uma; senão, texto normal."""
    photo = find_image(item["url"])
    print(f"FOTO ENCONTRADA: {photo}")
    if not photo:
        return send(cfg, chat, render(item, decision, sources, update=update))
    url = f"{cfg.telegram_api}/bot{cfg.token}/sendPhoto"
    body = {"chat_id": chat, "photo": photo,
            "caption": render_caption(item, decision, sources, update=update),
            "parse_mode": "HTML"}
    try:
        response = requests.post(url, json=body, timeout=35)
        data = response.json()
    except requests.RequestException as exc:
        raise Uncertain(type(exc).__name__) from None
    except ValueError:
        data = {}
    if data.get("ok"):
        return data["result"]["message_id"]
    # Algumas páginas bloqueiam o download da imagem pelo Telegram.
    # Nesse caso, publica a notícia em texto para não perder a matéria.
    log_message = data.get("description", "erro ao enviar foto")
    if response.status_code >= 500 or response.status_code == 429:
        raise Uncertain(f"sendPhoto HTTP {response.status_code}")
    return send(cfg, chat, render(item, decision, sources, update=update))
