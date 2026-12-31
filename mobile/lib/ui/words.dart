/// The app's words in Arabic and English. The Arabic addresses nobody as man or woman.
class Words {
  const Words({required this.arabic});
  final bool arabic;

  String call(String key) {
    final (english, arabicWords) = _all[key]!;
    return arabic ? arabicWords : english;
  }

  /// Why there is no whole answer. [detail] is "English / Arabic", as the computer writes it.
  String problem(String kind, String detail) {
    if (_all.containsKey('problem_$kind')) return this('problem_$kind');
    final parts = detail.split(' / ');
    final said = parts.length == 2 ? parts[arabic ? 1 : 0] : detail;
    return said.isEmpty ? this('problem_unknown') : said;
  }

  static const Map<String, (String, String)> _all = {
    // linking
    'pair_title': ('Link your computer', 'ربط الحاسوب'),
    'pair_how': (
      'In DeskPilot on the computer, open Choices, then Phones, and let phones ask. Then scan the code. '
          'Both have to be on the same network.',
      'في DeskPilot على الحاسوب: الخيارات، ثم الهواتف، ثم السماح للهواتف. بعدها يُمسح الرمز من هنا. '
          'يجب أن يكون الجهازان على الشبكة نفسها.'
    ),
    'scan': ('Scan the code', 'مسح الرمز'),
    'scanning': ('Point the camera at the code', 'الكاميرا نحو الرمز'),
    'paste': ('Paste the link', 'لصق الرابط'),
    'linking': ('Linking…', 'جارٍ الربط…'),
    'removed': (
      'The computer removed this phone. It can be linked again.',
      'أُزيل هذا الهاتف من الحاسوب. يمكن ربطه من جديد.'
    ),
    'not_a_link': ('This is not a code of DeskPilot.', 'هذا ليس رمزًا من DeskPilot.'),
    'bad_code': (
      'This code was used or is too old. The computer shows a new one.',
      'هذا الرمز مستخدم أو قديم. يعرض الحاسوب رمزًا جديدًا.'
    ),
    'pair_not_found': (
      'The computer cannot be reached. Are both on the same network? Some networks keep devices apart; '
          'the hotspot of the phone works then.',
      'تعذر الوصول إلى الحاسوب. هل الجهازان على الشبكة نفسها؟ بعض الشبكات تعزل الأجهزة، وعندها تنفع نقطة اتصال الهاتف.'
    ),
    'wrong_computer': (
      'Another computer answered than the one that made this code.',
      'أجاب حاسوب آخر غير الذي أنشأ هذا الرمز.'
    ),
    'no_camera': (
      'The camera cannot be used. The link can be pasted instead.',
      'لا يمكن استخدام الكاميرا. يمكن لصق الرابط بدلًا منها.'
    ),
    'settings': ('Open settings', 'فتح الإعدادات'),
    // the state of the computer
    'ready': ('connected', 'متصل'),
    'asking': ('answering', 'يجيب'),
    'searching': ('looking for the computer…', 'البحث عن الحاسوب…'),
    'not_found': ('not found', 'غير موجود'),
    'not_found_long': (
      'The computer was not found. Is it awake, with DeskPilot running, and on the same network?',
      'لم يُعثر على الحاسوب. هل هو شغّال، وDeskPilot مفتوح، وعلى الشبكة نفسها؟'
    ),
    'search_again': ('Search again', 'البحث من جديد'),
    // the chat
    'empty_title': ('Ask your computer', 'سؤال إلى الحاسوب'),
    'empty': (
      'Write, hold the microphone, or take a photo of a page and ask about it.',
      'بالكتابة، أو بالضغط المطوّل على الميكروفون، أو بتصوير ورقة والسؤال عنها.'
    ),
    'type_here': ('Write a question', 'السؤال هنا'),
    'send': ('Send', 'إرسال'),
    'stop': ('Stop', 'إيقاف'),
    'mic': ('Hold to talk', 'ضغط مطوّل للتحدث'),
    'mic_hint': ('Hold the microphone while talking', 'يبقى الميكروفون مضغوطًا أثناء الكلام'),
    'mic_live': ('Listening. Slide away to cancel', 'أستمع. السحب بعيدًا للإلغاء'),
    'mic_leave': ('Release to cancel', 'الإفلات للإلغاء'),
    'no_mic': ('The microphone is not allowed for this app.', 'الميكروفون غير مسموح لهذا التطبيق.'),
    'deaf': (
      'The model on this computer does not understand speech.',
      'النموذج الموجود على الحاسوب لا يفهم الكلام المسموع.'
    ),
    'photo': ('Add a photo', 'إضافة صورة'),
    'photo_take': ('Take a photo', 'التقاط صورة'),
    'photo_choose': ('Choose a photo', 'اختيار صورة'),
    'photo_on': ('Photo', 'صورة'),
    'photo_remove': ('Remove the photo', 'إزالة الصورة'),
    'photo_question': ('What is in this photo?', 'ماذا في هذه الصورة؟'),
    'photo_failed': ('No photo could be taken.', 'تعذر التقاط الصورة.'),
    'documents': ('My documents', 'مستنداتي'),
    'spoken': ('Spoken question', 'سؤال صوتي'),
    'page': ('page', 'صفحة'),
    'copy': ('Copy the answer', 'نسخ الجواب'),
    'copied': ('Copied', 'نُسخ'),
    'ask_again': ('Ask again', 'السؤال من جديد'),
    'waiting': ('Thinking…', 'أفكّر…'),
    'more': ('More', 'المزيد'),
    'new_chat': ('New chat', 'محادثة جديدة'),
    'unlink': ('Forget this computer', 'نسيان هذا الحاسوب'),
    'unlink_sure': (
      'The phone then has to be linked again with a new code.',
      'يحتاج الهاتف بعدها إلى الربط من جديد برمز جديد.'
    ),
    'cancel': ('Cancel', 'إلغاء'),
    // no whole answer
    'problem_busy': ('The computer is busy with another question.', 'الحاسوب مشغول بسؤال آخر.'),
    'problem_no_speech': ('No speech was heard.', 'لم يُسمع أي كلام.'),
    'problem_bad_audio': ('The recording was not understood.', 'لم يُفهم التسجيل.'),
    'problem_bad_photo': ('This photo cannot be opened.', 'تعذر فتح هذه الصورة.'),
    'problem_no_documents': ('No document was added on the computer.', 'لم يُضف أي مستند على الحاسوب.'),
    'problem_ollama_down': (
      'The engine for the models is not running on the computer.',
      'محرّك النماذج لا يعمل على الحاسوب.'
    ),
    'problem_model_missing': ('A model is missing on the computer.', 'ينقص الحاسوبَ أحد النماذج.'),
    'problem_stopped': ('Stopped.', 'أُوقف.'),
    'problem_not_found': ('The connection to the computer was lost.', 'انقطع الاتصال بالحاسوب.'),
    'problem_too_large': ('This question is too large.', 'هذا السؤال كبير جدًا.'),
    'problem_unknown': ('Something went wrong.', 'حدث خطأ ما.'),
  };
}

/// Whether a text is read from right to left, by its first letter that has a direction.
bool isRtl(String text) {
  final letter = RegExp(r'[A-Za-z\u00C0-\u024F\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFC]').firstMatch(text);
  return letter != null && letter[0]!.codeUnitAt(0) >= 0x590;
}
