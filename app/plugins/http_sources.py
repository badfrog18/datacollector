"""HTTP-basierte Quellen: HTTP/REST (JSON), Shelly, Tasmota, Home Assistant, IP-Symcon."""
from __future__ import annotations

import re
import time
from urllib.parse import quote, urljoin

from .. import meter
from .base import ConnectionPlugin, Field, timeout_s
from ._http import anon_session, extract, get_json, leaves_items, same_origin, session

DTYPES = ["auto", "zahl", "bool", "text"]


class _HttpBase(ConnectionPlugin):
    """Gemeinsames der HTTP-Quellen: Sitzung und Zeitgrenze."""

    default_port = 80
    supports_browse = True

    def __init__(self, params):
        super().__init__(params)
        self.s = None

    @property
    def timeout(self):
        return timeout_s(self.params, 5)

    def disconnect(self):
        if self.s is not None:
            self.s.close()
            self.s = None


# ------------------------------------------------------------------ HTTP/REST
class HttpJsonPlugin(_HttpBase):
    type_id = "http_json"
    label = "HTTP/REST (JSON)"
    description = ("Universeller Adapter: ruft eine URL ab und liest Werte per JSON-Pfad. "
                   "Pro Zyklus wird jede verschiedene URL nur einmal abgefragt.")
    connection_fields = [
        Field("base_url", "Basis-URL", required=True, help="z. B. http://192.168.178.30/api/v1/data"),
        Field("method", "Methode", "select", "GET", options=["GET", "POST"]),
        Field("body", "Body (bei POST)", "textarea"),
        Field("auth", "Anmeldung", "select", "keine", options=["keine", "Basic", "Digest", "Bearer-Token"]),
        Field("username", "Benutzer"),
        Field("password", "Passwort", "password"),
        Field("token", "Token", "password"),
        Field("headers", "Zusätzliche Header", "textarea", help="Eine Zeile pro Header, z. B. X-Api-Key: abc"),
        Field("verify_tls", "TLS-Zertifikat prüfen", "select", "ja", options=["ja", "nein"]),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("path", "Pfad (optional)", help="Wird an die Basis-URL angehängt, z. B. /status. Leer = Basis-URL"),
        Field("json_path", "JSON-Pfad", help="z. B. data.power oder sensors[0].value. Leer = ganze Antwort"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    anon_s = None

    def connect(self):
        self.s = session(self.params)
        get_json(self.s, self.params["base_url"].strip(), self.timeout, self.params.get("method") or "GET",
                 self.params.get("body"))

    def _url(self, path):
        """Adresse einer Variable: leer = Basis-URL, vollständig oder relativ zur Basis-URL."""
        base = self.params["base_url"].strip()
        if not path:
            return base
        if path.lower().startswith(("http://", "https://")):
            return path
        return base.rstrip("/") + "/" + path.lstrip("/")

    def _request(self, url):
        """Zugangsdaten, Zusatz-Header, Methode und Body nur an den Ursprung der Basis-URL. Eine volle URL
        im Pfad auf einen anderen Host (oder https -> http) wird ohne Anmeldung per GET abgefragt; sonst
        ließen sich die gespeicherten Zugangsdaten über eine Variable an einen fremden Server schicken."""
        if same_origin(self.params["base_url"].strip(), url):
            return get_json(self.s, url, self.timeout, self.params.get("method") or "GET", self.params.get("body"))
        if self.anon_s is None:
            self.anon_s = anon_session(self.params)
        return get_json(self.anon_s, url, self.timeout)

    def disconnect(self):
        super().disconnect()
        if self.anon_s is not None:
            self.anon_s.close()
            self.anon_s = None

    def read(self, variables):
        """Jede Adresse je Zyklus nur einmal abrufen, auch wenn viele Variablen daraus kommen. Ein Fehler
        wird ebenfalls gemerkt."""
        out, cache = {}, {}
        for v in variables:
            url = self._url((v.get("path") or "").strip())
            try:
                if url not in cache:
                    try:
                        cache[url] = self._request(url)
                    except Exception as e:
                        cache[url] = e
                doc = cache[url]
                if isinstance(doc, Exception):
                    raise doc
                out[v["id"]] = extract(doc, (v.get("json_path") or "").strip(), v.get("datatype"))
            except Exception as e:
                out[v["id"]] = e
        if cache and all(isinstance(d, Exception) for d in cache.values()):
            raise ConnectionError(f"Keine URL erreichbar: {next(iter(cache.values()))}")
        return out

    def browse(self):
        doc = get_json(self.s, self.params["base_url"].strip(), self.timeout, self.params.get("method") or "GET",
                       self.params.get("body"))
        return leaves_items(doc, lambda p: {"path": "", "json_path": p, "datatype": "auto"})


# ---------------------------------------------------------------------- Shelly
class ShellyPlugin(_HttpBase):
    type_id = "shelly"
    label = "Shelly"
    description = ("Shelly-Geräte direkt im Netzwerk (Gen1 über /status, Gen2/Gen3/Gen4 über RPC). "
                   "Variablen suchen listet alle Messwerte, z. B. switch:0.apower oder emeters[0].power.")
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("generation", "Generation", "select", "automatisch", options=["automatisch", "Gen1", "Gen2+"],
              help="Mit Passwort am besten fest wählen: Sonst bestimmt die Antwort des Geräts, wie es gesendet wird "
                   "(Gen1 lesbar, Gen2+ nur als Prüfsumme)."),
        Field("username", "Benutzer", help="Gen2+: immer 'admin'. Leer = kein Passwortschutz"),
        Field("password", "Passwort", "password"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("json_path", "Wert", required=True, help="z. B. switch:0.apower, em:0.total_act_power, meters[0].power"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def connect(self):
        """Gerätegeneration erkennen: Gen1 und Gen2+ haben andere Adressen und Anmeldeverfahren."""
        p = self.params
        gen = p.get("generation") or "automatisch"
        base = f"http://{p['host'].strip()}"
        if gen == "automatisch":
            with anon_session(p) as s:
                info = s.get(base + "/shelly", timeout=self.timeout).json()
            gen = "Gen2+" if info.get("gen", 1) >= 2 else "Gen1"
        self.gen = gen
        self.url = base + ("/rpc/Shelly.GetStatus" if gen == "Gen2+" else "/status")
        self.s = session(p, "Digest" if gen == "Gen2+" else "Basic")
        if gen == "Gen2+" and not p.get("username") and p.get("password"):
            from requests.auth import HTTPDigestAuth
            self.s.auth = HTTPDigestAuth("admin", p["password"])
        get_json(self.s, self.url, self.timeout)

    def _status(self):
        return get_json(self.s, self.url, self.timeout)

    def read(self, variables):
        doc = self._status()
        out = {}
        for v in variables:
            try:
                out[v["id"]] = extract(doc, (v.get("json_path") or "").strip(), v.get("datatype"))
            except Exception as e:
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    def browse(self):
        return leaves_items(self._status(), lambda p: {"json_path": p, "datatype": "auto"})

    def info(self):
        return {"generation": self.gen}


# --------------------------------------------------------------------- Tasmota
class TasmotaPlugin(_HttpBase):
    type_id = "tasmota"
    label = "Tasmota"
    description = "Tasmota-Geräte über HTTP (Status 0). Z. B. StatusSNS.ENERGY.Power oder StatusSNS.DS18B20.Temperature."
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("username", "Benutzer", help="Nur wenn ein Web-Passwort gesetzt ist (Standard: admin)"),
        Field("password", "Passwort", "password"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("json_path", "Wert", required=True, help="z. B. StatusSNS.ENERGY.Power, StatusSTS.POWER"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def connect(self):
        """Status-Adresse zusammensetzen. Tasmota erwartet Benutzer und Passwort im Abfrageteil, deshalb
        zeigen Fehlermeldungen ihn nie."""
        p = self.params
        q = "cmnd=Status%200"
        if p.get("password"):
            q = f"user={quote(p.get('username') or 'admin')}&password={quote(p['password'])}&" + q
        self.url = f"http://{p['host'].strip()}/cm?{q}"
        self.s = anon_session(self.params)
        doc = get_json(self.s, self.url, self.timeout)
        if isinstance(doc, dict) and doc.get("WARNING"):
            raise PermissionError(f"Tasmota: {doc['WARNING']}")

    def read(self, variables):
        doc = get_json(self.s, self.url, self.timeout)
        out = {}
        for v in variables:
            try:
                out[v["id"]] = extract(doc, (v.get("json_path") or "").strip(), v.get("datatype"))
            except Exception as e:
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    def browse(self):
        return leaves_items(get_json(self.s, self.url, self.timeout), lambda p: {"json_path": p, "datatype": "auto"})


# -------------------------------------------------------------- Home Assistant
class HomeAssistantPlugin(_HttpBase):
    type_id = "homeassistant"
    label = "Home Assistant"
    description = ("Liest Zustände und Attribute beliebiger Entitäten über die REST-API "
                   "(Langzeit-Zugriffstoken im HA-Profil unter 'Sicherheit' erstellen).")
    connection_fields = [
        Field("url", "Home-Assistant-URL", required=True, help="z. B. http://192.168.178.60:8123"),
        Field("token", "Langzeit-Zugriffstoken", "password", required=True),
        Field("verify_tls", "TLS-Zertifikat prüfen", "select", "ja", options=["ja", "nein"]),
        Field("timeout", "Timeout (s)", "number", 10),
    ]
    variable_fields = [
        Field("entity_id", "Entität", required=True, help="z. B. sensor.pv_leistung"),
        Field("attribute", "Attribut (optional)", help="Leer = Zustand (state). Sonst z. B. temperature, current_position"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def connect(self):
        self.s = session({**self.params, "auth": "Bearer-Token"})
        self.base = self.params["url"].strip().rstrip("/")
        r = get_json(self.s, self.base + "/api/", self.timeout)
        if not (isinstance(r, dict) and "message" in r):
            raise ConnectionError("Keine Home-Assistant-API unter dieser URL")

    def _states(self):
        """Alle Entitäten mit einer Anfrage, schneller als jede einzeln."""
        return {e["entity_id"]: e for e in get_json(self.s, self.base + "/api/states", self.timeout)}

    def read(self, variables):
        states = self._states()
        out = {}
        for v in variables:
            eid = (v.get("entity_id") or "").strip()
            e = states.get(eid)
            if e is None:
                out[v["id"]] = KeyError(f"Entität {eid} nicht gefunden")
                continue
            attr = (v.get("attribute") or "").strip()
            val = e.get("attributes", {}).get(attr) if attr else e.get("state")
            if val in (None, "unavailable", "unknown"):
                continue  # kein gültiger Wert -> nichts schreiben
            try:
                out[v["id"]] = extract(val, "", v.get("datatype")) if not isinstance(val, (dict, list)) else str(val)
            except Exception as e2:
                out[v["id"]] = e2
        return out

    def browse(self):
        items = []
        for eid, e in sorted(self._states().items()):
            name = e.get("attributes", {}).get("friendly_name", "")
            unit = e.get("attributes", {}).get("unit_of_measurement", "")
            items.append({"name": eid.replace(".", "_"), "label": f"{eid}  ({name})" if name else eid,
                          "info": f"{e.get('state')} {unit}".strip()[:40],
                          "params": {"entity_id": eid, "attribute": "", "datatype": "auto"},
                          **({"unit": str(unit)} if unit else {})})
        return items[:3000]


# ------------------------------------------------------------------- IP-Symcon
class IpSymconPlugin(_HttpBase):
    type_id = "ipsymcon"
    label = "IP-Symcon"
    description = ("Liest Variablen über die JSON-RPC-API von IP-Symcon (Port 3777). Anmeldung: "
                   "Lizenz-E-Mail + Fernzugriff-Passwort (Kern-Instanzen → Fernzugriff).")
    connection_fields = [
        Field("url", "IP-Symcon-URL", required=True, help="z. B. http://192.168.178.40:3777"),
        Field("username", "Benutzer (Lizenz-E-Mail)", required=True),
        Field("password", "Fernzugriff-Passwort", "password", required=True),
        Field("browse_root", "Suchen ab Objekt-ID", "number", 0, help="0 = ganzer Objektbaum"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("var_id", "Variablen-ID", "number", required=True, help="Objekt-ID der Variable, z. B. 12345"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def connect(self):
        self.s = session({**self.params, "auth": "Basic"})
        self.api = self.params["url"].strip().rstrip("/") + "/api/"
        self._n = 0
        self.rpc("IPS_GetKernelVersion")

    def rpc(self, method, *params):
        """Ein JSON-RPC-Aufruf an IP-Symcon."""
        self._n += 1
        r = self.s.post(self.api, json={"jsonrpc": "2.0", "method": method, "params": list(params), "id": self._n},
                        timeout=self.timeout)
        if r.status_code == 401:
            raise PermissionError("IP-Symcon: Anmeldung abgelehnt (E-Mail/Fernzugriff-Passwort prüfen)")
        r.raise_for_status()
        d = r.json()
        if d.get("error"):
            raise RuntimeError(f"IP-Symcon: {d['error'].get('message', d['error'])}")
        return d.get("result")

    def rpc_batch(self, calls):
        """Mehrere Aufrufe in einer Anfrage (JSON-RPC-Batch); Fallback einzeln."""
        payload = [{"jsonrpc": "2.0", "method": m, "params": list(p), "id": i} for i, (m, p) in enumerate(calls)]
        try:
            r = self.s.post(self.api, json=payload, timeout=self.timeout)
            r.raise_for_status()
            d = r.json()
            if isinstance(d, list):
                by_id = {x.get("id"): x for x in d}
                return [by_id.get(i, {}) for i in range(len(calls))]
        except Exception:
            pass
        out = []
        for m, p in calls:
            try:
                out.append({"result": self.rpc(m, *p)})
            except Exception as e:
                out.append({"error": {"message": str(e)}})
        return out

    def read(self, variables):
        out, calls, vids = {}, [], []
        for v in variables:
            try:
                calls.append(("GetValue", [int(v["var_id"])]))
                vids.append((v["id"], v.get("datatype")))
            except Exception:
                out[v["id"]] = ValueError("Variablen-ID fehlt/ungültig")
        if not calls:
            return out
        for (vid, dtype), res in zip(vids, self.rpc_batch(calls)):
            if "error" in res and res["error"]:
                out[vid] = RuntimeError(res["error"].get("message", res["error"]))
            else:
                try:
                    out[vid] = extract(res.get("result"), "", dtype)
                except Exception as e:
                    out[vid] = e
        return out

    def browse(self):
        """Variablen mit Pfad und Wert auflisten, optional nur unterhalb von browse_root."""
        root = int(self.params.get("browse_root") or 0)
        ids = self.rpc("IPS_GetVariableList") or []
        if root:
            below = self._children(root)
            ids = [i for i in ids if i in below]
        ids = ids[:2000]
        locs = self.rpc_batch([("IPS_GetLocation", [i]) for i in ids])
        vals = self.rpc_batch([("GetValue", [i]) for i in ids])
        items = []
        for i, l, val in zip(ids, locs, vals):
            loc = l.get("result") or str(i)
            items.append({"name": loc.split("\\")[-1] if loc else str(i), "label": f"{loc}  [{i}]",
                          "info": str(val.get("result"))[:40], "params": {"var_id": i, "datatype": "auto"}})
        return sorted(items, key=lambda x: x["label"])

    def _children(self, oid):
        """Alle Objekte unterhalb einer ID. Begrenzt in Anzahl und Dauer, weil je Objekt eine Anfrage nötig ist und der
        Server die Liste bestimmt."""
        seen, todo, end = {oid}, [oid], time.monotonic() + 120
        while todo and len(seen) < 20_000:
            if time.monotonic() > end:
                raise TimeoutError("Suchen dauert zu lange – Start-ID enger wählen")
            for c in self.rpc("IPS_GetChildrenIDs", todo.pop()) or []:
                if c not in seen:
                    seen.add(c)
                    todo.append(c)
        return seen - {oid}


# ----------------------------------------------------- WLAN-Lesekopf (Tasmota)
class TasmotaMeterPlugin(TasmotaPlugin):
    type_id = "tasmota_meter"
    label = "Stromzähler (WLAN-Lesekopf, Tasmota)"
    description = ("WLAN-Leseköpfe mit Tasmota-SML-Skript (z. B. Hichi, bitShake, Volkszähler-WiFi). "
                   "Variablen suchen listet die Zählerwerte aus dem Skript, z. B. Total_in, Power_cur.")
    variable_fields = [
        Field("json_path", "Wert", required=True, help="z. B. MT681.Total_in oder SML.Power_curr (Name laut Tasmota-Skript)"),
        Field("datatype", "Datentyp", "select", "zahl", options=DTYPES),
    ]

    def connect(self):
        """Status 10 liefert nur die Sensordaten, dort stehen die Zählerwerte des SML-Skripts."""
        super().connect()
        self.url = self.url.replace("cmnd=Status%200", "cmnd=Status%2010")

    def _sensors(self):
        """Sensordaten ohne den Zeitstempel."""
        doc = get_json(self.s, self.url, self.timeout)
        sns = doc.get("StatusSNS") if isinstance(doc, dict) else None
        if not isinstance(sns, dict):
            raise ValueError("Keine Sensordaten (StatusSNS) – ist das SML-Skript in Tasmota aktiv?")
        return {k: v for k, v in sns.items() if k != "Time"}

    def read(self, variables):
        doc = self._sensors()
        out = {}
        for v in variables:
            try:
                out[v["id"]] = extract(doc, (v.get("json_path") or "").strip(), v.get("datatype"))
            except Exception as e:
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    def browse(self):
        items = leaves_items(self._sensors(), lambda p: {"json_path": p, "datatype": "zahl"})
        for it in items:
            m = meter.name_preset(it["params"]["json_path"])
            if m:
                it["meter"] = m
        return items


# ---------------------------------------------------------- AI-on-the-Edge
class AiOnTheEdgePlugin(_HttpBase):
    type_id = "aiontheedge"
    label = "Wasser-/Gaszähler (AI-on-the-Edge, ESP32-CAM)"
    description = ("Liest den von AI-on-the-Edge-Device erkannten Zählerstand (ESP32-CAM am Wasser-, Gas- oder "
                   "Stromzähler) über /json. Werte mit Lesefehler werden nicht geschrieben.")
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("username", "Benutzer", help="Nur wenn in der Gerätekonfiguration ein Passwort gesetzt ist"),
        Field("password", "Passwort", "password"),
        Field("skip_errors", "Werte mit Lesefehler überspringen", "select", "ja", options=["ja", "nein"]),
        Field("timeout", "Timeout (s)", "number", 10),
    ]
    FIELDS = {"value": "Zählerstand", "rate": "Verbrauch pro Minute", "raw": "Rohwert", "pre": "Vorheriger Wert"}
    variable_fields = [
        Field("number", "Zähler (Name in AI-on-the-Edge)", "text", "main", help="Standard: main"),
        Field("field", "Wert", "select", "value", options=list(FIELDS)),
    ]

    def connect(self):
        host = self.params["host"].strip()
        self.url = (host if host.startswith("http") else f"http://{host}").rstrip("/") + "/json"
        self.s = session({**self.params, "auth": "Basic"})
        doc = get_json(self.s, self.url, self.timeout)
        if not isinstance(doc, dict) or not any(isinstance(v, dict) and "value" in v for v in doc.values()):
            raise ConnectionError("Keine AI-on-the-Edge-Antwort unter /json")

    def read(self, variables):
        """Fehlerhaft erkannte Ziffern („N“) nicht als Wert übernehmen, sonst springt der Zählerstand."""
        doc = get_json(self.s, self.url, self.timeout)
        skip = (self.params.get("skip_errors") or "ja") == "ja"
        out = {}
        for v in variables:
            num = (v.get("number") or "main").strip()
            entry = doc.get(num)
            if not isinstance(entry, dict):
                out[v["id"]] = KeyError(f"Zähler {num!r} nicht gefunden (vorhanden: {', '.join(doc)})")
                continue
            err = str(entry.get("error") or "no error").strip().lower()
            if skip and err not in ("no error", ""):
                continue  # Erkennung fehlgeschlagen -> nichts schreiben
            raw = str(entry.get(v.get("field") or "value", "")).strip()
            if raw in ("", "N", "NaN") or "N" in raw:
                continue  # Ziffer nicht erkannt
            try:
                out[v["id"]] = float(raw)
            except ValueError as e:
                out[v["id"]] = e
        return out

    def browse(self):
        doc = get_json(self.s, self.url, self.timeout)
        items = []
        for num, entry in doc.items():
            if not isinstance(entry, dict):
                continue
            for f, label in self.FIELDS.items():
                if f in entry:
                    it = {"name": f"{num}_{f}" if num != "main" else ("zaehlerstand" if f == "value" else f),
                          "label": f"{num}: {label}", "info": str(entry.get(f))[:40],
                          "params": {"number": num, "field": f}}
                    if f == "value":   # Zählerstand: als Wasserzähler vorbelegen (Art/Einheit im Dialog änderbar)
                        it["meter"] = meter.preset("wasser", "m³")
                    items.append(it)
        return items


# ------------------------------------------------------------ Fronius Solar API
FRONIUS_ENDPOINTS = {
    "powerflow": ("/solar_api/v1/GetPowerFlowRealtimeData.fcgi", lambda d: d),
    "inverter": ("/solar_api/v1/GetInverterRealtimeData.cgi?Scope=Device&DeviceId={dev}&DataCollection=CommonInverterData",
                 lambda d: d),
    "meter": ("/solar_api/v1/GetMeterRealtimeData.cgi?Scope=System", lambda d: d),
    "storage": ("/solar_api/v1/GetStorageRealtimeData.cgi?Scope=System", lambda d: d),
}


class FroniusSolarApiPlugin(_HttpBase):
    """Fronius-Wechselrichter über die lokale Solar API. Die Variable nennt zuerst den Bereich (powerflow,
    inverter, meter, storage), dann den Pfad."""

    type_id = "fronius_api"
    label = "Fronius (Solar API)"
    description = ("Fronius-Wechselrichter (Symo, Primo, Gen24, Tauro) über die lokale Solar API – ohne Modbus. "
                   "Liefert Leistungsfluss (PV, Netz, Verbrauch, Akku), Wechselrichter-, Smart-Meter- und Speicherwerte.")
    connection_fields = [
        Field("host", "IP-Adresse", required=True, help="IP des Wechselrichters bzw. Datamanagers"),
        Field("device_id", "Wechselrichter-Nr. (DeviceId)", "number", 1),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("json_path", "Wert", required=True,
              help="z. B. powerflow.Site.P_PV, powerflow.Site.P_Grid, inverter.PAC.Value, meter.0.PowerReal_P_Sum"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]

    def connect(self):
        host = self.params["host"].strip()
        self.base = (host if host.startswith("http") else f"http://{host}").rstrip("/")
        self.s = anon_session(self.params)
        doc = self._fetch("powerflow")
        if not isinstance(doc, dict):
            raise ConnectionError("Keine Fronius Solar API unter dieser Adresse")

    def _fetch(self, key):
        """Einen Bereich abrufen. Fehler meldet Fronius im Dokument, nicht über den HTTP-Status."""
        path = FRONIUS_ENDPOINTS[key][0].format(dev=int(self.params.get("device_id") or 1))
        doc = get_json(self.s, self.base + path, self.timeout)
        if not isinstance(doc, dict):
            raise ValueError("Unerwartete Antwort")
        status = doc.get("Head", {}).get("Status", {})
        if status.get("Code", 0) not in (0, None):
            raise RuntimeError(f"Fronius: {status.get('Reason') or status.get('UserMessage') or status.get('Code')}")
        return doc.get("Body", {}).get("Data", {})

    def read(self, variables):
        """Nur die benötigten Bereiche abrufen, jeden einmal je Zyklus."""
        cache, out = {}, {}
        for v in variables:
            path = (v.get("json_path") or "").strip()
            key = path.split(".", 1)[0]
            try:
                if key not in FRONIUS_ENDPOINTS:
                    raise ValueError("Pfad muss mit powerflow., inverter., meter. oder storage. beginnen")
                if key not in cache:
                    try:
                        cache[key] = self._fetch(key)
                    except Exception as e:
                        cache[key] = e
                if isinstance(cache[key], Exception):
                    raise cache[key]
                try:
                    val = extract({key: cache[key]}, path, v.get("datatype"))
                except (KeyError, IndexError):
                    if key == "inverter":
                        continue  # nachts liefert der Wechselrichter z. B. kein PAC -> nichts schreiben
                    raise
                if val is None:
                    continue  # z. B. P_PV nachts null
                out[v["id"]] = val
            except Exception as e:
                out[v["id"]] = e
        if cache and all(isinstance(c, Exception) for c in cache.values()):
            raise ConnectionError(f"Fronius nicht erreichbar: {next(iter(cache.values()))}")
        return out

    def browse(self):
        """Alle Bereiche durchsuchen; nicht vorhandene (z. B. kein Speicher) werden übergangen."""
        items = []
        for key in FRONIUS_ENDPOINTS:
            try:
                data = self._fetch(key)
            except Exception:
                continue
            for it in leaves_items({key: data}, lambda p: {"json_path": p, "datatype": "auto"}):
                if it["label"].endswith(".Unit") or it["label"].endswith("Timestamp"):
                    continue
                items.append(it)
        return items


# ------------------------------------------------------------------------ evcc
class EvccPlugin(_HttpBase):
    type_id = "evcc"
    label = "evcc"
    description = ("Liest den Zustand von evcc (PV, Netz, Hausverbrauch, Akku, Ladepunkte, Fahrzeuge) über /api/state. "
                   "Bequemer Weg, alle Wallboxen und Fahrzeuge zu erfassen, die evcc schon kennt.")
    connection_fields = [
        Field("url", "evcc-URL", required=True, help="z. B. http://192.168.178.60:7070"),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("json_path", "Wert", required=True,
              help="z. B. pvPower, grid.power, homePower, batterySoc, loadpoints[0].chargePower, loadpoints[0].chargedEnergy"),
        Field("datatype", "Datentyp", "select", "auto", options=DTYPES),
    ]
    SKIP = ("forecast", "tariff", "statistics", "vehicles.", "messages", "sponsor", "version", "fatal", "log",
            "mqtt", "influx", "eebus", "hems", "modbusproxy", "network", "interval", "smartCostType", "currency")
    # Die Ladespannung fehlt nach einem evcc-Neustart ganz, bis die Wallbox sie liefert (je nach Modell
    # erst mit angestecktem Auto). Das ist kein Fehler, sondern „noch kein Wert“.
    OPTIONAL = re.compile(r"loadpoints\[\d+\]\.chargeVoltages\[[0-2]\]")

    def connect(self):
        self.url = self.params["url"].strip().rstrip("/") + "/api/state"
        self.s = anon_session(self.params)
        self._state()

    def _state(self):
        """Gesamtzustand von evcc."""
        doc = get_json(self.s, self.url, self.timeout)
        if isinstance(doc, dict) and "result" in doc and isinstance(doc["result"], dict):
            doc = doc["result"]  # ältere evcc-Versionen
        if not isinstance(doc, dict):
            raise ConnectionError("Keine evcc-API unter dieser URL")
        return doc

    def read(self, variables):
        doc = self._state()
        out = {}
        for v in variables:
            path = (v.get("json_path") or "").strip()
            try:
                val = extract(doc, path, v.get("datatype"))
                if val is None:
                    continue
                out[v["id"]] = val
            except Exception as e:
                # Nur das fehlende Feld selbst; ein falscher Ladepunkt (IndexError) bleibt ein Fehler
                if isinstance(e, KeyError) and e.args == ("chargeVoltages",) and self.OPTIONAL.fullmatch(path):
                    continue
                out[v["id"]] = ValueError(f"{type(e).__name__}: {e}")
        return out

    def browse(self):
        items = leaves_items(self._state(), lambda p: {"json_path": p, "datatype": "auto"})
        return [i for i in items if not i["label"].startswith(self.SKIP)
                and isinstance(i["info"], str) and i["info"] not in ("", "None")]


# -------------------------------------------------------------------------- go-e
# (Name, Beschreibung, v2-Funktion, v1-Funktion) – v1 = alte API /status (Charger V2 ohne API v2)
def _idx(doc, key, i):
    arr = doc.get(key)
    return arr[i] if isinstance(arr, list) and len(arr) > i else None


GOE_VALUES = {
    "leistung": ("Ladeleistung [W]", lambda d: _idx(d, "nrg", 11), lambda d: _f(_idx(d, "nrg", 11), 10)),
    "energie_ladung": ("Energie aktuelle Ladung [Wh]", lambda d: d.get("wh"), lambda d: _f(d.get("dws"), 1 / 360)),
    "energie_gesamt": ("Energie gesamt [Wh]", lambda d: d.get("eto"), lambda d: _f(d.get("eto"), 100)),
    "zustand": ("Zustand (1 bereit, 2 lädt, 3 wartet auf Auto, 4 fertig, 5 Fehler)",
                lambda d: d.get("car"), lambda d: _f(d.get("car"), 1)),
    "strom_vorgabe": ("Strom-Vorgabe [A]", lambda d: d.get("amp"), lambda d: _f(d.get("amp"), 1)),
    "spannung_l1": ("Spannung L1 [V]", lambda d: _idx(d, "nrg", 0), lambda d: _f(_idx(d, "nrg", 0), 1)),
    "spannung_l2": ("Spannung L2 [V]", lambda d: _idx(d, "nrg", 1), lambda d: _f(_idx(d, "nrg", 1), 1)),
    "spannung_l3": ("Spannung L3 [V]", lambda d: _idx(d, "nrg", 2), lambda d: _f(_idx(d, "nrg", 2), 1)),
    "strom_l1": ("Strom L1 [A]", lambda d: _idx(d, "nrg", 4), lambda d: _f(_idx(d, "nrg", 4), 0.1)),
    "strom_l2": ("Strom L2 [A]", lambda d: _idx(d, "nrg", 5), lambda d: _f(_idx(d, "nrg", 5), 0.1)),
    "strom_l3": ("Strom L3 [A]", lambda d: _idx(d, "nrg", 6), lambda d: _f(_idx(d, "nrg", 6), 0.1)),
    "leistung_l1": ("Leistung L1 [W]", lambda d: _idx(d, "nrg", 7), lambda d: _f(_idx(d, "nrg", 7), 100)),
    "leistung_l2": ("Leistung L2 [W]", lambda d: _idx(d, "nrg", 8), lambda d: _f(_idx(d, "nrg", 8), 100)),
    "leistung_l3": ("Leistung L3 [W]", lambda d: _idx(d, "nrg", 9), lambda d: _f(_idx(d, "nrg", 9), 100)),
    "temperatur": ("Temperatur [°C]", lambda d: _idx(d, "tma", 0), lambda d: _f(d.get("tmp"), 1)),
    "fehler": ("Fehlercode (0 = kein Fehler)", lambda d: d.get("err"), lambda d: _f(d.get("err"), 1)),
}


def _f(x, factor):
    """Wert mal Faktor, None wenn das Gerät ihn nicht liefert."""
    try:
        return float(x) * factor
    except (TypeError, ValueError):
        return None


class GoePlugin(_HttpBase):
    """go-e Charger über die lokale API, v2 bevorzugt, ersatzweise v1."""

    type_id = "goe"
    label = "go-e Charger"
    description = ("go-eCharger (HOMEfix, HOME+, Gemini) über die lokale HTTP-API. In der go-e-App unter "
                   "Internet → Erweiterte Einstellungen „Lokale HTTP API v2“ aktivieren. Ältere Geräte nutzen API v1.")
    connection_fields = [
        Field("host", "IP-Adresse", required=True),
        Field("timeout", "Timeout (s)", "number", 5),
    ]
    variable_fields = [
        Field("value", "Wert", "select", "leistung", options=list(GOE_VALUES)),
        Field("key", "Eigener API-Schlüssel (optional)", help="Statt Wert direkt einen API-v2-Schlüssel lesen, z. B. nrg[11] oder cdi.value"),
    ]

    def connect(self):
        """API-Version erkennen: v2 muss in der App erst eingeschaltet werden."""
        host = self.params["host"].strip()
        self.base = (host if host.startswith("http") else f"http://{host}").rstrip("/")
        self.s = anon_session(self.params)
        try:
            doc = get_json(self.s, self.base + "/api/status", self.timeout)
            self.v2 = isinstance(doc, dict) and "car" in doc
        except Exception:
            self.v2 = False
        if not self.v2:
            doc = get_json(self.s, self.base + "/status", self.timeout)
            if not (isinstance(doc, dict) and "car" in doc):
                raise ConnectionError("Keine go-e-API gefunden (API v2 in der App aktivieren)")

    def _doc(self):
        return get_json(self.s, self.base + ("/api/status" if self.v2 else "/status"), self.timeout)

    def read(self, variables):
        """Entweder ein vordefinierter Wert (für v1 und v2 passend umgerechnet) oder ein eigener
        API-Schlüssel."""
        doc = self._doc()
        out = {}
        for v in variables:
            try:
                key = (v.get("key") or "").strip()
                if key:
                    val = extract(doc, key, "auto")
                else:
                    name = v.get("value") or "leistung"
                    if name not in GOE_VALUES:
                        raise ValueError(f"Unbekannter Wert {name}")
                    val = GOE_VALUES[name][1 if self.v2 else 2](doc)
                if val is None:
                    continue
                out[v["id"]] = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else val
            except Exception as e:
                out[v["id"]] = e
        return out

    def browse(self):
        doc = self._doc()
        items = []
        for name, (label, f2, f1) in GOE_VALUES.items():
            try:
                val = (f2 if self.v2 else f1)(doc)
            except Exception:
                val = None
            if val is not None:
                items.append({"name": name, "label": label, "info": str(val)[:40], "params": {"value": name}})
        return items

    def info(self):
        return {"api": "v2" if self.v2 else "v1"}
