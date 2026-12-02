#!/usr/bin/env bash
# Gera dist/markshot_<versao>_amd64.deb  (rode na raiz do projeto, dentro de um venv com requirements.txt)
set -euo pipefail
VERSION="${1:-1.0.0}"
cd "$(dirname "$0")/.."
python packaging/make_icons.py 2>/dev/null || true
pyinstaller --noconfirm --clean --windowed --name markshot \
  --add-data "assets/logo.png:assets" --add-data "assets/logo.svg:assets" markshot.py

PKG="build/deb/markshot_${VERSION}_amd64"
rm -rf "$PKG" && mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" \
  "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"
cp -r dist/markshot "$PKG/opt/markshot"
ln -s /opt/markshot/markshot "$PKG/usr/bin/markshot"
cp assets/logo-256.png "$PKG/usr/share/icons/hicolor/256x256/apps/markshot.png"
cat > "$PKG/usr/share/applications/markshot.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Markshot
Comment=Captura de região com atalho Print Screen
Exec=/usr/bin/markshot --settings
Icon=markshot
Categories=Utility;Graphics;
DESK
cat > "$PKG/DEBIAN/control" <<CTRL
Package: markshot
Version: ${VERSION}
Section: graphics
Priority: optional
Architecture: amd64
Depends: libegl1, libgl1, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libdbus-1-3, libfontconfig1
Maintainer: Markshot <markshot@localhost>
Description: Captura de região para Windows e Linux
 Roda em segundo plano; Print Screen seleciona uma região e copia para a área de transferência.
CTRL
mkdir -p dist
dpkg-deb --build --root-owner-group "$PKG" "dist/markshot_${VERSION}_amd64.deb"
echo "OK: dist/markshot_${VERSION}_amd64.deb"
