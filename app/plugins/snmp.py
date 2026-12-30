"""SNMP v1/v2c/v3 (Bibliothek: pysnmp). Liest OIDs, z. B. von USV, Switches, NAS, Druckern."""
from __future__ import annotations

import asyncio
import re
import time

from .base import ConnectionPlugin, Field, timeout_s

AUTH = {"keine": "USM_AUTH_NONE", "MD5": "USM_AUTH_HMAC96_MD5", "SHA": "USM_AUTH_HMAC96_SHA",
        "SHA-256": "USM_AUTH_HMAC192_SHA256", "SHA-512": "USM_AUTH_HMAC384_SHA512"}
PRIV = {"keine": "USM_PRIV_NONE", "DES": "USM_PRIV_CBC56_DES", "AES-128": "USM_PRIV_CFB128_AES",
        "AES-256": "USM_PRIV_CFB256_AES"}
MAX_BROWSE = 3000
CHUNK = 20
BROWSE_SMART = "Erkannte Messwerte (empfohlen)"
BROWSE_RAW = "Alle OIDs ab Start-OID"
RATE_VALUE = "Wert"
RATE_PER_S = "Änderung pro Sekunde"
# Tabellen ohne Messwert-Charakter (Routing, ARP, TCP/UDP-Verbindungen, Adressen) bei 'Alle OIDs' auslassen
SKIP_PREFIXES = tuple(p + "." for p in (
    "1.3.6.1.2.1.3", "1.3.6.1.2.1.4.20", "1.3.6.1.2.1.4.21", "1.3.6.1.2.1.4.22", "1.3.6.1.2.1.4.24",
    "1.3.6.1.2.1.4.32", "1.3.6.1.2.1.4.33", "1.3.6.1.2.1.4.34", "1.3.6.1.2.1.4.35", "1.3.6.1.2.1.4.36",
    "1.3.6.1.2.1.4.37", "1.3.6.1.2.1.6.13", "1.3.6.1.2.1.6.19", "1.3.6.1.2.1.6.20", "1.3.6.1.2.1.7.5",
    "1.3.6.1.2.1.7.7", "1.3.6.1.2.1.17.4", "1.3.6.1.2.1.17.7", "1.3.6.1.2.1.25.4", "1.3.6.1.2.1.25.5",
    "1.3.6.1.2.1.25.6", "1.3.6.1.2.1.55", "1.3.6.1.2.1.31.1.2", "1.3.6.1.2.1.10.7.2"))
IF = "1.3.6.1.2.1.2.2.1."
IFX = "1.3.6.1.2.1.31.1.1.1."


def _convert(val, dtype):
    """SNMP-Typ in Zahl oder Text wandeln. Nicht druckbare Bytes werden als Hex dargestellt."""
    from pysnmp.proto import rfc1902
    cls = type(val).__name__
    if cls in ("NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"):
        raise KeyError("OID nicht vorhanden")
    if isinstance(val, (rfc1902.Integer32, rfc1902.Integer, rfc1902.Counter32, rfc1902.Counter64,
                        rfc1902.Gauge32, rfc1902.Unsigned32, rfc1902.TimeTicks)):
        out = int(val)
        if dtype == "text":
            return str(out)
        return out
    if isinstance(val, rfc1902.OctetString):
        txt = val.asOctets().decode("utf-8", "replace") if all(32 <= b < 127 or b in (9, 10, 13) for b in val.asOctets()) \
            else val.prettyPrint()
        txt = txt.strip()
        if dtype in ("auto", "zahl"):
            try:
                return float(txt)
            except ValueError:
                if dtype == "zahl":
                    raise ValueError(f"Keine Zahl: {txt!r}")
        return txt
    return val.prettyPrint()


TXT_MAX = 200
_OID = re.compile(r"\d+(\.\d+)+")


def _oid(text) -> str:
    """OID aus Zahlen. Bei anderem Text sucht pysnmp ein gleichnamiges MIB-Modul und führt es aus."""
    oid = str(text or "").strip().lstrip(".")
    if not oid:
        raise ValueError("OID fehlt")
    if len(oid) > 1000 or not _OID.fullmatch(oid):
        raise ValueError("OID nur als Zahlen, z. B. 1.3.6.1.2.1.1.3.0")
    return oid


class SnmpPlugin(ConnectionPlugin):
    """SNMP-Gerät. pysnmp arbeitet mit asyncio; die Aufrufe laufen einzeln in einer eigenen Ereignisschleife."""

    type_id = "snmp"
    transport = "udp"
    label = "SNMP"
    description = ("SNMP v1/v2c/v3 – z. B. USV (Akkustand, Last), Switches (Traffic-Zähler), NAS, Drucker. "
                   "Variablen suchen durchläuft den OID-Baum ab der Start-OID.")
    supports_browse = True
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("port", "Port", "number", 161),
        Field("version", "Version", "select", "v2c", options=["v1", "v2c", "v3"]),
        Field("community", "Community (v1/v2c)", "password", "public"),
        Field("v3_user", "Benutzer (v3)"),
        Field("v3_auth", "Authentifizierung (v3)", "select", "SHA", options=list(AUTH)),
        Field("v3_auth_pw", "Auth-Passwort (v3)", "password"),
        Field("v3_priv", "Verschlüsselung (v3)", "select", "AES-128", options=list(PRIV)),
        Field("v3_priv_pw", "Priv-Passwort (v3)", "password"),
        Field("browse_mode", "Suchen", "select", BROWSE_SMART, options=[BROWSE_SMART, BROWSE_RAW],
              help="Empfohlen: erkennt Ports (mit Namen), Datenraten, CPU, RAM, Speicher, Temperaturen, USV-Werte. "
                   "'Alle OIDs' listet den OID-Baum ab der Start-OID (ohne Routing-/ARP-/Verbindungstabellen)."),
        Field("browse_root", "Start-OID (nur 'Alle OIDs')", default="1.3.6.1.2.1",
              help="1.3.6.1.2.1 = Standard-MIB, 1.3.6.1.4.1 = Herstellerbereich, 1.3.6.1.2.1.33 = USV-MIB"),
        Field("timeout", "Timeout (s)", "number", 2),
    ]
    variable_fields = [
        Field("oid", "OID", required=True, help="z. B. 1.3.6.1.2.1.1.3.0 (Laufzeit) oder 1.3.6.1.2.1.2.2.1.10.1 (ifInOctets Port 1)"),
        Field("datatype", "Datentyp", "select", "auto", options=["auto", "zahl", "text"]),
        Field("rate", "Auswertung", "select", RATE_VALUE, options=[RATE_VALUE, RATE_PER_S],
              help="'Änderung pro Sekunde' für Zähler (z. B. ifHCInOctets): ergibt Bytes/s, mit Faktor 8 Bit/s. "
                   "Zählerüberlauf und Neustart des Geräts werden erkannt."),
    ]

    def __init__(self, params):
        super().__init__(params)
        self.loop = None
        self.engine = None
        self.prev: dict[int, tuple[float, int, int]] = {}    # Variable -> (zeit, zähler, bits)

    def _run(self, coro):
        return self.loop.run_until_complete(coro)

    def connect(self):
        from pysnmp.hlapi.v3arch import asyncio as h
        self.h = h
        p = self.params
        self.loop = asyncio.new_event_loop()
        self.engine = h.SnmpEngine()
        ver = p.get("version") or "v2c"
        if ver == "v3":
            if not p.get("v3_user"):
                raise ValueError("Benutzer (v3) fehlt")
            auth = getattr(h, AUTH.get(p.get("v3_auth") or "SHA", "USM_AUTH_HMAC96_SHA"))
            priv = getattr(h, PRIV.get(p.get("v3_priv") or "keine", "USM_PRIV_NONE"))
            self.auth = h.UsmUserData(p["v3_user"], authKey=p.get("v3_auth_pw") or None,
                                      privKey=p.get("v3_priv_pw") or None, authProtocol=auth, privProtocol=priv)
        else:
            self.auth = h.CommunityData(p.get("community") or "public", mpModel=0 if ver == "v1" else 1)
        self.target = self._run(h.UdpTransportTarget.create(
            (p["host"].strip(), int(p.get("port") or 161)), timeout=timeout_s(p, 2), retries=1))
        # Verbindungsprobe: sysUpTime
        self._get(["1.3.6.1.2.1.1.3.0"])

    def disconnect(self):
        """Offene Aufgaben von pysnmp abbrechen, sonst bleiben sie nach dem Schließen der Schleife hängen."""
        try:
            if self.engine is not None:
                self.engine.close_dispatcher()
        except Exception:
            pass
        if self.loop is not None:
            try:
                pending = asyncio.all_tasks(self.loop)
                for t in pending:
                    t.cancel()
                if pending:
                    self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            self.loop.close()
        self.loop = self.engine = None

    def _get(self, oids):
        """Mehrere OIDs mit einer Anfrage lesen."""
        h = self.h
        err, status, index, binds = self._run(h.get_cmd(
            self.engine, self.auth, self.target, h.ContextData(), *[h.ObjectType(h.ObjectIdentity(o)) for o in oids]))
        if err:
            hint = " (IP, Port, Community bzw. v3-Zugang prüfen)" if "timeout" in str(err).lower() else ""
            raise ConnectionError(f"SNMP: {err}{hint}")
        if status:
            bad = oids[int(index) - 1] if index and int(index) <= len(oids) else "?"
            raise KeyError(f"SNMP-Fehler {status.prettyPrint()} bei {bad}")
        return [b[1] for b in binds]

    def read(self, variables):
        """In Gruppen lesen; schlägt eine wegen einer fehlenden OID fehl, wird diese Gruppe einzeln gelesen."""
        out, todo = {}, []
        for v in variables:
            try:
                todo.append((v, _oid(v.get("oid"))))
            except ValueError as e:
                out[v["id"]] = e
        for i in range(0, len(todo), CHUNK):
            chunk = todo[i:i + CHUNK]
            try:
                vals = self._get([o for _, o in chunk])
            except KeyError:
                # v1: eine fehlende OID lässt die ganze Anfrage scheitern -> einzeln lesen
                vals = []
                for _, o in chunk:
                    try:
                        vals.append(self._get([o])[0])
                    except KeyError as e:
                        vals.append(e)
            now = time.monotonic()
            for (v, _), val in zip(chunk, vals):
                try:
                    if isinstance(val, Exception):
                        raise val
                    if v.get("rate") == RATE_PER_S:
                        r = self._rate(v["id"], val, now)
                        if r is not None:
                            out[v["id"]] = r
                        continue      # erster Wert bzw. Neustart: noch keine Rate
                    out[v["id"]] = _convert(val, v.get("datatype") or "auto")
                except Exception as e:
                    out[v["id"]] = e
        return out

    def _rate(self, vid, val, now):
        """Änderung pro Sekunde aus zwei Zählerständen, Überlauf wird berücksichtigt. None beim ersten Wert."""
        cls = type(val).__name__
        if cls in ("NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"):
            raise KeyError("OID nicht vorhanden")
        try:
            cur = int(val)
        except (TypeError, ValueError):
            raise ValueError("'Änderung pro Sekunde' geht nur mit Zahlen/Zählern")
        bits = 64 if cls == "Counter64" else 32
        last = self.prev.get(vid)
        self.prev[vid] = (now, cur, bits)
        if not last or now - last[0] < 0.5:
            return None
        diff = cur - last[1]
        if diff < 0:
            if cls not in ("Counter32", "Counter64"):
                return None
            diff += 1 << bits
            if diff > (1 << bits) // 2:      # eher Neustart des Geräts als Überlauf
                return None
        return diff / (now - last[0])

    # ------------------------------------------------------------------ Suchen
    def _walk(self, root, limit=MAX_BROWSE):
        """OID-Teilbaum lesen -> {oid: wert} (Rohwerte)."""
        h = self.h
        bulk = (self.params.get("version") or "v2c") != "v1"

        async def walk():
            out = {}
            gen = h.bulk_walk_cmd(self.engine, self.auth, self.target, h.ContextData(), 0, 25,
                                  h.ObjectType(h.ObjectIdentity(root)), lexicographicMode=False) if bulk else \
                h.walk_cmd(self.engine, self.auth, self.target, h.ContextData(),
                           h.ObjectType(h.ObjectIdentity(root)), lexicographicMode=False)
            async for err, status, _idx, binds in gen:
                if err:
                    raise ConnectionError(f"SNMP: {err}")
                if status:
                    break
                for oid, val in binds:
                    if type(val).__name__ in ("NoSuchObject", "NoSuchInstance", "EndOfMibView"):
                        continue
                    out[str(oid)] = val
                if len(out) >= limit:
                    break
            return out
        return self._run(walk())

    def _col(self, base):
        """Tabellenspalte: {index: wert}"""
        try:
            return {o[len(base):]: v for o, v in self._walk(base.rstrip(".")).items() if o.startswith(base)}
        except ConnectionError:
            return {}

    @staticmethod
    def _txt(v):
        """Wert als Text, leer wenn er fehlt."""
        try:
            return str(_convert(v, "text"))[:TXT_MAX]   # der Text steckt danach in vielen Einträgen
        except Exception:
            return ""

    def browse(self):
        if (self.params.get("browse_mode") or BROWSE_SMART) == BROWSE_RAW:
            return self._browse_raw()
        items = []

        def add(group, label, oid, val=None, rate=False, scale=None, info=None, name=None):
            if info is None:
                try:
                    info = str(_convert(val, "auto"))[:40] if val is not None else ""
                except Exception:
                    info = ""
            it = {"group": group, "name": name or (label.split(" (")[0] if group.startswith(("System", "USV", "Synology", "CPU")) and not label.startswith("CPU") else label).replace(" – ", "."), "label": label, "info": info,
                  "params": {"oid": oid, "datatype": "auto", "rate": RATE_PER_S if rate else RATE_VALUE}}
            if scale is not None:
                it["scale"] = scale
            items.append(it)

        def get1(oid):
            try:
                v = self._get([oid])[0]
                return None if type(v).__name__ in ("NoSuchObject", "NoSuchInstance", "Null") else v
            except Exception:
                return None

        # System
        for oid, lab, sc in (("1.3.6.1.2.1.1.3.0", "Laufzeit (s)", 0.01), ("1.3.6.1.2.1.1.5.0", "Gerätename", None),
                             ("1.3.6.1.2.1.1.1.0", "Beschreibung", None)):
            v = get1(oid)
            if v is not None:
                add("System", lab, oid, v, scale=sc)

        # Ports (IF-MIB) mit Namen
        names = self._col(IFX + "1.") or self._col(IF + "2.")
        alias = self._col(IFX + "18.")
        status = self._col(IF + "8.")
        hc_in, hc_out = self._col(IFX + "6."), self._col(IFX + "10.")
        lo_in, lo_out = self._col(IF + "10."), self._col(IF + "16.")
        speed = self._col(IFX + "15.")
        ports = sorted(names, key=lambda i: (str(_convert(status.get(i), "auto")) != "1" if i in status else True,
                                             int(i) if i.isdigit() else 0))
        for i in ports:
            n = self._txt(names[i]) or f"Port {i}"
            a = self._txt(alias.get(i)) if i in alias else ""
            title = f"{n} ({a})" if a and a != n else n
            up = str(_convert(status[i], "auto")) == "1" if i in status else None
            grp = f"Port {title}" + ("" if up is None else (" · verbunden" if up else " · nicht verbunden"))
            if i in hc_in or i in lo_in:
                oid = (IFX + "6." if i in hc_in else IF + "10.") + i
                add(grp, f"{title} – Empfangen (bit/s)", oid, rate=True, scale=8, info="Rate aus Zähler",
                    name=f"{n}.rx_bits")
            if i in hc_out or i in lo_out:
                oid = (IFX + "10." if i in hc_out else IF + "16.") + i
                add(grp, f"{title} – Gesendet (bit/s)", oid, rate=True, scale=8, info="Rate aus Zähler",
                    name=f"{n}.tx_bits")
            if i in hc_in:
                add(grp, f"{title} – Empfangen gesamt (Bytes)", IFX + "6." + i, hc_in[i], name=f"{n}.rx_bytes")
            if i in hc_out:
                add(grp, f"{title} – Gesendet gesamt (Bytes)", IFX + "10." + i, hc_out[i], name=f"{n}.tx_bytes")
            if i in status:
                add(grp, f"{title} – Status (1 = verbunden, 2 = getrennt)", IF + "8." + i, status[i], name=f"{n}.status")
            if i in speed:
                add(grp, f"{title} – Geschwindigkeit (Mbit/s)", IFX + "15." + i, speed[i], name=f"{n}.speed")
            add(grp, f"{title} – Fehler empfangen (pro s)", IF + "14." + i, rate=True, info="Rate aus Zähler",
                name=f"{n}.rx_errors")

        # CPU / Speicher (HOST-RESOURCES-MIB)
        for idx, v in self._col("1.3.6.1.2.1.25.3.3.1.2.").items():
            add("CPU", f"CPU-Kern {idx} – Auslastung (%)", "1.3.6.1.2.1.25.3.3.1.2." + idx, v, name=f"cpu{idx}")
        sdescr = self._col("1.3.6.1.2.1.25.2.3.1.3.")
        sunits = self._col("1.3.6.1.2.1.25.2.3.1.4.")
        ssize = self._col("1.3.6.1.2.1.25.2.3.1.5.")
        for idx, d in sdescr.items():
            desc = self._txt(d)
            try:
                unit = int(sunits.get(idx, 1))
                size = int(ssize.get(idx, 0))
            except Exception:
                continue
            if not size:
                continue
            add("Speicher", f"{desc} – belegt (Bytes)", "1.3.6.1.2.1.25.2.3.1.6." + idx, scale=unit,
                info=f"von {size * unit / 1e9:.1f} GB", name=f"{desc}.belegt")
            add("Speicher", f"{desc} – Größe (Bytes)", "1.3.6.1.2.1.25.2.3.1.5." + idx, scale=unit,
                info=f"{size * unit / 1e9:.1f} GB", name=f"{desc}.groesse")

        # Linux/Net-SNMP (UCD-MIB): viele Router, NAS, Raspberry Pi
        ucd = (("1.3.6.1.4.1.2021.10.1.3.1", "Systemlast 1 min", None), ("1.3.6.1.4.1.2021.10.1.3.2", "Systemlast 5 min", None),
               ("1.3.6.1.4.1.2021.11.11.0", "CPU Leerlauf (%)", None),
               ("1.3.6.1.4.1.2021.4.5.0", "RAM gesamt (Bytes)", 1024), ("1.3.6.1.4.1.2021.4.6.0", "RAM frei (Bytes)", 1024),
               ("1.3.6.1.4.1.2021.4.15.0", "RAM Cache (Bytes)", 1024), ("1.3.6.1.4.1.2021.4.4.0", "Swap frei (Bytes)", 1024))
        for oid, lab, sc in ucd:
            v = get1(oid)
            if v is not None:
                add("System (Linux)", lab, oid, v, scale=sc)
        tnames = self._col("1.3.6.1.4.1.2021.13.16.2.1.2.")
        for idx, v in self._col("1.3.6.1.4.1.2021.13.16.2.1.3.").items():
            n = self._txt(tnames.get(idx)) or f"Sensor {idx}"
            add("Temperaturen", f"{n} (°C)", "1.3.6.1.4.1.2021.13.16.2.1.3." + idx, scale=0.001,
                info=f"{int(v) / 1000:.1f} °C" if str(v).lstrip("-").isdigit() else "", name=f"temp.{n}")

        # USV (UPS-MIB, RFC 1628)
        ups = (("1.3.6.1.2.1.33.1.2.1.0", "Batteriestatus (2 = normal, 3 = niedrig)", None),
               ("1.3.6.1.2.1.33.1.2.4.0", "Akku-Ladung (%)", None), ("1.3.6.1.2.1.33.1.2.3.0", "Restlaufzeit (min)", None),
               ("1.3.6.1.2.1.33.1.2.5.0", "Akku-Spannung (V)", 0.1), ("1.3.6.1.2.1.33.1.2.7.0", "Akku-Temperatur (°C)", None),
               ("1.3.6.1.2.1.33.1.3.3.1.3.1", "Eingangsspannung (V)", None),
               ("1.3.6.1.2.1.33.1.4.1.0", "Ausgang über (3 = Netz, 5 = Batterie)", None),
               ("1.3.6.1.2.1.33.1.4.4.1.5.1", "Last (%)", None), ("1.3.6.1.2.1.33.1.4.4.1.4.1", "Ausgangsleistung (W)", None))
        for oid, lab, sc in ups:
            v = get1(oid)
            if v is not None:
                add("USV", lab, oid, v, scale=sc)

        # Synology
        syn = (("1.3.6.1.4.1.6574.1.1.0", "Systemstatus (1 = normal)"), ("1.3.6.1.4.1.6574.1.2.0", "Temperatur (°C)"))
        for oid, lab in syn:
            v = get1(oid)
            if v is not None:
                add("Synology", lab, oid, v)
        dnames = self._col("1.3.6.1.4.1.6574.2.1.1.2.")
        for idx, v in self._col("1.3.6.1.4.1.6574.2.1.1.6.").items():
            n = self._txt(dnames.get(idx)) or f"Disk {idx}"
            add("Synology", f"{n} – Temperatur (°C)", "1.3.6.1.4.1.6574.2.1.1.6." + idx, v, name=f"{n}.temp")

        for it in items:     # Namen für Variablen: kurz und ohne Sonderzeichen außer . _ -
            it["name"] = "".join(c if c.isalnum() or c in "._-" else "_" for c in it["name"]).strip("_")[:80]
        if not items:
            return self._browse_raw()
        return items

    def _browse_raw(self):
        """Alle OIDs unterhalb von browse_root ohne Deutung auflisten."""
        root = _oid(self.params.get("browse_root") or "1.3.6.1.2.1")
        items = []
        for o, val in self._walk(root, MAX_BROWSE * 3).items():
            if o.startswith(SKIP_PREFIXES):
                continue
            try:
                conv = _convert(val, "auto")
            except Exception:
                continue
            items.append({"group": ".".join(o.split(".")[:8]), "name": o.replace(".", "_"), "label": o,
                          "info": str(conv)[:40], "params": {"oid": o, "datatype": "auto", "rate": RATE_VALUE}})
            if len(items) >= MAX_BROWSE:
                break
        return items
