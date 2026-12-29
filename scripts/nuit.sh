#!/bin/bash
# Chaque nuit : sauvegarde la base et les réglages, puis cherche des prospects
# si « Chaque nuit de semaine » est activé dans la page Recherche automatique.
set -euo pipefail
umask 077
APP="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${CRM_BACKUPS:-$HOME/sauvegardes-crm}"
KEEP=14
mkdir -p "$OUT"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
# Copie cohérente même pendant l'utilisation.
"$APP/.venv/bin/python" - "$APP/data/sellbird.db" "$TMP/sellbird.db" <<'PY'
import sqlite3, sys
src, dst = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True), sqlite3.connect(sys.argv[2])
src.backup(dst)
assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
PY
for f in .env sellbird.local.yaml; do if [ -f "$APP/$f" ]; then cp "$APP/$f" "$TMP/"; fi; done
NAME="$OUT/crm-$(date +%F-%H%M%S).tar.gz"
tar -C "$TMP" -czf "$NAME.part" .
mv "$NAME.part" "$NAME"
touch "$APP/data/derniere-sauvegarde"
# Ne garde que les dernières sauvegardes créées par ce script.
ls -1t "$OUT"/crm-*.tar.gz | tail -n +$((KEEP + 1)) | while read -r old; do rm -f -- "$old"; done
cd "$APP"
if [ "$(date +%u)" -le 5 ]; then exec .venv/bin/python -m dbvision.auto; fi
