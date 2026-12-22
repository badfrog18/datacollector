"""API-Tokens für Skripte, n8n, Home Assistant & Co. (Ersatz bzw. Ergänzung zu Basic-Auth).

- Ein Token gehört zu einem Benutzer und hat höchstens dessen Rechte (Rolle wird bei jeder Anfrage
  neu gelesen; gesperrte oder gelöschte Benutzer machen ihre Tokens sofort ungültig). Tokens von
  Domänenbenutzern gelten nur, solange die Neuprüfung gegen die Domäne (app/adcheck.py) sie zulässt.
- Umfang "read" = nur lesende Aufrufe (GET und lesende POSTs), "write" = alles, was die Rolle darf.
- Gespeichert wird nur der SHA-256 (Token hat 256 bit Zufall, daher kein langsamer Hash nötig);
  der Klartext wird nur beim Anlegen einmal zurückgegeben.
- Optionaler Ablauf, Widerruf = Löschen. Zuletzt benutzt (Zeit/IP) wird höchstens einmal pro Minute geschrieben.
"""
from __future__ import annotations

import hashlib
import secrets
import time

from . import store

PREFIX = "dct_"
SCOPES = ("read", "write")
MAX_TOKENS = 200
MAX_DAYS = 3650



class TokenError(ValueError):
    """Ungültige Angabe beim Anlegen eines Tokens; der Text geht direkt an den Benutzer."""

    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _db():
    return store.db()   # Tabelle api_tokens steht in store.SCHEMA


def _row(r) -> dict:
    """Datenbankzeile für die Ausgabe: ohne Hash, dafür mit expired."""
    d = dict(r)
    d.pop("token_hash", None)
    d["expired"] = bool(d["expires"] and d["expires"] < time.time())
    return d


def list_tokens(user_id=None) -> list[dict]:
    """Tokens mit Benutzername und Rolle, neueste zuerst; mit user_id nur die eines Benutzers."""
    q = ("SELECT t.*, u.username, u.role, u.enabled AS user_enabled FROM api_tokens t "
         "JOIN users u ON u.id=t.user_id")
    args = ()
    if user_id is not None:
        q += " WHERE t.user_id=?"
        args = (user_id,)
    with store._lock:
        rows = _db().execute(q + " ORDER BY t.created DESC", args).fetchall()
    out = []
    for r in rows:
        d = _row(r)
        d["user_enabled"] = bool(d["user_enabled"])
        out.append(d)
    return out


def create(user_id: int, name: str, scope: str = "read", days: int | None = None) -> tuple[str, dict]:
    """Neues Token -> (klartext, eintrag). Der Klartext wird nirgends gespeichert."""
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise TokenError("Name des Tokens fehlt oder ist zu lang (max. 80 Zeichen)")
    if scope not in SCOPES:
        raise TokenError("Umfang muss 'read' oder 'write' sein")
    if days is not None and not (1 <= int(days) <= MAX_DAYS):
        raise TokenError(f"Gültigkeit 1 bis {MAX_DAYS} Tage oder unbegrenzt")
    now = time.time()
    token = PREFIX + secrets.token_urlsafe(32)
    with store._lock:
        d = _db()
        if not d.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            raise TokenError("Benutzer nicht gefunden")
        if d.execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0] >= MAX_TOKENS:
            raise TokenError(f"Höchstens {MAX_TOKENS} Tokens")
        cur = d.execute("INSERT INTO api_tokens(name,user_id,token_hash,hint,scope,created,expires) VALUES(?,?,?,?,?,?,?)",
                        (name, user_id, _hash(token), token[-4:], scope, now, now + int(days) * 86400 if days else None))
        d.commit()
        tid = cur.lastrowid
    return token, next(t for t in list_tokens() if t["id"] == tid)


def revoke(tid: int) -> bool:
    """Token löschen. Es gilt ab der nächsten Anfrage nicht mehr. True = es gab das Token."""
    with store._lock:
        cur = _db().execute("DELETE FROM api_tokens WHERE id=?", (tid,))
        store.db().commit()
        store.durable()
    return cur.rowcount > 0


def looks_like(token: str) -> bool:
    """Erkennt eigene Tokens am Präfix, damit sie nicht als Passwort einer Basic-Anmeldung geprüft werden."""
    return (token or "").startswith(PREFIX)


def known(token: str) -> bool:
    """Token ist angelegt und nicht abgelaufen (auch wenn sein Benutzer gerade gesperrt ist)."""
    token = (token or "").strip()
    if not looks_like(token) or len(token) > 200:
        return False
    with store._lock:
        r = _db().execute("SELECT expires FROM api_tokens WHERE token_hash=?", (_hash(token),)).fetchone()
    return bool(r) and not (r["expires"] and r["expires"] < time.time())


def check(token: str, ip: str = "") -> tuple[dict, dict] | None:
    """Gültiges Token -> (benutzer, token-eintrag), sonst None."""
    token = (token or "").strip()
    if not looks_like(token) or len(token) > 200:
        return None
    h = _hash(token)
    now = time.time()
    with store._lock:
        d = _db()
        r = d.execute("SELECT * FROM api_tokens WHERE token_hash=?", (h,)).fetchone()
        if not r or (r["expires"] and r["expires"] < now):
            return None
        if not r["last_used"] or now - r["last_used"] > 60 or r["last_ip"] != ip:
            d.execute("UPDATE api_tokens SET last_used=?, last_ip=? WHERE id=?", (now, ip[:64], r["id"]))
            d.commit()
    from . import auth
    u = auth.get_user(r["user_id"])
    if not u or not u["enabled"] or auth.ad_denied(u):
        return None
    info = _row(r)
    return u, info
