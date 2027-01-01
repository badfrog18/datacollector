"""Verbindungstest in Stufen und Hilfen für die Diagnose-Seite.

Der Test prüft aus dem Container bzw. Dienst heraus nacheinander:
  1. Adresse auflösen (DNS)  2. Ping  3. Port (TCP) bzw. Schnittstelle (seriell)
  4. Protokoll-Verbindung (connect des Plugins)  5. Testwert lesen
und erklärt Fehler je Stufe (z. B. "No route to host" -> Gerät/VLAN/Firewall/Docker-Netz).
"""
from __future__ import annotations

import collections
import errno as _errno
import ipaddress
import logging
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import threading
import time

from . import eventlog

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
DNS_TIMEOUT_S = 5.0
TCP_TIMEOUT_S = 5.0
PING_COUNT, PING_TIMEOUT_S = 3, 1.0

# ---------------------------------------------------------------- Geheimnisse aus Meldungen entfernen
_RX_QUERY = re.compile(r"(?i)\b(password|passwd|pwd|pass|token|api[_-]?key|access[_-]?(?:token|key)|client_secret|secret|auth)=([^&\s'\"]+)")
_RX_USERINFO = re.compile(r"(://[^/\s:@]+):([^@/\s]+)@")
_RX_AUTH = re.compile(r"(?i)\b(bearer|basic|digest)\s+(?=[^\s'\"]*[0-9=._~+/-])[A-Za-z0-9+/=._~-]{12,}")
_RX_TOKEN = re.compile(r"\b(dct_|eyJ)[A-Za-z0-9_.-]{12,}")


def redact(text) -> str:
    """Passwörter/Tokens in URLs (z. B. Tasmota ?password=…) aus Fehlermeldungen entfernen."""
    if text is None:
        return text
    s = _RX_QUERY.sub(lambda m: f"{m.group(1)}=***", str(text))
    s = _RX_USERINFO.sub(r"\1:***@", s)
    return _RX_TOKEN.sub(r"\1***", _RX_AUTH.sub(r"\1 ***", s))


# ---------------------------------------------------------------- Fehler erklären
REFUSED = {_errno.ECONNREFUSED, 10061}
HOSTUNREACH = {getattr(_errno, "EHOSTUNREACH", 113), 113, 65, 10065}
NETUNREACH = {getattr(_errno, "ENETUNREACH", 101), 101, 51, 10051}
TIMEDOUT = {getattr(_errno, "ETIMEDOUT", 110), 110, 60, 10060}
RESET = {getattr(_errno, "ECONNRESET", 104), 104, 54, 10054, getattr(_errno, "EPIPE", 32), 10053}

HINTS = {
    "refused": "Das Gerät ist erreichbar, aber der Port ist geschlossen: Port falsch, Dienst am Gerät nicht aktiviert "
               "(z. B. Modbus TCP oder PUT/GET ausgeschaltet) oder das Gerät nimmt gerade keine Verbindung an.",
    "hostunreach": "Kein Weg zum Gerät (No route to host): Gerät aus oder nicht im Netz, IP-Adresse falsch, Gerät in "
                   "einem anderen VLAN/Subnetz ohne Route, oder eine Firewall blockt. Docker: Ist das Gerät vom "
                   "Server aus erreichbar? Mit eigenem Netz (macvlan/ipvlan, br0) erreicht der Container den "
                   "Server selbst nicht.",
    "netunreach": "Kein Netz zur Zieladresse: Der Container bzw. Rechner hat keine Route in dieses Netz "
                  "(Gateway, VLAN, Docker-Netzwerk prüfen).",
    "timeout": "Keine Antwort (Zeitüberschreitung): Gerät aus, IP-Adresse falsch, oder eine Firewall verwirft die "
               "Pakete. Bei UDP-Geräten auch: Gerät antwortet nicht an den Container (NAT/Docker-Netz).",
    "dns": "Name nicht auflösbar: Schreibweise prüfen oder die IP-Adresse eintragen. Im Container gilt dessen "
           "DNS-Server, lokale Namen (z. B. .fritz.box, .local) gehen dort oft nicht.",
    "reset": "Das Gerät hat die Verbindung abgebrochen: oft ist nur eine Verbindung gleichzeitig erlaubt "
             "(z. B. Modbus, KEBA) oder der Zugriff ist gesperrt.",
    "auth": "Anmeldung abgelehnt: Benutzer, Passwort bzw. Token prüfen und ob der Zugriff am Gerät freigegeben ist.",
    "tls": "TLS/Zertifikat-Problem: Port mit/ohne TLS verwechselt, oder das Zertifikat ist selbstsigniert bzw. passt "
           "nicht zum Namen.",
    "serial": "Schnittstelle nicht gefunden oder belegt: Gerät angesteckt? Docker: Gerät an den Container "
              "durchreichen (z. B. --device=/dev/ttyUSB0). Nur ein Programm kann die Schnittstelle gleichzeitig nutzen.",
    "protocol": "Port offen, aber das Gerät spricht nicht wie erwartet: Verbindungstyp, Rack/Slot, Unit-ID, "
                "Pfad oder Protokollversion prüfen.",
}


def _chain(e: BaseException):
    """Ausnahme samt aller verschachtelten Ursachen. Die eigentliche Ursache steckt bei requests, asyncua
    usw. oft tief innen."""
    seen, todo = set(), [e]
    while todo:
        x = todo.pop()
        if x is None or id(x) in seen or not isinstance(x, BaseException):
            continue
        seen.add(id(x))
        yield x
        todo += [x.__cause__, x.__context__, getattr(x, "reason", None)]
        todo += [a for a in getattr(x, "args", ()) if isinstance(a, BaseException)]


def classify(e: BaseException | str) -> str | None:
    """Fehlerart aus Exception bzw. Meldung: refused, hostunreach, netunreach, timeout, dns, reset, auth, tls, serial."""
    excs = list(_chain(e)) if isinstance(e, BaseException) else []
    text = " ".join(f"{type(x).__name__}: {x}" for x in excs).lower() if excs else str(e).lower()
    nums = {x.errno for x in excs if isinstance(x, OSError) and isinstance(x.errno, int)}
    nums |= {x.winerror for x in excs if isinstance(getattr(x, "winerror", None), int)}
    if any(isinstance(x, socket.gaierror) for x in excs) or any(t in text for t in (
            "name or service not known", "nodename nor servname", "getaddrinfo failed", "name does not resolve",
            "temporary failure in name resolution", "no address associated", "nameresolutionerror")):
        return "dns"
    if nums & HOSTUNREACH or "no route to host" in text or "host is unreachable" in text:
        return "hostunreach"
    if nums & NETUNREACH or "network is unreachable" in text:
        return "netunreach"
    if nums & REFUSED or "refused" in text or "verweigert" in text:
        return "refused"
    if nums & RESET or any(t in text for t in ("reset by peer", "broken pipe", "remotedisconnected",
                                                "connection aborted", "forcibly closed")):
        return "reset"
    if any(t in text for t in ("ssl", "certificate", "tls")):
        return "tls"
    if any(isinstance(x, PermissionError) for x in excs) or re.search(
            r"\b(401|403)\b|unauthori[sz]ed|forbidden|authenticat|bad user|access denied|login", text):
        return "auth"
    if nums & TIMEDOUT or any(isinstance(x, (TimeoutError, socket.timeout)) for x in excs) \
            or "timed out" in text or "timeout" in text or "keine antwort" in text:
        return "timeout"
    if "could not open port" in text or "/dev/tty" in text:
        return "serial"
    return None


def _err_text(e: BaseException) -> str:
    """Fehlertext für die Anzeige: mit Typ, Zugangsdaten maskiert, gekürzt."""
    msg = str(e).strip()
    return redact(f"{type(e).__name__}: {msg}" if msg else type(e).__name__)[:500]


def _step(key, title, status, detail="", hint="", ms=None):
    """Ein Schritt des Verbindungstests in der Form, die die Oberfläche erwartet."""
    return {"key": key, "title": title, "status": status, "detail": redact(detail), "hint": hint,
            "ms": round(ms, 1) if ms is not None else None}


def _fail_step(key, title, e, t0, default_hint=""):
    """Fehlgeschlagener Schritt mit Hinweis passend zur Fehlerart."""
    kind = classify(e)
    return _step(key, title, FAIL, _err_text(e), HINTS.get(kind, default_hint), (time.monotonic() - t0) * 1000)


# ---------------------------------------------------------------- Netzwerkstufen
def _resolve(host: str):
    """[(familie, ip)] – getaddrinfo hat kein Timeout, deshalb in einem Hilfsthread."""
    box = {}

    def run():
        """Eigener Thread, weil getaddrinfo keine Zeitgrenze kennt."""
        try:
            box["r"] = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=run, name="dns", daemon=True)
    t.start()
    t.join(DNS_TIMEOUT_S)
    if t.is_alive():
        raise TimeoutError(f"DNS-Anfrage länger als {DNS_TIMEOUT_S:.0f} s")
    if "e" in box:
        raise box["e"]
    out = []
    for fam, _, _, _, sa in box["r"]:
        if (fam, sa[0]) not in out:
            out.append((fam, sa[0]))
    out.sort(key=lambda x: x[0] != socket.AF_INET)  # IPv4 bevorzugen
    return out


def _source_ip(fam, ip, port) -> str | None:
    """Mit welcher eigenen Adresse der Container/Rechner das Ziel anspricht (kein Paket wird gesendet)."""
    s = socket.socket(fam, socket.SOCK_DGRAM)
    try:
        s.connect((ip, port or 9))
        return s.getsockname()[0]
    finally:
        s.close()


def _checksum(data: bytes) -> int:
    """Internet-Prüfsumme (RFC 1071) für das ICMP-Paket."""
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def _ping_socket(ip: str):
    """ICMP-Echo ohne Root (Linux: unprivilegiertes ICMP, ping_group_range). None = nicht erlaubt."""
    sock = None
    for kind in (socket.SOCK_DGRAM, socket.SOCK_RAW):
        try:
            sock = socket.socket(socket.AF_INET, kind, socket.IPPROTO_ICMP)
            break
        except (OSError, PermissionError):
            sock = None
    if sock is None:
        return None
    ident = os.getpid() & 0xFFFF
    times = []
    try:
        sock.settimeout(PING_TIMEOUT_S)
        for seq in range(1, PING_COUNT + 1):
            payload = b"datacollector-ping"
            hdr = struct.pack("!BBHHH", 8, 0, 0, ident, seq)
            pkt = struct.pack("!BBHHH", 8, 0, _checksum(hdr + payload), ident, seq) + payload
            t0 = time.monotonic()
            try:
                sock.sendto(pkt, (ip, 0))
                deadline = t0 + PING_TIMEOUT_S
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    sock.settimeout(left)
                    data, _ = sock.recvfrom(1024)
                    if data and data[0] >> 4 == 4:  # mit IP-Kopf (RAW bzw. macOS)
                        data = data[(data[0] & 0x0F) * 4:]
                    if len(data) >= 8:
                        typ, _, _, _, rseq = struct.unpack("!BBHHH", data[:8])
                        if typ == 0 and rseq == seq:
                            times.append((time.monotonic() - t0) * 1000)
                            break
            except socket.timeout:
                pass
            except OSError as e:
                return {"error": e, "sent": seq, "times": times}
        return {"sent": PING_COUNT, "times": times}
    finally:
        sock.close()


def _ping_cmd(ip: str):
    """Rückfall auf das System-ping (z. B. Windows). Nur mit geprüfter IP, ohne Shell."""
    exe = shutil.which("ping")
    if not exe:
        return None
    ipaddress.ip_address(ip)  # nur echte IP-Adressen an den Befehl geben
    win = platform.system() == "Windows"
    args = [exe, "-n" if win else "-c", "1", "-w" if win else "-W", "1000" if win else "1", ip]
    times = []
    for _ in range(PING_COUNT):
        t0 = time.monotonic()
        try:
            r = subprocess.run(args, capture_output=True, timeout=PING_TIMEOUT_S + 2, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode == 0:
            times.append((time.monotonic() - t0) * 1000)
    return {"sent": PING_COUNT, "times": times, "approx": True}


def _ping(ip: str):
    """Ping über einen Socket; fehlt dafür das Recht oder klappt er nicht, über das Ping-Programm des
    Systems."""
    if ":" in ip:  # IPv6: hier nicht unterstützt
        return None
    r = _ping_socket(ip)
    if r is None or (r.get("error") and not r["times"]):
        r2 = _ping_cmd(ip)
        if r2 is not None:
            return r2
    return r


def _tcp(ip: str, port: int):
    """Port prüfen: Verbindung auf- und gleich wieder abbauen."""
    s = socket.create_connection((ip, port), timeout=TCP_TIMEOUT_S)
    s.close()


# ---------------------------------------------------------------- Gesamttest
def run_test(conn: dict, variables: list[dict], running: bool = False) -> dict:
    """Verbindung in Stufen testen. variables = gespeicherte Variablen (für den Testwert)."""
    from . import store
    from .collector import read_once
    from .plugins import REGISTRY

    steps: list[dict] = []
    out = {"steps": steps, "values": {}, "info": {}, "ok": False}
    cls = REGISTRY.get(conn.get("type"))
    if cls is None:
        steps.append(_step("handshake", "Protokoll-Verbindung", FAIL, f"Unbekannter Verbindungstyp {conn.get('type')}"))
        return out
    plugin = cls(conn.get("params") or {})
    try:
        ep = plugin.endpoint()
    except Exception as e:  # noqa: BLE001 – kaputte Parameter dürfen den Test nicht abbrechen
        ep = None
        steps.append(_step("address", "Adresse", WARN, _err_text(e)))
    out["endpoint"] = ep
    fatal = False

    if ep and "serial" in ep:
        t0 = time.monotonic()
        dev = ep["serial"]
        if not dev:
            steps.append(_step("serial", "Schnittstelle", FAIL, "Keine Schnittstelle eingetragen", HINTS["serial"]))
            fatal = True
        elif os.name == "nt" or os.path.exists(dev):
            steps.append(_step("serial", "Schnittstelle", OK, dev, ms=(time.monotonic() - t0) * 1000))
        else:
            steps.append(_step("serial", "Schnittstelle", FAIL, f"{dev} gibt es nicht", HINTS["serial"]))
            fatal = True
    elif ep and ep.get("host"):
        host, port, proto = ep["host"], ep.get("port"), ep.get("transport") or "tcp"
        # 1. DNS
        t0 = time.monotonic()
        addrs = []
        try:
            literal = ipaddress.ip_address(host.strip("[]"))
            addrs = [(socket.AF_INET6 if literal.version == 6 else socket.AF_INET, str(literal))]
            steps.append(_step("dns", "Adresse auflösen (DNS)", OK, f"{host} (IP-Adresse, kein DNS nötig)"))
        except ValueError:
            try:
                addrs = _resolve(host)
                steps.append(_step("dns", "Adresse auflösen (DNS)", OK,
                                   f"{host} → {', '.join(a for _, a in addrs[:4])}", ms=(time.monotonic() - t0) * 1000))
            except Exception as e:  # noqa: BLE001
                steps.append(_fail_step("dns", "Adresse auflösen (DNS)", e, t0, HINTS["dns"]))
                fatal = True
        if addrs:
            fam, ip = addrs[0]
            out["ip"] = ip
            try:
                out["source_ip"] = _source_ip(fam, ip, port)
            except OSError as e:
                steps.append(_fail_step("route", "Route zum Gerät", e, time.monotonic(), HINTS["netunreach"]))
                fatal = True
            # 2. Ping (nur Hinweis: viele Geräte antworten nicht auf Ping)
            if not fatal:
                t0 = time.monotonic()
                pr = _ping(ip)
                if pr is None:
                    steps.append(_step("ping", "Ping", SKIP, "Ping ist hier nicht erlaubt (fehlende Rechte) – übersprungen"))
                elif pr["times"]:
                    tms = pr["times"]
                    steps.append(_step("ping", "Ping", OK, f"{len(tms)}/{pr['sent']} Antworten, Ø {sum(tms) / len(tms):.1f} ms",
                                       ms=sum(tms) / len(tms)))
                else:
                    e = pr.get("error")
                    kind = classify(e) if e else None
                    if kind in ("hostunreach", "netunreach"):
                        steps.append(_step("ping", "Ping", FAIL, _err_text(e), HINTS[kind]))
                    else:
                        steps.append(_step("ping", "Ping", WARN, f"0/{pr['sent']} Antworten",
                                           "Keine Antwort auf Ping. Viele Geräte und Firewalls beantworten keinen Ping – "
                                           "entscheidend ist der nächste Schritt."))
            # 3. Port
            if not fatal:
                if proto == "udp":
                    steps.append(_step("port", "Port", SKIP, f"UDP {port}: ohne Verbindungsaufbau, wird mit dem Protokoll geprüft"))
                elif not port:
                    steps.append(_step("port", "Port", SKIP, "Kein Port bekannt"))
                else:
                    t0 = time.monotonic()
                    try:
                        _tcp(ip, int(port))
                        steps.append(_step("port", "Port", OK, f"TCP {port} offen", ms=(time.monotonic() - t0) * 1000))
                    except Exception as e:  # noqa: BLE001
                        st = _fail_step("port", "Port", e, t0)
                        st["detail"] = f"TCP {port}: {st['detail']}"
                        steps.append(st)
                        fatal = True
                # Ping ging nicht, Port schon -> Ping-Hinweis entschärfen
                pst = next((s for s in steps if s["key"] == "ping"), None)
                if pst and pst["status"] == FAIL and not fatal:
                    pst["status"], pst["hint"] = WARN, ""
    elif ep is None:
        steps.append(_step("network", "Netzwerk", SKIP, "Kein einzelnes Ziel (z. B. Simulator, Routing/Multicast) – nur Protokolltest"))

    # 4. Protokoll + 5. Testwert
    if fatal:
        steps.append(_step("handshake", "Protokoll-Verbindung", SKIP, "übersprungen"))
        steps.append(_step("read", "Testwert lesen", SKIP, "übersprungen"))
        return out
    t0 = time.monotonic()
    try:
        plugin.connect()
    except Exception as e:  # noqa: BLE001
        port_ok = any(s["key"] == "port" and s["status"] == OK for s in steps)
        st = _fail_step("handshake", "Protokoll-Verbindung", e, t0, HINTS["protocol"] if port_ok else "")
        if running and classify(e) in ("reset", "refused", "timeout"):
            st["hint2"] = ("Die Verbindung läuft gerade im Collector. Manche Geräte erlauben nur einen Client – "
                           "zum Testen kurz stoppen.")
        steps.append(st)
        steps.append(_step("read", "Testwert lesen", SKIP, "übersprungen"))
        try:
            plugin.disconnect()
        except Exception:  # noqa: BLE001
            pass
        return out
    try:
        steps.append(_step("handshake", "Protokoll-Verbindung", OK, cls.label, ms=(time.monotonic() - t0) * 1000))
        try:
            out["info"] = {str(k): redact(v) for k, v in (plugin.info() or {}).items()}
        except Exception:  # noqa: BLE001
            out["info"] = {}
        active = [v for v in store.device_variables(variables) if v.get("enabled")]
        if not active:
            steps.append(_step("read", "Testwert lesen", SKIP, "Keine aktiven Variablen"))
            out["ok"] = True
            return out
        t0 = time.monotonic()
        try:
            values = read_once(plugin, variables)
        except Exception as e:  # noqa: BLE001
            steps.append(_fail_step("read", "Testwert lesen", e, t0, HINTS["protocol"]))
            return out
        for x in values.values():
            if x.get("error"):
                x["error"] = redact(x["error"])
        out["values"] = values
        good = [k for k, x in values.items() if "error" not in x]
        ms = (time.monotonic() - t0) * 1000
        if good:
            first = next(v for v in active if str(v["id"]) in good)
            val = values[str(first["id"])]["value"]
            detail = f"{len(good)}/{len(active)} Variablen OK, z. B. {first['name']} = {val!r}"[:300]
            steps.append(_step("read", "Testwert lesen", OK if len(good) == len(active) else WARN, detail, ms=ms))
            out["ok"] = True
        else:
            first_err = next(iter(values.values()))["error"]
            steps.append(_step("read", "Testwert lesen", FAIL, f"0/{len(active)} Variablen OK: {first_err}"[:500],
                               HINTS.get(classify(first_err), "Adresse/Datentyp der Variablen prüfen."), ms))
        return out
    finally:
        try:
            plugin.disconnect()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- Letzte Log-Meldungen
# Für log.warning(..., extra=IN_LOG): Verbindung oder Datenbank tragen den Fehler selbst ins dauerhafte Log ein.
IN_LOG = {"in_log": True}


class RingHandler(logging.Handler):
    """Merkt sich die letzten Warnungen/Fehler für die Diagnose-Seite (Geheimnisse entfernt)."""

    def __init__(self, size=200):
        super().__init__(level=logging.WARNING)
        self.buf: collections.deque = collections.deque(maxlen=size)

    def emit(self, record):
        """Meldung merken. Fehler werden verschluckt, das Protokollieren darf nie das Programm stören."""
        try:
            msg = record.getMessage()
            if "einrichtung" in msg.lower() or msg.startswith("====="):
                return  # Einrichtungscode-Hinweis nicht in der Oberfläche zeigen
            if record.exc_info and record.exc_info[1] is not None:
                msg += f" ({type(record.exc_info[1]).__name__}: {record.exc_info[1]})"
            msg = redact(msg)[:1000]
            self.buf.append({"ts": record.created, "level": record.levelname, "name": record.name, "msg": msg})
            # Nur eigene Meldungen: Bibliotheken (z. B. pymodbus) wiederholen bloß, was die Verbindung schon meldet
            own = record.name.split(".")[0] in ("app", "datacollector", "root")
            if own and not getattr(record, "in_log", False):   # in_log: steht schon im Log, siehe IN_LOG
                eventlog.LOG.event("programm", None, record.name, msg,
                                   level="error" if record.levelno >= logging.ERROR else "warn")
        except Exception:  # noqa: BLE001
            pass

    def items(self):
        return list(self.buf)


LOG = RingHandler()
STARTED = time.time()


def install_log_handler():
    """Ringpuffer ans Protokoll hängen (mehrfacher Aufruf schadet nicht)."""
    root = logging.getLogger()
    if LOG not in root.handlers:
        root.addHandler(LOG)


def system_info(version: str) -> dict:
    """Angaben zu System, Laufzeit und Speicherplatz für die Diagnose-Seite und die Metriken."""
    from .targets import buffer_dir
    info = {"version": version, "uptime_s": round(time.time() - STARTED), "python": platform.python_version(),
            "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "runtime": os.environ.get("DC_RUNTIME") or ("windows" if os.name == "nt" else "python"),
            "threads": threading.active_count()}
    try:
        du = shutil.disk_usage(buffer_dir())
        info.update(disk_free_mb=round(du.free / 1048576), disk_total_mb=round(du.total / 1048576))
    except OSError:
        pass
    return info
