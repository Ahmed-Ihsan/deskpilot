# DeskPilot on the phone

An Android app that asks the models of your computer over the local network, also without internet. It needs DeskPilot on the
computer with "Phones…" switched on. How it is meant to work: [the design](../docs/superpowers/specs/2026-12-31-phone-app-design.md).

| Folder | Contents |
|---|---|
| `lib/link/` | the connection: QR link, certificate check, search for a moved computer, Wi-Fi without internet |
| `lib/chat/` | the chat and the recorder |
| `lib/ui/` | the two pages, words in Arabic and English, colours |

```bash
flutter test && flutter analyze
```

## Make the APK

Once, make your own signing key. `keytool` asks for a password. Keep the file and the password: without them an installed app
cannot be updated, only removed and installed again.

```bash
keytool -genkeypair -v -keystore ~/deskpilot-phone.jks -alias deskpilot -keyalg RSA -keysize 4096 -validity 10000
```

Then write `android/key.properties` (git ignores it, and `*.jks`):

```
storeFile=/home/you/deskpilot-phone.jks
storePassword=…
keyAlias=deskpilot
keyPassword=…
```

```bash
flutter build apk --release --split-per-abi
```

Nearly every phone takes `build/app/outputs/flutter-apk/app-arm64-v8a-release.apk`. Copy it to the phone, open it and allow the
installation from this source. Without a key, `flutter build apk --debug` makes a large and slow APK for trying things out; it has
to be removed before the signed one can be installed.

## What the app may do

| Permission | For |
|---|---|
| Internet | the local network; Android has no permission for that alone. The app connects to private addresses only |
| Network state, change network | stay on a Wi-Fi that has no internet while mobile data is on |
| Microphone, camera | asked for on first use: spoken questions, the QR code and photos |

The link to the computer is kept encrypted with a key of the Android Keystore and is not part of backups. The chat and
recordings are kept in memory only. Android hands photos over as files; the app deletes them once they are read.
