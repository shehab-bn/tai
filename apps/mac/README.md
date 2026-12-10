# TosAI macOS app

This unsigned local app embeds the existing Next.js UI in `WKWebView`. It starts or reuses the loopback API on `127.0.0.1:8090` and web server on `127.0.0.1:3090`, polls approvals, and stops only processes it started.

Build the unsigned app bundle:

```sh
cd /Users/toshost/Sites/Toshost/TosAI
export TOSAI_PROJECT_ROOT="$PWD"
launchctl setenv TOSAI_PROJECT_ROOT "$TOSAI_PROJECT_ROOT"
[ -z "${SSH_AUTH_SOCK:-}" ] || launchctl setenv SSH_AUTH_SOCK "$SSH_AUTH_SOCK"
apps/mac/build_unsigned_app.sh
```

Launch the bundle (not the raw SwiftPM executable):

```sh
open /Users/toshost/Sites/Toshost/TosAI/apps/mac/dist/TosAI.app
```

For foreground diagnostics:

```sh
/Users/toshost/Sites/Toshost/TosAI/apps/mac/dist/TosAI.app/Contents/MacOS/TosAI
```

No signing or notarization is performed. Distribution later needs a Developer ID Application certificate, hardened runtime/entitlements, a signed archive, and Apple notarization credentials.
