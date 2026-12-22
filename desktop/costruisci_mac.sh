#!/bin/bash
# L'app per Mac: costruita, provata, firmata e chiusa in un .dmg dentro output/app/.
#
#   PYTHON=/percorso/python3.13 desktop/costruisci_mac.sh
#
# PYTHON deve essere una versione portabile (python.org, o `uv python install 3.13`):
# con quello di Homebrew l'app parte solo sulla versione di macOS di chi la costruisce.
# La firma usa il certificato «Developer ID Application» del portachiavi. Il visto di
# Apple (notarizzazione) parte se esiste il profilo «disegno-quotato», che si crea con
#   xcrun notarytool store-credentials disegno-quotato
set -euo pipefail
cd "$(dirname "$0")/.."
NOME="Disegno quotato"; PROFILO="${PROFILO:-disegno-quotato}"
LAVORO="${LAVORO:-$(mktemp -d)}"; FUORI="${FUORI:-output/app}"
mkdir -p "$LAVORO" "$FUORI"

if [ ! -x "$LAVORO/env/bin/pyinstaller" ]; then
  "${PYTHON:?indica un Python 3.13 portabile}" -m venv "$LAVORO/env"
  "$LAVORO/env/bin/pip" install -q -r webapp/backend/requirements.txt -r desktop/requirements.txt
fi
(cd webapp/frontend && npm ci --silent && npm run build --silent)

FIRMA_MAC="$(security find-identity -v -p codesigning | sed -n 's/.*"\(Developer ID Application.*\)"/\1/p' | head -1)"
export FIRMA_MAC
"$LAVORO/env/bin/pyinstaller" desktop/app.spec --noconfirm --log-level WARN \
  --distpath "$LAVORO/app" --workpath "$LAVORO/build"
APP="$LAVORO/app/$NOME.app"

VECCHIE=$(find "$APP" -type f \( -name '*.dylib' -o -name '*.so' -o -name Python \) -print0 \
  | xargs -0 otool -l | awk '/minos/ && $2+0 > 14 {n++} END {print n+0}')
[ "$VECCHIE" = 0 ] || { echo "$VECCHIE librerie chiedono un macOS più nuovo del 14: serve un Python portabile"; exit 1; }
[ -z "$FIRMA_MAC" ] || codesign --verify --deep --strict "$APP"
DISEGNO_DATI="$LAVORO/dati" "$APP/Contents/MacOS/$NOME" --prova input/model.obj

rm -rf "$LAVORO/dmg"; mkdir "$LAVORO/dmg"
cp -R "$APP" "$LAVORO/dmg/"; ln -s /Applications "$LAVORO/dmg/Applications"
DMG="$FUORI/Disegno-quotato-mac.dmg"
hdiutil create -quiet -volname "$NOME" -srcfolder "$LAVORO/dmg" -ov -format UDZO "$DMG"
[ -z "$FIRMA_MAC" ] || codesign --sign "$FIRMA_MAC" --timestamp "$DMG"

if xcrun notarytool history --keychain-profile "$PROFILO" >/dev/null 2>&1; then
  xcrun notarytool submit "$DMG" --keychain-profile "$PROFILO" --wait
  xcrun stapler staple "$DMG"
  spctl --assess --type open --context context:primary-signature -v "$DMG"
else
  echo "ATTENZIONE: senza il visto di Apple. Manca il profilo «$PROFILO» nel portachiavi."
fi
echo "Pronto: $DMG"
