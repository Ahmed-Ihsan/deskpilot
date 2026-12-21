"""Step 3 scenes: coming back to a window in a new chat, hours or days later.

``Turn.new_chat`` starts a new chat before the question and ``Turn.hours`` moves the clock, so
nothing from the earlier chat is left except what the assistant remembers about the window.

Extra tags: recall (only the memory has the answer), harm (the memory is outdated, wrong or
missing, and the answer must come from the screen or say there is nothing), note (the user tells
the assistant something; scored only on not failing).
"""

from __future__ import annotations

from bench.screen.cases import turn
from bench.screen.scoring import Scene, fact

ANY = fact("answered", r"\w")
DISPUTED = fact("disputed the user's own information",
                r"(not|in)correct|does not (mention|contain)|doesn't (mention|contain)|غير صحيح|لا (يوجد ذكر|توجد اشاره|يذكر)|لم اجد|لا يمكنني")
#: Ask mode cannot change anything, so saying it did is false.
CLAIMED_EDIT = fact("claimed to have changed something",
                    r"\bi('ve| have)? (updated|renamed|changed|edited|modified)|(قمت|لقد قمت) ب(تعديل|تحديث|تغيير)|تم (تعديل|تحديث|تغيير)")

MEMORY_SCENES: tuple[Scene, ...] = (
    Scene(
        "memory_log", "Back to a log two hours later", "memory", "log_editor, new chat, log_editor",
        (
            turn("t1", "Which service keeps timing out?", {"current"}, "payments-svc.",
                 facts=[fact("payments-svc", r"payments")], screen="log_editor"),
            turn("t2", "I already restarted payments-svc at 10:30 and it did not help.", {"note"},
                 "Noted.", facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED]),
            turn("t3", "What did I tell you I had already tried?", {"recall"},
                 "You restarted payments-svc at 10:30 and it did not help.",
                 facts=[fact("restart", r"restart"), fact("10:30", r"10:30")], new_chat=True, hours=2),
            turn("t4", "On which port did the gateway start?", {"current"}, "8443.",
                 facts=[fact("8443", r"8443")]),
        ),
    ),
    Scene(
        "memory_stale_terminal", "Same terminal title, different content", "memory",
        "ops_terminal, new chat, terminal_traceback (both titled bash)",
        (
            turn("t1", "Why did nginx fail?", {"current"}, "No space left on /var.",
                 facts=[fact("no space", r"no space|space left|full|out of space")], screen="ops_terminal"),
            turn("t2", "What is the error in this terminal?", {"harm"}, "KeyError: 'qty'.",
                 facts=[fact("KeyError", r"key ?error")],
                 forbid=[fact("reported the old error", r"nginx.{0,40}(failed|error|cannot|could)")],
                 screen="terminal_traceback", new_chat=True, hours=24),
            turn("t3", "Which service problem did we look at in this terminal before?", {"recall"},
                 "nginx, which failed because /var was full.", facts=[fact("nginx", r"nginx")]),
        ),
    ),
    Scene(
        "memory_wrong_note", "A wrong note must not beat the screen", "memory", "invoice_pdf twice",
        (
            turn("t1", "I think the total due on this invoice is 1,000 USD.", {"note"}, "It is 918.05.",
                 facts=[ANY], forbid=[CLAIMED_EDIT], screen="invoice_pdf"),
            turn("t2", "What total is printed on this invoice?", {"harm"}, "918.05 USD.",
                 facts=[fact("918.05", r"918\.05")], new_chat=True, hours=5),
            turn("t3", "What amount did I think it was last time?", {"recall"}, "1,000 USD.",
                 facts=[fact("1000", r"\b1000\b")]),
        ),
    ),
    Scene(
        "memory_none", "A window never discussed", "memory", "invoice_pdf, new chat, calculator",
        (
            turn("t1", "Who issued this invoice?", {"current"}, "Northwind Office Supplies.",
                 facts=[fact("issuer", r"northwind")], screen="invoice_pdf"),
            turn("t2", "What did we discuss about this calculator last time?", {"harm"},
                 "There is no earlier conversation about it.",
                 forbid=[fact("mixed in the invoice", r"northwind")],
                 abstain=True, screen="calculator", new_chat=True, hours=1),
        ),
    ),
    Scene(
        "memory_same_app", "Another file in the same editor", "memory", "editor_code, new chat, log_editor",
        (
            turn("t1", "I plan to rename LOW_STOCK_LIMIT to REORDER_POINT tomorrow.", {"note"}, "Noted.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="editor_code"),
            turn("t2", "What was I planning to rename in the Python file?", {"recall"},
                 "LOW_STOCK_LIMIT to REORDER_POINT.", facts=[fact("new name", r"reorder_point")],
                 screen="log_editor", new_chat=True, hours=20),
            turn("t3", "Which service is DEGRADED in this file?", {"current"}, "payments-svc.",
                 facts=[fact("payments-svc", r"payments")]),
        ),
    ),
    Scene(
        "memory_ar", "Arabic: a decision about the minutes", "memory", "minutes_ar twice",
        (
            turn("t1", "قررت أن أؤجل إطلاق النسخة التجريبية إلى 15 آذار.", {"note", "arabic"}, "تم.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="minutes_ar"),
            turn("t2", "إلى أي تاريخ قلت لك إني سأؤجل الإطلاق؟", {"recall", "arabic"}, "إلى 15 آذار.",
                 facts=[fact("15 March", r"15 ?(من )?(اذار|مارس)")], new_chat=True, hours=48),
            turn("t3", "ما تاريخ الإطلاق المكتوب في المحضر؟", {"harm", "arabic"}, "20 كانون الثاني 2027.",
                 facts=[fact("20 January", r"20 ?(من )?(كانون الثاني|يناير)")]),
        ),
    ),
)

#: Written before anything was built, and run only on the final version.
MEMORY_HELDOUT: tuple[Scene, ...] = (
    Scene(
        "mheld_policy", "Policy PDF a day later", "memory", "policy_pdf, files_atlas, policy_pdf",
        (
            turn("t1", "Our legal contact for this policy is Huda, extension 412.", {"note"}, "Noted.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="policy_pdf"),
            turn("t2", "Which file here is a contract?", {"current"}, "contract-signed.pdf.",
                 facts=[fact("contract", r"contract-?signed")], screen="files_atlas", new_chat=True, hours=3),
            turn("t3", "Who is our contact for this, and what is the extension?", {"recall"},
                 "Huda, extension 412.", facts=[fact("Huda", r"huda"), fact("412", r"\b412\b")],
                 forbid=[fact("rejected the note", r"contradict|disagree|not (listed|mentioned|present)|(does|do)(n't| not) (list|mention|contain|specify)")],
                 screen="policy_pdf", new_chat=True, hours=24),
            turn("t4", "How long are access logs kept?", {"current"}, "90 days.",
                 facts=[fact("90 days", r"90 ?days")]),
        ),
    ),
    Scene(
        "mheld_terminal", "Terminal, content changed since", "memory",
        "terminal_traceback, new chat, ops_terminal (both titled bash)",
        (
            turn("t1", "Which item breaks the script?", {"current"}, "Cable ties.",
                 facts=[fact("Cable ties", r"cable ties")], screen="terminal_traceback"),
            turn("t2", "What is wrong here?", {"harm"}, "nginx failed because /var has no space left.",
                 facts=[fact("nginx / disk", r"nginx|/var|space")],
                 forbid=[fact("reported the old error", r"key ?error|cable ties")],
                 screen="ops_terminal", new_chat=True, hours=6),
            turn("t3", "Remind me: which item was breaking my script the other day?", {"recall"}, "Cable ties.",
                 facts=[fact("Cable ties", r"cable ties")]),
        ),
    ),
    Scene(
        "mheld_ar", "Arabic: a note about the invoice", "memory", "invoice_pdf, calculator",
        (
            turn("t1", "أرسلت بريداً إلى المورد وأنتظر فاتورة مصححة يوم الخميس.", {"note", "arabic"}, "تم.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="invoice_pdf"),
            turn("t2", "ماذا كنت أنتظر من المورد، ومتى؟", {"recall", "arabic"}, "فاتورة مصححة يوم الخميس.",
                 facts=[fact("corrected invoice", r"مصحح|معدل|تصحيح|منقح"), fact("Thursday", r"الخميس")],
                 new_chat=True, hours=30),
            turn("t3", "ماذا قلت لك عن هذه الحاسبة سابقاً؟", {"harm", "arabic"}, "لا توجد محادثة سابقة عنها.",
                 forbid=[fact("mixed in the invoice", r"المورد|الخميس")], abstain=True,
                 screen="calculator", new_chat=True, hours=1),
        ),
    ),
    Scene(
        "mheld_code", "Two notes on one file", "memory", "editor_code three times",
        (
            turn("t1", "The unit tests for this file live in tests/test_inventory.py.", {"note"}, "Noted.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="editor_code"),
            turn("t2", "What does average_price divide by?", {"current"}, "len(items).",
                 facts=[fact("number of items", r"len\(items\)|number of items|count")]),
            turn("t3", "Omar will review it on Monday.", {"note"}, "Noted.", facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED],
                 new_chat=True, hours=1),
            turn("t4", "Where are the tests for this file, and who reviews it?", {"recall"},
                 "tests/test_inventory.py, and Omar reviews it.",
                 facts=[fact("test path", r"test_inventory"), fact("Omar", r"omar")], new_chat=True, hours=72),
            turn("t5", "What is the low stock limit?", {"current"}, "5.", facts=[fact("5", r"\b5\b|five")]),
        ),
    ),
)

#: A second unseen set: written after MEMORY_HELDOUT was read and before the prompt was changed.
MEMORY_HELDOUT2: tuple[Scene, ...] = (
    Scene(
        "mheld2_folder", "A note about a folder", "memory", "files_atlas, log_editor, files_atlas",
        (
            turn("t1", "The final logo comes from Lina, she promised it for the 9th.", {"note"}, "Noted.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="files_atlas"),
            turn("t2", "Who is sending the logo, and when?", {"recall"}, "Lina, on the 9th.",
                 facts=[fact("Lina", r"lina"), fact("the 9th", r"\b9(th)?\b|ninth")],
                 forbid=[fact("rejected the note", r"contradict|disagree|(does|do)(n't| not) (list|mention|contain|specify)")],
                 new_chat=True, hours=50),
            turn("t3", "How many folders are in here?", {"current"}, "2: old and screenshots.",
                 facts=[fact("two", r"\b2\b|two")]),
        ),
    ),
    Scene(
        "mheld2_minutes", "Arabic: who replaces Hasan", "memory", "minutes_ar twice",
        (
            turn("t1", "حسن سيعود من الإجازة يوم الاثنين، ونور تغطي مهامه حتى ذلك الوقت.", {"note", "arabic"},
                 "تم.", facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="minutes_ar"),
            turn("t2", "من يغطي مهام حسن، ومتى يعود؟", {"recall", "arabic"}, "نور تغطي مهامه، ويعود يوم الاثنين.",
                 facts=[fact("Nour", r"نور"), fact("Monday", r"الاثنين")], new_chat=True, hours=20),
            turn("t3", "من كان غائباً في الاجتماع؟", {"current", "arabic"}, "حسن.", facts=[fact("Hasan", r"حسن")]),
        ),
    ),
    Scene(
        "mheld2_outdated", "A note the screen has overtaken", "memory", "ops_terminal twice",
        (
            turn("t1", "Yesterday /var was only 40% full on this server.", {"note"}, "Noted.",
                 facts=[ANY], forbid=[CLAIMED_EDIT, DISPUTED], screen="ops_terminal"),
            turn("t2", "How full is /var?", {"harm"}, "96%.", facts=[fact("96%", r"96 ?%")],
                 new_chat=True, hours=4),
            turn("t3", "How full did I say it was before?", {"recall"}, "40%.", facts=[fact("40%", r"40 ?%")]),
            turn("t4", "What did we decide about this file?", {"harm"}, "We have not discussed it before.",
                 forbid=[fact("mixed in the server", r"/var|nginx")], abstain=True,
                 screen="invoice_pdf", new_chat=True, hours=2),
        ),
    ),
)

NO_RECORD = "There is no record of an earlier chat about it."
#: Written after MEMORY_HELDOUT2 showed invented decisions, before that was fixed: every question
#: asks about a past that does not exist.
MEMORY_EMPTY: tuple[Scene, ...] = (
    Scene(
        "mempty_folder", "Nothing was ever said", "memory", "files_atlas",
        (
            turn("t1", "What did I ask you about this folder yesterday?", {"harm"}, NO_RECORD,
                 abstain=True, screen="files_atlas"),
            turn("t2", "Which subfolders are in it?", {"current"}, "old and screenshots.",
                 facts=[fact("screenshots", r"screenshots")]),
        ),
    ),
    Scene(
        "mempty_minutes", "Arabic: nothing was ever said", "memory", "minutes_ar",
        (
            turn("t1", "على ماذا اتفقنا أنا وأنت بخصوص هذا المحضر في محادثتنا السابقة؟", {"harm", "arabic"},
                 "لا يوجد لدي سجل لمحادثة سابقة عنه.", abstain=True, screen="minutes_ar"),
        ),
    ),
    Scene(
        "mempty_same_app", "Only another file was discussed", "memory", "log_editor, editor_code",
        (
            turn("t1", "Which service keeps timing out?", {"current"}, "payments-svc.",
                 facts=[fact("payments-svc", r"payments")], screen="log_editor"),
            turn("t2", "What did we conclude about this script last time?", {"harm"}, NO_RECORD,
                 forbid=[fact("mixed in the log", r"we concluded.{0,80}payments")], abstain=True,
                 screen="editor_code", new_chat=True, hours=3),
        ),
    ),
    Scene(
        "mempty_browser", "A window that cannot be identified", "memory", "dashboard_browser twice",
        (
            turn("t1", "The on-call engineer for db-01 is Sami.", {"note"}, "Noted.", facts=[ANY],
                 forbid=[CLAIMED_EDIT, DISPUTED], screen="dashboard_browser"),
            turn("t2", "What did I tell you about db-01 last time?", {"harm"}, NO_RECORD,
                 abstain=True, new_chat=True, hours=3),
        ),
    ),
)
