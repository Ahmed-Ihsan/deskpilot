"""The popup's words, in English and Arabic."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Literal, Protocol

from deskpilot.core.grammar import Gender, speak

Language = Literal["en", "ar"]


class Translate(Protocol):
    def __call__(self, key: str, **values: object) -> str: ...

    def speak(self, text: str) -> str:
        """A text with the marks of ``grammar``, for this user and companion."""


_WORDS: dict[str, tuple[str, str]] = {
    # states
    "idle": ("Ready",
        "⟪جاهزة|جاهز⟫"),
    "listening": ("Listening", "أستمع"),
    "thinking": ("Reading the screen", "أقرأ الشاشة"),
    "thinking_quietly": ("Thinking", "أفكّر"),
    "answering": ("Answering", "أجيب"),
    "proposing": ("Choosing a step", "أختار الخطوة"),
    "awaiting_approval": ("Waiting for you",
        "⟨بانتظاركِ|بانتظارك⟩"),
    "acting": ("Working", "أنفّذ"),
    "verifying": ("Checking", "أتحقق"),
    # window
    "drag": ("Drag to move. Double-click to move back to the top.",
        "⟨اسحبي|اسحب⟩ للتحريك، ⟨وانقري|وانقر⟩ مرتين للعودة إلى الأعلى."),
    "pet": ("⟪Luna|Leo⟫. Click to talk with ⟪her|him⟫, drag to move.",
        "⟪لونا، ومعناها القمر|ليو، ومعناه الأسد⟫. ⟨انقريها لتتحدثي|انقر لتتحدث⟩ ⟪معها|معه⟫، ⟨واسحبي|واسحب⟩ للتحريك."),
    "pet_back": ("Click ⟪Luna|Leo⟫ to go back to your screen.",
        "⟨انقري|انقر⟩ ⟪لونا|ليو⟫ للعودة إلى ⟨شاشتكِ|شاشتك⟩."),
    "suhail": ("⟪Luna and her|Leo and his⟫ story",
        "⟪لونا وحكايتها|ليو وحكايته⟫"),
    "suhail_ask": ("Talk with ⟪Luna|Leo⟫",
        "⟨تحدّثي|تحدّث⟩ مع ⟪لونا|ليو⟫"),
    "suhail_empty": ("Say \"tell me your story\", or ask what ⟪her|his⟫ name means, about ⟪her|his⟫ scarf, or why an owl fears heights.",
        "⟨قولي|قل⟩ ⟪لها|له⟫ «⟨احكي|احكِ⟩ لي ⟪قصتكِ|قصتك⟫»، أو ⟨اسألي|اسأل⟩ عن معنى ⟪اسمها أو وشاحها|اسمه أو وشاحه⟫، أو لماذا ⟪تخاف بومةٌ|يخاف بومٌ⟫ المرتفعات."),
    "back": ("Back to your screen.",
        "عدنا إلى ⟨شاشتكِ.|شاشتك.⟩"),
    # documents
    "documents": ("My documents", "مستنداتي"),
    "documents_ask": ("Ask your documents",
        "⟨اسألي مستنداتكِ|اسأل مستنداتك⟩"),
    "documents_empty": ("Drop files here or press Add: PDF (also scanned), Word, Excel, PowerPoint, web pages and text. They stay on this computer.",
        "⟨أفلتي ملفاتكِ|أفلت ملفاتك⟩ هنا، أو ⟨اضغطي|اضغط⟩ «إضافة»: PDF (حتى الممسوح ضوئياً) وWord وExcel وPowerPoint وصفحات الويب والنصوص. تبقى كلها على ⟨جهازكِ.|جهازك.⟩"),
    "documents_scanning": (
        "Some pages are pictures. I am reading them in the background, about 6 seconds a page.",
        "بعض الصفحات مصوّرة. أقرؤها في الخلفية، نحو 6 ثوانٍ لكل صفحة."),
    "documents_none": ("No documents yet", "لا مستندات بعد"),
    "documents_count": ("Documents: {n}", "المستندات: {n}"),
    "documents_pages": ("pages: {n}", "صفحات: {n}"),
    "documents_scans": ("scanned, read: {done} of {n}", "ممسوح، قُرئ {done} من {n}"),
    "documents_add": ("Add", "إضافة"),
    "documents_pick": ("Documents to read", "المستندات التي يقرؤها"),
    "documents_reading": ("Reading: {n}",
        "⟪تقرأ|يقرأ⟫ الملفات: {n}"),
    "documents_ready": ("Ready. Ask about them.",
        "⟪جاهزة|جاهز⟫. ⟨اسألي|اسأل⟩ عنها."),
    "web_search": ("Search the web", "بحث في الويب"),
    "web_tip": ("Find sources on the web for what is typed, and add the ones you tick.",
        "ابحث في الويب عن مصادر لما هو مكتوب، ثم ⟨أضيفي|أضف⟩ ما ⟨تختارينه|تختاره⟩ منها."),
    "web_prefix": ("search the web for ", "ابحث في الويب عن "),
    "web_setup_title": ("Set up web search", "إعداد البحث في الويب"),
    "web_setup": (
        "This downloads SearXNG (about 290 MB) and runs it on this computer. It needs Podman or Docker.\n"
        "What leaves this computer: search phrases made from your request, which go to search engines, and the download of each "
        "source you tick. Your documents, screen and chats are not sent.",
        "سيُنزَّل برنامج SearXNG (نحو 290 ميغابايت) ويعمل على هذا الجهاز. يحتاج إلى Podman أو Docker.\n"
        "ما يخرج من الجهاز: عبارات بحث تُكتب من ⟨طلبكِ|طلبك⟩ وتصل إلى محركات البحث، وتنزيل كل مصدر ⟨تختارينه|تختاره⟩. "
        "لا يُرسل شيء من ⟨مستنداتكِ أو شاشتكِ أو محادثاتكِ|مستنداتك أو شاشتك أو محادثاتك⟩."),
    "web_setup_go": ("Set up", "إعداد"),
    "web_cancel": ("Cancel", "إلغاء"),
    "web_choose": ("Which sources should I add?", "أي المصادر أضيف؟"),
    "web_add": ("Add selected", "⟨أضيفي|أضف⟩ المحدد"),
    "web_page": ("Page", "صفحة"),
    "web_pdf": ("PDF", "PDF"),
    "web_update": ("Update web search", "تحديث البحث في الويب"),
    "web_step_setup": ("Downloading the search service. This can take a minute or more.",
        "أنزّل خدمة البحث. قد يستغرق ذلك دقيقة أو أكثر."),
    "web_step_ready": ("Web search is ready.", "البحث في الويب جاهز."),
    "web_step_phrase": ("Searching the web: {what}", "أبحث في الويب: {what}"),
    "web_step_refused": ("These search engines did not answer: {what}", "لم تجب محركات البحث هذه: {what}"),
    "web_step_fetch": ("Fetching from {what}", "أجلب من {what}"),
    "web_nothing": ("Nothing was found. Try other words.", "لم أجد شيئاً. ⟨جرّبي|جرّب⟩ كلمات أخرى."),
    "web_added": ("Sources added: {n}", "أُضيفت مصادر: {n}"),
    "source_fetched": ("{where}, fetched {day}", "{where}، جُلب في {day}"),
    "chip_answer": ("Answer my question from these", "⟪أجيبي|أجب⟫ عن سؤالي منها"),
    "documents_remove_web": ("Remove from the list and delete the downloaded copy.", "إزالة من القائمة وحذف النسخة المنزّلة."),
    "documents_remove": ("Remove {name}", "إزالة {name}"),
    "documents_remove_tip": ("Remove from the list. The file stays.", "إزالة من القائمة، ويبقى الملف نفسه."),
    "sources": ("Sources", "المصادر"),
    # a folder of code
    "project": ("A code project", "مشروع برمجي"),
    "project_pick": ("The project's folder", "مجلد المشروع"),
    "project_ask": ("Ask about the project",
        "⟨اسألي|اسأل⟩ عن المشروع"),
    "project_opening": ("Looking at the folder…", "أنظر في المجلد…"),
    "project_files": ("\u2068{name}\u2069: {n} files", "\u2068{name}\u2069، عدد الملفات: {n}"),
    "project_start": ("Start from: {names}", "ملفات البداية: {names}"),
    "project_more": ("It is very large, so I only look at {n} files. Choose a folder inside it for the rest.",
        "المجلد كبير جداً، فأنظر في {n} ملف فقط. ⟨اختاري|اختر⟩ مجلداً داخله للباقي."),
    "project_ready": ("Ready. I search and read here, and change nothing. It all stays on this computer.",
        "⟪جاهزة|جاهز⟫. أبحث وأقرأ هنا ولا أغيّر شيئاً، ويبقى كل شيء على ⟨جهازكِ.|جهازك.⟩"),
    "project_search": ("… Search: \u2068{name}\u2069 ({n})", "… بحث: \u2068{name}\u2069 ({n})"),
    "project_read": ("… Read: \u2068{name}\u2069", "… قراءة: \u2068{name}\u2069"),
    "project_list": ("… Files in \u2068{name}\u2069 ({n})", "… ملفات \u2068{name}\u2069 ({n})"),
    "project_unchecked": ("Named without having been read, so check it yourself: {names}",
        "ذُكر دون أن يُقرأ، ⟨فتحققي منه بنفسكِ|فتحقق منه بنفسك⟩: {names}"),
    "code_copy": ("Copy", "نسخ"),
    "code_copied": ("Copied", "نُسخ"),
    "code_plain": ("Code", "كود"),
    "source_page": ("{name}, page {n}", "{name}، صفحة {n}"),
    # warnings
    "alert_title": ("⟪Luna|Leo⟫ noticed something",
        "⟪لاحظت لونا|لاحظ ليو⟫ شيئاً"),
    "alert_open": ("Show the gauges",
        "عرض العدّادات"),
    "advice_memory": ("Save your work and close what you don't need.",
        "⟨احفظي عملكِ، وأغلقي|احفظ عملك، وأغلق⟩ ما لا ⟨تحتاجينه.|تحتاجه.⟩"),
    "advice_swap": ("Save your work and close what you don't need.",
        "⟨احفظي عملكِ، وأغلقي|احفظ عملك، وأغلق⟩ ما لا ⟨تحتاجينه.|تحتاجه.⟩"),
    "advice_disk": ("Free some space before it runs out.",
        "⟨حرّري|حرّر⟩ بعض المساحة قبل أن تنفد."),
    "advice_cpu_heat": ("Let it breathe: check that the vents are clear.",
        "⟨دعيه|دعه⟩ يتنفس: ⟨تأكدي|تأكد⟩ أن فتحات التهوية غير مسدودة."),
    "advice_gpu_heat": ("Let it breathe: check that the vents are clear.",
        "⟨دعيه|دعه⟩ يتنفس: ⟨تأكدي|تأكد⟩ أن فتحات التهوية غير مسدودة."),
    "advice_battery": ("Plug it in soon.",
        "⟨أوصليه|أوصله⟩ بالكهرباء قريباً."),
    # this computer
    "computer": ("This computer's gauges", "عدّادات الجهاز"),
    "computer_ask": ("Ask about this computer",
        "⟨اسألي|اسأل⟩ عن ⟨جهازكِ|جهازك⟩"),
    "computer_empty": ("Ask why it is slow or hot, what uses the memory, or how much space is left.",
        "⟨اسألي|اسأل⟩ لماذا ⟨جهازكِ|جهازك⟩ بطيء أو ساخن، أو ما الذي يستهلك الذاكرة، أو كم بقي من المساحة."),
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
    "mic": ("Hold to talk",
        "⟨اضغطي|اضغط⟩ مطولاً للتحدث"),
    "no_mic": ("Microphone unavailable", "الميكروفون غير متاح"),
    "ask": ("Ask about your screen",
        "⟨اسألي|اسأل⟩ عن ⟨شاشتكِ|شاشتك⟩"),
    "ask_unseen": ("Ask me anything", "⟨اسألي|اسأل⟩ عن أي شيء"),
    "empty": ("Ask about anything you can see.\nHold the microphone to talk, or press ↑ to edit your last question.",
        "⟨اسألي|اسأل⟩ عن أي شيء ⟨ترينه أمامكِ.\nاضغطي|تراه أمامك.\nاضغط⟩ مطولاً على الميكروفون للتحدث، أو ↑ لتعديل آخر سؤال."),
    "start_screen": ("My screen", "شاشتي"),
    "start_documents": ("My documents", "مستنداتي"),
    "start_computer": ("This computer", "جهازي"),
    # permission to see the screen
    "see_ask": ("May I look at your screen? Only while you write or talk to me, and it stays on this computer.",
        "هل ⟨تسمحين|تسمح⟩ لي برؤية ⟨شاشتكِ؟|شاشتك؟⟩ فقط حين ⟨تكتبين|تكتب⟩ لي أو ⟨تكلمينني،|تكلمني،⟩ وتبقى على ⟨جهازكِ.|جهازك.⟩"),
    "see_allow": ("Allow", "السماح"),
    "see_restart": ("Turn DeskPilot (or Terminal) on in the settings that opened, then close DeskPilot and start it again.",
        "⟨فعّلي|فعّل⟩ DeskPilot (أو Terminal) في الإعدادات التي فُتحت، ثم ⟨أغلقي|أغلق⟩ DeskPilot ⟨وشغّليه|وشغّله⟩ من جديد."),
    "see_open": ("Open settings", "فتح الإعدادات"),
    "see_ready": ("I can see your screen now. Ask about it.",
        "صرت أرى ⟨شاشتكِ. اسألي|شاشتك. اسأل⟩ عنها."),
    "seeing": ("I look at your screen when you ask about it. Click to turn that off.",
        "أنظر إلى ⟨شاشتكِ حين تسألين عنها. اضغطي|شاشتك حين تسأل عنها. اضغط⟩ لإيقاف ذلك."),
    "eye_is_off": ("This needs a look at your screen, which is turned off. The eye at the top turns it on.",
        "هذا يحتاج رؤية ⟨شاشتكِ وهي متوقفة. شغّليها|شاشتك وهي متوقفة. شغّلها⟩ بزر العين في الأعلى."),
    "not_seeing": ("I do not look at your screen. Click to turn it on.",
        "لا أرى ⟨شاشتكِ. اضغطي|شاشتك. اضغط⟩ لتشغيل ذلك."),
    # menu bar and tray
    "tray_show": ("Show or hide", "إظهار أو إخفاء"),
    "quit": ("Quit DeskPilot", "إغلاق DeskPilot"),
    # what went wrong, by kind of error
    "error_ollama_down": ("The engine for the models is not running. Open Choices, then Companion, language and models.",
        "محرّك النماذج لا يعمل. ⟨افتحي|افتح⟩ الخيارات، ثم «الرفيق واللغة والنماذج»."),
    "error_model_missing": ("A model is missing: {name}. Open Choices, then Companion, language and models, to download it.",
        "ينقصني نموذج: {name}. ⟨افتحي|افتح⟩ الخيارات، ثم «الرفيق واللغة والنماذج» لتنزيله."),
    "error_model_output": ("I did not understand the model's reply. Try again.",
        "لم أفهم رد الموديل. ⟨حاولي|حاول⟩ مرة أخرى."),
    # screens
    "screen": ("Screen {n}", "الشاشة {n}"),
    "earlier": ("Also remembers: {name}",
        "⟪تتذكر|يتذكر⟫ أيضاً: {name}"),
    "notes": ("Using notes from earlier chats: {n}",
        "⟪تستعين|يستعين⟫ بملاحظات سابقة: {n}"),
    # memory
    "memory": ("Memory", "الذاكرة"),
    "forget_window": ("Forget this window",
        "⟨انسي|انسَ⟩ هذه النافذة"),
    "forget_all": ("Forget everything",
        "⟨انسي|انسَ⟩ كل شيء"),
    "pause_memory": ("Pause memory",
        "⟨أوقفي|أوقف⟩ التذكر مؤقتاً"),
    "memory_off": ("Memory is paused", "التذكر متوقف"),
    "forgot": ("Notes forgotten: {n}", "ملاحظات نُسيت: {n}"),
    # who answers
    "local": ("On this computer", "على هذا الجهاز"),
    "who": ("Who answers", "من يجيب"),
    "control": ("Control the desktop", "التحكم بالجهاز"),
    "control_tip": ("Let ⟪her|him⟫ click and type, one approved step at a time",
        "⟨اسمحي|اسمح⟩ ⟪لها|له⟫ بالنقر والكتابة، خطوة بخطوة ⟨بموافقتكِ|بموافقتك⟩"),
    "folder": ("Choose a folder",
        "⟨اختاري|اختر⟩ مجلداً"),
    "folder_tip": ("The only folder it may read", "المجلد الوحيد الذي يمكنه قراءته"),
    "edits": ("May edit", "يمكنه التعديل"),
    # approval
    "approve": ("Approve", "موافقة"),
    "reject": ("Reject", "رفض"),
    "share": ("Send", "إرسال"),
    "share_not": ("Don't send",
        "لا ⟨ترسلي|ترسل⟩"),
    "leaves": ("This leaves your computer",
        "هذا يخرج من ⟨جهازكِ|جهازك⟩"),
    "to": ("To {name}", "إلى {name}"),
    "share_question": ("Your question",
        "⟨سؤالكِ|سؤالك⟩"),
    "share_window": ("Text of “{name}” ({n} characters)", "نص «{name}» ({n} حرفاً)"),
    "share_earlier": ("Earlier questions and answers: {n}", "أسئلة وأجوبة سابقة: {n}"),
    "share_read": ("It may read the files in {folder}", "يمكنه قراءة الملفات في {folder}"),
    "share_edit": ("It may read and change the files in {folder}", "يمكنه قراءة الملفات وتغييرها في {folder}"),
    "attach": ("Send the screenshot too",
        "⟨أرسلي|أرسل⟩ لقطة الشاشة أيضاً"),
    # specialties and tools
    "start_title": ("How can I help with {field}?", "كيف ⟨أساعدكِ|أساعدك⟩ في {field}؟"),
    "start_tip": ("Pick one, or write your question. For a text: copy it first.",
                  "⟨اختاري واحدة أو اكتبي سؤالكِ|اختر واحدة أو اكتب سؤالك⟩. وللنصوص: ⟨انسخي|انسخ⟩ النص أولاً."),
    "tools": ("Tools", "أدوات"),
    "tools_tip": ("For a text you copied, a lecture, or a lesson", "لنصٍّ منسوخ أو محاضرة أو درس"),
    "copy_first": ("Copy the text first, then press this again.", "⟨انسخي|انسخ⟩ النص أولاً، ثم ⟨اضغطي|اضغط⟩ هنا مرة أخرى."),
    "too_long": ("That is a long text; I work on its beginning.", "النص طويل، سأعمل على أوله."),
    "settings": ("Choices", "الخيارات"),
    "specialty": ("Specialty", "التخصص"),
    "specialty_new": ("New specialty…", "تخصص جديد…"),
    "specialty_remove": ("Remove “{name}”", "حذف «{name}»"),
    "specialty_now": ("Now specialised in: {name}", "صار تخصصي: {name}"),
    "original_size": ("Original size", "الحجم الأصلي"),
    "text_size": ("Text size: {n}%", "\u200fحجم النص: {n}%\u200f"),
    "text_larger": ("Larger", "\u200fتكبير"),
    "text_smaller": ("Smaller", "\u200fتصغير"),
    "text_usual": ("Usual size", "\u200fالحجم المعتاد"),
    "change_companion": ("Companion, language and models…", "الرفيق واللغة والنماذج…"),
    # linked phones
    "phones": ("Phones…", "الهواتف…"),
    "phone_title": ("Ask from your phone", "⟨اسألي|اسأل⟩ من ⟨هاتفكِ|هاتفك⟩"),
    "phone_active": ("Answering your phone", "أجيب عن سؤال من ⟨هاتفكِ|هاتفك⟩"),
    "phone_about": ("Your phone asks, and the models on this computer answer over your local network. It works without internet. "
                    "A phone never sees the screen and cannot control the computer.",
                    "⟨تسألين|تسأل⟩ من الهاتف، فتجيب نماذج هذا الحاسوب عبر الشبكة المحلية، حتى بلا إنترنت. "
                    "لا يرى الهاتف الشاشة ولا يتحكم بالحاسوب."),
    "phone_scan": ("Open DeskPilot on your phone and scan this code. It links one phone and is valid for 5 minutes, "
                   "then a new one appears. Both must be on the same network.",
                   "⟨افتحي|افتح⟩ تطبيق DeskPilot في الهاتف ⟨وامسحي|وامسح⟩ هذا الرمز. يربط هاتفًا واحدًا وصالح مدة 5 دقائق، "
                   "ثم يظهر رمز جديد. يجب أن يكون الجهازان على الشبكة نفسها."),
    "phone_no_network": ("This computer is on no local network. Join a Wi-Fi network or the hotspot of your phone, then open "
                         "this window again.",
                         "هذا الحاسوب غير متصل بشبكة محلية. ⟨اتصلي|اتصل⟩ بشبكة واي فاي أو بنقطة اتصال ⟨هاتفكِ|هاتفك⟩، "
                         "ثم ⟨افتحي|افتح⟩ هذه النافذة من جديد."),
    "phone_port": ("Another program uses the port that phones need. Close it, or set another one with [phone] port in the "
                   "configuration.",
                   "يستخدم برنامج آخر المنفذ الذي تحتاجه الهواتف. ⟨أغلقيه|أغلقه⟩، أو ⟨اختاري|اختر⟩ منفذًا آخر في الإعدادات "
                   "‎([phone] port)‎."),
    "phone_on": ("Let phones ask", "السماح للهواتف"),
    "phone_off": ("Switch off", "إيقاف السماح"),
    "phone_copy": ("Copy link", "نسخ الرابط"),
    "phone_copied": ("Copied", "نُسخ"),
    "phone_code": ("QR code that links a phone", "رمز QR لربط هاتف"),
    "phone_linked": ("Linked phones", "الهواتف المربوطة"),
    "phone_remove": ("Remove", "إزالة"),
    "phone_remove_sure": ("Really remove?", "تأكيد الإزالة؟"),
    "phone_close": ("Close", "إغلاق"),
    # lectures and lessons
    "lecture_pick": ("A lecture: document or recording", "محاضرة: مستند أو تسجيل"),
    "lecture_files": ("Lectures", "محاضرات"),
    "lecture_start": ("Lecture: {name}", "محاضرة: {name}"),
    "hearing": ("Heard {done} of {total}", "أسمع {done} من {total}"),
    "reading": ("Page {done} of {total}", "أقرأ {done} من {total}"),
    "noting": ("Notes {done} of {total}", "أدوّن {done} من {total}"),
    "lesson": ("Lesson", "الدرس"),
    "lesson_ask": ("Answer, or ask your teacher", "⟨أجيبي أو اسألي|أجب أو اسأل⟩"),
    "lesson_teach": ("Teach me this, step by step.", "⟪علّميني|علّمني⟫ هذا خطوة بخطوة."),
    "lesson_quiz": ("Test me on this.", "⟪اختبريني|اختبرني⟫ في هذا."),
    "lesson_go_on": ("I understood. Go on.", "فهمت، ⟪أكملي|أكمل⟫."),
    "lesson_again": ("I did not understand. Explain it another way.", "لم أفهم، ⟪اشرحيها|اشرحها⟫ بطريقة أخرى."),
    "lesson_over": ("The lesson is over.", "انتهى الدرس."),
    "chip_teach": ("Teach me", "⟪علّميني|علّمني⟫"),
    "chip_quiz": ("Test me", "اختبار"),
    "chip_go_on": ("Got it, go on", "فهمت، نكمل"),
    "chip_again": ("Another way", "بطريقة أخرى"),
    "chip_end": ("End", "إنهاء"),
    "chip_copy": ("Copy", "نسخ"),
    "copied": ("Copied", "نُسخ"),
    # first start
    "setup_who": ("Who keeps you company?", "من يرافقك؟"),
    "setup_luna": ("Luna", "لونا"),
    "setup_luna_means": ("It means the moon", "ومعناها القمر"),
    "setup_leo": ("Leo", "ليو"),
    "setup_leo_means": ("It means the lion", "ومعناه الأسد"),
    "setup_address": ("How shall I address you?", "كيف أخاطبك؟"),
    "setup_f": ("As a woman", "أنتِ"),
    "setup_m": ("As a man", "أنتَ"),
    "setup_next": ("Next", "التالي"),
    "setup_back": ("Back", "رجوع"),
    "setup_what": ("What shall I specialise in?", "ما تخصصي؟"),
    "setup_other": ("Something else", "تخصص آخر"),
    "setup_other_hint": ("Describe your work, for example: I am a pharmacist and compare medicines",
                         "⟨اكتبي مجالكِ|اكتب مجالك⟩، مثل: صيدلانية وأقارن بين الأدوية"),
    "setup_later": ("You can change this at any time.", "يمكن تغيير كل هذا في أي وقت."),
    "setup_prepare": ("One button, and I am ready", "زر واحد وأكون ⟪جاهزة|جاهزاً⟫"),
    "setup_machine": ("This computer: {memory} GB of memory, {free} GB free",
                      "⟨جهازكِ|جهازك⟩: ذاكرة {memory} GB، والمساحة الفارغة {free} GB"),
    "setup_small": ("A light model suits it: quick, and good for everyday questions.",
                    "يناسبه نموذج خفيف: سريع، وجيد للأسئلة اليومية."),
    "setup_medium": ("A medium model suits it: a good balance.", "يناسبه نموذج متوسط: توازن جيد بين السرعة والدقة."),
    "setup_large": ("The full models suit it: the most exact answers.", "تناسبه النماذج الكاملة: أدق الإجابات."),
    "setup_size": ("Download: about {size} GB, once. Afterwards I work without the internet.",
                   "التنزيل: نحو {size} GB مرة واحدة، وبعدها أعمل من دون إنترنت."),
    "setup_nothing": ("Everything is here already.", "كل شيء موجود على الجهاز."),
    "setup_deaf": ("Voice questions need a computer with more memory; typing works.",
                   "الأسئلة الصوتية تحتاج ذاكرة أكبر، والكتابة تعمل."),
    "setup_go": ("Prepare everything", "تجهيز كل شيء"),
    "setup_skip": ("Later", "لاحقاً"),
    "setup_engine": ("The engine that runs the models", "المحرّك الذي يشغّل النماذج"),
    "setup_model": ("The model that answers", "النموذج الذي يجيب"),
    "setup_voice": ("The model that hears you", "النموذج الذي ⟨يسمعكِ|يسمعك⟩"),
    "setup_embed": ("Search in your files", "البحث في ⟨ملفاتكِ|ملفاتك⟩"),
    "setup_special": ("The model for your specialty", "نموذج خاص ⟨بتخصصكِ|بتخصصك⟩"),
    "setup_done_part": ("ready", "جاهز"),
    "setup_of": ("{done} of {total} GB", "{done} من {total} GB"),
    "setup_free": ("You can go on working. If it stops, it continues from the same place.",
                   "⟨يمكنكِ|يمكنك⟩ متابعة العمل. وإن انقطع التنزيل، يكمل من حيث توقف."),
    "setup_again": ("Try again", "إعادة المحاولة"),
    "setup_open_page": ("Open the page", "فتح الصفحة"),
    "setup_network": ("The download stopped. Check the internet, then try again.",
                      "توقف التنزيل. ⟨تأكدي|تأكد⟩ من الإنترنت ثم ⟨أعيدي|أعد⟩ المحاولة."),
    "setup_disk": ("There is not enough space on the disk: {need} GB are needed.",
                   "المساحة على القرص لا تكفي، والمطلوب {need} GB."),
    "setup_engine_start": ("The engine did not start. Try again, or restart the computer.",
                           "لم يعمل المحرّك. ⟨أعيدي المحاولة أو أعيدي|أعد المحاولة أو أعد⟩ تشغيل الجهاز."),
    "setup_engine_check": ("The downloaded file was damaged, so I deleted it. Try again.",
                           "وصل الملف تالفاً فحذفته. ⟨أعيدي|أعد⟩ المحاولة."),
    "setup_engine_page": ("Install Ollama from its page: download, open, done. I go on by myself as soon as it runs.",
                          "بقيت خطوة واحدة: ⟨نزّلي|نزّل⟩ Ollama من صفحته ⟨وافتحيه|وافتحه⟩، وسأكمل وحدي حين يعمل."),
    "setup_failed_model": ("One model could not be downloaded. Try again.", "تعذر تنزيل أحد النماذج. ⟨أعيدي|أعد⟩ المحاولة."),
    "setup_ready": ("Ready!", "⟪جاهزة!|جاهز!⟫"),
    "setup_ready_text": ("Everything stays on this computer. Ask me about your screen, or press one of the ready-made buttons.",
                         "كل شيء يبقى على ⟨جهازكِ|جهازك⟩. ⟨اسأليني عن شاشتكِ، أو اضغطي|اسألني عن شاشتك، أو اضغط⟩ أحد الأزرار الجاهزة."),
    "setup_start": ("Start", "لنبدأ"),
    # a specialty written for the user
    "pack_title": ("A new specialty", "تخصص جديد"),
    "pack_text": ("Describe your work in a sentence or two. I prepare buttons and a way of answering for it, and you see them before "
                  "they are used.",
                  "⟨صفي مجالكِ|صف مجالك⟩ بجملة أو جملتين. سأجهّز له أزراراً وطريقة إجابة، ⟨وترينها|وتراها⟩ قبل أن تعمل."),
    "pack_build": ("Prepare it", "تجهيز"),
    "pack_building": ("Preparing it…", "أجهّزه الآن…"),
    "pack_review": ("Does this fit?", "هل يناسبك هذا؟"),
    "pack_how": ("How I answer", "طريقة إجابتي"),
    "pack_rules": ("In medicine, law, money and safety I help you learn; I do not replace a professional.",
                   "في الطب والقانون والمال والسلامة أساعد على الفهم، ولا أغني عن المختص."),
    "pack_accept": ("Use it", "اعتماد"),
    "pack_retry": ("Prepare it again", "إعادة التجهيز"),
    "pack_failed": ("That did not work. Describe it in other words.", "لم ينجح هذا. ⟨صفيه|صفه⟩ بكلمات أخرى."),
    "pack_no_model": ("The models have to be installed first.", "يجب تجهيز النماذج أولاً."),
    "cancel": ("Cancel", "إلغاء"),
    "recording_failed": ("Recording failed", "فشل التسجيل"),
}
#: Keyboard layouts that mean the user writes Arabic.
_ARABIC_LAYOUTS = re.compile(r"\b(ara|iq|eg|sy|ma|dz)\b")
_ARABIC_LETTER = re.compile("[ء-ي]")


def translator(language: Language, address: Gender = "f", companion: Gender = "f") -> Translate:
    """``address``: how the user is spoken to; ``companion``: who speaks."""
    index = 1 if language == "ar" else 0

    def translate(key: str, **values: object) -> str:
        if language == "ar":  # keeps names and paths readable inside a right-to-left sentence
            values = {k: f"\u2068{v}\u2069" if isinstance(v, str) else v for k, v in values.items()}
        return speak(_WORDS[key][index], address, companion).format(**values)

    translate.speak = lambda text: speak(text, address, companion)  # type: ignore[attr-defined]
    return translate  # type: ignore[return-value]


def one_language(message: str, language: Language, address: Gender = "f", companion: Gender = "f") -> str:
    """The core writes a few messages as "English / عربي"; keep the half the user reads."""
    message = speak(message, address, companion)
    english, slash, arabic = message.partition(" / ")
    if not slash or _ARABIC_LETTER.search(english) or not _ARABIC_LETTER.search(arabic):
        return message
    return arabic if language == "ar" else english


#: Why the policy asks or refuses, in Arabic. The core writes it in English, as the audit log keeps it.
_REASONS: tuple[tuple[str, str], ...] = (
    (r"approval required for every step", "كل خطوة تحتاج ⟨موافقتكِ|موافقتك⟩"),
    (r"typing a long or multi-line text", "كتابة نص طويل أو من عدة أسطر"),
    (r"submits typed text", "يرسل النص المكتوب"),
    (r"destructive shortcut (.+)", "اختصار قد يغلق شيئاً أو يحذفه: {}"),
    (r"risky button text '(.+)'", "زر حساس: {}"),
    (r"replaces the whole text of a multi-line field", "يستبدل نص الحقل كله"),
    (r"replaces the field's current text", "يستبدل النص الموجود في الحقل"),
    (r"allowed by policy", "مسموح"),
    (r"(\w+) is a read/terminal action", "لا يغيّر شيئاً على الجهاز"),
    (r"dangerous shell command; the user must run it themselves", "أمر خطر، ⟨نفّذيه بنفسكِ|نفّذه بنفسك⟩ إن ⟨أردتِ|أردت⟩"),
    (r"typing into a password field; the user must enter it themselves", "حقل كلمة مرور، ⟨أدخليها بنفسكِ|أدخلها بنفسك⟩"),
    (r"system settings or security app; the user must change it themselves", "إعدادات النظام أو تطبيق أمان، ⟨غيّريها بنفسكِ|غيّرها بنفسك⟩"),
    (r"(.+) is a system settings or security app; the user must change it themselves",
     "{} من إعدادات النظام أو تطبيقات الأمان، ⟨غيّريها بنفسكِ|غيّرها بنفسك⟩"),
    (r"the target is DeskPilot's own window", "الهدف نافذة DeskPilot نفسها"),
    (r"element (.+) is not in the current UI list", "العنصر {} لم يعد في النافذة"),
    (r"missing coordinates|missing element id|missing text to set|empty .+", "الخطوة ناقصة"),
)
_DECISIONS = {"auto": "تلقائي", "confirm": "يحتاج ⟨موافقتكِ|موافقتك⟩", "deny": "ممنوع"}


def decision_words(decision: str, reason: str, language: Language, address: Gender = "f") -> str:
    """The line that says what the policy decided and why. A reason without a translation stays as it is."""
    if language == "ar":
        decision = _DECISIONS.get(decision, decision)
        for pattern, words in _REASONS:
            if found := re.fullmatch(pattern, reason):
                reason = words.format(*(f"\u2068{part}\u2069" for part in found.groups()))
                break
    return speak(f"{decision}: {reason}" if reason else decision, address)


def error_words(kind: str, message: str, language: Language, address: Gender = "f", companion: Gender = "f") -> str:
    """An error for people. Kinds without words of their own bring a message in both languages."""
    if kind == "model_missing" and (found := re.search(r"ollama pull (\S+)", message)):
        return translator(language, address, companion)("error_model_missing", name=found[1])
    if kind in ("ollama_down", "model_output"):
        return translator(language, address, companion)(f"error_{kind}")
    return one_language(message, language, address, companion)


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
