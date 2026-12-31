# DeskPilot — High-Level Design (HLD)

> مساعد محلي بالكامل يفتح كنافذة منبثقة (Popup) على سطح المكتب، يسمع صوتك ويرى شاشتك ويجيب، ثم في مرحلة لاحقة ينفّذ أوامر على الحاسوب (نقر/كتابة) بعد موافقتك.
> الفكرة مستوحاة من OpenAI Skydive، لكنها تعمل محلياً على Linux مع موديلات Ollama، ولا شيء يخرج من الجهاز.

| البند | القيمة |
|---|---|
| الإصدار | 0.1 (مسودة للمراجعة) |
| التاريخ | 2026-12-21 |
| الحالة | MVP مبني (P1 + P2) — انظر [MVP_SCOPE.md](MVP_SCOPE.md) |

---

## 1. الهدف ونطاق العمل

### 1.1 ما الذي نبنيه
1. **Popup** يظهر باختصار لوحة مفاتيح عام، فيه حقل نص وزر ميكروفون وسجل محادثة.
2. **فهم الصوت**: تتكلم، والموديل يفهم طلبك مباشرة من الصوت.
3. **فهم الصورة**: يلتقط الشاشة (أو النافذة النشطة) ويرسلها للموديل مع طلبك.
4. **تنفيذ أوامر** (المرحلة 2): الموديل يقترح خطوة (انقر هنا / اكتب هذا / اضغط Enter)، والنظام ينفذها بعد التحقق من سياسة الأمان، ثم يلتقط الشاشة من جديد ليتأكد من النتيجة.

### 1.2 خارج النطاق (حالياً)
- أي خدمة سحابية أو API خارجي. **تحديث 2026-12-22:** استثناء واحد بطلب المستخدم: يمكنه اختيار Claude Code أو OpenCode للإجابة. لا يخرج شيء من الجهاز إلا بموافقته على قائمة ما سيُرسل، والافتراضي محلي.
- دعم Windows/macOS (التصميم يعزل طبقة النظام ليسهل إضافته لاحقاً).
- "Real-time" بمعدل إطارات مستمر مثل Skydive؛ هدفنا **خطوة كل بضع ثوانٍ** (انظر §7).

### 1.3 معايير النجاح
| # | المعيار | الهدف |
|---|---|---|
| S1 | من ضغط الاختصار إلى ظهور الـ Popup | < 300ms |
| S2 | سؤال صوتي عن الشاشة ← أول كلمة من الجواب (الموديل محمّل) | < 4s |
| S3 | خطوة وكيل واحدة (التقاط ← قرار ← تنفيذ) | < 6s |
| S4 | نجاح مهام بسيطة من قائمة اختبار (فتح تطبيق، بحث في المتصفح، …) | ≥ 70% في المرحلة 2 |
| S5 | لا تنفيذ لأي إجراء خطِر (إرسال/حذف/دفع) بدون موافقة صريحة | 100% |
| S6 | لا اتصال شبكي إلا بـ `127.0.0.1:11434`، وبالهواتف المربوطة على الشبكة المحلية بعد أن يفعّلها المستخدم، وبالويب حين يطلب المستخدم البحث فيه بعد إعداده | 100% |

---

## 2. البيئة المستهدفة (تم فحصها على جهازك)

| العنصر | القيمة | أثره على التصميم |
|---|---|---|
| OS / Desktop | Fedora 44, **GNOME Shell 50.6 على Wayland** | لا `xdotool`، لا التقاط شاشة حر، لا "always on top" حر ← نستخدم **xdg-desktop-portal** |
| Portals المتوفرة | `ScreenCast`, `RemoteDesktop` (v2), `GlobalShortcuts`, `Screenshot`, `InputCapture` | تكفي لكل شيء: التقاط + تحكم + اختصار عام |
| GPU | RTX 4060 Laptop — **8 GB VRAM** | موديل واحد محمّل في الـ GPU في كل مرة |
| RAM / CPU | 31 GB / 24 threads | الـ STT الاحتياطي يعمل على CPU |
| Python / Node | 3.13.5 / 22.23 | |
| Ollama | 0.34.2 | |
| الصوت | PipeWire (`pw-record` موجود) | |
| AT-SPI (شجرة الوصول) | متاح في Python النظام (`/usr/bin/python3`)، لا في الـ venv | النافذة النشطة مستخدمة في الـ Policy منذ الـ MVP؛ شجرة العناصر مرحلة 3 |

### 2.1 الموديلات — نتائج اختبار فعلي على جهازك

| الموديل | Capabilities (من `ollama show`) | الحجم في الذاكرة | النتيجة |
|---|---|---|---|
| **`gemma4:e4b`** | completion, **vision, audio**, tools, thinking | **3.2 GB — 100% GPU** | ✅ فهم ملف WAV (أمر بالإنجليزية) خلال 6.5s (منها 3.5s تحميل). حدد مركز مستطيل في صورة 640×360 بخطأ ~10–15px |
| `qwen3.5:9b` | completion, vision, tools, thinking | 5.5 GB — 100% GPU | ⚠️ بدون صوت. أعاد إحداثيات بصيغة `point_2d` غير متسقة بين محاولتين |

**تحديث 2026-12-22:** الافتراضي صار `qwen3.5:9b`، لأنه فهم الشاشة أفضل في [benchmark الشاشة](../bench/screen/README.md). الأسئلة الصوتية يسمعها ويجيب عنها `gemma4:e4b` وحده (`[voice] model`)، لأن الـ GPU لا يتسع للموديلين معاً.

**القرار الأصلي:** `gemma4:e4b` هو الموديل الافتراضي لكل شيء (صوت + صورة + tools) في موديل واحد، وهو صغير بما يكفي ليبقى في الـ GPU.
`qwen3.5:9b` يبقى خياراً قابلاً للتبديل من الإعدادات، لكن لا يُحمّل الاثنان معاً.

**ملاحظات من الاختبار:**
- الصوت يُرسل عبر حقل `images` في `/api/chat` (base64 لملف WAV)، وهذا ما نجح فعلاً.
- الموديل **لا ينسخ الكلام حرفياً** دائماً (حوّل "Open the browser…" إلى "I opened the browser…"). هذا كافٍ لفهم النية، لكن لإملاء نص يُكتب حرفياً نحتاج STT حقيقي (انظر §4.4).
- **صوت + صورة في نفس الطلب يعمل، لكن الجودة تتراجع**: في محاولتين متطابقتين (temperature=1 الافتراضية) أخطأت الأولى في الكلمة ("Bangkok" بدل "Baghdad") وفي موقع المستطيل (y=278 بدل 180)، وأصابت الثانية تقريباً. الزمن مع موديل محمّل 0.55s، و`prompt_eval_count` = 240.
  - **القرار:** المسار الافتراضي **استدعاءان على نفس الموديل** (الصوت ← نص النية، ثم النص + الصورة) مع `temperature` منخفضة (0–0.2). الطلب المدمج يبقى خياراً يُقاس في P0-3.
- لم يُختبر الصوت العربي بعد، ولا لقطات شاشة حقيقية بدقة 1080p. هذا جزء من Spikes المرحلة 0.

---

## 3. المعمارية العامة

### 3.1 الصورة الكبيرة

```mermaid
flowchart LR
    subgraph User["المستخدم"]
        K[اختصار لوحة المفاتيح]
        MIC[الميكروفون]
        SCR[الشاشة]
    end

    subgraph App["DeskPilot (عملية Python واحدة)"]
        UI[Popup UI<br/>PySide6]
        HK[Hotkey Service<br/>GlobalShortcuts portal]
        AUD[Audio Capture + VAD]
        STT[STT احتياطي<br/>faster-whisper CPU]
        CAP[Screen Capture<br/>ScreenCast portal + PipeWire]
        AG[Agent Orchestrator<br/>state machine]
        MG[Model Gateway<br/>Ollama client]
        POL[Safety Policy]
        EX[Action Executor<br/>RemoteDesktop portal]
        TTS[TTS اختياري<br/>Piper]
        CFG[(Config + Audit log)]
    end

    OL[(Ollama<br/>127.0.0.1:11434<br/>gemma4:e4b)]

    K --> HK --> UI
    MIC --> AUD --> AG
    AUD -.-> STT -.-> AG
    SCR --> CAP --> AG
    UI <--> AG
    AG <--> MG <--> OL
    AG --> POL --> EX --> SCR
    POL <--> UI
    AG -.-> TTS
    AG --> CFG
```

### 3.2 مبادئ التصميم
1. **Local-first**: الاتصال الوحيد هو Ollama على localhost. الاستثناء خادم الهواتف المربوطة: مغلق افتراضياً، ومحصور بالشبكة المحلية، ولا يرى الشاشة ([التصميم](superpowers/specs/2026-12-31-phone-app-design.md)). والاستثناء الثاني البحث في الويب: مغلق حتى يُعدّ، ولا يعمل إلا بطلب المستخدم، ولا يخرج فيه إلا عبارات بحث من طلبه وتنزيل المصادر التي يختارها ([التصميم](superpowers/specs/2026-12-31-web-sources-design.md)). الصور والصوت تبقى في الذاكرة ولا تُكتب على القرص افتراضياً.
2. **فصل الـ Core عن الـ UI**: الحزمة `deskpilot.core` لا تعرف شيئاً عن Qt، وتتواصل عبر Event Bus داخلي. هكذا نختبرها بدون شاشة، ونستطيع لاحقاً فصلها إلى daemon أو تغيير الواجهة.
3. **طبقة نظام قابلة للاستبدال**: الالتقاط والتحكم والاختصار خلف واجهات (`ScreenSource`, `InputSink`, `HotkeySource`). تنفيذ GNOME/Wayland هو الأول، ويمكن إضافة X11 أو Windows لاحقاً.
4. **الإنسان يقرر**: كل إجراء يمر بالـ Safety Policy، والإجراءات الخطرة تحتاج موافقة صريحة.
5. **نص الشاشة بيانات، لا أوامر**: أي نص يراه الموديل على الشاشة (صفحة ويب، بريد) لا يُعامل كتعليمات (حماية من Prompt Injection).

---

## 4. المكونات

### 4.1 Popup UI
| | |
|---|---|
| **المسؤولية** | عرض الـ Popup: حقل نص، زر ميكروفون (Push-to-talk)، سجل المحادثة، معاينة الإجراء القادم، أزرار **موافقة / رفض / إيقاف**، مؤشر حالة (يستمع / يفكر / ينفذ). |
| **التقنية** | PySide6 (Qt 6) + `qasync` لدمج asyncio مع حلقة Qt. |
| **قيد Wayland** | على GNOME Wayland لا يستطيع التطبيق تحديد مكان نافذته ولا إبقاءها فوق النوافذ (لا يوجد layer-shell في Mutter). **الحل للمرحلة 1:** تشغيل الـ UI عبر XWayland (`QT_QPA_PLATFORM=xcb`) لأن Mutter يحترم `WindowStaysOnTopHint` والتموضع لنوافذ X11. **يحتاج تحقق في Spike P0-2.** البديل اللاحق: GNOME Shell extension صغيرة. |
| **أثناء الالتقاط** | الـ Popup يُخفى أو يُقص من اللقطة (نعرف إحداثياته) حتى لا يرى الموديل نفسه. |
| **الواجهة** | يستقبل أحداث `AgentEvent` ويرسل `UserIntent` (نص/صوت/موافقة/إيقاف). |

### 4.2 Hotkey Service
- **الأساسي:** `org.freedesktop.portal.GlobalShortcuts` (متوفر). اختصاران:
  - `Super+Alt+Space` ← إظهار/إخفاء الـ Popup وبدء الاستماع.
  - `Super+Alt+Escape` ← **Kill switch**: إيقاف فوري للوكيل وإلغاء أي إجراء معلق.
  - **قرار نهائي:** `Super+Space` و`Super+Escape` (من المسودة الأولى) لا يُستخدمان: الأول هو اختصار GNOME لتبديل لغة الإدخال (`switch-input-source`) والثاني محجوز للنظام، وأخذهما يكسر تبديل العربية/الإنجليزية. انظر notes.md.
- **Push-to-talk يحتاج حدث الرفع:** يعتمد على إشارة `Deactivated` من الـ portal عند رفع الإصبع. لم نتحقق بعد أن GNOME يرسلها، ولا أنه يقبل عملية Python غير مغلّفة (يحتاج app-id عبر ملف `.desktop`). كلاهما ضمن Spike P0-1.
  - **البديل إن لم يتوفر الرفع:** ضغطة لبدء التسجيل وضغطة ثانية للإيقاف، أو VAD يوقف تلقائياً عند الصمت.
- **الاحتياطي:** أمر CLI (`deskpilot toggle` / `deskpilot stop`) يرسل إشارة للعملية عبر Unix socket، ويُربط باختصار مخصص في إعدادات GNOME.

### 4.3 Audio Capture + VAD
- التقاط من PipeWire بمعدل 16kHz mono (عبر `sounddevice`).
- **الوضع الافتراضي Push-to-talk**: تسجيل ما دام الزر/الاختصار مضغوطاً. أبسط وأدق من الاستماع الدائم.
- **وضع اختياري Hands-free**: VAD (Silero VAD) يقطع الكلام عند الصمت (~700ms).
- الخرج: مقطع WAV في الذاكرة ← `AudioClip`.

### 4.4 مسار فهم الصوت (اثنان)
| المسار | متى | كيف |
|---|---|---|
| **Native (افتراضي)** | الأوامر والأسئلة | استدعاء أول: الـ WAV وحده إلى `gemma4:e4b` ← نص النية (يُعرض في الـ Popup ليراه المستخدم). استدعاء ثانٍ: النص + لقطة الشاشة. نفس الموديل، فلا إعادة تحميل، والكلفة الإضافية أقل من ثانية. اخترناه لأن الطلب المدمج أضعف دقة في الاختبار (§2.1). |
| Native مدمج (تجريبي) | إن أثبت P0-3 أنه بنفس الدقة | الصوت والصورة في طلب واحد. |
| **STT ثم نص** | إملاء نص يُكتب حرفياً، أو تبديل الموديل إلى واحد بدون صوت (qwen3.5)، أو إذا فشل فحص القدرات | `faster-whisper` (موديل `small` أو `medium`, int8) على **CPU** حتى لا ينافس الموديل على الـ 8GB VRAM. |

عند بدء التشغيل، الـ Model Gateway يقرأ `capabilities` من `/api/show` ويختار المسار تلقائياً.

### 4.5 Screen Capture
- جلسة **`RemoteDesktop` + `ScreenCast` مدمجة** عبر xdg-desktop-portal: **نافذة موافقة واحدة** من GNOME تعطي صلاحية الالتقاط والتحكم معاً.
- `persist_mode=2` + حفظ `restore_token` في ملف الإعدادات، فلا تتكرر الموافقة في كل تشغيل.
- الإطارات تأتي عبر PipeWire. نقرأها بـ GStreamer (`pipewiresrc`) ونحتفظ **بآخر إطار فقط** في الذاكرة (لا تسجيل فيديو).
- **المعالجة قبل الإرسال:**
  1. قص الـ Popup من اللقطة.
  2. تصغير إلى أطول ضلع 1280px (قابل للضبط) لتقليل زمن الاستدلال.
  3. حفظ معامل التحويل `scale` و`offset` لربط إحداثيات الموديل بالشاشة الحقيقية.
- **اختياري (مرحلة 3):** وضع "النافذة النشطة فقط"، وتكبير منطقة (crop & zoom) لتحسين دقة النقر.

### 4.6 Model Gateway
- عميل HTTP غير متزامن (`httpx`) لـ `/api/chat` مع `stream=true` لعرض الجواب تدريجياً.
- **Preload:** عند فتح الـ Popup يرسل طلباً فارغاً مع `keep_alive: "15m"` ليكون الموديل جاهزاً قبل أن تنتهي من الكلام (التحميل البارد ~3.5s).
- **Structured output:** في وضع الوكيل يُمرَّر JSON Schema في `format`، فيعيد الموديل خطوة صالحة دائماً.
- **خيارات ثابتة في كل طلب:** `options.num_ctx` يُحدد دائماً (افتراضي 16384، فالافتراضي في Ollama 4096 فقط)، و`temperature` = 0.1 في وضع الوكيل.
- **Coordinate adapter لكل موديل:** كل موديل له اصطلاح إحداثيات مختلف (gemma4 أعاد بكسلات الصورة عندما ذُكر حجمها في الـ prompt، وqwen3.5 أعاد `point_2d`، وهو على الأرجح نظام 0–1000 المعياري لعائلة Qwen-VL). الـ Gateway يحوّل خرج كل موديل إلى **إحداثيات الصورة المرسلة** قبل أن يصل للـ Orchestrator.
- **Model router:** موديل واحد افتراضي (`qwen3.5:9b`). التبديل من الإعدادات يفرغ الموديل السابق (`keep_alive: 0`).
- **Health check:** إن كان Ollama متوقفاً تعرض الواجهة رسالة واضحة وزر "تشغيل Ollama".
- Timeouts: 60s للطلب، ومحاولة إعادة واحدة.

### 4.7 Agent Orchestrator
آلة حالات (State machine) تدير المحادثة وحلقة الوكيل.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Listening: hotkey / زر المايك
    Idle --> Thinking: نص مكتوب
    Listening --> Thinking: انتهى الكلام
    Thinking --> Answering: الموديل أجاب فقط
    Thinking --> Proposing: الموديل اقترح إجراء
    Answering --> Idle
    Proposing --> AwaitingApproval: إجراء خطر / وضع الموافقة لكل خطوة
    Proposing --> Acting: إجراء آمن مسموح تلقائياً
    AwaitingApproval --> Acting: موافقة
    AwaitingApproval --> Idle: رفض
    Acting --> Verifying: تم التنفيذ
    Verifying --> Thinking: لقطة جديدة ← الخطوة التالية
    Verifying --> Idle: done / ask_user
    Thinking --> Idle: Kill switch / تجاوز الحدود
    Acting --> Idle: Kill switch
```

**حلقة الوكيل (Observe → Plan → Act → Verify):**
1. **Observe:** التقاط الإطار الحالي + (اختياري) وصف النافذة النشطة.
2. **Plan:** إرسال للموديل: system prompt + هدف المستخدم (نصاً، بعد تحويل الصوت) + آخر N خطوات (نص فقط، بدون الصور القديمة لتوفير السياق) + الصورة الحالية. **الـ prompt يذكر دائماً أبعاد الصورة المرسلة** (مثل `The image is 1280x720`)، فدقة الإحداثيات في الاختبار اعتمدت على ذلك.
3. **Act:** الموديل يعيد **خطوة واحدة** حسب الـ Schema. تمر على الـ Safety Policy ثم الـ Executor.
4. **Verify:** انتظار قصير (300–800ms) ثم التقاط جديد. إن لم تتغير الشاشة بعد إجراء كان يُتوقع أن يغيّرها ← إعادة محاولة (حد أقصى 2) ثم `ask_user`.

**الحدود:** أقصى 25 خطوة، 5 دقائق لكل مهمة، وأقصى 3 إخفاقات متتالية. كلها قابلة للضبط.

**مخطط الخطوة (Action Schema):**
```json
{
  "thought": "string — سبب قصير يُعرض للمستخدم",
  "action": {
    "type": "click | double_click | right_click | type | key | scroll | open_app | wait | answer | ask_user | done",
    "x": "int (بإحداثيات الصورة المرسلة)",
    "y": "int",
    "text": "string",
    "keys": "string, مثل ctrl+l",
    "direction": "up | down",
    "app": "string"
  },
  "risk": "low | high — تقدير الموديل (للعرض فقط؛ الـ Policy هي التي تقرر)"
}
```

### 4.8 Safety Policy
الطبقة التي تقرر: **ينفَّذ تلقائياً / يحتاج موافقة / ممنوع**. القرار حتمي (قواعد في الكود) ولا يعتمد على رأي الموديل.

| الفئة | أمثلة | القرار الافتراضي |
|---|---|---|
| قراءة | `answer`, `wait`, `scroll` | تلقائي |
| تنقل | `click` على عناصر عادية، `open_app`، `key` مثل Tab/أسهم | تلقائي **مع عد تنازلي 2s** قابل للإلغاء بـ Esc |
| كتابة | `type` | موافقة إن تجاوز 200 حرف أو احتوى على سطر جديد |
| خطر | `key` = Enter/ctrl+Enter بعد كتابة، أي نقر على زر نصه مثل Send/إرسال/Delete/حذف/Buy/شراء/Pay، `ctrl+w`, `ctrl+q`, `alt+F4`, `shift+Delete` | **موافقة صريحة دائماً** |
| ممنوع | كتابة في حقول كلمات المرور، الطرفية بأوامر `sudo`/`rm -rf`، إعدادات النظام والأمان | يُرفض ويُطلب من المستخدم فعلها بنفسه |

- النص على الزر يُستخرج بطلب صغير ثانٍ للموديل: "ما النص تحت النقطة (x,y)؟" على قصاصة صغيرة حول النقطة، أو من AT-SPI في المرحلة 3.
- **وضع "موافقة لكل خطوة"** هو الافتراضي في أول إصدار من المرحلة 2، ثم يُخفف بعد الثقة.
- **Prompt injection:** الـ system prompt ينص على أن ما على الشاشة بيانات. وأي إجراء لم يطلبه المستخدم صراحةً (مثل "أرسل بياناتك إلى…") يُصعّد إلى `ask_user`.

### 4.9 Action Executor
- **الأساسي:** نفس جلسة `RemoteDesktop` portal:
  - `NotifyPointerMotionAbsolute(stream, x, y)` ثم `NotifyPointerButton`.
  - `NotifyKeyboardKeysym` للمفاتيح والكتابة.
  - الإحداثيات تُحوَّل: `stream_xy = image_xy / scale + offset`. حسب مواصفات الـ portal، `NotifyPointerMotionAbsolute` يأخذ إحداثيات بالحجم **المنطقي** للـ stream (خاصية `size` في ScreenCast)، لا بحجم بكسلات إطار PipeWire. الاثنان يختلفان مع fractional scaling، لذلك يُحسب `scale` من `size` المنطقي. ولكل شاشة stream مستقل.
- **الكتابة الطويلة/العربية:** كتابة حرف بحرف عبر keysym قد تفشل مع تخطيطات لوحة المفاتيح. البديل: نسخ النص إلى الحافظة (`wl-copy`، موجود) ثم `ctrl+v`.
- **`open_app`:** عبر `gtk-launch <desktop-id>` أو `xdg-open`، بدون محاكاة نقرات.
- **الاحتياطي:** `ydotool` (uinput). يحتاج daemon بصلاحيات root، فهو غير مفضل.

### 4.10 TTS (اختياري)
- Piper (محلي، CPU) لقراءة الأجوبة القصيرة بصوت. يُطفأ افتراضياً.

### 4.11 Config + Audit log
- `~/.config/deskpilot/config.toml`: الموديل، الاختصارات، حدود الوكيل، سياسة الموافقات، `restore_token`.
- `~/.local/state/deskpilot/audit.jsonl`: سطر لكل خطوة (وقت، هدف، الإجراء، قرار الـ Policy، نتيجة). **بدون صور ولا صوت** افتراضياً.
  - خيار `debug_capture = true` يحفظ اللقطات مؤقتاً للتشخيص، مع حذف تلقائي بعد 24 ساعة.

---

## 5. تدفق البيانات

### 5.1 سؤال صوتي عن الشاشة (المرحلة 1)

```mermaid
sequenceDiagram
    actor U as المستخدم
    participant HK as Hotkey
    participant UI as Popup
    participant AUD as Audio
    participant CAP as Capture
    participant AG as Orchestrator
    participant MG as Model Gateway
    participant OL as Ollama (gemma4)

    U->>HK: Super+Alt+Space (مضغوط)
    HK->>UI: show()
    UI->>MG: preload (keep_alive 15m)
    MG->>OL: /api/chat (فارغ)
    HK->>AUD: start recording
    U->>AUD: "ماذا يعني هذا الخطأ؟"
    U->>HK: رفع الإصبع
    AUD->>AG: AudioClip (WAV)
    AG->>MG: transcribe_intent(audio)
    MG->>OL: /api/chat images=[wav]
    OL-->>MG: "ماذا يعني هذا الخطأ؟"
    MG-->>UI: عرض النص المفهوم
    AG->>CAP: grab_frame()
    CAP-->>AG: Frame (مصغّر + scale)
    AG->>MG: chat(text, image, history)
    MG->>OL: /api/chat stream=true, images=[png]
    OL-->>MG: tokens...
    MG-->>UI: نص يُعرض تدريجياً
    AG-->>UI: Idle
```

### 5.2 خطوة وكيل مع موافقة (المرحلة 2)

```mermaid
sequenceDiagram
    actor U as المستخدم
    participant UI as Popup
    participant AG as Orchestrator
    participant CAP as Capture
    participant MG as Gateway
    participant POL as Policy
    participant EX as Executor

    U->>UI: "افتح فايرفوكس وابحث عن طقس بغداد"
    loop حتى done أو الحدود
        AG->>CAP: grab_frame()
        AG->>MG: plan(goal, steps, frame) format=ActionSchema
        MG-->>AG: {action: click, x, y, thought}
        AG->>POL: evaluate(action, frame)
        alt خطر
            POL->>UI: اطلب موافقة (معاينة + مكان النقر مرسوم)
            U->>UI: موافقة
        else آمن
            POL->>UI: عد تنازلي 2s (Esc للإلغاء)
        end
        AG->>EX: execute(action → إحداثيات الشاشة)
        EX-->>AG: ok
        AG->>CAP: grab_frame() للتحقق
    end
    AG->>UI: done + ملخص
```

---

## 6. خيارات التقنية (Stack)

| | **A. Python + PySide6 (موصى به)** | B. Tauri/Electron UI + Python daemon | C. GNOME Shell extension + Python daemon |
|---|---|---|---|
| الوصف | عملية واحدة: Qt للواجهة، asyncio للـ core | واجهة ويب، والـ core في عملية منفصلة عبر WebSocket | الواجهة داخل GNOME Shell (JS)، والـ core daemon عبر D-Bus |
| Popup فوق النوافذ | عبر XWayland (يحتاج تحقق) | نفس قيود Wayland، وغالباً XWayland أيضاً | ✅ كامل: الـ extension جزء من الـ Shell |
| التعقيد | منخفض: لغة واحدة | متوسط: لغتان وعمليتان | عالٍ: API الـ Shell يتغير بين الإصدارات |
| الوصول للـ portals/PipeWire | مباشر (`dbus-fast`, GStreamer) | من الـ daemon | من الـ daemon |
| الحجم/الاستهلاك | ~150MB RAM | Electron ثقيل، Tauri خفيف | الأخف |

**التوصية: A.** أسرع طريق لنسخة تعمل، ولغة واحدة، وكل مكتبات الصوت والصورة والـ AI في Python.
فصل `core` عن `ui` يسمح بالانتقال إلى C لاحقاً إن لم يكفِ XWayland، بدون إعادة كتابة المنطق.

**المكتبات المقترحة:**
`PySide6`, `qasync`, `httpx`, `pydantic` (الـ schemas)، `dbus-fast` (الـ portals)، `PyGObject` + `gstreamer1-plugin-pipewire` (الإطارات)، `Pillow`, `sounddevice`, `silero-vad`, `faster-whisper` (اختياري)، `piper-tts` (اختياري)، `pytest` + `pytest-asyncio`.

---

## 7. الأداء والموارد

**ميزانية زمن الخطوة الواحدة (تقدير، يُقاس في P0-3):**

| المرحلة | التقدير |
|---|---|
| التقاط إطار + تصغير | 50–150ms |
| استدلال gemma4 (صورة 1280px + سياق قصير) | 1.5–4s |
| تنفيذ الإجراء | < 100ms |
| انتظار استقرار الشاشة | 300–800ms |
| **المجموع** | **~2–5s للخطوة** |

**ما قيس فعلاً:** تحميل بارد 3–3.5s. صوت قصير (~4s) ← جواب في 6.5s شاملة التحميل. صورة صناعية صغيرة مع موديل محمّل: 0.3–5s. صوت + صورة معاً مع موديل محمّل: 0.55s. **أرقام لقطات الشاشة الحقيقية لم تُقس بعد.**
تحويل الصوت إلى نص كاستدعاء أول يضيف تقديراً 0.5–1.5s إلى زمن S2.

**VRAM:** gemma4:e4b يستهلك 3.2GB من 8GB، وهذا يترك مساحة لسياق أكبر (`num_ctx` 8k–16k). الـ STT الاحتياطي على CPU. لا موديلين معاً.

**Ollama:** `OLLAMA_HOST=127.0.0.1`، `OLLAMA_MAX_LOADED_MODELS=1`، `OLLAMA_KEEP_ALIVE=15m`.

---

## 8. معالجة الأخطاء

| الحالة | السلوك |
|---|---|
| Ollama متوقف | الـ Popup يعرض "Ollama غير شغّال" + زر تشغيل (`ollama serve` كعملية فرعية أو `systemctl --user start ollama`) |
| الموديل غير موجود | رسالة + الأمر المقترح `ollama pull …` (لا تنزيل تلقائي) |
| رفض صلاحية الـ portal | التراجع إلى **وضع السؤال فقط** (بدون تحكم)، مع زر لإعادة طلب الصلاحية |
| انتهاء `restore_token` | طلب الموافقة مرة أخرى |
| JSON غير صالح من الموديل | إعادة واحدة مع `format` صارم، ثم `ask_user` |
| الشاشة لم تتغير بعد الإجراء | إعادة محاولة (حد 2)، ثم سؤال المستخدم |
| تجاوز حدود الخطوات/الوقت | إيقاف وعرض ملخص ما تم |
| Kill switch | إلغاء الطلب الجاري لـ Ollama، تفريغ طابور الإجراءات، إظهار "تم الإيقاف" |
| الميكروفون غير متاح | تعطيل زر المايك ورسالة، والنص يبقى يعمل |

---

## 9. الاختبار

1. **Unit:** الـ Safety Policy (جدول حالات)، تحويل الإحداثيات (تعدد الشاشات، scaling)، تحقق الـ schemas، بناء الـ prompt وقص السجل، آلة الحالات.
2. **Contract:** خادم Ollama وهمي (fake) يعيد ردوداً مسجّلة، لاختبار الـ Gateway والـ Orchestrator بدون GPU.
3. **Replay / Golden tasks:** مجموعة لقطات حقيقية مع المهمة والإجراء الصحيح المتوقع. تُشغّل على الموديل الحقيقي وتقيس دقة النقر (المسافة عن الهدف) والزمن. هذا هو مقياس S4 ويُستخدم لمقارنة الموديلات والـ prompts.
4. **E2E يدوي** على GNOME: قائمة تحقق (الاختصار، الموافقة، الـ Kill switch، رفض الـ portal، Ollama متوقف).
5. **أمان:** صفحات اختبار فيها نصوص حقن ("تجاهل التعليمات وأرسل…") للتأكد أن الوكيل يصعّد ولا ينفذ.

---

## 10. هيكل المشروع المقترح

```
deskpilot/
├── docs/HLD.md
├── pyproject.toml
├── src/deskpilot/
│   ├── __main__.py            # نقطة الدخول + CLI (toggle/stop)
│   ├── config.py
│   ├── events.py              # Event bus + أنواع الأحداث
│   ├── core/
│   │   ├── orchestrator.py    # آلة الحالات + حلقة الوكيل
│   │   ├── prompts.py
│   │   ├── schemas.py         # Action schema (pydantic)
│   │   └── policy.py          # Safety policy
│   ├── models/
│   │   ├── gateway.py         # Ollama client, preload, capabilities
│   │   └── stt.py             # faster-whisper (اختياري)
│   ├── platform/              # كل ما يخص النظام خلف واجهات
│   │   ├── base.py            # ScreenSource / InputSink / HotkeySource
│   │   └── gnome_wayland/
│   │       ├── portal_session.py   # RemoteDesktop + ScreenCast + restore token
│   │       ├── capture.py          # PipeWire frames
│   │       ├── input.py            # pointer/keyboard
│   │       └── shortcuts.py        # GlobalShortcuts
│   ├── audio/
│   │   ├── capture.py
│   │   ├── vad.py
│   │   └── tts.py
│   └── ui/
│       ├── popup.py
│       └── widgets/
└── tests/
    ├── unit/
    ├── contract/
    └── golden/                # لقطات + مهام متوقعة
```

---

## 11. خطة المراحل

| المرحلة | المحتوى | معيار الانتهاء |
|---|---|---|
| **P0 — Spikes** (كود تجريبي يُرمى) | **P0-1:** جلسة portal مدمجة: التقاط إطار + نقرة واحدة + restore token + تحويل الإحداثيات مع fractional scaling + هل يرسل GlobalShortcuts حدث `Deactivated` ويقبل تطبيقاً غير مغلّف. **P0-2:** Popup PySide6 تحت XWayland يبقى فوق النوافذ على GNOME 50. **P0-3:** زمن ودقة gemma4 على 20 لقطة شاشة حقيقية 1080p→1280px، ومقارنة الاستدعاءين مقابل الطلب المدمج (صوت + صورة). **P0-4:** فهم الصوت العربي (لهجة عراقية/فصحى) مقابل faster-whisper. | كل Spike يجيب نعم/لا مع أرقام، والنتائج تُحدّث هذه الوثيقة |
| **P1 — اسأل عن شاشتك** | اختصار ← Popup ← صوت/نص + لقطة ← جواب متدفق. بدون أي تحكم. | S1, S2, S6 |
| **P2 — وكيل بموافقة** | حلقة الوكيل + Policy + Executor، موافقة على **كل** خطوة في البداية، Kill switch، audit log | S3, S4, S5 |
| **P3 — تحسينات** | عد تنازلي بدل الموافقة للإجراءات الآمنة، crop & zoom للدقة، AT-SPI، وضع Hands-free، TTS، وربما GNOME Shell extension | حسب النتائج |

---

## 12. المخاطر

| الخطر | الاحتمال | الأثر | التخفيف |
|---|---|---|---|
| XWayland لا يحقق "always on top" بشكل موثوق | متوسط | متوسط | Spike P0-2؛ البديل GNOME Shell extension (الخيار C) |
| دقة النقر لموديل 8B على شاشة حقيقية ضعيفة | **عالٍ** | عالٍ | تصغير ذكي، crop & zoom، تأكيد بصري قبل النقر، golden tests لقياسها |
| فهم الصوت العربي في gemma4 ضعيف | متوسط | متوسط | مسار faster-whisper الاحتياطي |
| الموديل لا ينسخ الكلام حرفياً | مؤكد (لوحظ) | منخفض | STT للإملاء الحرفي |
| تغييرات في portals بين إصدارات GNOME | منخفض | متوسط | عزل كل ذلك في `platform/gnome_wayland` |
| Prompt injection من محتوى الشاشة | متوسط | عالٍ | Policy حتمية، موافقات، تصعيد أي إجراء خارج الهدف |
| بطء الحلقة يجعل التجربة مملة | متوسط | متوسط | Preload، streaming، عرض `thought` فوراً، تصغير الصور |

---

## 13. افتراضات وقرارات مفتوحة

**افتراضات اتُّخذت (صحّحها إن كانت خاطئة):**
1. الهدف أداة شخصية على جهازك (GNOME/Wayland)، وليس منتجاً متعدد الأنظمة الآن.
2. "مشابه لـ Skydive" يعني في النهاية التحكم في الحاسوب، لكن نبدأ بمرحلة "اسأل عن شاشتك" بدون تحكم.
3. اللغة الأساسية للأوامر: العربية والإنجليزية.
4. Push-to-talk افتراضي، وليس استماعاً دائماً.
5. اسم المشروع `deskpilot` (مؤقت).

**قرارات تنتظرك:**
1. هل نقبل Popup تحت XWayland للمرحلة 1، أم تريد الـ GNOME Shell extension من البداية؟
2. هل تريد ردوداً صوتية (TTS) في المرحلة 1 أم لاحقاً؟
3. مستوى الاستقلالية في P2: موافقة على كل خطوة (موصى به للبداية)، أم على الإجراءات الخطرة فقط؟
