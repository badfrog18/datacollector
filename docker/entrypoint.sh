#!/bin/sh
# Startet den Collector als unprivilegierter Benutzer (Standard 99:100 = Unraid nobody:users).
# PUID/PGID anpassbar. Serielle Geräte (/dev/ttyUSB*, /dev/ttyACM*, ...) bekommen die passende Gruppe.
set -e
PUID="${PUID:-99}"
PGID="${PGID:-100}"
if [ "$(id -u)" = "0" ] && [ "${RUN_AS_ROOT:-0}" != "1" ]; then
  mkdir -p /data
  chown -R "$PUID:$PGID" /data 2>/dev/null || true
  chmod 700 /data 2>/dev/null || true
  if [ -n "${BACKUP_DIR:-}" ]; then   # eigener Sicherungsordner (z. B. andere Unraid-Freigabe), legt Docker als root an
    mkdir -p "$BACKUP_DIR"
    chown -R "$PUID:$PGID" "$BACKUP_DIR" 2>/dev/null || true
    chmod 700 "$BACKUP_DIR" 2>/dev/null || true
  fi
  EXTRA=""
  for d in /dev/ttyUSB* /dev/ttyACM* /dev/ttyAMA* /dev/ttyS*; do
    [ -e "$d" ] && EXTRA="$EXTRA,$(stat -c %g "$d")"
  done
  exec setpriv --reuid="$PUID" --regid="$PGID" --groups="$PGID$EXTRA" --inh-caps=-all --no-new-privs \
    python -m app.run
fi
exec python -m app.run
