"""Endpunkte der WebUI und REST-API, nach Themen aufgeteilt.

Aufbau:
- guard.py    Middleware vor jedem Endpunkt: Anmeldung, Rollen, API-Tokens, CSRF, Änderungsprotokoll
- common.py   gemeinsame Helfer für Verbindungen und Variablen (maskieren, prüfen, 404)
- dbquery.py  alle Leseabfragen auf die Messwert-Datenbanken, mit Grenzen für gleichzeitige Abfragen
- watch.py    Überwachung (Störungen, Alarme) und die Liste offener Meldungen
- pages.py    HTML-Seiten und Dateien im Wurzelpfad
- alle übrigen: je Datei ein Thema mit eigenem APIRouter, eingebunden in app/main.py

Zwischen den Modulen wird das Modul importiert (dbquery.history(...)), nicht die einzelne Funktion. So sieht
man beim Aufruf, woher sie kommt, und Tests können sie an einer Stelle ersetzen.
"""
