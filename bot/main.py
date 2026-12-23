import argparse
import logging
import signal
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

import requests

from . import collector, config, editor, telegram
from .db import DB

log = logging.getLogger("bot")
stop = threading.Event()
BATCH = 40


def setup_logging(cfg):
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  RotatingFileHandler(cfg.data_dir / "bot.log", maxBytes=2_000_000,
                                      backupCount=3, encoding="utf-8")])


def make_alert(cfg, db):
    def alert(key, text):
        log.error("ALERTA: %s", text)
        if not cfg.admin or time.time() - float(db.get("alert:" + key, 0)) < 6 * 3600:
            return
        try:
            telegram.send(cfg, cfg.admin, "⚠️ Bot de tênis: " + telegram.esc(text))
            db.set("alert:" + key, time.time())
        except Exception as exc:
            log.error("não foi possível alertar: %s", exc)
    return alert


def edit_and_publish(cfg, db, alert):
    db.q("UPDATE items SET status='expired' WHERE status='pending' AND published<?",
         time.time() - cfg.max_age_h * 3600)
    rows = [dict(r) for r in db.q(
        "SELECT * FROM items WHERE status='pending' ORDER BY published DESC LIMIT ?", BATCH)]
    if not rows:
        log.info("nada novo para publicar")
        return True
    recent = [r["post_title"] for r in db.q(
        "SELECT post_title FROM items WHERE status IN ('published','uncertain') AND sent_at>?"
        " ORDER BY sent_at DESC LIMIT 120", time.time() - 72 * 3600)]
    try:
        decisions = editor.analyze(cfg, rows, recent)
        db.set("ai_fails", 0)
    except Exception as exc:
        fails = int(db.get("ai_fails", 0)) + 1
        db.set("ai_fails", fails)
        log.warning("Gemini indisponível; publicando notícias com dados originais: %s", exc)
        if fails >= 3:
            alert("ai", f"IA falhou {fails} ciclos seguidos: {exc}")
        decisions = [
            {
                "id": r["id"],
                "action": "publish",
                "title": r["title"],
                "summary": r["summary"] or "Acesse a fonte original para conferir os detalhes.",
                "topic": "",
                "category": "outro",
                "tournament": "",
                "players": [],
                "result": "",
                "confirmed": False,
                "urgent": False,
                "priority": 0,
                "corroborators": []
            }
            for r in rows
        ]

    by_id = {r["id"]: r for r in rows}
    decisions = [d for d in decisions if isinstance(d, dict) and d.get("id") in by_id]
    decisions.sort(key=lambda d: (bool(d.get("urgent")), int(d.get("priority") or 0)), reverse=True)
    sent = 0
    for d in decisions:
        item = by_id[d["id"]]
        action = d.get("action")
        if db.q("SELECT status FROM items WHERE id=?", item["id"])[0]["status"] != "pending":
            continue
        if action in ("skip", "duplicate"):
            db.update(item["id"], status="irrelevant" if action == "skip" else "duplicate")
            continue
        if action not in ("publish", "update") or not d.get("title") or not d.get("summary"):
            continue
        others = [by_id[i] for i in d.get("corroborators") or [] if i in by_id and i != item["id"]]
        invented = editor.unsupported_numbers(d, [item, *others])
        if invented:
            attempts = item["attempts"] + 1
            log.warning("item %s bloqueado, números sem fonte: %s", item["id"], invented)
            db.update(item["id"], attempts=attempts, status="rejected" if attempts >= 3 else "pending")
            continue
        topic = str(d.get("topic") or "").strip().lower()
        urgent = bool(d.get("urgent"))
        if sent >= cfg.max_posts and not urgent:
            continue  # fica na fila para o próximo ciclo
        if topic and not urgent and db.q(
                "SELECT COUNT(*) n FROM items WHERE topic=? AND sent_at>?",
                topic, time.time() - 6 * 3600)[0]["n"] >= cfg.max_per_topic:
            continue
        d["brazil"] = editor.is_brazil(item["title"], d["title"], d["summary"])
        names = list(dict.fromkeys([item["source"], *(o["source"] for o in others)]))
        # grava ANTES de enviar: se o servidor cair no meio, não repete
        db.update(item["id"], status="sending", post_title=d["title"], topic=topic,
                  category=d.get("category"), tournament=d.get("tournament"),
                  brazil=int(d["brazil"]), urgent=int(urgent), sent_at=time.time())
        try:
            message_id = telegram.send_news(cfg, cfg.channel, item, d, names, update=action == "update")
        except telegram.Uncertain as exc:
            db.update(item["id"], status="uncertain")
            alert("uncertain", f"Envio sem confirmação ({exc}). Confira o canal: {d['title']}")
            continue
        except Exception as exc:
            db.update(item["id"], status="pending", sent_at=None)
            alert("send", f"Falha ao publicar: {exc}")
            return False
        db.update(item["id"], status="published", message_id=message_id)
        for o in others:
            db.update(o["id"], status="duplicate")
        sent += 1
        stop.wait(cfg.send_delay)
    log.info("%d publicações", sent)
    return True


def cycle(cfg, db):
    alert = make_alert(cfg, db)
    db.set("last_start", time.time())  # controla o intervalo mesmo após reinício
    ok = collector.collect(cfg, db, alert)
    healthy = edit_and_publish(cfg, db, alert) and ok > 0
    if healthy:
        db.set("last_success", time.time())
        if cfg.healthcheck:
            try:
                requests.get(cfg.healthcheck, timeout=10)
            except requests.RequestException:
                log.warning("ping de saúde falhou")
    return healthy


def recover(db, alert):
    stuck = db.q("SELECT id, post_title FROM items WHERE status='sending'")
    for row in stuck:
        db.update(row["id"], status="uncertain")
        alert("recover", f"Reinício durante um envio. Confira o canal: {row['post_title']}")


def run(cfg, db):
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    recover(db, make_alert(cfg, db))
    interval = cfg.interval_min * 60
    while not stop.is_set():
        wait = float(db.get("last_start", 0)) + interval - time.time()
        if wait > 0:
            stop.wait(min(wait, interval))
            continue
        try:
            cycle(cfg, db)
        except Exception as exc:
            log.exception("erro inesperado no ciclo")
            db.set("last_start", time.time())
            make_alert(cfg, db)("cycle", f"Erro no ciclo: {type(exc).__name__}: {exc}")
    log.info("encerrado")


def doctor(cfg):
    good = True

    def check(name, fn):
        nonlocal good
        try:
            print(f"OK    {name}: {fn()}")
        except Exception as exc:
            good = False
            print(f"FALHA {name}: {str(exc).replace(cfg.token or '***', '***')[:200]}")

    def tg(method, **params):
        data = requests.post(f"{cfg.telegram_api}/bot{cfg.token}/{method}",
                             json=params, timeout=20).json()
        if not data.get("ok"):
            raise RuntimeError(data.get("description"))
        return data["result"]

    check("bot", lambda: "@" + tg("getMe")["username"])
    check("canal", lambda: tg("getChat", chat_id=cfg.channel)["title"])
    check("bot é admin do canal", lambda: tg(
        "getChatMember", chat_id=cfg.channel, user_id=tg("getMe")["id"])["status"])
    check("Gemini", lambda: f"{len(editor.analyze(cfg, [dict(id=1, source='teste', title='Tennis test', summary='')], []))} resposta")
    for src in cfg.sources:
        def probe():
            items = collector.parse_feed(collector.fetch(collector.feed_url(src)), src, cfg.trusted)
            if not items:
                raise RuntimeError("respondeu, mas sem itens aproveitáveis")
            newest = max(items, key=lambda i: i["published"])
            age = (time.time() - newest["published"]) / 3600
            link = requests.get(newest["url"], headers=collector.UA, timeout=20).status_code
            return f"{len(items)} itens, mais recente há {age:.1f}h, link HTTP {link}"
        check(src["name"], probe)
    return 0 if good else 1


def status(db):
    for key in ("last_start", "last_success"):
        value = db.get(key)
        print(key, time.ctime(float(value)) if value else "nunca")
    for r in db.q("SELECT status, COUNT(*) n FROM items GROUP BY status"):
        print(r["status"], r["n"])
    for r in db.q("SELECT * FROM sources WHERE fails>0"):
        print("fonte com falha:", r["name"], r["fails"], r["last_error"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["run", "once", "doctor", "test-message", "status"])
    command = ap.parse_args().command
    cfg = config.load()
    setup_logging(cfg)
    db = DB(cfg.data_dir / "news.db")
    if command == "status":
        return status(db)
    missing = [n for n, v in [("TELEGRAM_BOT_TOKEN", cfg.token), ("TELEGRAM_CHANNEL_ID", cfg.channel),
                              ("GEMINI_API_KEY", cfg.gemini_key)] if not v]
    if missing:
        sys.exit("Faltam variáveis de ambiente: " + ", ".join(missing))
    if command == "doctor":
        sys.exit(doctor(cfg))
    if command == "test-message":
        print("enviada, id", telegram.send(cfg, cfg.channel, "🎾 <b>Teste</b>: bot conectado."))
        return
    import fcntl  # Linux/macOS: impede duas instâncias publicando ao mesmo tempo
    lock = open(cfg.data_dir / "bot.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("Já existe outra instância rodando.")
    if command == "once":
        recover(db, make_alert(cfg, db))
        sys.exit(0 if cycle(cfg, db) else 1)
    run(cfg, db)


if __name__ == "__main__":
    main()
