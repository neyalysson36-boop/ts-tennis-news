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

FALLBACK_IMAGE = "https://raw.githubusercontent.com/neyalysson36-boop/ts-tennis-news/main/ts-tennis-fallback.png"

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

    title = esc(d.get("title") or "Notícia de tênis")
    summary = esc(d.get("summary") or "")

    lines = [head, "", f"🎾 <b>{title[:200]}</b>"]

    if summary:
        lines += ["", summary[:900]]

    if d.get("confirmed") is False:
        lines += ["", "⚠️ <i>Informação ainda não confirmada oficialmente.</i>"]

    details = []

    players = ", ".join(map(str, d.get("players") or [])).strip()
    tournament = str(d.get("tournament") or "").strip()
    result = str(d.get("result") or "").strip()

    if players:
        details.append(f"• Jogadores: {esc(players[:200])}")

    if tournament:
        details.append(f"• Torneio: {esc(tournament)}")

    if result:
        details.append(f"• Situação: {esc(result)}")

    if details:
        lines += ["", "📌 <b>DETALHES</b>"] + details

    lines += [
        "",
        f"🕒 {date:%d/%m/%Y %H:%M} (Brasília)",
        "",
        f"📰 Fonte: {esc(', '.join(sources))}"
    ]

    if len(sources) > 1:
        lines[-1] += " (relatado por mais de um veículo)"

    lines += ["", f'🔗 <a href="{esc(item["url"])}">Leia mais</a>']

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
    """Legenda curta para foto, respeitando o limite do Telegram."""
    head = ("🚨 <b>URGENTE</b> · " if d.get("urgent") else "") + ICONS.get(d.get("category"), ICONS["outro"])

    if update:
        head += " · ATUALIZAÇÃO"

    date = datetime.fromtimestamp(item["published"], ZoneInfo("America/Sao_Paulo"))

    title = esc(d.get("title") or "Notícia de tênis")
    summary = esc(d.get("summary") or "")

    lines = [head, "", f"🎾 <b>{title[:140]}</b>"]

    if summary:
        lines += ["", summary[:300]]

    if d.get("confirmed") is False:
        lines += ["", "⚠️ <i>Informação ainda não confirmada oficialmente.</i>"]

    players = ", ".join(map(str, d.get("players") or [])).strip()
    tournament = str(d.get("tournament") or "").strip()
    result = str(d.get("result") or "").strip()

    if players:
        lines.append(f"👤 {esc(players[:100])}")

    if tournament:
        lines.append(f"🏟 {esc(tournament[:100])}")

    if result:
        lines.append(f"📊 {esc(result[:100])}")

    lines += [
        f"🕒 {date:%d/%m/%Y %H:%M} (Brasília)",
        f"📰 {esc(', '.join(sources)[:100])}"
    ]

    link = item.get("url", "")

    if link and len(link) <= 300:
        lines.append(f'🔗 <a href="{esc(link)}">Leia a notícia completa</a>')

    caption = "\n".join(lines)

    while len(caption) > 1000 and summary:
        summary = summary[:-50]
        lines = [line for line in lines if line != esc(d.get("summary") or "")[:300]]
        if summary:
            lines.insert(4, summary)
        caption = "\n".join(lines)

    return caption[:1024]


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
    """Publica a notícia com foto original ou imagem ilustrativa padrão."""

    photo = find_image(item["url"])
    illustrative = False

    if not photo:
        photo = FALLBACK_IMAGE
        illustrative = True

    print(f"FOTO ENCONTRADA: {photo}")

    caption = render_caption(item, decision, sources, update=update)

    if illustrative:
        caption += "\n\n🖼️ <i>Imagem ilustrativa</i>"

    url = f"{cfg.telegram_api}/bot{cfg.token}/sendPhoto"

    body = {
        "chat_id": chat,
        "photo": photo,
        "caption": caption,
        "parse_mode": "HTML"
    }

    try:
        response = requests.post(url, json=body, timeout=35)
        data = response.json()
    except requests.RequestException as exc:
        raise Uncertain(type(exc).__name__) from None
    except ValueError:
        data = {}

    if data.get("ok"):
        return data["result"]["message_id"]

    if response.status_code >= 500 or response.status_code == 429:
        raise Uncertain(f"sendPhoto HTTP {response.status_code}")

    if not illustrative:
        print("Foto da matéria recusada. Tentando imagem padrão.")

        body["photo"] = FALLBACK_IMAGE
        body["caption"] = render_caption(
            item, decision, sources, update=update
        ) + "\n\n🖼️ <i>Imagem ilustrativa</i>"

        try:
            response = requests.post(url, json=body, timeout=35)
            data = response.json()
        except requests.RequestException as exc:
            raise Uncertain(type(exc).__name__) from None
        except ValueError:
            data = {}

        if data.get("ok"):
            return data["result"]["message_id"]

        if response.status_code >= 500 or response.status_code == 429:
            raise Uncertain(f"sendPhoto HTTP {response.status_code}")

    print("Não foi possível enviar foto. Publicando em texto.")
    return send(cfg, chat, render(item, decision, sources, update=update))
