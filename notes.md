# Notes — DeskPilot

ملاحظات عمل سريعة: ما اختُبر، ما تقرر، وما ينتظر قراراً. التصميم الكامل في [docs/HLD.md](docs/HLD.md)، وسجل التغييرات في [CHANGELOG.md](CHANGELOG.md).

## البيئة (2026-12-21)
- Fedora 44، GNOME Shell 50.6 على **Wayland**.
- RTX 4060 Laptop بذاكرة 8 GB VRAM، و31 GB RAM، و24 thread.
- Python 3.13.5، Node 22.23، Ollama 0.34.2.
- Portals متوفرة: ScreenCast، RemoteDesktop v2، GlobalShortcuts، Screenshot، InputCapture.
- غير مثبت: `python3-gobject` (لـ AT-SPI وGStreamer)، `xdotool`، `grim`.

## نتائج اختبار الموديلات
| الاختبار | gemma4:e4b | qwen3.5:9b |
|---|---|---|
| Capabilities | vision, audio, tools, thinking | vision, tools, thinking |
| الذاكرة | 3.2 GB، 100% GPU | 5.5 GB، 100% GPU |
| صوت (WAV إنجليزي) | ✅ فهم المعنى، لكن ليس حرفياً | — |
| تحديد موقع (640×360) | خطأ ~10–15px | صيغة `point_2d` غير متسقة |
| صوت + صورة معاً | يعمل لكن أخطأ مرة من مرتين | — |
| تحميل بارد | ~3–3.5s | ~5.2s |

- الصوت يُرسل عبر حقل `images` في `/api/chat` (base64 لملف WAV).
- يجب ذكر أبعاد الصورة في الـ prompt حتى تكون الإحداثيات صحيحة.
- `num_ctx` الافتراضي 4096، ويجب تحديده صراحةً.

## قرارات متخذة
- الموديل الافتراضي `gemma4:e4b`، وموديل واحد في الـ GPU في كل مرة.
- الصوت: استدعاءان (صوت ← نص، ثم نص + صورة)، وtemperature منخفضة في وضع الوكيل.
- التقاط الشاشة والتحكم: جلسة RemoteDesktop + ScreenCast portal واحدة مع restore token.
- Stack: Python + PySide6، والـ core مفصول عن الـ UI.

## قرارات مفتوحة
1. الـ Popup: XWayland أم GNOME Shell extension؟
2. TTS في المرحلة 1 أم لاحقاً؟
3. استقلالية الوكيل في P2: موافقة على كل خطوة أم الخطرة فقط؟

## لم يُختبر بعد
- فهم الصوت العربي.
- الزمن والدقة على لقطات شاشة حقيقية 1080p.
- بقاء الـ Popup فوق النوافذ تحت XWayland.
- حدث `Deactivated` (رفع الإصبع) من GlobalShortcuts، وقبوله لتطبيق غير مغلّف.

## أوامر مفيدة
```bash
ollama serve                    # تشغيل الخادم
ollama show gemma4:e4b          # القدرات
ollama ps                       # ما المحمّل وأين (GPU/CPU)
```
