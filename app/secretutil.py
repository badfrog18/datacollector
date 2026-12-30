"""Umgang mit maskierten Geheimnissen ("********") aus der Oberfläche.

Die Oberfläche bekommt gespeicherte Passwörter/Tokens nie zu sehen, nur SECRET. Schickt sie SECRET zurück,
wird der gespeicherte Wert eingesetzt – aber nur, wenn sich das Ziel (Adresse, Port, Verschlüsselung) nicht
geändert hat. Sonst könnte man die Adresse auf einen eigenen Rechner umstellen und sich das Passwort schicken lassen.
"""
from __future__ import annotations

import re

SECRET = "********"

# Felder, die bestimmen, wohin bzw. wie ein Passwort gesendet wird
ADDRESS_KEYS = {
    "host", "port", "url", "base_url", "server", "instance", "webhook", "endpoint", "serial_port",
    "tls", "sslmode", "verify_tls", "tls_ca", "tls_fingerprint", "security", "security_mode", "security_policy",
    "protocol", "mode", "auth", "version", "database", "knxkeys_file", "secure", "ssl_ca",
    "generation",   # Shelly: entscheidet zwischen Digest und Basic (Passwort lesbar)
}


# Mehrzeiliges Feld „Zusätzliche Header“ (Name: Wert je Zeile): Werte tragen oft API-Schlüssel
HEADERS_KEY = "headers"


# Zugangsdaten mitten in einem Text: „http://benutzer:passwort@…“, „?apikey=…“ und JSON „"password": "…"“ (Feld „Body“)
_NAME = r"(?:passw|pwd|token|secret|api[_-]?key|access[_-]?key)"
_IN_TEXT = [re.compile(r"(://[^/\s:@?#]*:)([^/\s@?#]+)(@)"),
            re.compile(rf"(?i)([?&][^=&#\s]{{0,40}}{_NAME}[^=&#\s]{{0,40}}=)([^&#\s]+)()"),
            re.compile(rf"(?i)(\"[^\"]{{0,40}}{_NAME}[^\"]{{0,40}}\"\s*:\s*\")((?:[^\"\\]|\\.)+)(\")")]


def mask_text(v, by: str = SECRET):
    """Zugangsdaten innerhalb eines Textes ersetzen, alles andere bleibt."""
    if isinstance(v, str):
        for rx in _IN_TEXT:
            v = rx.sub(lambda m: m.group(1) + by + m.group(3), v)
    return v


def _masked_text(v) -> bool:
    """Steht an einer solchen Stelle der Platzhalter?"""
    return isinstance(v, str) and SECRET in v and any(m.group(2) == SECRET for rx in _IN_TEXT for m in rx.finditer(v))


class SecretReuseError(ValueError):
    """Gespeichertes Geheimnis darf hier nicht weiterverwendet werden, der Benutzer muss es neu eingeben."""

    pass


def mask_headers(text) -> str:
    """Header-Namen bleiben sichtbar, Werte werden zu SECRET."""
    return "\n".join(ln.split(":", 1)[0] + ": " + SECRET if ":" in ln and ln.split(":", 1)[1].strip() else ln
                     for ln in str(text or "").splitlines())


def masked_header_names(text) -> list[str]:
    """Namen der Zusatz-Header, deren Wert noch aus Sternchen besteht."""
    return [ln.split(":", 1)[0].strip() for ln in str(text or "").splitlines()
            if ":" in ln and ln.split(":", 1)[1].strip() == SECRET]


def has_masked(params: dict | None) -> bool:
    """Enthält maskierte Werte (Passwort-Feld oder Header-Zeile), die nur mit gespeicherten Werten auflösbar sind."""
    p = params or {}
    return any(v == SECRET or _masked_text(v) for v in p.values()) or bool(masked_header_names(p.get(HEADERS_KEY)))


def _merge_headers(new_text, old_text) -> str:
    """Maskierte Header-Werte durch die gespeicherten ersetzen, neue Zeilen bleiben."""
    old = {}
    for ln in str(old_text or "").splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            old[k.strip().lower()] = v.strip()
    out = []
    for ln in str(new_text or "").splitlines():
        if ":" in ln and ln.split(":", 1)[1].strip() == SECRET:
            name = ln.split(":", 1)[0].strip()
            if name.lower() not in old:
                raise SecretReuseError(f"Header „{name}“: Wert bitte neu eingeben")
            ln = f"{name}: {old[name.lower()]}"
        out.append(ln)
    return "\n".join(out)


def _norm(v):
    """Werte vergleichbar machen: 1883, 1883.0 und „1883“ sind dieselbe Adresse."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def secret_keys(classes, attr: str) -> set[str]:
    """Schlüssel aller Passwort-Felder der angegebenen Typen (attr = Name der Feldliste)."""
    return {f.key for c in classes for f in getattr(c, attr) if f.type == "password"} | {"password", "token"}


def mask_params(params: dict, fields, all_secrets: set[str]) -> dict:
    """Passwörter durch SECRET ersetzen. Schlüssel, die der Typ gar nicht kennt (Reste eines früheren Typs oder
    Plugin nicht geladen), werden auch maskiert, wenn sie bei irgendeinem anderen Typ ein Passwort sind."""
    own = {f.key: f.type for f in fields}
    out = {}
    for k, v in params.items():
        if v and (own[k] == "password" if k in own else k in all_secrets):
            v = SECRET
        elif v and k == HEADERS_KEY:
            v = mask_headers(v)
        else:
            v = mask_text(v)
        out[k] = v
    return out


def mask_var(params: dict | None) -> dict:
    """Parameter einer Variable für die Ausgabe: Zugangsdaten in Adressen und Texten maskiert."""
    return {k: mask_text(v) for k, v in (params or {}).items()}


def merge_var(new: dict | None, old: dict | None) -> dict:
    """Gegenstück zu mask_var(): Unveränderte maskierte Texte wieder durch die gespeicherten ersetzen."""
    out = dict(new or {})
    for k, v in out.items():
        if _masked_text(v):
            if mask_text((old or {}).get(k)) != v:
                raise SecretReuseError(f"Feld „{k}“ geändert – bitte die Zugangsdaten darin neu eingeben")
            out[k] = old[k]
    return out


def check_type(new_type: str, old_type: str, params: dict | None) -> None:
    """Gespeicherte Geheimnisse gelten nur für den Typ, für den sie eingegeben wurden: Ein anderer Typ sendet sie
    anders oder kennt das Feld nicht als Passwort und zeigte es im Klartext."""
    if new_type != old_type and has_masked(params):
        raise SecretReuseError("Typ geändert – bitte Passwort/Token aus Sicherheitsgründen neu eingeben")


def address_changed(new: dict, old: dict, address_keys=ADDRESS_KEYS) -> list[str]:
    """Felder, die bestimmen, wohin gesendet wird, und sich geändert haben."""
    return [k for k in address_keys if (k in new or k in old) and _norm(new.get(k)) != _norm(old.get(k))]


def merge(new: dict, old: dict | None, address_keys=ADDRESS_KEYS) -> dict:
    """Eingaben mit den gespeicherten Geheimnissen zusammenführen. Hat sich die Adresse geändert, wird
    abgelehnt: Sonst ließe sich ein gespeichertes Passwort an einen fremden Server schicken und dort
    mitlesen."""
    old = old or {}
    uses = [k for k, v in new.items() if v == SECRET and old.get(k)]
    for k in [k for k, v in new.items() if k != HEADERS_KEY and v != SECRET and _masked_text(v)]:
        if mask_text(old.get(k)) != new[k]:
            raise SecretReuseError(f"Feld „{k}“ geändert – bitte die Zugangsdaten darin neu eingeben")
        new = {**new, k: old[k]}
        uses.append(k)
    masked_headers = bool(masked_header_names(new.get(HEADERS_KEY)))
    if uses or masked_headers:
        changed = address_changed(new, old, address_keys)
        if changed:
            raise SecretReuseError("Adresse bzw. Verbindungsart geändert (" + ", ".join(sorted(changed)) +
                                   ") – bitte Passwort/Token aus Sicherheitsgründen neu eingeben")
    out = {k: (old.get(k, "") if v == SECRET else v) for k, v in new.items()}
    if masked_headers:
        out[HEADERS_KEY] = _merge_headers(new[HEADERS_KEY], old.get(HEADERS_KEY))
    return out
