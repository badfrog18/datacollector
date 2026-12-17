# Berechnet (Formel)

Formel-Variablen rechnen aus den aktuellen Werten anderer Verbindungen einen neuen Wert, z. B. Eigenverbrauch, Summen über drei Phasen oder Wirkungsgrade. Das Ergebnis läuft wie jede andere Variable durch Faktor/Offset, Schreibmodus, Zähler, Alarme und in die Datenbanken.

Verbindung vom Typ **Berechnet (Formel)** anlegen, dann je Variable eine Formel eintragen. Die Syntax wird beim Speichern geprüft (auch bei Mehrfachänderung und CSV-Import).

## Beispiele

| Zweck | Formel |
|---|---|
| Eigenverbrauch | `max(0, [Fronius/PAC] - [Zähler/Einspeisung])` |
| Summe dreier Phasen | `[Zähler/P_L1] + [Zähler/P_L2] + [Zähler/P_L3]` |
| Mittelwert | `avg(T_Vorlauf, T_Ruecklauf)` |
| Grenzwert als 1/0 | `if([Speicher/SOC] < 20, 1, 0)` |
| Fehlender Wert ersetzen | `default([Wallbox/Leistung], 0) + [Haus/Leistung]` |

## Syntax

* Zahlen `12`, `3.5`, `1e3`; Operatoren `+ - * / % ^` (Potenz), Klammern.
* Vergleiche `< <= > >= == !=` ergeben 1 oder 0. Texte in Anführungszeichen (`"printing"` oder `'printing'`) gibt es nur für Vergleiche (`==`, `!=`, auch mit Text-Variablen), z. B. `if(status == "printing", 1, 0)`.
* Funktionen: `min(…)`, `max(…)`, `avg(…)`, `abs(x)`, `round(x[, stellen])`, `sqrt(x)`, `floor(x)`, `ceil(x)`, `if(bedingung, dann, sonst)` (wertet nur den gewählten Zweig aus), `default(x, ersatz)`.
* Logik: `and(a, b, …)`, `or(a, b, …)`, `not(x)` ergeben 1 oder 0; `and`/`or` werten nur so weit aus, wie nötig (wie `if`). Beispiel: `and(status == "printing", [Drucker/Düse] > 200)`.
* Zeitbezug: `integral(x)` summiert x · Stunden (Trapez), z. B. `integral([Fronius/PAC]) / 1000` = kWh aus der Leistung. `delta(x)` ist die Änderung seit dem letzten Zyklus, `delta(x, 3600)` über die letzten 3600 s. `mean(x, 900)` ist der zeitgewichtete Mittelwert der letzten 900 s. Das Zeitfenster ist eine feste Zahl in Sekunden (1 s bis 31 Tage). Höchstens 8 Zeitfunktionen je Formel.
* Der Zustand von `integral`/`delta`/`mean` wird je Variable gesichert (alle 60 s und beim Stoppen) und übersteht Neustarts und Wiederherstellen. Ändert man nur den Rest der Formel, läuft die Summe weiter; ändert sich das Argument von `integral()`, beginnt sie bei 0.
* Pausen länger als **Max. Lücke für integral/delta/mean (s)** (Standard 300) werden nicht überbrückt. Fehlt der Eingangswert, bleibt die Summe stehen, `mean()` rechnet mit den vorhandenen Werten, `delta()` liefert keinen Wert.
* Zeitfunktionen sammeln nur Werte, wenn sie ausgewertet werden: besser `integral(if(bedingung, x, 0))` als `if(bedingung, integral(x), …)`. Für Tages-/Monatsverbrauch die Variable als Zähler markieren.
* Variablen als bloßer Name (`PV_Leistung`) oder in eckigen Klammern: `[Variable]` bzw. `[Verbindung/Variable]`. Die Form mit Verbindung ist nötig, wenn der Variablenname in mehreren Verbindungen vorkommt, und bei Namen mit Leerzeichen.
* Eingangswerte sind die angezeigten Werte, also nach Faktor/Offset und Zähler-Bereinigung.
* Formeln derselben Verbindung dürfen aufeinander aufbauen; die Reihenfolge ist egal, Zirkelbezüge werden erkannt.
* Höchstens 1000 Zeichen je Formel. Die Formel wird nie als Programmcode ausgeführt (eigener Parser, kein `eval`).

## Wann wird nichts geschrieben?

Fehlt ein Eingangswert, ist er älter als **Max. Alter der Eingangswerte (s)** (Standard 120 s, 0 = unbegrenzt), keine Zahl, oder wird durch 0 geteilt, schreibt die Variable in diesem Zyklus nichts. Der Grund steht beim Wert in der Liste. Mit `default(x, ersatz)` lässt sich stattdessen ein Ersatzwert verwenden.

## Einstellungen

<!-- AUTO:conn:formula -->
**Berechnet (Formel)** – Berechnet Variablen aus Werten anderer Verbindungen, z. B. Eigenverbrauch = PV − Einspeisung. Fehlt ein Wert, ist er veraltet oder wird durch 0 geteilt, wird nichts geschrieben.

*Einstellungen der Verbindung*

| Feld | Standard | Hinweis |
|---|---|---|
| Max. Alter der Eingangswerte (s) | `120` | Ältere Werte gelten als fehlend (z. B. Gerät offline). 0 = unbegrenzt |
| Max. Lücke für integral/delta/mean (s) | `300` | Längere Pausen zwischen zwei Werten (Ausfall, Neustart) werden nicht überbrückt. 0 = unbegrenzt |

*Einstellungen je Variable*

| Feld | Standard | Hinweis |
|---|---|---|
| Formel (Pflichtfeld) |  | z. B. max(0, [Fronius/PAC] - [Zähler/Einspeisung]). Variablen als Name oder [Verbindung/Variable]; + - * / % ^ ( ), Vergleiche, min max avg abs round sqrt floor ceil, if(b, x, y), default(x, ersatz) für fehlende Werte oder Division durch 0. Zeitbezug: integral(x) = x · Stunden (W -> Wh), delta(x) bzw. delta(x, sekunden), mean(x, sekunden) |
<!-- /AUTO -->
