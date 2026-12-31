import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:phone/chat/chat.dart';
import 'package:phone/chat/recorder.dart';
import 'package:phone/link/client.dart';
import 'package:phone/link/wifi.dart';
import 'package:phone/main.dart';
import 'package:phone/ui/answer.dart';
import 'package:phone/ui/composer.dart';
import 'package:phone/ui/words.dart';

import 'chat_test.dart' show MemoryStore;

/// A chat whose state a test sets directly; it never touches the network.
class StillChat extends Chat {
  StillChat() : super(store: MemoryStore(), system: PhoneSystem());

  ChatState now = ChatState.ready;
  final asked = <String>[];
  final spoken = <Uint8List>[];
  int again = 0, stopped = 0;

  @override
  ChatState get state => now;
  @override
  bool get canAsk => now == ChatState.ready;
  @override
  Future<void> start() async {}
  @override
  Future<void> search() async {}
  @override
  Future<void> resume() async {}
  @override
  void ask(String text) => asked.add(text);
  @override
  void askSpoken(Uint8List wav) => spoken.add(wav);
  @override
  void askAgain() => again++;
  @override
  void stop() => stopped++;

  void change(void Function() work) {
    work();
    notifyListeners();
  }
}

class FakeRecorder implements Recorder {
  bool allowed = true;
  final calls = <String>[];

  @override
  Future<bool> start({required void Function() onLimit}) async {
    calls.add('start');
    return allowed;
  }

  @override
  Future<Uint8List?> stop() async {
    calls.add('stop');
    return Uint8List.fromList([1]);
  }

  @override
  Future<void> cancel() async => calls.add('cancel');
  @override
  void dispose() {}
}

final pixel = base64.decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==');

void main() {
  late StillChat chat;
  late FakeRecorder recorder;
  var cameraRefused = false;
  setUp(() {
    chat = StillChat();
    recorder = FakeRecorder();
    cameraRefused = false;
  });

  Future<void> show(WidgetTester tester, {bool arabic = false, Size size = const Size(400, 800), double text = 1}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    tester.platformDispatcher.localeTestValue = Locale(arabic ? 'ar' : 'en');
    tester.platformDispatcher.localesTestValue = [Locale(arabic ? 'ar' : 'en')];
    tester.platformDispatcher.textScaleFactorTestValue = text;
    addTearDown(tester.view.reset);
    addTearDown(tester.platformDispatcher.clearAllTestValues);
    await tester.pumpWidget(PhoneApp(
      chat: chat,
      recorder: recorder,
      pickPhoto: ({required bool camera}) async => pixel,
      scanner: (onCode, onFailed) {
        if (cameraRefused) onFailed();
        return TextButton(onPressed: () => onCode('nonsense'), child: const Text('FAKE CAMERA'));
      },
    ));
    await tester.pump();
  }

  Exchange exchange(String question, String answer, {String? problem, List<Source> sources = const []}) =>
      Exchange(question: question)
        ..answer = answer
        ..writing = false
        ..problem = problem
        ..sources = sources;

  testWidgets('Arabic runs from right to left', (tester) async {
    await show(tester, arabic: true);
    expect(Directionality.of(tester.element(find.byType(TextField))), TextDirection.rtl);
    expect(find.text('سؤال إلى الحاسوب'), findsOneWidget);
  });

  testWidgets('a written question is sent once and the field is empty', (tester) async {
    await show(tester);
    expect(find.byTooltip('Send'), findsNothing);
    await tester.enterText(find.byType(TextField), ' hi ');
    await tester.pump();
    await tester.tap(find.byTooltip('Send'));
    await tester.pump();
    expect(chat.asked, [' hi ']);
    expect(find.text(' hi '), findsNothing);
  });

  testWidgets('while it answers there is only stop', (tester) async {
    chat.now = ChatState.asking;
    await show(tester);
    await tester.tap(find.byTooltip('Stop'));
    expect(chat.stopped, 1);
    expect(find.byTooltip('Hold to talk'), findsNothing);
  });

  testWidgets('sources and problems stand under the answer', (tester) async {
    chat.exchanges.addAll([
      exchange('q1', 'seven years', sources: [(label: 'A', document: 'عقد.pdf', page: 2)]),
      exchange('q2', '', problem: 'busy'),
    ]);
    await show(tester);
    final answer = tester.getBottomLeft(find.textContaining('seven years')).dy;
    expect(tester.getTopLeft(find.textContaining('عقد.pdf')).dy, greaterThanOrEqualTo(answer));
    expect(find.textContaining('page 2'), findsOneWidget);
    await tester.tap(find.text('Ask again'));
    expect(chat.again, 1);
  });

  testWidgets('only the last question can be asked again', (tester) async {
    chat.exchanges.addAll([exchange('q1', '', problem: 'busy'), exchange('q2', 'fine')]);
    await show(tester);
    expect(find.text('Ask again'), findsNothing);
  });

  testWidgets('an answer fetches nothing and opens nothing', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: AnswerText('![a picture](https://example.com/x.png) and [a link](https://example.com) **bold**'),
    ));
    expect(find.byType(Image), findsNothing);
    expect(find.textContaining('a picture', findRichText: true), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('each answer has the direction of its language', (tester) async {
    chat.exchanges.addAll([exchange('q', '1. جواب عربي'), exchange('س', 'An English answer')]);
    await show(tester);
    TextDirection of(String text) =>
        Directionality.of(tester.element(find.textContaining(text, findRichText: true).first));
    expect((of('جواب عربي'), of('An English answer')), (TextDirection.rtl, TextDirection.ltr));
  });

  group('the microphone', () {
    Future<TestGesture> press(WidgetTester tester) async {
      final gesture = await tester.startGesture(tester.getCenter(find.byTooltip('Hold to talk')));
      await tester.pump(const Duration(milliseconds: 600));
      return gesture;
    }

    testWidgets('sends when it is released', (tester) async {
      await show(tester);
      final gesture = await press(tester);
      expect(find.text('Listening. Slide away to cancel'), findsOneWidget);
      await gesture.up();
      await tester.pumpAndSettle();
      expect((recorder.calls.join(' '), chat.spoken.length), ('start stop', 1));
    });

    testWidgets('sends nothing when the finger slides away', (tester) async {
      await show(tester);
      final gesture = await press(tester);
      await gesture.moveBy(const Offset(0, -200));
      await tester.pump();
      expect(find.text('Release to cancel'), findsOneWidget);
      await gesture.up();
      await tester.pumpAndSettle();
      expect((recorder.calls.join(' '), chat.spoken.length), ('start cancel', 0));
    });

    testWidgets('a short tap explains how it works', (tester) async {
      await show(tester);
      await tester.tap(find.byTooltip('Hold to talk'));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Hold the microphone while talking'), findsOneWidget);
      expect((recorder.calls.join(' '), chat.spoken.length), ('start cancel', 0));
      await tester.pumpAndSettle(const Duration(seconds: 5));
    });

    testWidgets('is not covered by the words about it', (tester) async {
      await show(tester);
      await tester.tap(find.byTooltip('Hold to talk'));
      await tester.pump(const Duration(seconds: 1));
      expect(tester.getBottomLeft(find.byType(SnackBar)).dy,
          lessThanOrEqualTo(tester.getTopLeft(find.byType(Composer)).dy));
      final gesture = await press(tester);
      expect(find.text('Listening. Slide away to cancel'), findsOneWidget);
      await gesture.up();
      await tester.pumpAndSettle(const Duration(seconds: 5));
    });

    testWidgets('that is not allowed leads to the settings', (tester) async {
      recorder.allowed = false;
      await show(tester);
      final gesture = await press(tester);
      await gesture.up();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Open settings'), findsOneWidget);
      expect(chat.spoken, isEmpty);
      await tester.enterText(find.byType(TextField), 'typing still works');
      await tester.pump();
      expect(find.byTooltip('Send'), findsOneWidget);
      await tester.pumpAndSettle(const Duration(seconds: 10));
    });

    testWidgets('is let go when the page is left', (tester) async {
      await show(tester);
      final gesture = await press(tester);
      chat.change(() => chat.now = ChatState.unlinked);
      await tester.pump();
      expect(recorder.calls, ['start', 'cancel']);
      await gesture.up();
    });

    testWidgets('is not offered when the computer cannot hear', (tester) async {
      chat.hears = false;
      await show(tester);
      expect(find.byTooltip('Hold to talk'), findsNothing);
      expect(find.textContaining('does not understand speech'), findsOneWidget);
    });
  });

  testWidgets('a photo is added, asked about without words, and removed', (tester) async {
    await show(tester);
    await tester.tap(find.byTooltip('Add a photo'));
    await tester.pumpAndSettle();
    await tester.runAsync(() async {
      await tester.tap(find.text('Take a photo'));
      await Future<void>.delayed(const Duration(milliseconds: 50));
    });
    await tester.pumpAndSettle();
    expect(chat.photo, pixel);
    await tester.tap(find.byTooltip('Send'));
    expect(chat.asked, ['What is in this photo?']);
    await tester.tap(find.byTooltip('Remove the photo'));
    await tester.pump();
    expect(chat.photo, isNull);
  });

  testWidgets('documents are offered when there are some', (tester) async {
    await show(tester);
    expect(find.text('My documents'), findsNothing);
    chat.change(() => chat.documents = ['a.pdf']);
    await tester.pump();
    await tester.tap(find.text('My documents'));
    expect(chat.withDocuments, isTrue);
  });

  testWidgets('a computer that is not there can be searched again', (tester) async {
    chat.now = ChatState.notFound;
    await show(tester);
    expect(find.text('Search again'), findsOneWidget);
  });

  group('linking', () {
    testWidgets('a code of something else is told', (tester) async {
      chat.now = ChatState.unlinked;
      await show(tester);
      await tester.tap(find.text('Scan the code'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('FAKE CAMERA'));
      await tester.pump();
      expect(find.text('This is not a code of DeskPilot.'), findsOneWidget);
    });

    testWidgets('after a visit to the settings the camera can be tried again', (tester) async {
      chat.now = ChatState.unlinked;
      cameraRefused = true;
      await show(tester);
      await tester.tap(find.text('Scan the code'));
      await tester.pump();
      expect(find.text('Scan the code'), findsNothing);
      for (final state in ['inactive', 'hidden', 'paused', 'hidden', 'inactive', 'resumed']) {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.values.byName(state));
      }
      await tester.pump();
      expect(find.text('Scan the code'), findsOneWidget);
    });

    testWidgets('scanning can be left', (tester) async {
      chat.now = ChatState.unlinked;
      await show(tester);
      await tester.tap(find.text('Scan the code'));
      await tester.pump();
      await tester.tap(find.text('Cancel'));
      await tester.pump();
      expect(find.text('FAKE CAMERA'), findsNothing);
    });

    testWidgets('a removed phone is told so', (tester) async {
      chat.now = ChatState.removed;
      await show(tester, arabic: true);
      expect(find.textContaining('أُزيل هذا الهاتف'), findsOneWidget);
    });
  });

  for (final arabic in [true, false]) {
    testWidgets('nothing is cut off on a small phone with large text (arabic: $arabic)', (tester) async {
      chat
        ..documents = ['a.pdf']
        ..photo = pixel;
      chat.exchanges.addAll([
        exchange('س' * 60, '# عنوان\n\n${'كلمة ' * 60}\n\n| أ | ب |\n|---|---|\n| ${'خلية ' * 8} | ٢ |\n\n```\n${'code ' * 30}\n```',
            sources: [(label: 'A', document: '${'long-name-' * 8}.pdf', page: 12)]),
        exchange('q', 'half', problem: 'not_found'),
      ]);
      await show(tester, arabic: arabic, size: const Size(320, 640), text: 2);
      expect(tester.takeException(), isNull);
      for (final state in [ChatState.asking, ChatState.notFound, ChatState.unlinked, ChatState.removed]) {
        chat.change(() => chat.now = state);
        await tester.pump();
        expect(tester.takeException(), isNull, reason: '$state');
      }
    });
  }

  testWidgets('everything can be touched and is named', (tester) async {
    chat
      ..documents = ['a.pdf']
      ..photo = pixel;
    chat.exchanges.add(exchange('q', 'answer', problem: 'stopped'));
    final semantics = tester.ensureSemantics();
    await show(tester);
    await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
    await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
    semantics.dispose();
  });

  test('problems without words of their own say what the computer said', () {
    const arabic = Words(arabic: true);
    expect(arabic.problem('other', 'broken / مكسور'), 'مكسور');
    expect(const Words(arabic: false).problem('other', ''), 'Something went wrong.');
  });

  test('a recording becomes a WAV file', () {
    final wav = toWav(Uint8List.fromList([1, 2, 3, 4, 5]), 16000);
    final data = ByteData.sublistView(wav);
    expect(ascii.decode(wav.sublist(0, 4)), 'RIFF');
    expect((wav.length, data.getUint32(24, Endian.little), data.getUint32(40, Endian.little)), (48, 16000, 4));
    expect(wav.sublist(44), [1, 2, 3, 4]);
  });
}
