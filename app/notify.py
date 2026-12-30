"""Benachrichtigung bei Verbindungsabbrüchen und Grenzwert-Alarmen (Bibliothek: apprise).

Überwacht Verbindungen (Quellen) und Datenbanken (Ziele). Ist etwas länger als
die eingestellte Wartezeit gestört, geht eine Meldung an alle aktiven Kanäle;
bei Wiederherstellung eine Entwarnung. Dazu kommen die Grenzwert-Regeln je
Variable (app/alarms.py).
"""
from __future__ import annotations

import logging
import socket
import threading
import time
import uuid
from urllib.parse import quote, urlparse

from . import alarms, anomaly, store
from .plugins.base import Field

log = logging.getLogger(__name__)
SECRET = "********"

CHANNEL_TYPES = {
    "email": {
        "label": "E-Mail (SMTP)",
        "fields": [
            Field("host", "SMTP-Server", required=True, help="z. B. smtp.gmail.com, mail.gmx.net"),
            Field("port", "Port", "number", 587),
            Field("security", "Verschlüsselung", "select", "STARTTLS", options=["STARTTLS", "SSL/TLS", "keine"]),
            Field("user", "Benutzer"),
            Field("password", "Passwort", "password", help="Bei Gmail/Outlook ein App-Passwort verwenden"),
            Field("from_addr", "Absender", required=True),
            Field("to_addr", "Empfänger", required=True, help="Mehrere mit Komma trennen"),
        ],
    },
    "pushover": {
        "label": "Pushover",
        "fields": [
            Field("user_key", "User Key", required=True),
            Field("app_token", "API Token (Anwendung)", "password", required=True),
            Field("priority", "Priorität", "select", "high", options=["normal", "high", "emergency"]),
        ],
    },
    "telegram": {
        "label": "Telegram",
        "fields": [
            Field("bot_token", "Bot-Token", "password", required=True, help="von @BotFather, z. B. 123456:ABC-DEF…"),
            Field("chat_id", "Chat-ID", required=True, help="eigene ID z. B. über @userinfobot"),
        ],
    },
    "ntfy": {
        "label": "ntfy",
        "fields": [
            Field("server", "Server", default="https://ntfy.sh"),
            Field("topic", "Topic", required=True),
            Field("token", "Access-Token", "password", help="Optional, bei geschütztem Topic"),
        ],
    },
    "gotify": {
        "label": "Gotify",
        "fields": [
            Field("server", "Server-URL", required=True, help="z. B. http://192.168.178.60:8070"),
            Field("token", "App-Token", "password", required=True),
        ],
    },
    "discord": {
        "label": "Discord",
        "fields": [Field("webhook", "Webhook-URL", "password", required=True)],
    },
    "apprise": {
        "label": "Eigene Apprise-URL",
        "fields": [Field("url", "Apprise-URL", "password", required=True,
                         help="Für weitere Dienste, siehe github.com/caronc/apprise/wiki")],
    },
}


def _q(s):
    """Wert für eine URL maskieren, auch „/“ und „@“."""
    return quote(str(s or ""), safe="")


def build_url(ch: dict) -> str:
    """Kanal-Einstellungen in die URL-Schreibweise von apprise übersetzen."""
    t, p = ch["type"], ch.get("params") or {}
    if t == "email":
        sec = p.get("security") or "STARTTLS"
        scheme = "mailto" if sec == "keine" else "mailtos"
        auth = f"{_q(p.get('user'))}:{_q(p.get('password'))}@" if p.get("user") else ""
        mode = {"STARTTLS": "&mode=starttls", "SSL/TLS": "&mode=ssl"}.get(sec, "")
        to = ",".join(x.strip() for x in str(p.get("to_addr", "")).split(",") if x.strip())
        return (f"{scheme}://{auth}{p['host'].strip()}:{int(p.get('port') or 587)}"
                f"?from={_q(p.get('from_addr'))}&to={_q(to)}{mode}")
    if t == "pushover":
        return f"pover://{_q(p['user_key'])}@{_q(p['app_token'])}?priority={p.get('priority') or 'high'}"
    if t == "telegram":
        return f"tgram://{p['bot_token'].strip()}/{p['chat_id'].strip()}"
    if t == "ntfy":
        u = urlparse((p.get("server") or "https://ntfy.sh").strip())
        scheme = "ntfys" if u.scheme == "https" else "ntfy"
        tok = f"?token={_q(p['token'])}" if p.get("token") else ""
        return f"{scheme}://{u.netloc}{u.path.rstrip('/')}/{_q(p['topic'])}{tok}"
    if t == "gotify":
        u = urlparse(p["server"].strip())
        scheme = "gotifys" if u.scheme == "https" else "gotify"
        return f"{scheme}://{u.netloc}{u.path.rstrip('/')}/{_q(p['token'])}"
    if t == "discord":
        return p["webhook"].strip()  # apprise versteht Webhook-URLs direkt
    if t == "apprise":
        return p["url"].strip()
    raise ValueError(f"Unbekannter Kanal {t}")


def send(channels: list[dict], title: str, body: str, attach: list[str] | None = None, translate: bool = True) -> dict:
    """attach: Dateipfade (E-Mail, Telegram, ntfy … hängen sie an, andere Dienste senden nur den Text).
    translate=False: Titel/Text sind schon in der Zielsprache."""
    import apprise
    from .i18n import tr
    if translate:
        lang = get_cfg().get("lang") or "de"
        title, body = tr(title, lang), tr(body, lang)
    results = {}
    for ch in channels:
        a = apprise.Apprise()
        try:   # body_format: Namen und Gerätetexte sind Text, E-Mail und Telegram würden sie sonst als HTML lesen
            if not a.add(build_url(ch)):
                results[ch["name"]] = "ungültige Einstellungen"
                continue
            ok = a.notify(title=title, body=body, attach=attach or None, body_format=apprise.NotifyFormat.TEXT)
            results[ch["name"]] = "ok" if ok else "Senden fehlgeschlagen (Details im Log)"
        except Exception as e:
            results[ch["name"]] = f"Fehler: {e}"
    return results


# ---------------- Einstellungen ----------------
DEFAULTS = {"enabled": True, "delay_min": 5, "recovery": True, "repeat_h": 0, "db_warn_pct": 90, "channels": [], "lang": "de"}


def get_cfg() -> dict:
    """Einstellungen mit Vorgaben ergänzt, Zugangsdaten im Klartext. Für die Oberfläche masked_cfg() nehmen."""
    cfg = {**DEFAULTS, **(store.get_setting("notify", {}) or {})}
    return cfg


def masked_cfg() -> dict:
    """Einstellungen für die Oberfläche, Zugangsdaten durch Sternchen ersetzt."""
    cfg = get_cfg()
    chans = []
    for ch in cfg["channels"]:
        fields = CHANNEL_TYPES.get(ch["type"], {}).get("fields", [])
        pw = {f.key for f in fields if f.type == "password"}
        chans.append({**ch, "params": {k: (SECRET if k in pw and v else v) for k, v in ch["params"].items()}})
    return {**cfg, "channels": chans}


def merge_channel(new: dict, old: dict | None) -> dict:
    """Sternchen aus der Oberfläche durch die gespeicherten Zugangsdaten ersetzen. Bei neuem Kanaltyp oder
    geänderter Adresse müssen sie neu eingegeben werden, sonst ließen sie sich an einen fremden Server
    schicken."""
    from .secretutil import ADDRESS_KEYS, SecretReuseError, merge
    old_p = (old or {}).get("params", {})
    if old and new.get("type") != old.get("type") and SECRET in new.get("params", {}).values():
        raise SecretReuseError("Kanaltyp geändert – bitte Passwort/Token neu eingeben")
    new["params"] = merge(new.get("params", {}), old_p, ADDRESS_KEYS | {"smtp_host", "to_addr", "chat_id", "user_key"})
    if not new.get("id"):
        new["id"] = uuid.uuid4().hex[:8]
    return new


def save_cfg(cfg: dict):
    store.set_setting("notify", cfg)


# ---------------- Überwachung ----------------
class Monitor:
    def __init__(self, get_states, get_values=None):
        """get_states() -> {schlüssel: (anzeigename, gestört: bool, fehlertext[, texte])}; texte = eigene Meldung statt
        „gestört“/„wieder OK“: {"title", "body", "ok_title", "ok_body"}
        get_values() -> ({vid: werte-eintrag}, {vids laufender Verbindungen}, {vid: anzeigename}[, {vid: einheit}])"""
        self.get_states = get_states
        self.get_values = get_values
        self.alarms = alarms.AlarmEngine(store.get_setting("alarm_active", {}) or {})
        self._saved_active = self.alarms.active_ids()
        self.anomaly = anomaly.Engine()
        self.lock = threading.Lock()
        self.since: dict[str, float] = {}
        self.alerted: dict[str, float] = {}
        self.last_send: dict | None = None
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="notify", daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        """Alle 10 s prüfen. Die drei Prüfungen sind einzeln abgesichert, damit ein Fehler die anderen nicht
        aufhält."""
        while not self._stop.wait(10):
            try:
                self.check()
            except Exception as e:
                log.warning("Benachrichtigungs-Prüfung fehlgeschlagen: %s", e)
            try:
                self.check_alarms()
            except Exception as e:
                log.warning("Grenzwert-Prüfung fehlgeschlagen: %s", e)
            try:
                self.check_anomalies()
            except Exception as e:
                log.warning("Anomalie-Prüfung fehlgeschlagen: %s", e)

    def reset_alarm(self, rid: str):
        """Zustand einer geänderten oder gelöschten Regel vergessen."""
        with self.lock:
            self.alarms.reset(rid)

    def check_alarms(self, now: float | None = None):
        """Grenzwert-Regeln auswerten und Meldungen verschicken. Gesendet wird außerhalb der Sperre, weil das
        dauern kann."""
        if self.get_values is None:
            return
        rules = alarms.get_rules()
        with self.lock:
            if not rules and not self.alarms.st:
                return
            cfg = get_cfg()
            now = time.time() if now is None else now
            lt = time.localtime(now)
            res = self.get_values()
            values, running, names = res[:3]
            units = res[3] if len(res) > 3 else {}
            events = self.alarms.evaluate(rules, values, running, now, lt.tm_hour * 60 + lt.tm_min,
                                          float(cfg.get("repeat_h") or 0) * 3600)
            active = self.alarms.active_ids()
            if set(active) != set(self._saved_active):
                store.set_setting("alarm_active", active)   # offene Alarme überstehen einen Neustart
                self._saved_active = active
        chans = [c for c in cfg["channels"] if c.get("enabled", True)]
        host = socket.gethostname()
        for kind, rule, value, minutes in events:
            log.info("Grenzwert-Alarm %s: %s (Wert %s)", kind, rule["name"], value)
            if not (cfg.get("enabled") and chans) or (kind in ("go", "window") and not cfg.get("recovery")):
                continue
            title, body = alarms.message(kind, rule, value, names.get(rule["vid"], f"Variable {rule['vid']}"), host, minutes,
                                         units.get(rule["vid"], ""))
            res = send(chans, title, body)
            self.last_send = {"ts": now, "title": title.split(": ", 1)[-1], "result": res}

    def check_anomalies(self, now: float | None = None):
        """Anomalie-Regeln auswerten und Meldungen verschicken."""
        if self.get_values is None:
            return
        rules = anomaly.get_rules()
        if not rules and not self.anomaly.st:
            self.anomaly.set_rules([])
            return
        cfg = get_cfg()
        now = time.time() if now is None else now
        res = self.get_values()
        values, running, names = res[:3]
        units = res[3] if len(res) > 3 else {}
        events = self.anomaly.tick(rules, values, running, now, float(cfg.get("repeat_h") or 0) * 3600)
        chans = [c for c in cfg["channels"] if c.get("enabled", True)]
        host = socket.gethostname()
        for kind, rule, info in events:
            log.info("Anomalie %s: %s (Wert %s, üblich %s)", kind, rule["name"], info.get("q"), info.get("med"))
            if not (cfg.get("enabled") and chans) or (kind in ("go", "window") and not cfg.get("recovery")):
                continue
            title, body = anomaly.message(kind, rule, info, names.get(rule["vid"], f"Variable {rule['vid']}"), host,
                                          units.get(rule["vid"], ""), names.get(rule.get("ref_vid"), ""))
            res = send(chans, title, body)
            self.last_send = {"ts": now, "title": title.split(": ", 1)[-1], "result": res}

    def anomaly_snapshot(self):
        return self.anomaly.snapshot(anomaly.get_rules(), time.time())

    def alarm_snapshot(self):
        with self.lock:
            return self.alarms.snapshot(time.time())

    def check(self):
        """Störungen von Verbindungen, Datenbanken usw. melden: nach der Verzögerung, dann als Erinnerung,
        zuletzt die Entwarnung."""
        cfg = get_cfg()
        now = time.time()
        states = self.get_states()
        host = socket.gethostname()
        chans = [c for c in cfg["channels"] if c.get("enabled", True)]
        delay = float(cfg.get("delay_min") or 0) * 60
        repeat = float(cfg.get("repeat_h") or 0) * 3600
        for key in list(self.since):
            if key not in states:
                self.since.pop(key, None)
                self.alerted.pop(key, None)
        for key, (name, bad, err, *own) in states.items():
            txt = own[0] if own else None
            if bad:
                self.since.setdefault(key, now)
                dur = now - self.since[key]
                last = self.alerted.get(key)
                due = (last is None and dur >= delay) or (last is not None and repeat and now - last >= repeat)
                if due and cfg.get("enabled") and chans:
                    mins = int(dur // 60)
                    title = txt["title"] if txt else f"{name} gestört"
                    res = send(chans, f"⚠️ Datencollector: {title}",
                               f"{txt['body']}\nRechner: {host}" if txt else
                               f"{name} ist seit {mins} min nicht verfügbar.\nFehler: {err or '-'}\nRechner: {host}")
                    log.warning("Störungsmeldung %s gesendet: %s", name, res)
                    self.alerted[key] = now
                    self.last_send = {"ts": now, "title": title, "result": res}
            else:
                if key in self.alerted and cfg.get("enabled") and cfg.get("recovery") and chans:
                    dur = int((now - self.since.get(key, now)) // 60)
                    title = txt["ok_title"] if txt else f"{name} wieder OK"
                    res = send(chans, f"✅ Datencollector: {title}",
                               f"{txt['ok_body']}\nRechner: {host}" if txt else
                               f"{name} läuft wieder (Ausfall ca. {dur} min).\nRechner: {host}")
                    log.info("Entwarnung %s gesendet: %s", name, res)
                    self.last_send = {"ts": now, "title": title, "result": res}
                self.since.pop(key, None)
                self.alerted.pop(key, None)

    def snapshot(self):
        """Stand für die Oberfläche: was gestört ist, seit wann (min) und die letzte Meldung."""
        now = time.time()
        return {"disturbed": {k: round((now - t) / 60, 1) for k, t in self.since.items()},
                "alerted": list(self.alerted), "last_send": self.last_send}
