#!/usr/bin/env bash
# Makes the key that signs the app, and android/key.properties. Asks for the password in a window and shows it nowhere.
set -euo pipefail
store="${DESKPILOT_KEY:-$HOME/deskpilot-phone.jks}"
properties="$(cd "$(dirname "$0")" && pwd)/android/key.properties"
say() { zenity --"$1" --width=420 --title="DeskPilot" --text="$2" 2>/dev/null || true; echo "$2"; }

for file in "$store" "$properties"; do
    if [[ -e "$file" ]]; then say error "الملف موجود من قبل، ولم يتغير شيء: $file"; exit 1; fi
done

text=$'اختر كلمة مرور لمفتاح التطبيق.\n6 رموز على الأقل: حروف إنجليزية وأرقام.\nاحتفظ بها، فلا يمكن استرجاعها.'
while true; do
    answer="$(zenity --forms --width=420 --title="DeskPilot" --text="$text" --separator=$'\n' \
        --add-password="كلمة المرور" --add-password="كلمة المرور مرة أخرى" 2>/dev/null)" || { echo "أُلغي. لم يتغير شيء."; exit 1; }
    password="${answer%%$'\n'*}"; again="${answer#*$'\n'}"
    if [[ "$password" != "$again" ]]; then text="الكلمتان مختلفتان. حاول من جديد."
    elif [[ ! "$password" =~ ^[A-Za-z0-9._@%+=-]{6,}$ ]]; then text=$'6 رموز على الأقل، من الحروف الإنجليزية والأرقام\nوالرموز  . _ @ % + = -'
    else break; fi
done

umask 077
# Through the environment: a password among the arguments could be read by other programs.
if ! KEY_PASSWORD="$password" keytool -genkeypair -keystore "$store" -alias deskpilot -keyalg RSA -keysize 4096 \
    -validity 10000 -dname "CN=DeskPilot" -storepass:env KEY_PASSWORD -keypass:env KEY_PASSWORD 2>/dev/null; then
    say error "تعذر إنشاء المفتاح."; exit 1
fi
printf 'storeFile=%s\nstorePassword=%s\nkeyAlias=deskpilot\nkeyPassword=%s\n' "$store" "$password" "$password" > "$properties"
say info "تم إنشاء المفتاح: $store. احتفظ بنسخة منه ومن كلمة المرور في مكان آمن."
