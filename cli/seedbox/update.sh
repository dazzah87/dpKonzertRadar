#!/bin/sh
# Holt die neue Version von GitHub und spielt sie ein. Aufruf: sudo konzertradar update
set -eu
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo: sudo konzertradar update" >&2; exit 1; }
repo=$(cat /opt/konzertradar/repo)
[ -d "$repo/.git" ] || { echo "$repo gibt es nicht mehr. Neu klonen und install.sh ausführen." >&2; exit 1; }
echo "Aktuelle Version: $(python3 /opt/konzertradar/konzertradar.py --version | cut -d' ' -f2)"
# git läuft als Besitzer des Ordners, nicht als root
besitzer=$(stat -c %U "$repo")
runuser -u "$besitzer" -- env HOME="$(getent passwd "$besitzer" | cut -d: -f6)" git -C "$repo" pull --ff-only
exec "$repo/cli/seedbox/install.sh"
