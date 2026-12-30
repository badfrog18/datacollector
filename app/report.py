"""Verbrauchsberichte: Tag/Woche/Monat/Jahr als CSV und PDF, zum Herunterladen oder zeitgesteuert per Benachrichtigung.

Ein Bericht ist eine Liste von Variablen aus einer Datenbank (Ziel mit Verlauf):
* Zähler (Variable mit Zähler-Einstellung): Verbrauch je Zeile aus dem bereinigten Stand (wie Verlauf -> Verbrauch),
  dazu Summe und Zählerstand am Anfang/Ende.
* andere Zahlen: Ø (Mittel der Stundenmittel), Min und Max je Zeile.
Zeilen: Tag = Stunden, Woche/Monat = Tage, Jahr = Monate. Grenzen in Ortszeit.

Zeitplan: nach Ende eines Zeitraums zur eingestellten Stunde (Tag: täglich, Woche: montags, Monat: am 1.,
Jahr: am 1.1.) geht der Bericht für den abgelaufenen Zeitraum an die gewählten Kanäle (E-Mail mit Anhang;
Kanäle ohne Anhänge bekommen nur die Zusammenfassung). Fehlschläge werden mit wachsendem Abstand wiederholt.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import uuid
from datetime import date, datetime, timedelta

from . import meter as meter_mod
from . import store

log = logging.getLogger(__name__)

KINDS = ("tag", "woche", "monat", "jahr")
ROWS = {"tag": "stunde", "woche": "tag", "monat": "tag", "jahr": "monat"}
FORMATS = ("pdf", "csv")
MAX_REPORTS = 50
MAX_ITEMS = 12
CHECK_S = 60
RETRY_S = (900, 3600, 6 * 3600)      # 15 min, 1 h, danach alle 6 h
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

_lock = threading.Lock()              # Zustand und Senden
_thread: threading.Thread | None = None
_stop = threading.Event()


class ReportError(Exception):
    """Bericht nicht möglich; der Text wird angezeigt."""

    pass


# ---------------------------------------------------------------- Einstellungen
def get_reports() -> list[dict]:
    return list((store.get_setting("reports", {}) or {}).get("items", []))


def save_reports(items: list[dict]):
    store.set_setting("reports", {"items": items})


def get_report(rid: str) -> dict | None:
    return next((r for r in get_reports() if r.get("id") == rid), None)


def _state_all() -> dict:
    """Versandstand aller Berichte."""
    return dict(store.get_setting("report_state", {}) or {})


def state(rid: str) -> dict:
    """Versandstand eines Berichts: zuletzt gesendet, Fehler, nächster Versuch."""
    return dict(_state_all().get(rid) or {})


def _set_state(rid: str, **kw):
    """Versandstand ergänzen; None löscht ein Feld."""
    with _lock:
        st = _state_all()
        cur = dict(st.get(rid) or {})
        cur.update(kw)
        st[rid] = {k: v for k, v in cur.items() if v is not None}
        store.set_setting("report_state", st)


def _drop_state(rid: str):
    """Versandstand eines gelöschten Berichts entfernen."""
    with _lock:
        st = _state_all()
        if st.pop(rid, None) is not None:
            store.set_setting("report_state", st)


def clean(r: dict, var_ids: set[int], target_ids: set[int], channel_ids: set[str], lang_codes: set[str]) -> dict:
    """Eingabe prüfen und normieren. ValueError mit deutscher Meldung bei Fehlern."""
    name = str(r.get("name") or "").strip()
    if not name or len(name) > 100:
        raise ValueError("Name eingeben (höchstens 100 Zeichen)")
    try:
        target = int(r.get("target"))
    except (TypeError, ValueError):
        raise ValueError("Datenbank wählen")
    if target not in target_ids:
        raise ValueError("Datenbank nicht gefunden oder ohne Verlauf")
    items = []
    for x in r.get("items") or []:
        try:
            vid = int(x)
        except (TypeError, ValueError):
            continue
        if vid in var_ids and vid not in items:
            items.append(vid)
    if not items:
        raise ValueError("Mindestens eine Variable wählen")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"Höchstens {MAX_ITEMS} Variablen je Bericht")
    kind = r.get("kind") or "monat"
    if kind not in KINDS:
        raise ValueError("Unbekannter Zeitraum")
    formats = [f for f in FORMATS if f in (r.get("formats") or [])]
    if not formats:
        raise ValueError("Mindestens ein Format (PDF oder CSV) wählen")
    try:
        hour = int(r.get("hour", 6))
    except (TypeError, ValueError):
        hour = 6
    if not 0 <= hour <= 23:
        raise ValueError("Uhrzeit 0 bis 23")
    chans = [str(c) for c in (r.get("channels") or []) if str(c) in channel_ids][:20]
    lang = str(r.get("lang") or "")
    if lang and lang not in lang_codes:
        raise ValueError("Unbekannte Sprache")
    rid = str(r.get("id") or "")
    if not re.fullmatch(r"[0-9a-f]{8}", rid):
        rid = uuid.uuid4().hex[:8]
    return {"id": rid, "name": name, "enabled": bool(r.get("enabled", True)), "target": target, "items": items,
            "kind": kind, "send": bool(r.get("send")), "hour": hour, "formats": formats, "channels": chans, "lang": lang}


def upsert(rep: dict):
    """Bericht speichern. Zeitplan neu geändert -> erst Zeiträume, deren Sendezeit danach liegt (kein Nachsenden)."""
    reps = get_reports()
    old = next((r for r in reps if r["id"] == rep["id"]), None)
    if old is None and len(reps) >= MAX_REPORTS:
        raise ValueError(f"Höchstens {MAX_REPORTS} Berichte")
    sched = lambda r: (r.get("enabled"), r.get("send"), r.get("kind"), r.get("hour"))  # noqa: E731
    save_reports([r for r in reps if r["id"] != rep["id"]] + [rep])
    if old is None or sched(old) != sched(rep):
        _set_state(rep["id"], armed=time.time(), retry_at=None, tries=None)


def delete(rid: str):
    save_reports([r for r in get_reports() if r["id"] != rid])
    _drop_state(rid)


# ---------------------------------------------------------------- Zeiträume
def period(kind: str, day: date) -> tuple[datetime, datetime]:
    """Zeitraum (Ortszeit), der den Tag enthält: [anfang, ende)."""
    d = datetime(day.year, day.month, day.day)
    if kind == "tag":
        return d, d + timedelta(days=1)
    if kind == "woche":
        a = d - timedelta(days=d.weekday())
        return a, a + timedelta(days=7)
    if kind == "monat":
        a = d.replace(day=1)
        return a, datetime(a.year + a.month // 12, a.month % 12 + 1, 1)
    if kind == "jahr":
        return datetime(d.year, 1, 1), datetime(d.year + 1, 1, 1)
    raise ValueError("Unbekannter Zeitraum")


def last_completed(kind: str, now: float | None = None) -> tuple[datetime, datetime]:
    """Der zuletzt abgeschlossene Zeitraum."""
    cur_start, _ = period(kind, datetime.fromtimestamp(time.time() if now is None else now).date())
    return period(kind, (cur_start - timedelta(days=1)).date())


def period_key(kind: str, start: datetime) -> str:
    """Kennung eines Zeitraums. Daran erkennt der Versand, was schon gesendet ist."""
    return f"{kind}:{start:%Y-%m-%d}"


def send_time(rep: dict, now: float | None = None) -> tuple[float, datetime, datetime]:
    """-> (Sendezeit für den zuletzt abgeschlossenen Zeitraum, dessen Anfang, Ende)."""
    a, b = last_completed(rep["kind"], now)
    return b.timestamp() + int(rep.get("hour", 6)) * 3600, a, b


def due(rep: dict, st: dict, now: float | None = None) -> tuple[datetime, datetime] | None:
    """Fälliger Zeitraum (Beginn, Ende) oder None: noch nicht so weit, schon gesendet oder Pause nach einem
    Fehler."""
    if not (rep.get("enabled") and rep.get("send")):
        return None
    now = time.time() if now is None else now
    t_send, a, b = send_time(rep, now)
    if now < t_send or t_send < float(st.get("armed") or 0):
        return None
    key = period_key(rep["kind"], a)
    if st.get("sent") == key:
        return None
    if st.get("fail_key") == key and now < float(st.get("retry_at") or 0):
        return None
    return a, b


# ---------------------------------------------------------------- Daten
def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _var_index() -> dict[int, dict]:
    """Alle Variablen nach ID mit dem, was der Bericht braucht."""
    out = {}
    for c in store.list_connections():
        for v in store.list_variables(c["id"]):
            out[v["id"]] = {"id": v["id"], "name": v["name"], "connection": c["name"],
                            "measurement": v.get("measurement") or c.get("measurement") or c["name"],
                            "meter": v.get("meter") if meter_mod.active(v.get("meter")) else None,
                            "unit": str(v.get("unit") or ((v.get("meter") or {}).get("unit") if meter_mod.active(v.get("meter")) else "") or "")}
    return out


def build(rep: dict, start: datetime, end: datetime, now: float | None = None, target_types=None,
          deadline: float | None = None) -> dict:
    """Daten des Berichts: Spalten, Zeilen und Zusammenfassung (Zahlen unformatiert)."""
    from .targets import TARGET_TYPES
    target_types = target_types or TARGET_TYPES
    now = time.time() if now is None else now
    t = store.get_target(int(rep["target"]))
    if not t or t["type"] not in target_types or not target_types[t["type"]].supports_history:
        raise ReportError("Datenbank nicht gefunden oder ohne Verlauf")
    vars_ = _var_index()
    items = [vars_[v] for v in rep["items"] if v in vars_]
    if not items:
        raise ReportError("Die Variablen des Berichts gibt es nicht mehr")
    s, e = start.timestamp(), end.timestamp()
    rowp = ROWS[rep["kind"]]
    rows = meter_mod.bounds(s, e, rowp)
    while len(rows) > 1 and rows[-1] > e:
        rows.pop()
    if len(rows) < 2 or rows[-1] < e:
        rows.append(e)
    groups: dict[tuple, list[dict]] = {}
    for it in items:
        groups.setdefault((it["connection"], it["measurement"]), []).append(it)
    tgt = target_types[t["type"]](t["params"])
    tgt.deadline = deadline   # Gesamtfrist beim Abruf über die Oberfläche; der Zeitplan darf länger rechnen
    res: dict[int, dict] = {}
    try:
        for (conn, meas), its in groups.items():
            if deadline is not None and time.monotonic() > deadline:
                raise ReportError("Bericht dauert zu lange (Gesamtfrist 60 s) – weniger Variablen oder kürzeren Zeitraum wählen")
            meters = [i for i in its if i["meter"]]
            values = [i for i in its if not i["meter"]]
            if meters:
                q0 = s - (7 * 86400 if rowp != "stunde" else 86400)    # Stand vor dem Zeitraum
                data = tgt.history(meas, conn, [i["name"] for i in meters], q0, min(e, now + 60),
                                   meter_mod.bucket_for(rowp, q0, e), "max")
                for i in meters:
                    bars = meter_mod.consumption(data.get(i["name"], []), rows, now)
                    vals = [b[2] for b in bars]
                    known = [v for v in vals if v is not None]
                    readings = [b[3] for b in bars if b[3] is not None], [b[4] for b in bars if b[4] is not None]
                    res[i["id"]] = {"rows": vals, "total": round(sum(known), 6) if known else None,
                                    "first": readings[0][0] if readings[0] else None,
                                    "last": readings[1][-1] if readings[1] else None}
            if values:
                names = [i["name"] for i in values]
                q1 = min(e, now + 60)
                agg = {a: tgt.history(meas, conn, names, s, q1, 3600, a) for a in ("mean", "min", "max")}
                for i in values:
                    per = {a: [(p[0] / 1000, _num(p[1])) for p in agg[a].get(i["name"], []) if p and _num(p[1]) is not None]
                           for a in agg}
                    rr = []
                    for a, b in zip(rows, rows[1:]):
                        sel = {k: [v for ts, v in pts if a <= ts < b] for k, pts in per.items()}
                        rr.append((sum(sel["mean"]) / len(sel["mean"]) if sel["mean"] else None,
                                   min(sel["min"]) if sel["min"] else None, max(sel["max"]) if sel["max"] else None))
                    inside = {k: [v for ts, v in pts if s <= ts < e] for k, pts in per.items()}
                    allm, alln, allx = inside["mean"], inside["min"], inside["max"]
                    res[i["id"]] = {"rows": rr, "mean": sum(allm) / len(allm) if allm else None,
                                    "min": min(alln) if alln else None, "max": max(allx) if allx else None}
    except ReportError:
        raise
    except Exception as ex:
        raise ReportError(f"{type(ex).__name__}: {str(ex).splitlines()[0] if str(ex) else ''}"[:300])
    finally:
        try:
            tgt.close()
        except Exception:
            pass
    return {"name": rep["name"], "kind": rep["kind"], "start": s, "end": e, "rows": rows, "target": t["name"],
            "partial": e > now, "items": [{**i, **res.get(i["id"], {})} for i in items], "created": now}


# ---------------------------------------------------------------- Formatieren
def _tr(lang):
    from .i18n import tr
    return lambda text, *a: tr(text, lang).format(*a) if a else tr(text, lang)


def _decimal_comma(lang: str) -> bool:
    """Dezimalkomma in allen Sprachen außer Englisch."""
    return (lang or "de").split("-")[0] not in ("en",)


def fmt_num(v, lang: str, digits: int = 3) -> str:
    """Zahl für den Bericht, ohne überflüssige Nullen am Ende; None ergibt eine leere Zelle."""
    if v is None:
        return ""
    s = f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{v:.0f}"
    if s in ("-0", ""):
        s = "0"
    return s.replace(".", ",") if _decimal_comma(lang) else s


def _fmt_day(d: datetime, lang: str) -> str:
    """Datum in der Schreibweise der Sprache."""
    return f"{d:%Y-%m-%d}" if (lang or "de").startswith("en") else f"{d:%d.%m.%Y}"


def row_label(ts: float, kind: str, lang: str) -> str:
    """Beschriftung einer Zeile: Uhrzeit, Monat oder Tag, je nach Berichtsart."""
    d = datetime.fromtimestamp(ts)
    if ROWS[kind] == "stunde":
        return f"{d:%H:%M}"
    if ROWS[kind] == "monat":
        return f"{d:%Y-%m}"
    return _fmt_day(d, lang)


def period_label(data: dict, lang: str) -> str:
    """Zeitraum für die Überschrift. Das Ende ist exklusiv, daher eine Sekunde abziehen."""
    a = datetime.fromtimestamp(data["start"])
    b = datetime.fromtimestamp(data["end"]) - timedelta(seconds=1)
    if data["kind"] == "tag":
        return _fmt_day(a, lang)
    if data["kind"] == "monat":
        return f"{a:%Y-%m}"
    if data["kind"] == "jahr":
        return f"{a:%Y}"
    return f"{_fmt_day(a, lang)} – {_fmt_day(b, lang)}"


def _col_name(i: dict) -> str:
    """Eindeutiger Spaltenname; Variablennamen können sich zwischen Verbindungen wiederholen."""
    return f"{i['connection']}/{i['name']}"


def _unit(i: dict) -> str:
    """Einheit in eckigen Klammern, leer wenn es keine gibt."""
    return f" [{i['unit']}]" if i.get("unit") else ""


def summary_lines(data: dict, lang: str) -> list[str]:
    """Kurzfassung für den Text der Benachrichtigung: Zähler mit Summe, andere mit Mittel, Min und Max."""
    t = _tr(lang)
    out = []
    for i in data["items"]:
        if i["meter"]:
            v = fmt_num(i.get("total"), lang) or "–"
            out.append(f"{_col_name(i)}: {v}{' ' + i['unit'] if i.get('unit') and i.get('total') is not None else ''}")
        else:
            out.append(f"{_col_name(i)}: {t('Ø')} {fmt_num(i.get('mean'), lang) or '–'}, "
                       f"{t('Min')} {fmt_num(i.get('min'), lang) or '–'}, {t('Max')} {fmt_num(i.get('max'), lang) or '–'}"
                       f"{' ' + i['unit'] if i.get('unit') else ''}")
    return out


def to_csv(data: dict, lang: str = "de") -> bytes:
    """Semikolon und Dezimalkomma (Excel in DE/AT/…), bei Englisch Komma und Dezimalpunkt. UTF-8 mit BOM."""
    t = _tr(lang)
    sep = ";" if _decimal_comma(lang) else ","
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=sep, lineterminator="\r\n")
    head = [t("Zeitraum")]
    for i in data["items"]:
        if i["meter"]:
            head.append(f"{_col_name(i)} {t('Verbrauch')}{_unit(i)}")
        else:
            head += [f"{_col_name(i)} {t(x)}{_unit(i)}" for x in ("Ø", "Min", "Max")]
    w.writerow([_safe(h) for h in head])
    rows = data["rows"]
    for n, a in enumerate(rows[:-1]):
        line = [row_label(a, data["kind"], lang)]
        for i in data["items"]:
            r = (i.get("rows") or [])[n] if n < len(i.get("rows") or []) else None
            if i["meter"]:
                line.append(fmt_num(r, lang))
            else:
                line += [fmt_num(x, lang) for x in (r or (None, None, None))]
        w.writerow(line)
    tot = [t("Summe") + " / " + t("Ø")]
    for i in data["items"]:
        if i["meter"]:
            tot.append(fmt_num(i.get("total"), lang))
        else:
            tot += [fmt_num(i.get(k), lang) for k in ("mean", "min", "max")]
    w.writerow(tot)
    return ("﻿" + buf.getvalue()).encode("utf-8")


def _safe(s: str) -> str:
    """Keine Formeln in Tabellenprogrammen (Namen kommen vom Benutzer)."""
    s = str(s)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _pdf_class():
    """PDF-Klasse mit Fußzeile. Steht in einer Funktion, damit fpdf erst beim ersten Bericht geladen wird."""
    from fpdf import FPDF

    class PDF(FPDF):
        footer_text = ""

        def footer(self):
            self.set_y(-12)
            self.set_font("dc", size=7)
            self.set_text_color(120)
            self.cell(0, 6, f"{self.footer_text}  ·  {self.page_no()}/{{nb}}", align="R")
    return PDF


def to_pdf(data: dict, lang: str = "de", version: str = "") -> bytes:
    """Bericht als PDF. Eigene Schriften, weil die eingebauten von fpdf nur Latin-1 können (kein Polnisch
    oder Tschechisch)."""
    from fpdf.fonts import FontFace
    t = _tr(lang)
    items = data["items"]
    ncols = 1 + sum(1 if i["meter"] else 1 for i in items)
    PDF = _pdf_class()
    pdf = PDF(orientation="L" if ncols > 7 else "P", format="A4")
    pdf.set_auto_page_break(True, 15)
    pdf.add_font("dc", "", os.path.join(FONT_DIR, "DejaVuSansCondensed.ttf"))
    pdf.add_font("dc", "B", os.path.join(FONT_DIR, "DejaVuSansCondensed-Bold.ttf"))
    pdf.footer_text = (f"Datencollector {version} · {socket.gethostname()} · "
                       f"{t('erstellt')} {_fmt_day(datetime.fromtimestamp(data['created']), lang)} "
                       f"{datetime.fromtimestamp(data['created']):%H:%M}")
    pdf.set_title(data["name"])
    pdf.set_creator("Datencollector")
    pdf.add_page()
    pdf.set_font("dc", "B", 16)
    pdf.cell(0, 9, data["name"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("dc", "", 10)
    kind_txt = {"tag": "Tagesbericht", "woche": "Wochenbericht", "monat": "Monatsbericht", "jahr": "Jahresbericht"}[data["kind"]]
    pdf.cell(0, 6, f"{t(kind_txt)} · {t('Zeitraum')}: {period_label(data, lang)} · {t('Datenbank')}: {data['target']}",
             new_x="LMARGIN", new_y="NEXT")
    if data.get("partial"):
        pdf.set_text_color(180, 90, 0)
        pdf.cell(0, 6, t("Zeitraum noch nicht abgeschlossen – Werte bis jetzt."), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)
    pdf.ln(3)
    head_style = FontFace(emphasis="BOLD", fill_color=(225, 232, 240))

    # Zusammenfassung
    pdf.set_font("dc", "B", 12)
    pdf.cell(0, 8, t("Zusammenfassung"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("dc", "", 9)
    with pdf.table(col_widths=(40, 16, 16, 16, 16), text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"),
                   headings_style=head_style, line_height=5.5, first_row_as_headings=True,
                   cell_fill_color=(244, 246, 249), cell_fill_mode="ROWS") as tb:
        tb.row([t("Variable"), t("Verbrauch") + " / " + t("Ø"), t("Min") + " / " + t("Stand Anfang"),
                t("Max") + " / " + t("Stand Ende"), t("Einheit")])
        for i in items:
            if i["meter"]:
                tb.row([_col_name(i), fmt_num(i.get("total"), lang) or "–", fmt_num(i.get("first"), lang) or "–",
                        fmt_num(i.get("last"), lang) or "–", i.get("unit") or ""])
            else:
                tb.row([_col_name(i), (t("Ø") + " " + fmt_num(i.get("mean"), lang)) if i.get("mean") is not None else "–",
                        fmt_num(i.get("min"), lang) or "–", fmt_num(i.get("max"), lang) or "–", i.get("unit") or ""])
    pdf.ln(4)

    # Balken je Zähler
    for i in [x for x in items if x["meter"]]:
        _bars(pdf, i, data, lang, t)

    # Einzelwerte
    if pdf.get_y() > pdf.h - 60:
        pdf.add_page()
    pdf.set_font("dc", "B", 12)
    pdf.cell(0, 8, t("Einzelwerte"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("dc", "", 8 if ncols > 5 else 9)
    head = [t("Zeitraum")] + [f"{_col_name(i)}\n{t('Verbrauch') if i['meter'] else t('Ø')}{_unit(i)}" for i in items]
    widths = (22,) + (30,) * len(items)
    with pdf.table(col_widths=widths, text_align=("LEFT",) + ("RIGHT",) * len(items), headings_style=head_style,
                   line_height=4.6, repeat_headings=1, cell_fill_color=(244, 246, 249), cell_fill_mode="ROWS") as tb:
        tb.row(head)
        for n, a in enumerate(data["rows"][:-1]):
            line = [row_label(a, data["kind"], lang)]
            for i in items:
                r = (i.get("rows") or [])[n] if n < len(i.get("rows") or []) else None
                line.append(fmt_num(r if i["meter"] else (r or (None,))[0], lang))
            tb.row(line)
        tb.row([t("Summe") + " / " + t("Ø")] + [fmt_num(i.get("total") if i["meter"] else i.get("mean"), lang) for i in items],
               style=FontFace(emphasis="BOLD"))
    pdf.set_creation_date(datetime.fromtimestamp(data["created"]).astimezone())
    return bytes(pdf.output())


def _bars(pdf, i, data, lang, t):
    """Balkendiagramm des Verbrauchs einer Variable, direkt mit PDF-Linien gezeichnet (ohne
    Grafikbibliothek)."""
    vals = [v if v is not None else 0.0 for v in (i.get("rows") or [])]
    if not vals:
        return
    h, top_pad = 38, 8
    if pdf.get_y() + h + top_pad + 10 > pdf.h - 15:
        pdf.add_page()
    pdf.set_font("dc", "B", 10)
    pdf.cell(0, 6, f"{_col_name(i)} – {t('Verbrauch')}{_unit(i)}", new_x="LMARGIN", new_y="NEXT")
    x0, y0 = pdf.l_margin + 12, pdf.get_y() + 2
    w = pdf.w - pdf.r_margin - x0
    vmax = max(vals) or 1.0
    pdf.set_draw_color(190)
    pdf.set_line_width(0.1)
    pdf.set_font("dc", "", 6)
    pdf.set_text_color(90)
    for k in range(5):                         # Gitter + Beschriftung
        yy = y0 + h - h * k / 4
        pdf.line(x0, yy, x0 + w, yy)
        pdf.set_xy(pdf.l_margin, yy - 2)
        pdf.cell(11, 4, fmt_num(vmax * k / 4, lang, 2 if vmax < 1 else 1 if vmax < 10 else 0), align="R")
    n = len(vals)
    bw = w / n
    pdf.set_fill_color(47, 111, 179)
    step = max(1, round(n / 12))
    for k, v in enumerate(vals):
        bh = h * v / vmax
        if bh > 0:
            pdf.rect(x0 + k * bw + bw * 0.12, y0 + h - bh, bw * 0.76, bh, style="F")
        if k % step == 0:
            lab = row_label(data["rows"][k], data["kind"], lang)
            if ROWS[data["kind"]] == "tag":
                lab = lab[:5] if not lang.startswith("en") else lab[5:]
            pdf.set_xy(x0 + k * bw - 4, y0 + h + 0.5)
            pdf.cell(bw + 8, 3.5, lab, align="C")
    pdf.set_text_color(0)
    pdf.set_fill_color(255)
    pdf.set_y(y0 + h + 7)


def filename(data: dict, fmt: str, lang: str) -> str:
    """Dateiname aus Berichtsname und Zeitraum, nur mit unbedenklichen Zeichen."""
    t = _tr(lang)
    a = datetime.fromtimestamp(data["start"])
    stamp = {"tag": f"{a:%Y-%m-%d}", "woche": f"{a:%G-W%V}", "monat": f"{a:%Y-%m}", "jahr": f"{a:%Y}"}[data["kind"]]
    base = re.sub(r"[^\w.-]+", "_", f"{t('Bericht')}_{data['name']}_{stamp}", flags=re.UNICODE).strip("_")
    return f"{base[:120]}.{fmt}"


def render(data: dict, fmt: str, lang: str, version: str = "") -> bytes:
    """Bericht im gewünschten Format erzeugen."""
    if fmt == "csv":
        return to_csv(data, lang)
    if fmt == "pdf":
        return to_pdf(data, lang, version)
    raise ReportError("Unbekanntes Format")


# ---------------------------------------------------------------- Senden
def report_lang(rep: dict) -> str:
    from . import notify
    return rep.get("lang") or notify.get_cfg().get("lang") or "de"


def send(rep: dict, start: datetime, end: datetime, version: str = "") -> dict:
    """Bericht erzeugen und an die Kanäle senden. -> {kanal: ergebnis}. ReportError bei Fehlern."""
    from . import notify
    lang = report_lang(rep)
    t = _tr(lang)
    chans = [c for c in notify.get_cfg()["channels"] if c.get("enabled", True)]
    if rep.get("channels"):
        chans = [c for c in chans if c.get("id") in rep["channels"]]
    if not chans:
        raise ReportError("Kein aktiver Benachrichtigungskanal für diesen Bericht")
    data = build(rep, start, end)
    tmp = tempfile.mkdtemp(prefix="dc-report-")
    try:
        os.chmod(tmp, 0o700)
        files = []
        for fmt in rep["formats"]:
            p = os.path.join(tmp, filename(data, fmt, lang))
            with open(p, "wb") as f:
                f.write(render(data, fmt, lang, version))
            files.append(p)
        title = f"📊 {t('Bericht')}: {rep['name']} ({period_label(data, lang)})"
        body = "\n".join([f"{t('Zeitraum')}: {period_label(data, lang)}", ""] + summary_lines(data, lang)
                         + ["", f"{t('Rechner')}: {socket.gethostname()}"])
        res = notify.send(chans, title, body, attach=files, translate=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not any(v == "ok" for v in res.values()):
        raise ReportError(t("Senden fehlgeschlagen") + ": " + "; ".join(f"{k}: {v}" for k, v in res.items()))
    return res


def run_due(now: float | None = None, version: str = ""):
    """Alle fälligen Berichte senden. Schlägt es fehl, folgt ein neuer Versuch mit wachsender Pause; ein
    Fehler hält die anderen Berichte nicht auf."""
    for rep in get_reports():
        st = state(rep["id"])
        p = due(rep, st, now)
        if not p:
            continue
        a, b = p
        key = period_key(rep["kind"], a)
        try:
            res = send(rep, a, b, version)
            log.info("Bericht %s (%s) gesendet: %s", rep["name"], key, res)
            _set_state(rep["id"], sent=key, sent_at=time.time(), result=res, error="", retry_at=0, tries=0, fail_key="")
        except Exception as e:
            tries = int(st.get("tries") or 0) if st.get("fail_key") == key else 0
            wait = RETRY_S[min(tries, len(RETRY_S) - 1)]
            msg = str(e)[:300] if isinstance(e, ReportError) else f"{type(e).__name__}: {e}"[:300]
            log.warning("Bericht %s (%s) nicht gesendet: %s – neuer Versuch in %d min", rep["name"], key, msg, wait // 60)
            _set_state(rep["id"], error=msg, error_at=time.time(), retry_at=time.time() + wait, tries=tries + 1, fail_key=key)


def _loop(version):
    while not _stop.wait(CHECK_S):
        try:
            run_due(version=version)
        except Exception as e:
            log.warning("Berichte: %s", e)


def start(version: str = ""):
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(version,), name="reports", daemon=True)
    _thread.start()


def stop():
    _stop.set()


def selftest() -> int:
    """Kleines PDF mit der eingebauten Schrift erzeugen (für den Selbsttest der EXE). -> Größe in Byte."""
    now = time.time()
    a, b = period("tag", date.today())
    rows = meter_mod.bounds(a.timestamp(), b.timestamp(), "stunde")[:25]
    data = {"name": "Selbsttest äöü ł ř €", "kind": "tag", "start": a.timestamp(), "end": b.timestamp(), "rows": rows,
            "target": "-", "partial": False, "created": now,
            "items": [{"id": 1, "name": "E", "connection": "Z", "unit": "kWh", "meter": {"kind": "strom_bezug"},
                       "rows": [1.0] * (len(rows) - 1), "total": float(len(rows) - 1), "first": 0.0, "last": 24.0}]}
    return len(to_pdf(data, "de"))
