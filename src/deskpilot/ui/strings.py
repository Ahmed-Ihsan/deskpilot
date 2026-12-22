"""The popup's words, in English and Arabic."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from typing import Literal

Language = Literal["en", "ar"]
Translate = Callable[..., str]

_WORDS: dict[str, tuple[str, str]] = {
    # states
    "idle": ("Ready", "جاهز"),
    "listening": ("Listening", "أستمع"),
    "thinking": ("Reading the screen", "أقرأ الشاشة"),
    "answering": ("Answering", "أجيب"),
    "proposing": ("Choosing a step", "أختار الخطوة"),
    "awaiting_approval": ("Waiting for you", "بانتظارك"),
    "acting": ("Working", "أنفّذ"),
    "verifying": ("Checking", "أتحقق"),
    # window
    "drag": ("Drag to move. Double-click to move back to the top.", "اسحب للتحريك، وانقر مرتين للعودة إلى الأعلى."),
    "pet": ("Suhail. Click to talk with him, drag to move.", "سهيل. انقره لتتحدث معه، واسحبه للتحريك."),
    "pet_back": ("Click Suhail to go back to your screen.", "انقر سهيل للعودة إلى شاشتك."),
    "suhail": ("Suhail and his story", "سهيل وحكايته"),
    "suhail_ask": ("Talk with Suhail", "تحدّث مع سهيل"),
    "suhail_empty": (
        "Say \"tell me your story\", or ask about his goggles, his scarf, or why a falcon fears heights.",
        "قل له «احكِ لي قصتك»، أو اسأله عن نظارته أو وشاحه، أو لماذا يخاف صقرٌ المرتفعات.",
    ),
    "back": ("Back to your screen.", "عدنا إلى شاشتك."),
    "hide": ("Hide", "إخفاء"),
    "new_chat": ("New chat. Notes about windows are kept.", "محادثة جديدة، مع بقاء ملاحظات النوافذ."),
    "stop": ("Stop (Esc)", "إيقاف (Esc)"),
    "send": ("Send", "إرسال"),
    "mic": ("Hold to talk", "اضغط مطولاً للتحدث"),
    "no_mic": ("Microphone unavailable", "الميكروفون غير متاح"),
    "ask": ("Ask about your screen", "اسأل عن شاشتك"),
    "empty": (
        "Ask about anything you can see.\nHold the microphone to talk, or press ↑ to edit your last question.",
        "اسأل عن أي شيء تراه أمامك.\nاضغط مطولاً على الميكروفون للتحدث، أو ↑ لتعديل آخر سؤال.",
    ),
    # screens
    "screen": ("Screen {n}", "الشاشة {n}"),
    "earlier": ("Also remembers: {name}", "يتذكر أيضاً: {name}"),
    "notes": ("Using notes from earlier chats: {n}", "يستعين بملاحظات سابقة: {n}"),
    # memory
    "memory": ("Memory", "الذاكرة"),
    "forget_window": ("Forget this window", "انسَ هذه النافذة"),
    "forget_all": ("Forget everything", "انسَ كل شيء"),
    "pause_memory": ("Pause memory", "أوقف التذكر مؤقتاً"),
    "memory_off": ("Memory is paused", "التذكر متوقف"),
    "forgot": ("Notes forgotten: {n}", "ملاحظات نُسيت: {n}"),
    # who answers
    "local": ("On this computer", "على هذا الجهاز"),
    "who": ("Who answers", "من يجيب"),
    "control": ("Control the desktop", "التحكم بالجهاز"),
    "control_tip": ("Let it click and type, one approved step at a time", "اسمح له بالنقر والكتابة، خطوة بخطوة بموافقتك"),
    "folder": ("Choose a folder", "اختر مجلداً"),
    "folder_tip": ("The only folder it may read", "المجلد الوحيد الذي يمكنه قراءته"),
    "edits": ("May edit", "يمكنه التعديل"),
    # approval
    "approve": ("Approve", "موافقة"),
    "reject": ("Reject", "رفض"),
    "share": ("Send", "إرسال"),
    "share_not": ("Don't send", "لا ترسل"),
    "leaves": ("This leaves your computer", "هذا يخرج من جهازك"),
    "to": ("To {name}", "إلى {name}"),
    "share_question": ("Your question", "سؤالك"),
    "share_window": ("Text of “{name}” ({n} characters)", "نص «{name}» ({n} حرفاً)"),
    "share_earlier": ("Earlier questions and answers: {n}", "أسئلة وأجوبة سابقة: {n}"),
    "share_read": ("It may read the files in {folder}", "يمكنه قراءة الملفات في {folder}"),
    "share_edit": ("It may read and change the files in {folder}", "يمكنه قراءة الملفات وتغييرها في {folder}"),
    "attach": ("Send the screenshot too", "أرسل لقطة الشاشة أيضاً"),
    "recording_failed": ("Recording failed", "فشل التسجيل"),
}
#: Keyboard layouts that mean the user writes Arabic.
_ARABIC_LAYOUTS = re.compile(r"\b(ara|iq|eg|sy|ma|dz)\b")
_ARABIC_LETTER = re.compile("[ء-ي]")


def translator(language: Language) -> Translate:
    index = 1 if language == "ar" else 0

    def translate(key: str, **values: object) -> str:
        if language == "ar":  # keeps names and paths readable inside a right-to-left sentence
            values = {k: f"\u2068{v}\u2069" if isinstance(v, str) else v for k, v in values.items()}
        return _WORDS[key][index].format(**values)

    return translate


def one_language(message: str, language: Language) -> str:
    """The core writes a few messages as "English / عربي"; keep the half the user reads."""
    english, slash, arabic = message.partition(" / ")
    if not slash or _ARABIC_LETTER.search(english) or not _ARABIC_LETTER.search(arabic):
        return message
    return arabic if language == "ar" else english


def detect_language(setting: str = "auto") -> Language:
    """``setting`` if it names a language, else Arabic for users with an Arabic locale or keyboard."""
    if setting in ("en", "ar"):
        return setting  # type: ignore[return-value]
    if (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").startswith("ar"):
        return "ar"
    return "ar" if _ARABIC_LAYOUTS.search(_keyboard_layouts()) else "en"


def _keyboard_layouts() -> str:
    """The layouts set in GNOME and for the whole system (GNOME uses those when it has none)."""
    found = []
    for argv in (["gsettings", "get", "org.gnome.desktop.input-sources", "sources"], ["localectl", "status"]):
        try:
            found.append(subprocess.run(argv, capture_output=True, text=True, timeout=2).stdout)
        except (OSError, subprocess.SubprocessError):
            continue
    layouts = [line for text in found for line in text.splitlines() if "xkb" in line or "Layout" in line]
    return "\n".join(layouts)
