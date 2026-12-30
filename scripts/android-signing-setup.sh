#!/usr/bin/env bash
# One-time setup of the Android signing key (android/README.md): creates it
# outside the repo and stores it as GitHub Actions secrets, so every APK can
# be installed over the previous one. Needs openssl (ships with Git for
# Windows) and, for the upload, a logged-in GitHub CLI.
set -euo pipefail
REPO="${REPO:-Feki-Tech/ai-gym-coach}"
DIR="${GYMCOACH_KEY_DIR:-$HOME/.gymcoach}"
export MSYS_NO_PATHCONV=1          # Git Bash: leave "/CN=..." alone

mkdir -p "$DIR" && chmod 700 "$DIR"
cd "$DIR"                          # relative names below, for the same reason
umask 077
if [ -e gymcoach.p12 ]; then
    echo "Using the existing key in $DIR"
else
    KEYSTORE_PASS="$(openssl rand -hex 24)"
    export KEYSTORE_PASS
    openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 10950 \
        -subj "/CN=Gym Coach/O=Feki-Tech" \
        -keyout key.pem.tmp -out cert.pem.tmp 2>/dev/null
    openssl pkcs12 -export -name gymcoach -inkey key.pem.tmp \
        -in cert.pem.tmp -out gymcoach.p12.tmp -passout env:KEYSTORE_PASS
    rm -f key.pem.tmp cert.pem.tmp
    printf '%s' "$KEYSTORE_PASS" > password.txt
    mv gymcoach.p12.tmp gymcoach.p12
    echo "Created $DIR/gymcoach.p12 and password.txt - back up both."
fi

if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    openssl base64 -A -in gymcoach.p12 | gh secret set ANDROID_KEYSTORE_B64 -R "$REPO"
    gh secret set ANDROID_KEYSTORE_PASSWORD -R "$REPO" < password.txt
    echo "Stored as secrets of $REPO."
else
    echo "GitHub CLI not logged in. Run 'gh auth login' and start this script"
    echo "again, or add the two secrets by hand (Settings > Secrets > Actions):"
    echo "  ANDROID_KEYSTORE_B64       output of: openssl base64 -A -in gymcoach.p12"
    echo "  ANDROID_KEYSTORE_PASSWORD  content of password.txt"
    exit 1
fi
