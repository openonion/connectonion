#!/bin/bash
# Build the Mac app behind `co nod` for every Mac, sign it with a Developer ID, have Apple notarize it, and put it where
# the package ships it. Run on a Mac with Xcode's command line tools. Nothing here is uploaded except to Apple.
#
#   security find-identity -v -p codesigning          # shows the exact name of your Developer ID
#   xcrun notarytool store-credentials co-notary      # once; asks for your Apple ID, team and app-specific password
#   IDENTITY="Developer ID Application: <name> (<team>)" NOTARY_PROFILE=co-notary scripts/sign_nod_helper.sh
#
# Without NOTARY_PROFILE it stops after signing and leaves the app in dist/nod/, to try before Apple sees it.
# IDENTITY=- signs for this Mac only, which is how CI checks that the script still builds.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${IDENTITY:?Set IDENTITY to your Developer ID Application name, or to - for a trial build}"
source=connectonion/cli/commands/experiments/nod_helper
out=dist/nod
app="$out/ConnectOnion Nod.app"
program="$app/Contents/MacOS/nod"

mkdir -p dist
[ ! -e dist/nod ] || mv dist/nod "dist/nod-before-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$app/Contents/MacOS"
cp "$source/Info.plist" "$app/Contents/Info.plist"
for arch in arm64 x86_64; do
  xcrun swiftc -O -swift-version 5 -target "$arch-apple-macos14.0" "$source/nod.swift" -o "$out/nod-$arch"
done
lipo -create "$out/nod-arm64" "$out/nod-x86_64" -output "$program"

# Apple notarizes only a hardened runtime with a secure timestamp. A trial signature cannot have the timestamp.
timestamp=--timestamp
[ "$IDENTITY" != - ] || timestamp=--timestamp=none
codesign --force --options runtime "$timestamp" --sign "$IDENTITY" "$app"
codesign --verify --strict --verbose=2 "$app"
if [ -z "${NOTARY_PROFILE:-}" ]; then
  echo "Signed, not notarized: $app"
  exit 0
fi

ditto -c -k --keepParent "$app" "$out/to-notarize.zip"
xcrun notarytool submit "$out/to-notarize.zip" --keychain-profile "$NOTARY_PROFILE" --wait
xcrun stapler staple "$app"
spctl --assess --type execute --verbose=2 "$app"
ditto -c -k --keepParent "$app" "$source/ConnectOnion-Nod.zip"
echo "Ready to commit: $source/ConnectOnion-Nod.zip"
