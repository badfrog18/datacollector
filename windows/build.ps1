# Lokaler Build unter Windows (Python 3.12 installiert):
#   powershell -ExecutionPolicy Bypass -File windows\build.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
python -m pip install -r windows\requirements-windows.txt
python windows\make_icon.py
# Lizenztexte der Bibliotheken: PyInstaller übernimmt sie nicht, sie müssen bei der Weitergabe aber dabei sein
python -m app.licenses dist\Datencollector-Lizenzen.txt
if ($LASTEXITCODE -ne 0) { throw "Lizenztexte konnten nicht gesammelt werden" }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Datencollector `
  --icon windows\datacollector.ico `
  --add-data "app\static;app\static" --add-data "app\fonts;app\fonts" --add-data "CHANGELOG.md;." --add-data "dist\Datencollector-Lizenzen.txt;." `
  --collect-submodules app --collect-submodules uvicorn --collect-all s7commplus --collect-submodules asyncua --collect-all apprise --collect-data snap7 --collect-data s7 `
  --collect-submodules pymodbus --collect-submodules paho --collect-submodules influxdb_client --collect-submodules requests --collect-all pysnmp --collect-submodules pyasn1 --collect-submodules serial --collect-submodules ldap3 --collect-submodules xknx --collect-submodules pyzipper --collect-submodules Cryptodome --collect-submodules defusedxml --collect-submodules smbclient --collect-submodules smbprotocol --collect-submodules spnego --collect-submodules minio --collect-submodules bacpypes3 --collect-submodules pycomm3 --collect-submodules websockets --collect-all fpdf --collect-submodules fontTools `
  --collect-submodules mcp.server --collect-submodules mcp.shared --collect-submodules mcp.types --collect-submodules mcp.os --collect-submodules mcp_types --collect-submodules sse_starlette --collect-submodules opentelemetry --copy-metadata opentelemetry-api --collect-all jsonschema_specifications --collect-submodules jwt `
  --collect-submodules psycopg --hidden-import psycopg_binary --hidden-import psycopg_binary._psycopg --hidden-import psycopg_binary.pq --collect-binaries psycopg_binary --hidden-import pymssql._pymssql `
  --hidden-import pystray._win32 --hidden-import win32timezone --hidden-import servicemanager --hidden-import win32serviceutil --hidden-import win32event `
  windows\launcher.py
Write-Host "Fertig: dist\Datencollector.exe"
