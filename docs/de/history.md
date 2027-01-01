# Verlauf und Ansichten

![Verlauf](../img/history.png)

## Verlauf

Reiter **Verlauf**: Datenbank wählen, links bis zu 8 Variablen anhaken, Zeitraum wählen (1 h … 5 Jahre).

* Die Werte kommen direkt aus der gewählten Datenbank (InfluxDB, SQL Server, MariaDB, PostgreSQL, TimescaleDB oder interne Datenbank) und werden auf ca. 1 Punkt pro Bildschirmpixel gemittelt – auch ein Jahr lädt flott.
* **Zoom:** Bereich mit der Maus aufziehen, Doppelklick = zurück. Beim Überfahren zeigt ein Feld Zeit und Werte.
* **Lücken:** *Lücken automatisch zeigen* (Vorgabe) richtet sich nach dem Takt jeder Variable: Die Linie wird unterbrochen, wenn drei Abfragen fehlen, frühestens nach 5 s. Bei *nur bei Änderung* zusätzlich frühestens nach dem doppelten Wert von *Spätestens schreiben*. Ohne festen Takt bleibt die Linie verbunden: *nur bei Änderung* ohne Pflicht-Schreiben, *Aufzeichnen nur wenn*, MQTT *nur neue Nachrichten*, KNX *nur neue Telegramme*.
  * Alternativ *Werte immer verbinden* oder *Lücke ab 1 min / 15 min / 1 h / 6 h zeigen*. Auch diese richten sich nach dem Takt: Seltener abgefragte Variablen zeigen erst dann eine Lücke, wenn wirklich ein Wert fehlt. Ohne festen Takt frühestens ab 15 min. Der Browser merkt sich die Wahl.
  * Bei langen Zeiträumen wird eine Lücke erst ab zwei Rasterschritten sichtbar, dann hineinzoomen. Bei [verdichteten](retention.md) alten Werten zählt deren Abstand nicht als Lücke.
  * Ob das Gerät oder die Datenbank ausgefallen war, zeigt der [Verbindungsstatus](writing.md#verbindungsstatus-aufzeichnen).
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
