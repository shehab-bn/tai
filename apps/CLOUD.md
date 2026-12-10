# TosAI Cloud clients

The native clients use an existing TosAI Cloud deployment over HTTPS. Enter
its origin (for example, `https://tosai.example.invalid`) and sign in with a
client organization account. Choose an available route and start a chat.

- **Mac:** Run `swift build --package-path apps/cloud-mac` with the local Swift
  toolchain. The client uses Keychain and starts no local services.
  The existing Staff/local-mode project is separate from this Cloud build.
- **Android:** From `apps/android`, run `gradle --offline assembleDebug` with
  the Android 35 SDK, JDK 17 and cached Android Gradle Plugin 8.7.3.
  The client stores ciphertext sealed with a key in Android Keystore.

Device tokens expire after 12 hours. Signing out revokes the current token.
An account administrator can revoke all sessions for an account through a
password reset or by disabling the account. Device sign-in and sign-out are
audited. Behind Nginx, configure the API to trust forwarded HTTPS information
from the loopback proxy only. Cloud operators can set positive integer
`TOSAI_MIN_MAC_BUILD` and `TOSAI_MIN_ANDROID_BUILD` values to reject older builds
(the current build for both apps is 1).

Device credentials authorize chat only. Review server-tool approvals in the
web dashboard. Native biometric approvals still need server-side verification
and device testing before native approval endpoints can be enabled.
