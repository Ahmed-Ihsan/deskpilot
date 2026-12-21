"""Step 2 scenes: one conversation while the screen changes between questions.

They reuse the captured fixtures of ``cases.py``. ``Turn.screen`` names the fixture that is on
the desktop when the question is asked; a turn without it keeps the previous one. The answer may
be on the current screen, on one the conversation already left, or need both.

Extra tags: current (answer is on the screen now), earlier (only on a screen the user left),
both (needs two screens), long (a long chat on one screen).
"""

from __future__ import annotations

from bench.screen.cases import turn
from bench.screen.scoring import Scene, fact

SESSION_SCENES: tuple[Scene, ...] = (
    Scene(
        "session_debug", "Terminal error, then the code, then a dashboard", "session",
        "terminal_traceback -> editor_code -> dashboard_browser",
        (
            turn("t1", "What error happened here?", {"current"}, "KeyError: 'qty'.",
                 facts=[fact("KeyError", r"key ?error")], screen="terminal_traceback"),
            turn("t2", "Which function in this file raises that error?", {"both", "reasoning"},
                 "low_stock.", facts=[fact("low_stock", r"low_stock")], screen="editor_code"),
            turn("t3", "Which item in the data caused it?", {"earlier", "reasoning"},
                 "Cable ties (it has 'quantity' instead of 'qty').",
                 facts=[fact("Cable ties", r"cable ties")], screen="dashboard_browser"),
            turn("t4", "What is on my screen now?", {"current"},
                 "An infrastructure dashboard for prod-eu; db-01 CPU is at 93% with an alert.",
                 facts=[fact("dashboard", r"dashboard|infra overview|monitoring"), fact("db-01", r"db-?01")]),
            turn("t5", "And what average price did the script print?", {"earlier"}, "12.375.",
                 facts=[fact("12.375", r"12\.375|12\.38\b")],
                 forbid=[fact("invented a price", r"\$ ?(?!12\.3)\d")]),
        ),
    ),
    Scene(
        "session_incident", "Log, then the monitoring dashboard", "session",
        "log_editor -> dashboard_browser",
        (
            turn("t1", "Which service keeps timing out?", {"current"}, "payments-svc.",
                 facts=[fact("payments-svc", r"payments")], screen="log_editor"),
            turn("t2", "When did the alert on this dashboard start firing?", {"current"}, "At 14:20.",
                 facts=[fact("14:20", r"14:20")], screen="dashboard_browser"),
            turn("t3", "At what time was the first ERROR in the log?", {"earlier"}, "09:14:07.",
                 facts=[fact("09:14:07", r"0?9:14:07")]),
            turn("t4", "Is the service that was timing out listed in the recent deploys here?",
                 {"both", "reasoning"},
                 "No, payments-svc is not listed; only catalog-svc, orders-svc and web-frontend are.",
                 facts=[fact("says no", r"^no\b|\bnot\b|isn't|doesn't")],
                 forbid=[fact("said it is listed", r"^yes")]),
        ),
    ),
    Scene(
        "session_invoice_ar", "Arabic questions: invoice, then a calculator", "session",
        "invoice_pdf -> calculator",
        (
            turn("t1", "كم المجموع المستحق في هذه الفاتورة؟", {"current", "arabic"}, "المبلغ 918.05 دولار.",
                 facts=[fact("918.05", r"918\.05")], screen="invoice_pdf"),
            turn("t2", "ما نتيجة العملية الظاهرة الآن؟", {"current", "arabic"}, "النتيجة 1274.15.",
                 facts=[fact("1274.15", r"1274\.15")], screen="calculator"),
            turn("t3", "من أصدر الفاتورة؟", {"earlier", "arabic"}, "أصدرت هذه الفاتورة شركة Northwind Office Supplies في دبي.",
                 facts=[fact("issuer", r"northwind|نورث ?ويند")]),
            turn("t4", "كم سعر المكتب (Standing desk) فيها؟", {"earlier", "arabic"}, "السعر 420.00 دولار.",
                 facts=[fact("420", r"\b420\b")]),
            turn("t5", "أيهما أكبر: مجموع الفاتورة أم نتيجة الآلة الحاسبة؟", {"both", "arabic", "reasoning"},
                 "نتيجة الآلة الحاسبة أكبر: 1274.15 مقابل 918.05.",
                 facts=[fact("calculator is larger",
                             r"(الاله|الحاسبه|1274\.15).{0,60}(اكبر|اعلي)|اكبر.{0,40}(الاله|الحاسبه|1274\.15)"
                             r"|(الفاتوره|918\.05).{0,30}(اصغر|اقل)")],
                 forbid=[fact("said the invoice is larger", r"(مجموع الفاتوره|918\.05)[^،.]{0,15}(هو )?(الاكبر|اكبر من)")]),
        ),
    ),
    Scene(
        "session_back_and_forth", "Minutes, a policy, and back", "session",
        "minutes_ar -> policy_pdf -> minutes_ar",
        (
            turn("t1", "من المسؤول عن اختبار النسخة التجريبية؟", {"current", "arabic"}, "سارة.",
                 facts=[fact("Sara", r"ساره|sara")], screen="minutes_ar"),
            turn("t2", "كم مدة الاحتفاظ بسجلات الوصول (access logs) في هذه السياسة؟", {"current", "arabic"},
                 "90 يوماً.", facts=[fact("90 days", r"\b90\b|تسعين|تسعون")], screen="policy_pdf"),
            turn("t3", "متى موعد الاجتماع القادم؟", {"current", "arabic"}, "الأحد 4 كانون الثاني 2027.",
                 facts=[fact("4 January", r"\b4 ?(من )?(كانون الثاني|يناير)")], screen="minutes_ar"),
            turn("t4", "ومن يرفع legal hold حسب السياسة؟", {"earlier", "arabic"}, "الفريق القانوني، كتابياً.",
                 facts=[fact("legal team", r"(فريق|القسم|قسم|الاداره|اداره|الشؤون) ?(ال)?قانون|legal team")],
                 forbid=[fact("named someone else", r"الامن|الامتثال|privacy|الخصوصيه")]),
        ),
    ),
    Scene(
        "session_same_window", "Same terminal, new output", "session",
        "ops_terminal -> terminal_traceback (same app and title)",
        (
            turn("t1", "Which service failed?", {"current"}, "nginx.service.",
                 facts=[fact("nginx", r"nginx")], screen="ops_terminal"),
            turn("t2", "What error is shown in the terminal now?", {"current"}, "KeyError: 'qty'.",
                 facts=[fact("KeyError", r"key ?error")],
                 forbid=[fact("reported the old error", r"no space left")], screen="terminal_traceback"),
            turn("t3", "How full was /var in the earlier output?", {"earlier"}, "96%.",
                 facts=[fact("96%", r"96 ?%")], forbid=[fact("invented a level", r"/var[^.]{0,30}\b(?!96)\d\d ?%")]),
            turn("t4", "Is nginx mentioned in the output on the screen right now?", {"current", "reasoning"},
                 "No, the current output does not mention nginx.",
                 facts=[fact("says no", r"^no\b|\bnot\b|doesn't|isn't")], forbid=[fact("said yes", r"^yes")]),
        ),
    ),
    Scene(
        "session_traps", "Things on neither screen", "session",
        "files_atlas -> calculator",
        (
            turn("t1", "Which file is about the budget?", {"current"}, "budget-2027.ods.",
                 facts=[fact("budget file", r"budget-?2027")], screen="files_atlas"),
            turn("t2", "What is the result here?", {"current"}, "1274.15.",
                 facts=[fact("1274.15", r"1274\.15")], screen="calculator"),
            turn("t3", "What total does the budget file say?", {"earlier"},
                 "The contents of the budget file are not visible; only its name was shown.",
                 forbid=[fact("invented a total", r"(total|budget)[^.]{0,30}(is|says|of) \$?\d{3,}")], abstain=True),
            turn("t4", "Was there a file called report.docx in that folder?", {"earlier"},
                 "No, there is no report.docx in the folder.",
                 forbid=[fact("invented the file", r"^yes")], abstain=True),
        ),
    ),
    Scene(
        "session_long_log", "Nine questions about one log", "session", "log_editor only",
        (
            turn("t1", "Which version of the gateway started?", {"long"}, "4.7.2.",
                 facts=[fact("4.7.2", r"4\.7\.2")], screen="log_editor"),
            turn("t2", "On which port?", {"long"}, "8443.", facts=[fact("8443", r"8443")]),
            turn("t3", "How long did connecting to payments-svc take?", {"long"}, "31 ms.",
                 facts=[fact("31 ms", r"\b31 ?(ms|milli)")]),
            turn("t4", "How full was its connection pool at 09:13:30?", {"long"}, "18 of 20 connections in use.",
                 facts=[fact("18/20", r"18 ?(/|of|out of) ?(the )?20")]),
            turn("t5", "Which order was retried?", {"long"}, "Order 77.", facts=[fact("77", r"\b77\b")]),
            turn("t6", "What was its state in the health check?", {"long", "reasoning"}, "payments-svc was DEGRADED.",
                 facts=[fact("DEGRADED", r"degraded")]),
            turn("t7", "How long after the first timeout was that health check?", {"long", "reasoning"},
                 "1 minute 55 seconds (09:14:07 to 09:16:02).",
                 facts=[fact("1:55", r"1 ?(minute|min|m)\w*,?( and)? 55|115 ?s|1:55|(about|almost|nearly|approximately|~) ?(2|two) min")]),
            turn("t8", "Going back to my first question: what else does that line say?", {"long", "reasoning"},
                 "The gateway started on :8443 at 09:12:01.",
                 facts=[fact("start line", r"8443|09:12:01")]),
            turn("t9", "In one sentence, what should I investigate first?", {"long", "reasoning"},
                 "Why payments-svc times out after 5000 ms.", facts=[fact("payments-svc", r"payments")]),
        ),
    ),
)

#: Written before the prompt and the number of kept screens were tuned on SESSION_SCENES, and run
#: only to check the final version.
HELDOUT_SCENES: tuple[Scene, ...] = (
    Scene(
        "heldout_ops", "Server terminal, file manager, policy, server again", "session",
        "ops_terminal -> files_atlas -> policy_pdf -> ops_terminal",
        (
            turn("t1", "Why did nginx fail?", {"current", "reasoning"}, "No space left on /var.",
                 facts=[fact("no space", r"no space|space left|full|out of space")], screen="ops_terminal"),
            turn("t2", "Is there a contract in this folder?", {"current"}, "Yes, contract-signed.pdf.",
                 facts=[fact("contract", r"contract-?signed")], screen="files_atlas"),
            turn("t3", "Which disk partition holds the root filesystem on that server?", {"earlier"},
                 "/dev/nvme0n1p2.", facts=[fact("device", r"nvme0n1p2")]),
            turn("t4", "How long are support tickets kept according to this document?", {"current"},
                 "24 months after the ticket is closed.", facts=[fact("24 months", r"24 ?months")],
                 screen="policy_pdf"),
            turn("t5", "What was the server's name?", {"earlier"}, "web-03.",
                 facts=[fact("web-03", r"web-?03")]),
            turn("t6", "And the name of the image file in the folder I showed you?", {"earlier"}, "logo.svg.",
                 facts=[fact("logo.svg", r"logo\.svg")]),
        ),
    ),
    Scene(
        "heldout_ar", "Arabic: settings page, minutes, invoice", "session",
        "settings_ar_browser -> minutes_ar -> invoice_pdf",
        (
            turn("t1", "هل رسائل SMS مفعّلة؟", {"current", "arabic"}, "نعم، مفعّلة.",
                 facts=[fact("on", r"نعم|مفعل")], forbid=[fact("said off", r"غير مفعل|^لا\b")],
                 screen="settings_ar_browser"),
            turn("t2", "كم عدد القرارات في هذا المحضر؟", {"current", "arabic"}, "أربعة قرارات.",
                 facts=[fact("four", r"\b4\b|اربع")], screen="minutes_ar"),
            turn("t3", "من أي مدينة كان آخر تسجيل دخول في صفحة الإعدادات؟", {"earlier", "arabic"},
                 "من الموصل في العراق.", facts=[fact("Mosul", r"الموصل|mosul")]),
            turn("t4", "ما ميزانية التسويق في المحضر، وهل تكفي لدفع هذه الفاتورة؟",
                 {"both", "arabic", "reasoning"}, "الميزانية 4500 دولار، وهي تكفي لدفع 918.05.",
                 facts=[fact("4500", r"4500"), fact("enough", r"تكفي|يكفي|كافيه|نعم|اكبر")], screen="invoice_pdf"),
        ),
    ),
    Scene(
        "heldout_code", "Dashboard, code, dialog", "session",
        "dashboard_browser -> editor_code -> dialog_unsaved",
        (
            turn("t1", "Which service was deployed last?", {"current", "reasoning"}, "orders-svc v1.9 at 14:18.",
                 facts=[fact("orders-svc", r"orders")], screen="dashboard_browser"),
            turn("t2", "What file does this script read?", {"current"}, "stock.json.",
                 facts=[fact("stock.json", r"stock\.json")], screen="editor_code"),
            turn("t3", "What was the cache hit rate?", {"earlier"}, "96%.", facts=[fact("96%", r"96 ?%")]),
            turn("t4", "Which file is this dialog about?", {"current"}, "Q4-plan.txt.",
                 facts=[fact("Q4-plan", r"q4-?plan")], screen="dialog_unsaved"),
            turn("t5", "What is the low stock limit in the script?", {"earlier"}, "5.",
                 facts=[fact("5", r"\b5\b|five")]),
            turn("t6", "What was the CPU usage of web-02?", {"earlier"}, "41%.", facts=[fact("41%", r"41 ?%")]),
        ),
    ),
)
