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
* Vergleiche `< <= > >= == !=` ergeben 1 oder 0.
* Funktionen: `min(…)`, `max(…)`, `avg(…)`, `abs(x)`, `round(x[, stellen])`, `sqrt(x)`, `floor(x)`, `ceil(x)`, `if(bedingung, dann, sonst)` (wertet nur den gewählten Zweig aus), `default(x, ersatz)`.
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
