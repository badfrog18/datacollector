# Verbrauchsberichte

Reiter **Berichte**: Tages-, Wochen-, Monats- oder Jahresbericht aus einer Datenbank mit Verlauf (InfluxDB oder SQL) als **PDF** und/oder **CSV** – herunterladen oder zeitgesteuert per Benachrichtigung verschicken.

## Inhalt

* **Zähler-Variablen** (⚡): Verbrauch je Stunde/Tag/Monat aus dem bereinigten Zählerstand (wie *Verlauf → Verbrauch je …*), Summe sowie Zählerstand am Anfang und Ende.
* **Andere Variablen:** Ø (Mittel der Stundenmittel), Minimum und Maximum.
* **PDF:** Zusammenfassung, Balkendiagramm je Zähler und Tabelle. Umlaute und alle 8 Sprachen (Schrift DejaVu liegt bei).
* **CSV:** Semikolon und Dezimalkomma (Englisch: Komma und Punkt), UTF-8 mit BOM für Excel.
* Zeitgrenzen in Ortszeit (`TZ`), auch bei Zeitumstellung (Tage mit 23/25 Stunden).
* Höchstens 12 Variablen je Bericht, 50 Berichte.

## Herunterladen

Für den **letzten abgeschlossenen**, den **laufenden** oder einen frei gewählten Zeitraum („mit Datum“: der Zeitraum, der diesen Tag enthält). Admin und Bearbeiter; aus dem Dialog auch als Vorschau, ohne zu speichern.

## Zeitgesteuert senden

Nur Admin. Nach Ende des Zeitraums zur eingestellten Stunde (täglich, montags, am 1. des Monats bzw. am 1. Januar) an alle oder ausgewählte [Benachrichtigungskanäle](notifications.md):

* E-Mail, Telegram, ntfy, Pushover und Discord bekommen PDF/CSV als **Anhang**, andere Kanäle nur die Zusammenfassung im Text.
* Sprache wählbar (Standard: Sprache der Meldungen).
* Neu angelegte oder geänderte Zeitpläne senden keine alten Zeiträume nach.
* Fehlschläge (z. B. Datenbank nicht erreichbar) werden nach 15 min, 1 h und dann alle 6 h wiederholt, bis der nächste Zeitraum fällig ist. Fehler stehen in der Liste und im Protokoll.
* **Senden** schickt den Bericht sofort.

Export/Import der Konfiguration enthält die Berichte (Variablen über Verbindungs- und Variablennamen zugeordnet).
