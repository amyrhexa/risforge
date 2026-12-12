#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ICON_DIR="$SCRIPT_DIR/../risforge/resources/icons"

cd "$ICON_DIR"

[[ -f icon.svg ]] || {
    echo "Error: icon.svg not found in $ICON_DIR" >&2
    exit 1
}

for size in 16 24 32 48 64 128 256; do
    rsvg-convert \
        -w "$size" \
        -h "$size" \
        icon.svg \
        -o "risforge-${size}.png"
done

if command -v magick >/dev/null 2>&1; then
    IMAGE_CMD=(magick)
elif command -v convert >/dev/null 2>&1; then
    IMAGE_CMD=(convert)
else
    echo "Error: ImageMagick is not installed." >&2
    exit 1
fi

"${IMAGE_CMD[@]}" \
    risforge-16.png \
    risforge-24.png \
    risforge-32.png \
    risforge-48.png \
    risforge-64.png \
    risforge-128.png \
    risforge-256.png \
    risforge.ico
