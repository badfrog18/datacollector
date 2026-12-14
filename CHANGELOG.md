# Changelog

Alle nennenswerten Änderungen am Datencollector. Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Hinzugefügt
- Modbus-Gerätevorlagen für Wechselrichter: Huawei SUN2000, Kostal Plenticore, Victron GX, Sungrow SH-Hybrid, SolaX X1/X3 Hybrid G3/G4, GoodWe ET/EH/BT/BH, Growatt (Protokoll V1.24). Register nach Herstellerdoku, Teststand 📄.
- Modbus-Gerätevorlagen für Wärmepumpen: Lambda EU-L, iDM Navigator 2.0, Stiebel Eltron WPM über ISG, Nibe S-Serie. Register nach Herstellerdoku, Teststand 📄.
- Übersetzungen der neuen Vorlagen in allen Sprachen; Muster wie „Spannung {0} [V]“ übersetzen auch die Beschriftungen älterer Vorlagen.
- Tests für alle Modbus-Vorlagen (tests/test_modbus_templates.py).

### Geändert
- Unraid-Vorlage und CA-Profil: Beschreibung nennt jetzt die mehrsprachige Weboberfläche (8 Sprachen) statt „web UI (German)“.
- Docker-Image basiert jetzt auf Python 3.13 (vorher 3.12); alle Abhängigkeiten haben Wheels für amd64 und arm64. Windows-EXE bleibt vorerst auf 3.12 (#1).
- paho-mqtt 2.2 (Fehlerbehebungen bei Keepalive, QoS-2-Zählung und fehlerhaften Paketen) (#8).
- CI: GitHub Actions auf aktuelle Major-Versionen (Node 24) angehoben, weiter auf Commit-SHAs gepinnt: checkout 7.0.1, setup-python 7.1.0, setup-qemu 4.4.0, setup-buildx 4.4.1, login 4.8.0, metadata 6.2.0 (#2–#7).
- Unraid-Vorlage und CA-Profil verweisen für Support jetzt auf den Forum-Thread https://forums.unraid.net/topic/201595-support-badfrog18-datencollector/ (vorher GitHub-Issues).

### Behoben
- JSON-Pfad: Schlüssel mit Punkten (z. B. OBIS-Kennzahlen `1.8.0` vom AMIS-Leser) werden jetzt gelesen, statt mit `KeyError '1'` zu scheitern. Betrifft MQTT und alle HTTP/JSON-Quellen. Danke an @ChristianAT (#10).

## [0.22.0] – 2026-12-12
- Ältere Versionen: siehe Commit-Historie bzw. GitHub-Releases.
