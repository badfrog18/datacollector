"""ETS-Import: Gruppenadressen aus einer ETS-Projektdatei (.knxproj) oder einem Gruppenadressen-Export
(XML oder CSV aus der ETS) lesen.

Eigene Umsetzung (keine GPL-Bibliothek). Sicherheit:
* Dateien werden nur im Speicher gelesen, nie entpackt (kein Pfad-Traversal).
* Begrenzte Größe der Einzeldateien und Anzahl der Einträge (Zip-Bombe).
* XML über defusedxml (keine Entitäten, keine externen Verweise).
"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import zipfile

MAX_UPLOAD = 60 * 1024 * 1024        # hochgeladene Datei
MAX_MEMBER = 200 * 1024 * 1024       # eine Datei im Archiv (entpackt)
MAX_ENTRIES = 20000
MAX_ADDR = 65535


class EtsError(ValueError):
    """Datei kann nicht gelesen werden; der Text wird angezeigt."""

    pass


class PasswordNeeded(EtsError):
    """Projekt ist geschützt: Passwort fehlt oder ist falsch."""

    pass


def _xml(data: bytes):
    """XML sicher lesen: defusedxml lehnt Entity-Bomben und externe Verweise ab."""
    from defusedxml import ElementTree as ET
    try:
        return ET.fromstring(data)
    except Exception as e:
        raise EtsError(f"XML nicht lesbar: {type(e).__name__}") from e


def _local(tag: str) -> str:
    """Tag ohne Namensraum; der ändert sich mit jeder ETS-Version."""
    return tag.rsplit("}", 1)[-1]


def ga_str(addr: int, style: str = "ThreeLevel") -> str:
    """Gruppenadresse aus der 16-Bit-Zahl, geschrieben wie im Projekt eingestellt."""
    if style == "TwoLevel":
        return f"{addr >> 11}/{addr & 0x7FF}"
    if style == "Free":
        return str(addr)
    return f"{addr >> 11}/{(addr >> 8) & 7}/{addr & 0xFF}"


def dpt_of(text: str) -> str:
    """'DPST-9-1' -> '9.001', 'DPT-9' -> '9', mehrere -> erster."""
    t = (text or "").replace(",", " ").split()
    if not t:
        return ""
    m = re.match(r"DPST-(\d+)-(\d+)", t[0])
    if m:
        return f"{int(m.group(1))}.{int(m.group(2)):03d}"
    m = re.match(r"DPT-(\d+)", t[0])
    if m:
        return m.group(1)
    m = re.match(r"(\d+)\.(\d+)", t[0])
    if m:
        return f"{int(m.group(1))}.{int(m.group(2)):03d}"
    return ""


def _read_member(z: zipfile.ZipFile, name: str) -> bytes:
    """Datei aus dem Archiv lesen, höchstens MAX_MEMBER. Zweite Prüfung nach dem Lesen, weil die Größenangabe
    im Archiv gelogen sein kann."""
    info = z.getinfo(name)
    if info.file_size > MAX_MEMBER:
        raise EtsError(f"{name} ist zu groß")
    with z.open(info) as f:
        data = f.read(MAX_MEMBER + 1)
    if len(data) > MAX_MEMBER:
        raise EtsError(f"{name} ist zu groß")
    return data


def _check_zip(z: zipfile.ZipFile):
    """Archiv mit übermäßig vielen Dateien ablehnen."""
    if len(z.infolist()) > MAX_ENTRIES:
        raise EtsError("Zu viele Dateien im Archiv")


def _ets6_password(pw: str) -> bytes:
    """ETS 6 verschlüsselt nicht mit dem Projektpasswort selbst, sondern mit diesem abgeleiteten Schlüssel
    (Salt und Runden gibt ETS vor)."""
    return base64.b64encode(hashlib.pbkdf2_hmac("sha256", pw.encode("utf-16-le"), b"21.project.ets.knx.org", 65536, 32))


def _open_protected(raw: bytes, password: str):
    """Inneres, verschlüsseltes Projektarchiv öffnen (ETS6: AES + abgeleitetes Passwort, ETS5: ZipCrypto)."""
    if not password:
        raise PasswordNeeded("Das Projekt ist mit einem Passwort geschützt – bitte Projektpasswort eingeben.")
    import pyzipper
    tries = [(pyzipper.AESZipFile, _ets6_password(password)), (pyzipper.AESZipFile, password.encode("utf-8")),
             (zipfile.ZipFile, password.encode("utf-8"))]
    last = None
    for cls, pwd in tries:
        try:
            z = cls(io.BytesIO(raw))
            _check_zip(z)
            z.setpassword(pwd)
            name = next((n for n in z.namelist() if n.lower().endswith("0.xml")), None)
            if not name:
                raise EtsError("Projektdaten (0.xml) fehlen")
            data = _read_member(z, name)
            meta = next((n for n in z.namelist() if n.lower().endswith("project.xml")), None)
            return data, (_read_member(z, meta) if meta else b"")
        except (RuntimeError, zipfile.BadZipFile) as e:
            last = e
        except Exception as e:     # zlib-Fehler bei falschem ZipCrypto-Passwort
            last = e
    raise EtsError("Falsches Projektpasswort") from last


def _project_xml(data: bytes, password: str = "") -> tuple[bytes, bytes]:
    """0.xml und project.xml aus der Projektdatei holen; bei geschützten Projekten liegen sie in einem
    inneren ZIP."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise EtsError("Keine gültige ETS-Projektdatei (.knxproj)") from e
    _check_zip(z)
    names = z.namelist()
    pid = next((n[:-len(".signature")] for n in names if n.startswith("P-") and n.endswith(".signature")), None)
    if pid is None:
        pid = next((n.split("/")[0] for n in names if re.match(r"P-[0-9A-Fa-f]+/0\.xml$", n)), None)
    if pid is None:
        raise EtsError("Kein ETS-Projekt in der Datei gefunden")
    if pid + ".zip" in names:
        return _open_protected(_read_member(z, pid + ".zip"), password)
    zero = next((n for n in names if n.lower() == f"{pid}/0.xml".lower()), None)
    if not zero:
        raise EtsError("Projektdaten (0.xml) fehlen")
    meta = next((n for n in names if n.lower() == f"{pid}/project.xml".lower()), None)
    return _read_member(z, zero), (_read_member(z, meta) if meta else b"")


def _style(meta: bytes) -> str:
    """Schreibweise der Gruppenadressen im Projekt, Vorgabe dreistufig."""
    if not meta:
        return "ThreeLevel"
    for el in _xml(meta).iter():
        st = el.get("GroupAddressStyle")
        if st in ("ThreeLevel", "TwoLevel", "Free"):
            return st
    return "ThreeLevel"


def _walk_ranges(el, path, out, style, numeric):
    """Gruppenbereiche rekursiv durchlaufen und Adressen mit ihrem Pfad (Haupt-/Mittelgruppe) sammeln.
    numeric: Adresse steht als Zahl da (Projektdatei) statt als Text (Export)."""
    for ch in el:
        tag = _local(ch.tag)
        if tag == "GroupRange":
            _walk_ranges(ch, path + [ch.get("Name") or ""], out, style, numeric)
        elif tag == "GroupAddress":
            a = (ch.get("Address") or "").strip()
            if numeric:
                if not a.isdigit() or int(a) > MAX_ADDR:
                    continue
                ga = ga_str(int(a), style)
            else:
                if not re.fullmatch(r"\d{1,5}(/\d{1,4}){0,2}", a):
                    continue
                ga = a
            out.append({"ga": ga, "name": ch.get("Name") or ga, "dpt": dpt_of(ch.get("DatapointType") or ch.get("DPTs") or ""),
                        "path": [p for p in path if p], "desc": ch.get("Description") or ""})
        else:
            _walk_ranges(ch, path, out, style, numeric)
        if len(out) > MAX_ENTRIES:
            raise EtsError("Zu viele Gruppenadressen")


def _from_xml(data: bytes, style: str, numeric: bool):
    root = _xml(data)
    out = []
    _walk_ranges(root, [], out, style, numeric)
    return out


def _from_csv(data: bytes):
    """CSV-Export der ETS lesen. Zeichensatz und Trennzeichen hängen von Version und Einstellung ab und
    werden erkannt."""
    text = None
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(enc)
            if "\x00" not in text:
                break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise EtsError("CSV nicht lesbar")
    sample = text[:4000]
    delim = max(";,\t", key=sample.count)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return []
    head = [h.strip().strip('"').lower() for h in rows[0]]

    def col(*names):
        return next((i for i, h in enumerate(head) if h in names), None)
    i_addr = col("address", "adresse")
    i_name = col("group name", "name", "gruppenname")
    i_dpt = col("datapointtype", "dpt", "datenpunkttyp")
    i_desc = col("description", "beschreibung")
    out, path = [], ["", ""]
    if i_addr is None:
        # ETS-Export im Format "1/1" (Hauptgruppe, Mittelgruppe, Gruppenadresse in Spalten), ohne Kopfzeile
        for r in rows:
            r = [c.strip().strip('"') for c in r]
            if len(r) >= 3 and re.fullmatch(r"\d+/\d+/\d+", r[-1] if r[-1] else ""):
                out.append({"ga": r[-1], "name": next((c for c in r[:-1] if c), r[-1]), "dpt": "", "path": [], "desc": ""})
        return out
    for r in rows[1:]:
        if len(r) <= i_addr:
            continue
        a = r[i_addr].strip().strip('"')
        name = r[i_name].strip() if i_name is not None and len(r) > i_name else a
        m = re.fullmatch(r"(\d+)/(\d+)/-|(\d+)/-/-", a)
        if m:            # Haupt- bzw. Mittelgruppe
            if m.group(3) is not None:
                path = [name, ""]
            else:
                path = [path[0], name]
            continue
        if not re.fullmatch(r"\d{1,5}(/\d{1,4}){0,2}", a):
            continue
        out.append({"ga": a, "name": name or a,
                    "dpt": dpt_of(r[i_dpt]) if i_dpt is not None and len(r) > i_dpt else "",
                    "path": [p for p in path if p], "desc": r[i_desc].strip() if i_desc is not None and len(r) > i_desc else ""})
        if len(out) > MAX_ENTRIES:
            raise EtsError("Zu viele Gruppenadressen")
    return out


def parse(data: bytes, filename: str = "", password: str = "") -> list[dict]:
    """-> [{ga, name, dpt, path: [Hauptgruppe, Mittelgruppe], desc}]"""
    if len(data) > MAX_UPLOAD:
        raise EtsError("Datei zu groß (max. 60 MB)")
    fn = (filename or "").lower()
    if data[:2] == b"PK" or fn.endswith(".knxproj"):
        zero, meta = _project_xml(data, password)
        return _from_xml(zero, _style(meta), numeric=True)
    head = data[:600].lstrip(b"\xef\xbb\xbf").lstrip()
    if head.startswith(b"<"):
        return _from_xml(data, "ThreeLevel", numeric=False)
    return _from_csv(data)
