# Entwicklung

## Eigenen Verbindungstyp schreiben

Datei `app/plugins/meintyp.py` anlegen – sie wird automatisch geladen:

```python
from .base import ConnectionPlugin, Field

class MeinTyp(ConnectionPlugin):
    type_id = "meintyp"
    label = "Mein Gerät"
    description = "Liest Werte aus meinem Gerät."
    connection_fields = [Field("host", "IP-Adresse", required=True)]
    variable_fields = [Field("address", "Adresse", required=True)]

    def connect(self):
        ...  # Verbindung aufbauen, Exception bei Fehler

    def disconnect(self):
        ...

    def read(self, variables):
        # variables: [{"id": 1, "name": "...", "address": "..."}]
        return {v["id"]: 42.0 for v in variables}
```

* `read()` liefert pro Variable einen Wert oder eine Exception. Fehlt eine Variable im Ergebnis, wird in diesem Zyklus nichts geschrieben.
* Optional `supports_browse = True` und `browse()` für „Variablen suchen“: Liste von `{"name", "label", "info", "params", "scale"?, "group"?, "meter"?}`.
* Formulare entstehen automatisch aus `connection_fields`/`variable_fields`.
* Neue Texte in `app/static/lang/*.json` übersetzen (`tools/i18n_check.py`).
* Optional `validate_variable(params)`: prüft Variablen-Parameter beim Speichern (Exception mit Meldung = abgelehnt), z. B. die Formel-Syntax.
* Optional `endpoint()` bzw. die Klassenattribute `transport` (`"tcp"`/`"udp"`) und `default_port`, damit *Verbindung testen* weiß, wohin die Verbindung geht. Standard: Felder `host`/`port`/`url`.
* Unter Windows den neuen `type_id` im Selbsttest (`app/win_main.py`) ergänzen.

## Wiki pflegen

Das Wiki liegt in `docs/de` und `docs/en` (gleiche Dateinamen in beiden Sprachen). Die Einstellungs-Tabellen zwischen `<!-- AUTO:… -->` werden erzeugt:

```sh
python tools/gen_docs.py           # Tabellen aus dem Programm neu erzeugen (--check prüft nur)
pip install mkdocs-material mkdocs-static-i18n
mkdocs serve                       # Vorschau unter http://127.0.0.1:8000
```

Bei jedem Push auf `main` baut GitHub Actions die Webseite (GitHub Pages).

## Release

`VERSION` in `app/main.py` anheben und den Abschnitt in `CHANGELOG.md` anlegen. Der Push auf `main` baut Docker-Image und Windows-EXE und legt das Release `v<Version>` an. Die Beschreibung kommt aus `.github/release-notes/v<Version>.md` (handgeschriebene Notes DE/EN), sonst aus dem CHANGELOG-Abschnitt (`tools/release_notes.py`).
