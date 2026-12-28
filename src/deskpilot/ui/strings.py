"""The popup's words, in English and Arabic."""

from __future__ import annotations

import os
import re
import subprocess
import sys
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
    "awaiting_approval": ("Waiting for you", "بانتظاركِ"),
    "acting": ("Working", "أنفّذ"),
    "verifying": ("Checking", "أتحقق"),
    # window
    "drag": ("Drag to move. Double-click to move back to the top.", "اسحبي للتحريك، وانقري مرتين للعودة إلى الأعلى."),
    "pet": ("Luna. Click to talk with her, drag to move.", "لونا، ومعناها القمر. انقريها لتتحدثي معها، واسحبيها للتحريك."),
    "pet_back": ("Click Luna to go back to your screen.", "انقري لونا للعودة إلى شاشتكِ."),
    "suhail": ("Luna and her story", "لونا وحكايتها"),
    "suhail_ask": ("Talk with Luna", "تحدّثي مع لونا"),
    "suhail_empty": (
        "Say \"tell me your story\", or ask what her name means, about her scarf, or why an owl fears heights.",
        "قولي لها «احكي لي قصتكِ»، أو اسأليها عن معنى اسمها أو وشاحها، أو لماذا تخاف بومةٌ المرتفعات.",
    ),
    "back": ("Back to your screen.", "عدنا إلى شاشتكِ."),
    # documents
    "documents": ("My documents", "مستنداتي"),
    "documents_ask": ("Ask your documents", "اسألي مستنداتكِ"),
    "documents_empty": (
        "Drop files here or press Add: PDF (also scanned), Word, Excel, PowerPoint, web pages and text. They stay on this computer.",
        "أفلتي ملفاتكِ هنا، أو اضغطي «إضافة»: PDF (حتى الممسوح ضوئياً) وWord وExcel وPowerPoint وصفحات الويب والنصوص. تبقى كلها على جهازكِ."),
    "documents_scanning": (
        "Some pages are pictures. I am reading them in the background, about 6 seconds a page.",
        "بعض الصفحات مصوّرة. أقرؤها في الخلفية، نحو 6 ثوانٍ لكل صفحة."),
    "documents_none": ("No documents yet", "لا مستندات بعد"),
    "documents_count": ("Documents: {n}", "المستندات: {n}"),
    "documents_pages": ("pages: {n}", "صفحات: {n}"),
    "documents_scans": ("scanned, read: {done} of {n}", "ممسوح، قُرئ {done} من {n}"),
    "documents_add": ("Add", "إضافة"),
    "documents_pick": ("Documents to read", "المستندات التي يقرؤها"),
    "documents_reading": ("Reading: {n}", "يقرأ الملفات: {n}"),
    "documents_ready": ("Ready. Ask about them.", "جاهز. اسألي عنها."),
    "documents_remove": ("Remove {name}", "إزالة {name}"),
    "documents_remove_tip": ("Remove from the list. The file stays.", "إزالة من القائمة، ويبقى الملف نفسه."),
    "sources": ("Sources: {list}", "المصادر: {list}"),
    "source_page": ("{name}, page {n}", "{name}، صفحة {n}"),
    # warnings
    "alert_title": ("Luna noticed something", "لاحظت لونا شيئاً"),
    "alert_open": ("Show the gauges", "عرض العدّادات"),
    "advice_memory": ("Save your work and close what you don't need.", "احفظي عملكِ، وأغلقي ما لا تحتاجينه."),
    "advice_swap": ("Save your work and close what you don't need.", "احفظي عملكِ، وأغلقي ما لا تحتاجينه."),
    "advice_disk": ("Free some space before it runs out.", "حرّري بعض المساحة قبل أن تنفد."),
    "advice_cpu_heat": ("Let it breathe: check that the vents are clear.", "دعيه يتنفس: تأكدي أن فتحات التهوية غير مسدودة."),
    "advice_gpu_heat": ("Let it breathe: check that the vents are clear.", "دعيه يتنفس: تأكدي أن فتحات التهوية غير مسدودة."),
    "advice_battery": ("Plug it in soon.", "أوصليه بالكهرباء قريباً."),
    # this computer
    "computer": ("This computer's gauges", "عدّادات الجهاز"),
    "computer_ask": ("Ask about this computer", "اسألي عن جهازكِ"),
    "computer_empty": (
        "Ask why it is slow or hot, what uses the memory, or how much space is left.",
        "اسألي لماذا جهازكِ بطيء أو ساخن، أو ما الذي يستهلك الذاكرة، أو كم بقي من المساحة.",
    ),
    "dial_cpu": ("Processor", "المعالج"),
    "dial_memory": ("Memory", "الذاكرة"),
    "dial_gpu": ("Graphics", "الرسوميات"),
    "dial_vram": ("Video RAM", "ذاكرة الرسوميات"),
    "dial_disk": ("Disk", "القرص"),
    "disk_free": ("Free: {n}", "المتاح: {n}"),
    "gpu_asleep": ("asleep", "نائم"),
    "calm": ("Nothing is under strain.", "كل شيء هادئ، ولا ضغط على الجهاز."),
    "mostly": (", mostly by {name}", "، والسبب الأكبر {name}"),
    "and": (", ", "، "),
    "top_cpu": ("Busiest: {names}", "الأكثر عملاً: {names}"),
    "top_memory": ("Most memory: {names}", "الأكثر استهلاكاً للذاكرة: {names}"),
    "strain_memory": ("Memory is {n}% full", "الذاكرة ممتلئة بنسبة {n}%"),
    "strain_swap": ("Programs keep waiting for memory", "البرامج تنتظر الذاكرة باستمرار"),
    "strain_cpu": ("The processor is {n}% busy", "المعالج مشغول بنسبة {n}%"),
    "strain_disk_wait": ("Programs keep waiting for the disk", "البرامج تنتظر القرص باستمرار"),
    "strain_vram": ("Video RAM is {n}% full", "ذاكرة الرسوميات ممتلئة بنسبة {n}%"),
    "strain_gpu": ("The graphics card is {n}% busy", "كرت الرسوميات مشغول بنسبة {n}%"),
    "strain_cpu_heat": ("The processor is hot: {n}°", "المعالج ساخن: {n}°"),
    "strain_gpu_heat": ("The graphics card is hot: {n}°", "كرت الرسوميات ساخن: {n}°"),
    "strain_disk": ("The disk {where} is {n}% full", "القرص {where} ممتلئ بنسبة {n}%"),
    "strain_battery": ("The battery is at {n}%", "البطارية عند {n}%"),
    "hide": ("Hide", "إخفاء"),
    "new_chat": ("New chat. Notes about windows are kept.", "محادثة جديدة، مع بقاء ملاحظات النوافذ."),
    "stop": ("Stop (Esc)", "إيقاف (Esc)"),
    "send": ("Send", "إرسال"),
    "mic": ("Hold to talk", "اضغطي مطولاً للتحدث"),
    "no_mic": ("Microphone unavailable", "الميكروفون غير متاح"),
    "ask": ("Ask about your screen", "اسألي عن شاشتكِ"),
    "empty": (
        "Ask about anything you can see.\nHold the microphone to talk, or press ↑ to edit your last question.",
        "اسألي عن أي شيء ترينه أمامكِ.\nاضغطي مطولاً على الميكروفون للتحدث، أو ↑ لتعديل آخر سؤال.",
    ),
    "start_screen": ("My screen", "شاشتي"),
    "start_documents": ("My documents", "مستنداتي"),
    "start_computer": ("This computer", "جهازي"),
    # permission to see the screen
    "see_ask": ("May I look at your screen? Only while you write or talk to me, and it stays on this computer.",
                "هل تسمحين لي برؤية شاشتكِ؟ فقط حين تكتبين لي أو تكلمينني، وتبقى على جهازكِ."),
    "see_allow": ("Allow", "السماح"),
    "see_restart": ("Turn DeskPilot (or Terminal) on in the settings that opened, then close DeskPilot and start it again.",
                    "فعّلي DeskPilot (أو Terminal) في الإعدادات التي فُتحت، ثم أغلقي DeskPilot وشغّليه من جديد."),
    "see_open": ("Open settings", "فتح الإعدادات"),
    "see_ready": ("I can see your screen now. Ask about it.", "صرت أرى شاشتكِ. اسألي عنها."),
    # menu bar and tray
    "tray_show": ("Show or hide", "إظهار أو إخفاء"),
    "tray_quit": ("Quit DeskPilot", "إغلاق DeskPilot"),
    # what went wrong, by kind of error
    "error_ollama_down": ("Ollama is not running. Start it with: ollama serve", "Ollama غير مشغّل. شغّليه بالأمر: ollama serve"),
    "error_model_missing": ("The model is not installed yet. Run: {command}", "الموديل غير منصّب بعد. نفّذي: {command}"),
    "error_model_output": ("I did not understand the model's reply. Try again.", "لم أفهم رد الموديل. حاولي مرة أخرى."),
    # screens
    "screen": ("Screen {n}", "الشاشة {n}"),
    "earlier": ("Also remembers: {name}", "يتذكر أيضاً: {name}"),
    "notes": ("Using notes from earlier chats: {n}", "يستعين بملاحظات سابقة: {n}"),
    # memory
    "memory": ("Memory", "الذاكرة"),
    "forget_window": ("Forget this window", "انسي هذه النافذة"),
    "forget_all": ("Forget everything", "انسي كل شيء"),
    "pause_memory": ("Pause memory", "أوقفي التذكر مؤقتاً"),
    "memory_off": ("Memory is paused", "التذكر متوقف"),
    "forgot": ("Notes forgotten: {n}", "ملاحظات نُسيت: {n}"),
    # who answers
    "local": ("On this computer", "على هذا الجهاز"),
    "who": ("Who answers", "من يجيب"),
    "control": ("Control the desktop", "التحكم بالجهاز"),
    "control_tip": ("Let it click and type, one approved step at a time", "اسمحي له بالنقر والكتابة، خطوة بخطوة بموافقتكِ"),
    "folder": ("Choose a folder", "اختاري مجلداً"),
    "folder_tip": ("The only folder it may read", "المجلد الوحيد الذي يمكنه قراءته"),
    "edits": ("May edit", "يمكنه التعديل"),
    # approval
    "approve": ("Approve", "موافقة"),
    "reject": ("Reject", "رفض"),
    "share": ("Send", "إرسال"),
    "share_not": ("Don't send", "لا ترسلي"),
    "leaves": ("This leaves your computer", "هذا يخرج من جهازكِ"),
    "to": ("To {name}", "إلى {name}"),
    "share_question": ("Your question", "سؤالكِ"),
    "share_window": ("Text of “{name}” ({n} characters)", "نص «{name}» ({n} حرفاً)"),
    "share_earlier": ("Earlier questions and answers: {n}", "أسئلة وأجوبة سابقة: {n}"),
    "share_read": ("It may read the files in {folder}", "يمكنه قراءة الملفات في {folder}"),
    "share_edit": ("It may read and change the files in {folder}", "يمكنه قراءة الملفات وتغييرها في {folder}"),
    "attach": ("Send the screenshot too", "أرسلي لقطة الشاشة أيضاً"),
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


#: Why the policy asks or refuses, in Arabic. The core writes it in English, as the audit log keeps it.
_REASONS: tuple[tuple[str, str], ...] = (
    (r"approval required for every step", "كل خطوة تحتاج موافقتكِ"),
    (r"typing a long or multi-line text", "كتابة نص طويل أو من عدة أسطر"),
    (r"submits typed text", "يرسل النص المكتوب"),
    (r"destructive shortcut (.+)", "اختصار قد يغلق شيئاً أو يحذفه: {}"),
    (r"risky button text '(.+)'", "زر حساس: {}"),
    (r"replaces the whole text of a multi-line field", "يستبدل نص الحقل كله"),
    (r"replaces the field's current text", "يستبدل النص الموجود في الحقل"),
    (r"allowed by policy", "مسموح"),
    (r"(\w+) is a read/terminal action", "لا يغيّر شيئاً على الجهاز"),
    (r"dangerous shell command; the user must run it themselves", "أمر خطر، نفّذيه بنفسكِ إن أردتِ"),
    (r"typing into a password field; the user must enter it themselves", "حقل كلمة مرور، أدخليها بنفسكِ"),
    (r"system settings or security app; the user must change it themselves", "إعدادات النظام أو تطبيق أمان، غيّريها بنفسكِ"),
    (r"(.+) is a system settings or security app; the user must change it themselves",
     "{} من إعدادات النظام أو تطبيقات الأمان، غيّريها بنفسكِ"),
    (r"the target is DeskPilot's own window", "الهدف نافذة DeskPilot نفسها"),
    (r"element (.+) is not in the current UI list", "العنصر {} لم يعد في النافذة"),
    (r"missing coordinates|missing element id|missing text to set|empty .+", "الخطوة ناقصة"),
)
_DECISIONS = {"auto": "تلقائي", "confirm": "يحتاج موافقتكِ", "deny": "ممنوع"}


def decision_words(decision: str, reason: str, language: Language) -> str:
    """The line that says what the policy decided and why. A reason without a translation stays as it is."""
    if language == "ar":
        decision = _DECISIONS.get(decision, decision)
        for pattern, words in _REASONS:
            if found := re.fullmatch(pattern, reason):
                reason = words.format(*(f"\u2068{part}\u2069" for part in found.groups()))
                break
    return f"{decision}: {reason}" if reason else decision


def error_words(kind: str, message: str, language: Language) -> str:
    """An error for people. Kinds without words of their own bring a message in both languages."""
    if kind == "model_missing" and (found := re.search(r"ollama pull \S+", message)):
        return translator(language)("error_model_missing", command=found[0])
    if kind in ("ollama_down", "model_output"):
        return translator(language)(f"error_{kind}")
    return one_language(message, language)


def detect_language(setting: str = "auto") -> Language:
    """``setting`` if it names a language, else Arabic for users with an Arabic locale or keyboard."""
    if setting in ("en", "ar"):
        return setting  # type: ignore[return-value]
    if (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").startswith("ar"):
        return "ar"
    return "ar" if _ARABIC_LAYOUTS.search(_keyboard_layouts()) else "en"


def _keyboard_layouts() -> str:
    """The layouts set in GNOME and for the whole system (GNOME uses those when it has none)."""
    if sys.platform == "win32":
        return _windows_layouts()
    if sys.platform == "darwin":
        try:
            found = subprocess.run(["defaults", "read", "com.apple.HIToolbox", "AppleEnabledInputSources"],
                                   capture_output=True, text=True, timeout=2).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        return "ara" if "Arabic" in found else ""
    found = []
    for argv in (["gsettings", "get", "org.gnome.desktop.input-sources", "sources"], ["localectl", "status"]):
        try:
            found.append(subprocess.run(argv, capture_output=True, text=True, timeout=2).stdout)
        except (OSError, subprocess.SubprocessError):
            continue
    layouts = [line for text in found for line in text.splitlines() if "xkb" in line or "Layout" in line]
    return "\n".join(layouts)


def _windows_layouts() -> str:
    import ctypes

    user = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    layouts = (ctypes.c_void_p * 32)()
    count = user.GetKeyboardLayoutList(32, layouts)
    # The low ten bits are the language; 1 is Arabic in all its countries.
    return "ara" if any((layouts[i] or 0) & 0x3FF == 1 for i in range(min(count, 32))) else ""
