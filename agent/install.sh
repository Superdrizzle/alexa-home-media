#!/bin/sh
# Alexa Home Media — shell install for agents with SSH/terminal on the HA host.
# Usage:  sh install.sh [version] [config_dir]
#   version    release tag, default v0.1.2 (use "main" for latest code)
#   config_dir HA config dir, default /config
set -eu

VERSION="${1:-v0.1.2}"
CONFIG_DIR="${2:-/config}"
REPO="Superdrizzle/alexa-home-media"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [ "$VERSION" = "main" ]; then
  URL="https://codeload.github.com/$REPO/tar.gz/refs/heads/main"
else
  URL="https://codeload.github.com/$REPO/tar.gz/refs/tags/$VERSION"
fi

echo "Downloading $REPO $VERSION…"
curl -fsSL "$URL" -o "$TMP/repo.tar.gz"
tar -xzf "$TMP/repo.tar.gz" -C "$TMP"
SRC="$(find "$TMP" -maxdepth 1 -type d -name 'alexa-home-media-*' | head -1)"
[ -n "$SRC" ] || { echo "ERROR: unexpected tarball layout" >&2; exit 1; }

mkdir -p "$CONFIG_DIR/custom_components" "$CONFIG_DIR/custom_sentences/en"
if [ -d "$CONFIG_DIR/custom_components/alexa_home_media" ]; then
  cp -r "$CONFIG_DIR/custom_components/alexa_home_media" \
        "$CONFIG_DIR/custom_components/alexa_home_media.bak"
  echo "Backed up existing install to alexa_home_media.bak"
fi
rm -rf "$CONFIG_DIR/custom_components/alexa_home_media"
cp -r "$SRC/custom_components/alexa_home_media" "$CONFIG_DIR/custom_components/"
cp "$SRC/custom_sentences/en/alexa_home_media.yaml" \
   "$CONFIG_DIR/custom_sentences/en/"
find "$CONFIG_DIR/custom_components/alexa_home_media" -name __pycache__ \
  -type d -exec rm -rf {} + 2>/dev/null || true
echo "Installed files into $CONFIG_DIR"

if command -v ha >/dev/null 2>&1; then
  echo "Restarting Home Assistant core…"
  ha core restart
else
  echo "Restart Home Assistant now (Settings > System > Restart),"
  echo "or POST /api/services/homeassistant/restart with a token."
fi
echo "Then add the integration:"
echo "  https://my.home-assistant.io/redirect/config_flow_start/?domain=alexa_home_media"
echo "or finish headlessly: HA_URL=… HA_TOKEN=… python3 agent/install.py --skip-store"
