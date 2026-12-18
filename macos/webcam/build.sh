#!/bin/sh
# Builds "E-M1 Webcam.app" and copies it to /Applications.
# Needs: Xcode, XcodeGen (brew install xcodegen), a paid Apple Developer team (system extension entitlement).
#   OMCAP_TEAM_ID=ABCDE12345 ./build.sh
set -e
cd "$(dirname "$0")"
: "${OMCAP_TEAM_ID:?set OMCAP_TEAM_ID to your Apple Developer Team ID (developer.apple.com → Membership)}"
export OMCAP_TEAM_ID
xcodegen generate
xcodebuild -project OMCapWebcam.xcodeproj -scheme OMCapWebcam -configuration Release \
  -derivedDataPath build -allowProvisioningUpdates build
rm -rf "/Applications/E-M1 Webcam.app"
cp -R "build/Build/Products/Release/E-M1 Webcam.app" /Applications/
echo "Installed. Open /Applications/E-M1 Webcam.app and press Install camera."
