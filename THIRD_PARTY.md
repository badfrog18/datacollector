# Verwendete Bibliotheken und ihre Lizenzen

Der Datencollector selbst steht unter der [MIT-Lizenz](LICENSE). Er nutzt die folgenden Bibliotheken,
die jeweils unter ihrer eigenen Lizenz stehen. Docker-Image, Windows-EXE und Raspberry-Pi-Installation
installieren sie unverändert aus PyPI.

**Die vollständigen Lizenztexte** liegen jeder Fassung bei: in der Weboberfläche unter Info → „Lizenzen der
Bibliotheken“ (Docker, Linux, Windows), in der Android-App unter Einstellungen. Neben der Windows-EXE liegen sie beim
Release zusätzlich als `Datencollector-Lizenzen.txt`. Gesammelt werden sie beim Bauen bzw. Abruf aus den installierten
Paketen (`app/licenses.py`); was ein Paket nicht selbst mitbringt, liegt in `app/license_texts/`.

| Bibliothek | Zweck | Lizenz |
|---|---|---|
| FastAPI, uvicorn | Weboberfläche/API | MIT, BSD-3-Clause |
| s7commplus | Siemens S7CommPlus | MIT |
| python-snap7 | Siemens PUT/GET | MIT |
| pymodbus, pyserial | Modbus TCP/RTU, serielle Schnittstellen | BSD-3-Clause, BSD |
| paho-mqtt | MQTT | EPL-2.0 **oder** BSD-3-Clause (hier: BSD-3-Clause) |
| asyncua | OPC UA | LGPL-3.0+ |
| pysnmp, pyasn1 | SNMP | BSD-2-Clause |
| requests | HTTP-Quellen | Apache-2.0 |
| influxdb-client | InfluxDB | MIT |
| pymssql | Microsoft SQL Server | LGPL-2.1+ |
| PyMySQL | MariaDB/MySQL | MIT |
| psycopg, psycopg-binary | PostgreSQL | LGPL-3.0 |
| ldap3 | Anmeldung mit Domänenkonto (Active Directory/LDAP) | LGPL-3.0 |
| xknx, ifaddr | KNX (KNXnet/IP) | MIT |
| pyzipper, pycryptodomex | ETS-Import: passwortgeschützte Projekte (AES-Zip) | MIT, BSD/Public Domain |
| defusedxml | ETS-Import: sicheres Lesen von XML | PSF-2.0 |
| apprise | Benachrichtigungen | BSD-2-Clause |
| BACpypes3 | BACnet/IP | MIT |
| pycomm3 | EtherNet/IP (CIP) | MIT |
| websockets | Creality-3D-Drucker (WebSocket) | BSD-3-Clause |
| smbprotocol, pyspnego, cryptography | Zusätzliches Sicherungsziel: SMB-Freigabe | MIT, MIT, Apache-2.0 **oder** BSD-3-Clause |
| minio, urllib3, certifi, argon2-cffi, pycryptodome | Zusätzliches Sicherungsziel: S3-kompatibler Speicher | Apache-2.0, MIT, MPL-2.0, MIT, BSD/Public Domain |
| fpdf2, fonttools, Pillow | Verbrauchsberichte als PDF, Prüfung der Anlagenbilder | LGPL-3.0, MIT, MIT-CMU |
| mcp, mcp-types (offizielle MCP-Python-SDK), sse-starlette, httpx2, httpcore2, PyJWT, jsonschema, referencing, rpds-py, attrs, python-multipart, truststore, opentelemetry-api | MCP-Server `/mcp` für KI-Assistenten | MIT, MIT, BSD-3-Clause, BSD-3-Clause, BSD-3-Clause, MIT, MIT, MIT, MIT, MIT, Apache-2.0, MIT, Apache-2.0 |
| starlette, pydantic, pydantic-core, anyio, annotated-types, annotated-doc, typing-extensions, typing-inspection | Unterpakete von FastAPI und MCP | BSD-3-Clause, MIT, MIT, MIT, MIT, MIT, PSF-2.0, MIT |
| h11, httptools, click, watchfiles, python-dotenv, uvloop (nicht unter Windows) | Unterpakete von uvicorn | MIT, MIT, BSD-3-Clause, MIT, BSD-3-Clause, MIT **oder** Apache-2.0 |
| reactivex, python-dateutil | Unterpakete von influxdb-client | MIT, BSD-3-Clause |
| aiosqlite, sortedcontainers, pytz | Unterpakete von asyncua | MIT, Apache-2.0, MIT |
| Markdown, PyYAML, requests-oauthlib, oauthlib | Unterpakete von apprise | BSD-3-Clause, MIT, ISC, BSD-3-Clause |
| charset-normalizer, idna | Unterpakete von requests | MIT, BSD-3-Clause |
| cffi, pycparser, argon2-cffi-bindings | Unterpakete von cryptography und argon2-cffi | MIT-0, BSD-3-Clause, MIT |
| jsonschema-specifications, tzdata | Unterpakete von jsonschema und psycopg (Zeitzonen unter Windows) | MIT, Apache-2.0 |
| FreeTDS, libpq, OpenSSL | fertig übersetzt in pymssql, psycopg-binary und cryptography enthalten | LGPL-2.0+, PostgreSQL, Apache-2.0 (1.1: OpenSSL/SSLeay) |
| MIT Kerberos, OpenLDAP, Cyrus SASL, keyutils, PCRE2, libselinux | nur Linux, in pymssql und psycopg-binary enthalten | MIT, OLDAP-2.8, BSD (CMU), LGPL-2.0+, BSD-3-Clause, Public Domain |
| DejaVu Sans Condensed (in `app/fonts/`) | Schrift der PDF-Berichte (alle Sprachen) | Bitstream-Vera-Lizenz, frei weitergebbar (siehe `app/fonts/LICENSE-DejaVu.txt`) |
| uPlot (in `app/static/`) | Verlaufsdiagramme | MIT (siehe `uPlot.LICENSE`) |
| qrcode-generator 2.0.4 von Kazuhiko Arase (in `app/static/qrcode.js`) | QR-Code zum Koppeln der Android-App | MIT (Hinweis im Dateikopf) |
| Swagger UI 5.36 (in `app/static/swagger/`) | OpenAPI-Doku unter /api-docs | Apache-2.0 (siehe `LICENSE`, `NOTICE`; enthaltene Bibliotheken in `swagger-ui-bundle.js.LICENSE.txt`: MIT bzw. DOMPurify Apache-2.0/MPL-2.0) |
| pywebview, pystray, Pillow, pywin32 | nur Windows-Programm | BSD-3-Clause, LGPL-3.0, MIT-CMU, PSF |
| bottle, proxy_tools, pythonnet, clr_loader, Microsoft WebView2, pywin32-ctypes, sspilib, six | nur Windows-Programm, Unterpakete | MIT, MIT/BSD-3-Clause, MIT, MIT, BSD-3-Clause, BSD-3-Clause, MIT, MIT |
| Python | Laufzeit in Docker-Image und Windows-EXE | PSF-2.0 |
| PyInstaller | nur zum Bauen der EXE (Startprogramm steckt in der EXE) | GPL-2.0 mit Ausnahme für erzeugte Programme |

### Android-App (`android/`)

| Bibliothek | Zweck | Lizenz |
|---|---|---|
| AndroidX Core, Activity, WorkManager | App-Grundlage, Hintergrundabfrage | Apache-2.0 |
| Kotlin-Standardbibliothek, Kotlin Coroutines, Guava ListenableFuture | Laufzeit und Unterpakete | Apache-2.0 |
| ZXing Android Embedded (journeyapps), ZXing Core | QR-Code scannen (ohne Google-Dienste) | Apache-2.0 |

## Hinweis zu LGPL-Bibliotheken

asyncua, pymssql, psycopg, ldap3, fpdf2 und pystray stehen unter der LGPL. Sie werden unverändert verwendet und nur
importiert, ihre Lizenz gilt für sie selbst weiter. Im Docker-Image und bei der Pi-Installation liegen sie als
normale Python-Pakete vor und können ausgetauscht werden. Die Windows-EXE bündelt sie mit PyInstaller; da der
komplette Quelltext und das Build-Skript (`windows/build.ps1`) in diesem Repository liegen, kann jeder die EXE
mit einer geänderten Version dieser Bibliotheken neu bauen. Die Quelltexte der Bibliotheken gibt es auf PyPI
bzw. in ihren Projekten.

Der SML-Parser für Stromzähler (`app/plugins/_sml.py`) ist eine eigene Umsetzung, damit keine GPL-Bibliothek
nötig ist.
