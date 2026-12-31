import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import 'chat/chat.dart';
import 'chat/recorder.dart';
import 'link/finder.dart';
import 'link/store.dart';
import 'link/wifi.dart';
import 'ui/chat_page.dart';
import 'ui/composer.dart';
import 'ui/pair_page.dart';
import 'ui/theme.dart';
import 'ui/words.dart';

void main() {
  LicenseRegistry.addLicense(() async* {
    for (final (font, file) in [('IBM Plex Sans Arabic', 'IBMPlexSansArabic'), ('El Messiri', 'ElMessiri')]) {
      yield LicenseEntryWithLineBreaks([font], await rootBundle.loadString('assets/fonts/$file-OFL.txt'));
    }
  });
  runApp(PhoneApp(
    chat: Chat(store: SecureStore(), system: PhoneSystem(), finder: UdpFinder()),
    recorder: MicrophoneRecorder(),
    pickPhoto: pickPhoto,
  ));
}

/// As large as the computer reads photos; the rest would only be sent for nothing.
Future<Uint8List?> pickPhoto({required bool camera}) async {
  final file = await ImagePicker().pickImage(
    source: camera ? ImageSource.camera : ImageSource.gallery,
    maxWidth: 1600,
    maxHeight: 1600,
    imageQuality: 85,
  );
  try {
    return await file?.readAsBytes();
  } finally {
    await PhoneSystem().forgetPhotos();
  }
}

class PhoneApp extends StatefulWidget {
  const PhoneApp({super.key, required this.chat, required this.recorder, required this.pickPhoto, this.scanner});

  final Chat chat;
  final Recorder recorder;
  final PickPhoto pickPhoto;
  final Scanner? scanner;

  @override
  State<PhoneApp> createState() => _PhoneAppState();
}

class _PhoneAppState extends State<PhoneApp> {
  late final AppLifecycleListener _life;

  @override
  void initState() {
    super.initState();
    _life = AppLifecycleListener(onHide: widget.chat.pause, onShow: () => unawaited(widget.chat.resume()));
    unawaited(widget.chat.start());
  }

  @override
  void dispose() {
    _life.dispose();
    widget.recorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'DeskPilot',
        debugShowCheckedModeBanner: false,
        theme: Sky.theme(),
        supportedLocales: const [Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: Builder(
          builder: (context) {
            final words = Words(arabic: Localizations.localeOf(context).languageCode == 'ar');
            return AnnotatedRegion<SystemUiOverlayStyle>(
              value: SystemUiOverlayStyle.light,
              child: Scaffold(
                body: DecoratedBox(
                  decoration: Sky.background,
                  child: SizedBox.expand(
                    child: ListenableBuilder(
                      listenable: widget.chat,
                      builder: (context, _) => switch (widget.chat.state) {
                        ChatState.starting => const SizedBox(),
                        ChatState.unlinked || ChatState.removed => PairPage(
                            chat: widget.chat,
                            words: words,
                            scanner: widget.scanner,
                          ),
                        _ => ChatPage(
                            chat: widget.chat,
                            words: words,
                            recorder: widget.recorder,
                            pickPhoto: widget.pickPhoto,
                          ),
                      },
                    ),
                  ),
                ),
              ),
            );
          },
        ),
      );
}
