import html
import time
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
