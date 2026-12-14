# Changelog

Alle nennenswerten Änderungen am Datencollector. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Geändert
- Unraid-Vorlage und CA-Profil verweisen für Support jetzt auf den Forum-Thread https://forums.unraid.net/topic/201595-support-badfrog18-datencollector/ (vorher GitHub-Issues).

### Behoben
- JSON-Pfad: Schlüssel mit Punkten (z. B. OBIS-Kennzahlen `1.8.0` vom AMIS-Leser) werden jetzt gelesen, statt mit `KeyError '1'` zu scheitern. Betrifft MQTT und alle HTTP/JSON-Quellen. Danke an @ChristianAT (#10).

## [0.22.0] – 2026-12-12
- Ältere Versionen: siehe Commit-Historie bzw. GitHub-Releases.
