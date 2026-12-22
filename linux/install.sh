#!/bin/bash
# Datencollector ohne Docker installieren bzw. aktualisieren
# (Raspberry Pi OS 64-Bit / Debian / Ubuntu, Python >= 3.11)
#
#   curl -fsSL https://raw.githubusercontent.com/badfrog18/datacollector/main/linux/install.sh | sudo bash
#
# Optionen (Umgebungsvariablen): PORT=8090  BRANCH=main  INSTALL_DIR=/opt/datacollector  DATA_DIR=/var/lib/datacollector
set -euo pipefail

REPO="badfrog18/datacollector"
BRANCH="${BRANCH:-main}"
PORT="${PORT:-8090}"
INSTALL_DIR="${INSTALL_DIR:-/opt/datacollector}"
DATA_DIR="${DATA_DIR:-/var/lib/datacollector}"
SERVICE_USER="datacollector"

if [ "$(id -u)" -ne 0 ]; then echo "Bitte mit sudo ausführen."; exit 1; fi

echo "==> Pakete installieren"
if [ -z "${SKIP_APT:-}" ] && command -v apt-get >/dev/null; then
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip curl ca-certificates tar >/dev/null
fi
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "Python $PYV ist zu alt (mind. 3.11 nötig, z. B. Raspberry Pi OS Bookworm)."; exit 1; }
ARCH=$(uname -m)
case "$ARCH" in
  aarch64|x86_64) ;;
  armv7l|armv6l) echo "Hinweis: 32-Bit-System ($ARCH). Empfohlen ist Raspberry Pi OS 64-Bit; einige Treiber (MSSQL/PostgreSQL) müssen sonst kompiliert werden und können fehlen.";;
esac

echo "==> Benutzer und Ordner"
id "$SERVICE_USER" >/dev/null 2>&1 || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
getent group dialout >/dev/null && usermod -aG dialout "$SERVICE_USER"  # USB-Lesekopf / RS485-Adapter
mkdir -p "$INSTALL_DIR" "$DATA_DIR"

echo "==> Programm herunterladen ($REPO@$BRANCH)"
TMP=$(mktemp -d)
curl -fsSL "https://codeload.github.com/$REPO/tar.gz/$BRANCH" | tar -xz -C "$TMP" --strip-components=1
rm -rf "$INSTALL_DIR/app.new"
cp -r "$TMP/app" "$INSTALL_DIR/app.new"
cp "$TMP/requirements.txt" "$INSTALL_DIR/requirements.txt"
cp "$TMP/CHANGELOG.md" "$INSTALL_DIR/CHANGELOG.md" 2>/dev/null || true
rm -rf "$TMP"

echo "==> Python-Umgebung (dauert auf dem Pi beim ersten Mal einige Minuten)"
[ -x "$INSTALL_DIR/venv/bin/python" ] || python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install -q --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install -q -r "$INSTALL_DIR/requirements.txt"

rm -rf "$INSTALL_DIR/app.old"
[ -d "$INSTALL_DIR/app" ] && mv "$INSTALL_DIR/app" "$INSTALL_DIR/app.old"
mv "$INSTALL_DIR/app.new" "$INSTALL_DIR/app"
chown -R "$SERVICE_USER:$SERVICE_USER" "$DATA_DIR"
chmod 750 "$DATA_DIR"

echo "==> Dienst einrichten"
if [ -f /etc/default/datacollector ]; then
  echo "    /etc/default/datacollector existiert, bleibt unverändert"
else
  cat > /etc/default/datacollector <<CONF
# Einstellungen für den Datencollector (nach Änderung: sudo systemctl restart datacollector)
PORT=$PORT
TZ=$(cat /etc/timezone 2>/dev/null || echo Europe/Vienna)
LOG_LEVEL=INFO
# HTTPS mit selbstsigniertem Zertifikat (1 = an). Eigenes Zertifikat: TLS_CERT=/pfad/cert.pem TLS_KEY=/pfad/key.pem
HTTPS=0
# Notfall-Zugang als Admin (leer = aus). Benutzer werden in der WebUI unter „Benutzer“ verwaltet.
WEBUI_USER=admin
WEBUI_PASSWORD=
CONF
fi
# enthält ggf. das Notfall-Passwort: nur root und der Dienst dürfen lesen
chown "root:$SERVICE_USER" /etc/default/datacollector
chmod 640 /etc/default/datacollector

cat > /etc/systemd/system/datacollector.service <<UNIT
[Unit]
Description=Datencollector (Gerätedaten -> Datenbanken)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
Environment=COLLECTOR_DB=$DATA_DIR/collector.db
Environment=DC_RUNTIME=linux-service
EnvironmentFile=/etc/default/datacollector
ExecStart=$INSTALL_DIR/venv/bin/python -m app.run
Restart=always
RestartSec=5
# Härtung
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=$DATA_DIR
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT

if command -v systemctl >/dev/null && [ -d /run/systemd/system ]; then
  systemctl daemon-reload
  systemctl enable --now datacollector >/dev/null
  systemctl restart datacollector
  sleep 3
  systemctl is-active --quiet datacollector && STATE="läuft" || STATE="FEHLER – siehe: journalctl -u datacollector -n 50"
else
  STATE="systemd nicht verfügbar – manuell starten: cd $INSTALL_DIR && COLLECTOR_DB=$DATA_DIR/collector.db PORT=$PORT venv/bin/python -m app.run"
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "Fertig. Dienst: $STATE"
echo "WebUI: http://${IP:-<ip>}:$PORT"
echo "Daten: $DATA_DIR   Einstellungen: /etc/default/datacollector"
sleep 2
[ -f "$DATA_DIR/EINRICHTUNGSCODE.txt" ] && echo && head -1 "$DATA_DIR/EINRICHTUNGSCODE.txt" && echo "→ im Browser öffnen, Code eingeben und den ersten Admin anlegen."
echo "Update: diesen Befehl einfach erneut ausführen. Deinstallieren: sudo bash $INSTALL_DIR/uninstall.sh"
cat > "$INSTALL_DIR/uninstall.sh" <<UN
#!/bin/bash
systemctl disable --now datacollector 2>/dev/null || true
rm -f /etc/systemd/system/datacollector.service
systemctl daemon-reload 2>/dev/null || true
rm -rf "$INSTALL_DIR"
echo "Entfernt. Daten in $DATA_DIR und /etc/default/datacollector bleiben erhalten (bei Bedarf selbst löschen)."
UN
chmod +x "$INSTALL_DIR/uninstall.sh"
