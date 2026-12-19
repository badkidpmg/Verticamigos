#!/usr/bin/env bash
set -euo pipefail

PORT=8080

if ! command -v pasta >/dev/null 2>&1; then
    echo "Falta 'pasta' (paquete passt). Instálalo para servir sólo en localhost." >&2
    exit 1
fi

# packwiz serve escucha en todas las interfaces. pasta lo aísla en un
# namespace de red y sólo expone 127.0.0.1 y ::1 en el puerto 8080.
exec pasta --config-net \
    -t "127.0.0.1/${PORT}:${PORT}" \
    -t "::1/${PORT}:${PORT}" \
    -- packwiz serve --port "${PORT}"
