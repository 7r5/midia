#!/bin/sh
# Crea .env con claves nuevas. No pisa un .env existente.
set -eu
cd "$(dirname "$0")"
[ -e .env ] && { echo "Ya existe .env; no lo toco."; exit 1; }
c() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
umask 077
sed -e "s|^CLAVES=.*|CLAVES=panel:$(c),muse:$(c),claude:$(c)|" -e "s|^NTFY_TEMA=.*|NTFY_TEMA=midia-$(c)|" .env.ejemplo > .env
echo "Listo: .env creado."
