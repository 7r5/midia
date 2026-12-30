#!/bin/sh
# Crea .env con claves nuevas. No pisa un .env existente.
set -eu
cd "$(dirname "$0")"
c() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
if [ "${1:-}" = "--segunda" ]; then
  [ -e .env ] || { echo "Primero corre ./generar-claves.sh"; exit 1; }
  grep -q "panel2:" .env && { echo "La segunda persona ya tiene claves."; exit 1; }
  sed -e "s|^\(CLAVES=.*\)|\1,panel2:$(c),muse2:$(c)|" -e "/^NTFY_TEMA_2=/d" .env > .env.nuevo
  echo "NTFY_TEMA_2=midia-$(c)" >> .env.nuevo
  grep -q "^NOMBRE_2=" .env.nuevo || echo "NOMBRE_2=" >> .env.nuevo
  chmod 600 .env.nuevo && mv .env.nuevo .env
  echo "Listo: llena NOMBRE_2 en .env y reinicia."
  exit 0
fi
[ -e .env ] && { echo "Ya existe .env; no lo toco."; exit 1; }
c() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
umask 077
sed -e "s|^CLAVES=.*|CLAVES=panel:$(c),muse:$(c),claude:$(c)|" -e "s|^NTFY_TEMA=.*|NTFY_TEMA=midia-$(c)|" .env.ejemplo > .env
echo "Listo: .env creado."
