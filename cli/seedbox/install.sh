#!/bin/sh
# Installiert oder aktualisiert den Konzert-Radar als systemd-Dienst (Debian 12 oder neuer). Als root ausführen.
set -eu
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo oder als root ausführen." >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 fehlt: apt install python3" >&2; exit 1; }
# Einige Hallen schicken ihre Seite nur mit Brotli gepackt. Ohne das Paket läuft alles andere trotzdem.
python3 -c 'import brotli' 2>/dev/null || apt-get install -y python3-brotli ||
  echo "python3-brotli fehlt: Hallen wie die Uber Arena lassen sich so nicht lesen." >&2
hier=$(cd "$(dirname "$0")" && pwd)

# Erst testen, ob die neue Fassung hier startet. Sonst bliebe ein kaputtes Programm liegen, das auch keine Störung meldet
python3 -B "$hier/../konzertradar.py" --version >/dev/null ||
  { echo "Die neue Version startet auf diesem Server nicht. Es bleibt alles, wie es war." >&2; exit 1; }

version() { python3 /opt/konzertradar/konzertradar.py --version | cut -d' ' -f2; }
vorher=
[ ! -e /opt/konzertradar/konzertradar.py ] || vorher=$(version)

install -d -m 755 /opt/konzertradar
install -m 644 "$hier/../konzertradar.py" "$hier/../konzertradar_live.py" /opt/konzertradar/
install -m 755 "$hier/update.sh" /opt/konzertradar/
(cd "$hier/../.." && pwd) > /opt/konzertradar/repo
install -m 644 "$hier"/konzertradar*.service "$hier"/konzertradar*.timer /etc/systemd/system/
cat > /usr/local/bin/konzertradar <<'ENDE'
#!/bin/sh
[ "${1:-}" != update ] || exec /opt/konzertradar/update.sh
# root nutzt Einstellungen und Gedächtnis des Dienstes, samt seinen Sperrpausen. Alle anderen können es nicht lesen und
# rufen deshalb keine Quellen ab
if [ "$(id -u)" = 0 ]; then
  export KONZERTRADAR_CONFIG="${KONZERTRADAR_CONFIG:-/etc/konzertradar/config.ini}"
  [ ! -d /var/lib/konzertradar ] || export STATE_DIRECTORY="${STATE_DIRECTORY:-/var/lib/konzertradar}"
else
  export KONZERTRADAR_OHNE_ABRUF=1
fi
exec python3 /opt/konzertradar/konzertradar.py "$@"
ENDE
chmod 755 /usr/local/bin/konzertradar

[ -e /etc/konzertradar/config.ini ] || /usr/local/bin/konzertradar einrichten

systemctl daemon-reload
systemctl enable --now konzertradar.timer konzertradar-erinnern.timer
pruefung=ok
if [ -n "$vorher" ]; then
  # Beim Aktualisieren nicht warten. Scheitern Prüfungen, meldet das der Dienst selbst über Discord
  systemctl start --no-block konzertradar.service || pruefung=fehler
  echo "Eine Prüfung läuft jetzt im Hintergrund weiter. Zusehen: journalctl -fu konzertradar"
else
  echo "Erste Prüfung läuft, das dauert ein paar Minuten ..."
  systemctl start konzertradar.service || pruefung=fehler
fi
systemctl list-timers "konzertradar*" --no-pager
echo "Protokoll: journalctl -u konzertradar"
echo
neu=$(version)
if [ "$vorher" = "$neu" ]; then
  echo "Version $neu ist installiert, eine neuere gibt es nicht."
elif [ -n "$vorher" ]; then
  echo "Neue Version $neu erfolgreich installiert (vorher $vorher)."
else
  echo "Version $neu erfolgreich installiert."
fi
[ "$pruefung" = ok ] || { echo "Die Prüfung ist aber fehlgeschlagen, der Grund steht im Protokoll." >&2; exit 1; }
