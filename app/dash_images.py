"""Bilder für die Dashboard-Kachel „Anlagenbild“ (z. B. Heizungsschema mit Werten darauf).

Gespeichert in der Konfigurationsdatenbank (settings "dash_image:<id>"), damit Sicherungen und
Export/Import sie mitnehmen. Die ID ist der Anfang des SHA-256 des Inhalts: gleiches Bild = gleiche ID,
und die Antwort darf lange im Browser bleiben.

Erlaubt: PNG, JPEG, WebP, GIF und SVG, höchstens 2 MB und 8000 × 8000 Pixel. SVG kann Skripte enthalten:
Angenommen werden nur bekannte SVG-Elemente (dazu die inaktiven Zusatzdaten der üblichen Zeichenprogramme),
keine Skripte, Ereignis-Attribute, externen Verweise, eingebettetes HTML, DTD/Entitäten oder
Verarbeitungsanweisungen. Ausgeliefert wird jedes Bild zusätzlich mit einer Content-Security-Policy „sandbox“
und als Download: Direkt im Browser geöffnet wird es nicht angezeigt, in der Kachel (<image>) schon.
"""
import base64
import hashlib
import io
import math
import re
import time
import xml.etree.ElementTree as ET

from . import store

PREFIX = "dash_image:"
MAX_BYTES = 2 * 1024 * 1024
MAX_PX = 8000
MAX_IMAGES = 20
MAX_TOTAL = 20 * 1024 * 1024   # alle Bilder zusammen: sie stecken in jeder Sicherung der Konfiguration
KEEP_UNUSED_S = 86400   # hochgeladen, aber (noch) in keiner Kachel: einen Tag aufheben
HEADERS = {   # beim Ausliefern
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox",
    "Content-Disposition": "attachment",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, max-age=604800, immutable",
}

_SVG_NS = "http://www.w3.org/2000/svg"
_SVG_TAGS = frozenset("""
    svg g defs symbol use switch title desc metadata style view image path rect circle ellipse line polyline polygon
    text tspan textpath tref linearGradient radialGradient stop pattern hatch hatchpath solidcolor clippath mask marker
    meshgradient meshrow meshpatch flowroot flowregion flowpara flowspan flowdiv
    filter feblend fecolormatrix fecomponenttransfer fecomposite feconvolvematrix fediffuselighting fedisplacementmap
    fedistantlight fedropshadow feflood fefunca fefuncb fefuncg fefuncr fegaussianblur feimage femerge femergenode
    femorphology feoffset fepointlight fespecularlighting fespotlight fetile feturbulence
    font font-face font-face-src font-face-name glyph missing-glyph hkern vkern""".lower().split())
# Zusatzdaten der Zeichenprogramme (Inkscape, Illustrator, Figma, Sketch, Affinity, CorelDRAW, Visio): Browser beachten sie nicht
_EDITOR_NS = ("http://www.inkscape.org/namespaces/", "http://sodipodi.sourceforge.net/", "http://inkscape.sourceforge.net/",
              "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "http://purl.org/dc/", "http://creativecommons.org/ns#",
              "http://web.resource.org/cc/", "http://ns.adobe.com/", "adobe:ns:meta/", "http://www.serif.com/",
              "http://www.figma.com/figma/ns", "http://www.bohemiancoding.com/sketch/ns",
              "http://www.corel.com/coreldraw/", "http://www.openswatchbook.org/uri/2009/osb",
              "http://schemas.microsoft.com/visio/", "https://boxy-svg.com")
_NO_CSS = re.compile(r"id|class|(data|aria)-.*")   # hier steht freier Text, kein CSS
_DATA_IMG = re.compile(r"data:image/(png|jpeg|jpg|gif|webp);base64,", re.I)
# Backslash: CSS-Escapes könnten jede andere Prüfung umgehen (\75rl = url)
_CSS_BAD = re.compile(r"\\|@import|expression\s*\(|image\s*\(|image-set\s*\(|src\s*\(|url\s*\((?!\s*['\"]?(#|data:image/(png|jpeg|jpg|gif|webp);))", re.I)
_LEN = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(px)?\s*$")


MAX_ELEMENTS = 100_000   # gezeichnete Elemente, Verweise (<use>, Muster, Filter) mehrfach gezählt
_REF = re.compile(r"url\(\s*['\"]?#([^'\")\s]{1,200})")


class ImageError(ValueError):
    """Bild wird nicht angenommen; der Text wird angezeigt."""

    pass


def _local(name: str) -> str:
    """Name ohne Namensraum, klein geschrieben."""
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()


def _ns(name: str) -> str:
    """Namensraum aus der ElementTree-Schreibweise „{namensraum}name“."""
    return name[1:].split("}", 1)[0] if name.startswith("{") else ""


def _css_bad(css: str) -> bool:
    """Enthält das CSS externe Verweise oder Skript?"""
    # einmal wie geschrieben, einmal ohne Kommentare (split statt Regex: bleibt bei 2 MB „/*/*/*…“ schnell)
    return bool(_CSS_BAD.search(css) or _CSS_BAD.search("".join(p.split("/*", 1)[0] for p in css.split("*/"))))


class _Builder(ET.TreeBuilder):
    """Merkt sich Verarbeitungsanweisungen (<?xml-stylesheet …?>), auch vor dem ersten Element."""
    def __init__(self):
        super().__init__()
        self.pis = []

    def pi(self, target, data=None):
        """Verarbeitungsanweisungen nur merken; _svg entscheidet, welche erlaubt sind."""
        self.pis.append(target)


def _length(s) -> float | None:
    """„120“ oder „120px“ in eine Zahl; andere Einheiten ergeben None."""
    s = str(s or "")
    m = _LEN.match(s) if len(s) <= 40 else None   # lange Ziffernfolgen kosten im Muster quadratisch Zeit
    return float(m.group(1)) if m else None


def _drawn(root) -> int:
    """Wie viele Elemente der Browser zeichnet, wenn er allen Verweisen folgt. Zehn Ebenen mit je zehn <use> auf die
    vorige ergeben aus wenigen KB zehn Milliarden Elemente. Kreise zählen nicht, Browser brechen sie ab."""
    ids, order = {}, []
    stack = [(root, None)]
    parent = {}
    while stack:
        el, up = stack.pop()
        parent[el] = up
        order.append(el)
        i = el.get("id")
        if i:
            ids.setdefault(i, el)
        stack.extend((c, el) for c in el)
    refs = {}
    for el in order:
        out = []
        for k, v in el.attrib.items():
            if _local(k) == "href":
                if v.startswith("#"):
                    out.append(v[1:])
            elif "url(" in v:
                out += _REF.findall(v)
        t = [ids[r] for r in out if r in ids]
        if t:
            refs[el] = t
    cost, busy = {}, set()
    for start in order:   # ohne Rekursion, die Verschachtelung bestimmt der Absender
        todo = [(start, False)]
        while todo:
            el, done = todo.pop()
            if done:
                busy.discard(el)
                cost[el] = min(10 ** 9, 1 + sum(cost.get(c, 0) for c in (*el, *refs.get(el, ()))))
            elif el not in cost and el not in busy:
                busy.add(el)
                todo.append((el, True))
                todo.extend((c, False) for c in (*el, *refs.get(el, ())))
    return cost[root]


def _svg(data: bytes) -> tuple[int, int]:
    """SVG prüfen und Größe liefern. Erlaubt ist nur, was in den Listen oben steht: SVG kann Skripte
    enthalten und würde sonst im Browser anderer Benutzer laufen."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImageError("SVG muss UTF-8 sein") from None
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise ImageError("SVG mit DOCTYPE/ENTITY wird nicht angenommen – bitte als „einfaches SVG“ speichern")
    try:
        builder = _Builder()
        root = ET.fromstring(text, parser=ET.XMLParser(target=builder))
    except ET.ParseError:
        raise ImageError("SVG lässt sich nicht lesen") from None
    if _local(root.tag) != "svg":
        raise ImageError("Keine SVG-Datei")
    if any(p != "xpacket" for p in builder.pis):   # xpacket: Rahmen der Metadaten von Adobe-Programmen
        raise ImageError("SVG mit Verarbeitungsanweisung (z. B. xml-stylesheet) wird nicht angenommen")
    for el in root.iter():
        ns, tag = _ns(el.tag), _local(el.tag)
        editor = ns.startswith(_EDITOR_NS)
        if not editor and (ns not in ("", _SVG_NS) or tag not in _SVG_TAGS):
            raise ImageError(f"SVG enthält <{tag[:40]}> (Skripte, Links und eingebettetes HTML sind nicht erlaubt)")
        if tag == "style" and len(el):   # nur Text; verschachtelt würde jede Ebene den ganzen Rest noch einmal lesen
            raise ImageError("SVG: <style> enthält weitere Elemente")
        if tag == "style" and _css_bad(el.text or ""):
            raise ImageError("SVG: Stilangabe mit externem Verweis oder Skript")
        for k, v in el.attrib.items():
            name = _local(k)
            if name.startswith("on") and not _ns(k):
                raise ImageError(f"SVG enthält das Ereignis-Attribut {name}")
            if _ns(k) == "http://www.w3.org/XML/1998/namespace" and name == "base":
                raise ImageError("SVG verweist auf eine externe Datei – Bilder bitte einbetten")
            if name == "href" and not (v.startswith("#") or _DATA_IMG.match(v)):
                raise ImageError("SVG verweist auf eine externe Datei – Bilder bitte einbetten")
            # Füllung, Filter, Mauszeiger usw. sind CSS wie style="…"
            if not editor and not _ns(k) and name != "href" and not _NO_CSS.fullmatch(name) and _css_bad(v):
                raise ImageError("SVG: Stilangabe mit externem Verweis oder Skript")
            if "javascript:" in re.sub(r"[\x00-\x20]+", "", v).lower():
                raise ImageError("SVG enthält javascript:")
    if _drawn(root) > MAX_ELEMENTS:
        raise ImageError("SVG ist zu aufwendig (zu viele Elemente oder verschachtelte Verweise)")
    w = h = None
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        try:
            w, h = float(vb[2]), float(vb[3])
        except ValueError:
            pass
    if not (w and h):
        w, h = _length(root.get("width")), _length(root.get("height"))
    if not (w and h and w > 0 and h > 0 and math.isfinite(w) and math.isfinite(h)):
        raise ImageError("SVG ohne viewBox bzw. Breite/Höhe")
    return max(1, round(w)), max(1, round(h))


def _gif_size(data: bytes) -> None:
    """Größe der Fläche und des ersten Einzelbilds aus dem GIF-Kopf lesen und gegen MAX_PX prüfen."""
    def size(i):
        if max(data[i] | data[i + 1] << 8, data[i + 2] | data[i + 3] << 8) > MAX_PX:
            raise ImageError(f"Bild höchstens {MAX_PX} × {MAX_PX} Pixel")
    try:
        size(6)
        i = 13 + (3 << (data[10] & 7) + 1 if data[10] & 0x80 else 0)
        while data[i] == 0x21:   # Erweiterungen (Steuerung, Kommentar) überspringen
            i += 2
            while data[i]:
                i += data[i] + 1
            i += 1
        if data[i] == 0x2C:
            size(i + 1)          # Lage
            size(i + 5)          # Breite, Höhe
    except IndexError:
        raise ImageError("Bilddatei beschädigt oder unbekanntes Format") from None


def _raster(data: bytes) -> tuple[str, int, int]:
    """Pixelbild prüfen, liefert (MIME-Typ, Breite, Höhe). Der Typ kommt aus dem Inhalt, nicht aus dem
    Dateinamen."""
    from PIL import Image
    if data[:3] == b"GIF":
        # Pillow belegt beim Öffnen die Fläche des ersten Bilds; die Grenze unten käme dafür zu spät
        _gif_size(data)
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as im:   # liest nur den Kopf, entpackt nichts
            fmt, (w, h) = im.format, im.size
            im.verify()
    except Exception:
        raise ImageError("Bilddatei beschädigt oder unbekanntes Format") from None
    mime = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}.get(fmt)
    if not mime:
        raise ImageError("Erlaubt sind PNG, JPEG, WebP, GIF und SVG")
    return mime, w, h


def validate(data: bytes) -> tuple[str, int, int]:
    """-> (MIME-Typ, Breite, Höhe); ImageError mit deutscher Meldung."""
    if not data:
        raise ImageError("Leere Datei")
    if len(data) > MAX_BYTES:
        raise ImageError("Bild zu groß (höchstens 2 MB)")
    head = data[:16]
    if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff") or head.startswith(b"GIF8") or \
            (head.startswith(b"RIFF") and data[8:12] == b"WEBP"):
        mime, w, h = _raster(data)
    elif b"<svg" in data[:4096].lower():
        mime, (w, h) = "image/svg+xml", _svg(data)
    else:
        raise ImageError("Erlaubt sind PNG, JPEG, WebP, GIF und SVG")
    if w > MAX_PX or h > MAX_PX or w < 1 or h < 1:
        raise ImageError(f"Bild höchstens {MAX_PX} × {MAX_PX} Pixel")
    return mime, w, h


def _keys() -> list[str]:
    """Schlüssel aller gespeicherten Bilder in den Einstellungen."""
    with store._lock:
        return [r["key"] for r in store.db().execute("SELECT key FROM settings WHERE key LIKE ?", (PREFIX + "%",))]


def _delete(key: str):
    with store._lock:
        store.db().execute("DELETE FROM settings WHERE key=?", (key,))
        store.db().commit()


def save(data: bytes, name: str = "", now: float | None = None, max_total: int | None = MAX_TOTAL) -> dict:
    """Bild prüfen und speichern. Die ID ist der Hash des Inhalts, dasselbe Bild belegt also nur einmal
    Platz."""
    mime, w, h = validate(data)
    iid = hashlib.sha256(data).hexdigest()[:16]
    meta = {"id": iid, "mime": mime, "w": w, "h": h, "name": str(name or "")[:100], "size": len(data)}
    keys = _keys()
    if PREFIX + iid not in keys and len(keys) >= MAX_IMAGES:
        raise ImageError(f"Höchstens {MAX_IMAGES} Bilder – nicht mehr verwendete werden nach einem Tag gelöscht")
    if max_total is not None and PREFIX + iid not in keys:
        used = sum(m.get("size") or 0 for m in metas(k[len(PREFIX):] for k in keys).values())
        if used + len(data) > max_total:
            raise ImageError(f"Alle Bilder zusammen höchstens {max_total // 1048576} MB – nicht mehr verwendete werden "
                             f"nach einem Tag gelöscht")
    store.set_setting(PREFIX + iid, {**meta, "ts": time.time() if now is None else now,
                                     "data": base64.b64encode(data).decode()})
    return meta


def get(iid: str) -> dict | None:
    """Bild mit Inhalt (Base64) oder None; die ID wird geprüft, weil sie aus der Adresse kommt."""
    return store.get_setting(PREFIX + iid) if re.fullmatch(r"[0-9a-f]{16}", iid or "") else None


_META: dict = {}   # ID = Inhalt, die Angaben ändern sich also nie


def metas(ids) -> dict[str, dict]:
    """{id: {id, mime, w, h, name, size}} der vorhandenen Bilder, ohne jedes Mal alle Bilddaten zu lesen."""
    have, out = set(_keys()), {}
    for iid in sorted(ids):
        if PREFIX + iid not in have:
            continue
        if iid not in _META:
            d = get(iid) or {}
            _META[iid] = {k: d.get(k) for k in ("id", "mime", "w", "h", "name", "size")}
        out[iid] = _META[iid]
    return out


def gc(used: set[str], now: float | None = None):
    """Bilder löschen, die keine Kachel mehr verwendet (frisch hochgeladene bleiben einen Tag)."""
    now = time.time() if now is None else now
    for k in _keys():
        iid = k[len(PREFIX):]
        if iid in used:
            continue
        d = store.get_setting(k) or {}
        if now - float(d.get("ts") or 0) > KEEP_UNUSED_S:
            _delete(k)


def export(used: set[str]) -> list[dict]:
    """Verwendete Bilder für Sicherung und Export der Dashboards."""
    return [d for d in (get(i) for i in sorted(used)) if d]


def import_(items) -> int:
    """Bilder aus einem Export übernehmen (erneut geprüft). -> Anzahl."""
    n = 0
    for d in items if isinstance(items, list) else []:
        try:
            data = base64.b64decode(str(d.get("data") or ""), validate=True)
            save(data, d.get("name", ""), max_total=None)   # Export mit mehr Bildern bleibt einspielbar
            n += 1
        except (ImageError, ValueError, TypeError, AttributeError):
            continue
    return n
