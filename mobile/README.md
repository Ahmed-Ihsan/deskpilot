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

Once, make your own signing key. Keep the file and its password, also somewhere outside this computer: without them an
installed app cannot be updated, only removed and installed again.

```bash
./make-key.sh
```

It asks for a password in a window (needs `zenity`, `keytool` and Linux or macOS), then writes `~/deskpilot-phone.jks` and
`android/key.properties`, readable by you only. Git ignores both kinds of file. By hand it is:

```bash
keytool -genkeypair -v -keystore ~/deskpilot-phone.jks -alias deskpilot -keyalg RSA -keysize 4096 -validity 10000
```

and `android/key.properties` with:

```
storeFile=/home/you/deskpilot-phone.jks
storePassword=…
keyAlias=deskpilot
keyPassword=…
```

Then:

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
