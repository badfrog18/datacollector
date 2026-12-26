# Verlauf und Ansichten

![Verlauf](../img/history.png)

## Verlauf

Reiter **Verlauf**: Datenbank wählen, links bis zu 8 Variablen anhaken, Zeitraum wählen (1 h … 5 Jahre).

* Die Werte kommen direkt aus der gewählten Datenbank (InfluxDB, SQL Server, MariaDB, PostgreSQL, TimescaleDB oder interne Datenbank) und werden auf ca. 1 Punkt pro Bildschirmpixel gemittelt – auch ein Jahr lädt flott.
* **Zoom:** Bereich mit der Maus aufziehen, Doppelklick = zurück. Beim Überfahren zeigt ein Feld Zeit und Werte.
* **Lücken:** Zeiten ohne Wert (z. B. bei *nur bei Änderung*) werden überbrückt. Mit *Lücke ab 15 min / 1 h / 6 h zeigen* wird die Linie bei längeren Pausen unterbrochen – so sieht man Ausfälle.
* *Jede Variable eigenes Diagramm* (Standard) oder alle in einem.
* **CSV** exportiert die angezeigten Daten; *Auto-Aktualisierung* lädt alle 15 s neu.
* **Variablenliste:** lange Namen werden vollständig angezeigt (Umbruch an `_` und `.`, voller Name als Tooltip). Variablen mit gemeinsamem Präfix (Teil vor dem letzten Punkt, z. B. DB-Name) stehen unter einer Zwischenüberschrift. Verbindungen und Präfix-Gruppen lassen sich auf- und zuklappen (*Alle aufklappen*/*Alle zuklappen*), die Seitenleiste an der unteren rechten Ecke breiter ziehen; beides merkt sich der Browser.
* **Einheit:** Y-Achse, Legende und Tooltip zeigen die [Einheit der Variable](writing.md#einheit-je-variable).
* **Darstellung „Verbrauch je …“** zeigt Zählerstände als Balken, siehe [Zähler](meters.md).

## Voreingestellte Ansichten (für Betrachter)

Im Reiter **Verlauf** Datenbank und Variablen wählen und **Als Ansicht speichern …**: Name, Standard-Zeitraum, Darstellung (Kurve oder Verbrauch je …), ein oder mehrere Diagramme. Freigabe *für alle Betrachter* oder nur für ausgewählte. Über *– Ansicht laden –* lässt sich eine Ansicht öffnen, ändern oder löschen.

Betrachter melden sich im Browser an und landen auf **`/ansicht`**: links die freigegebenen Ansichten, rechts die Diagramme. Sie können nur den **Zeitraum** ändern (Schaltflächen, *Von/bis*, Zoom), Auto-Aktualisierung einschalten und CSV laden. Variablen, Verbindungen und Einstellungen sehen sie nicht; der Server liefert ihnen nur die Daten der freigegebenen Ansichten.

Direktlink auf eine Ansicht: `http://<server>:8090/ansicht#<Nr>`.

![Betrachter-Seite](../img/viewer.png)
