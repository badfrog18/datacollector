# FAQ und Fehlerbehebung

**Ich komme nicht mehr in die Oberfläche (Passwort vergessen).**
Siehe [Notfall-Zugang](users.md#notfall-zugang-und-passwort-vergessen).

**Wo finde ich den Einrichtungscode?**
Im Log (Zeile `ERSTEINRICHTUNG`) und in `EINRICHTUNGSCODE.txt` im Datenordner.

**Nach dem Update sieht die Oberfläche komisch aus.**
Mit Strg+F5 neu laden (Browser-Cache).

**Eine Verbindung zeigt „Warnung“.**
Die Verbindung steht, aber einzelne Variablen liefern nichts. Unter dem Namen steht welche und warum; in der Liste sind sie rot.

**Es kommen keine Daten in der Datenbank an.**
Oben rechts das Feld *Datenbanken* prüfen (Fehler, Puffer). *Schreiben nach* in der Verbindung prüfen. Bei *nur bei Änderung* wird erst nach einer Änderung bzw. nach *Spätestens schreiben* geschrieben.

**Die Werte in der Datenbank sind um den Faktor falsch.**
Bis Version 0.21 wurde der Faktor bei Einzelwerten doppelt angewendet. Ab 0.22.0 behoben, ältere Daten sind entsprechend skaliert.

**Docker: Gerät per UDP/Multicast nicht erreichbar (KNX-Routing, KEBA).**
Im Bridge-Netz kommen Multicast und Antworten an feste Ports nicht an. Netzwerktyp *Host* verwenden oder Tunneling (KNX).

**USB-Adapter wird im Container nicht gefunden.**
Als *Device* durchreichen (`/dev/serial/by-id/…`) und den Pfad in der Verbindung eintragen.

**Zeiten in SQL sind eine Stunde verschoben.**
Die Spalte `zeit` ist UTC. In Abfragen in Ortszeit umrechnen.

**Verbrauchsbalken zeigen falsche Tagesgrenzen.**
Zeitzone `TZ` des Containers prüfen.

**Ich wechsle die Datenbank. Kann ich die alten Werte mitnehmen?**
Ja, siehe [Alte Werte übernehmen](databases.md#alte-werte-ubernehmen).

**Wann hatte eine Variable einen Fehler?**
Unter **Diagnose → Fehler und Warnungen** steht es auch nach einem Neustart, siehe [Log](diagnostics.md#fehler-und-warnungen).

**Im Verlauf ist eine Lücke. War es das Gerät oder die Datenbank?**
Dafür in der Verbindung [Verbindungsstatus aufzeichnen](writing.md#verbindungsstatus-aufzeichnen) einschalten. Ein Datenbankausfall wird aus dem [Puffer](writing.md#puffer-bei-datenbank-ausfall) nachgeschrieben. Für die Vergangenheit hilft das [Log](diagnostics.md#fehler-und-warnungen).

**Wie viele Variablen schafft der Collector?**
Tausende; begrenzend sind meist das Gerät und das Abfrageintervall. Benachbarte Modbus-Register und OPC-UA-Knoten werden gebündelt gelesen.

**Wo melde ich Fehler oder Wünsche?**
Als [GitHub-Issue](https://github.com/badfrog18/datacollector/issues).
