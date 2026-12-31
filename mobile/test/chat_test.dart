import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:phone/chat/chat.dart';
import 'package:phone/link/client.dart';
import 'package:phone/link/finder.dart';
import 'package:phone/link/store.dart';
import 'package:phone/link/wifi.dart';

import 'fake_computer.dart';

class MemoryStore implements Store {
  MemoryStore([this.computer]);
  Computer? computer;

  @override
  Future<Computer?> load() async => computer;

  @override
  Future<void> save(Computer? computer) async => this.computer = computer;
}

class FakeSystem extends PhoneSystem {
  final calls = <String>[];

  @override
  Future<bool> holdWifi() async {
    calls.add('hold');
    return true;
  }

  @override
  Future<void> releaseWifi() async => calls.add('release');

  @override
  Future<void> keepScreenOn(bool on) async => calls.add('screen $on');

  @override
  Future<String> name() async => 'Pixel';
}

class SlowFinder implements ComputerFinder {
  final asked = Completer<void>(), found = Completer<(String, int)?>();

  @override
  Future<(String, int)?> find(String fingerprint, int port) {
    asked.complete();
    return found.future;
  }
}

Future<void> until(bool Function() ready) async {
  for (var i = 0; i < 300 && !ready(); i++) {
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
  expect(ready(), isTrue);
}

void answer(FakeComputer desk, List<Map<String, Object?>> lines) =>
    desk.onAsk = (HttpResponse response) => lines.map(line).forEach(response.write);

void main() {
  late FakeComputer desk;
  late MemoryStore store;
  late FakeSystem system;
  late Chat chat;

  setUp(() async {
    desk = await FakeComputer.start();
    store = MemoryStore(desk.computer());
    system = FakeSystem();
    chat = Chat(store: store, system: system);
    answer(desk, [
      {'type': 'thinking'},
      {'type': 'chunk', 'text': 'x '},
      {'type': 'done', 'text': 'whole'},
    ]);
  });
  tearDown(() async {
    chat.dispose();
    await desk.stop();
  });

  Map<String, Object?> lastAsked() => jsonDecode(desk.requests.last.$3) as Map<String, Object?>;

  test('without a computer it has to be linked', () async {
    store.computer = null;
    await chat.start();
    expect(chat.state, ChatState.unlinked);
    await chat.link(desk.link());
    expect((chat.state, store.computer!.token), (ChatState.ready, 'new-token'));
    expect(jsonDecode(desk.requests.first.$3), {'code': 'code', 'name': 'Pixel'});
    expect(system.calls.first, 'hold'); // before anything is sent
  });

  test('a wrong code leaves it unlinked and is told', () async {
    store.computer = null;
    await chat.start();
    await expectLater(chat.link(desk.link(code: 'old')), throwsA(isA<BadCode>()));
    expect((chat.state, store.computer), (ChatState.unlinked, null));
  });

  test('a linked computer is greeted', () async {
    await chat.start();
    expect((chat.state, chat.hears, chat.computerName), (ChatState.ready, true, 'desk'));
    expect(chat.documents, ['عقد.pdf']);
  });

  test('a computer that cannot hear', () async {
    desk.hears = false;
    await chat.start();
    expect(chat.hears, isFalse);
  });

  test('a computer that is not there, and comes back', () async {
    final port = desk.port;
    await desk.stop();
    await chat.start();
    expect(chat.state, ChatState.notFound);
    desk = await FakeComputer.start('one', port);
    await chat.search();
    expect(chat.state, ChatState.ready);
  });

  test('an answer grows and ends whole', () async {
    final go = Completer<void>();
    desk.onAsk = (response) async {
      response.write(line({'type': 'chunk', 'text': 'Hel'}));
      response.write(line({'type': 'chunk', 'text': 'lo'}));
      await response.flush();
      await go.future;
      response.write(line({'type': 'sources', 'items': [{'label': 'A', 'document': 'd', 'page': 2}]}));
      response.write(line({'type': 'done', 'text': 'Hello.'}));
    };
    await chat.start();
    chat.ask('hi');
    expect((chat.state, chat.exchanges.single.question), (ChatState.asking, 'hi'));
    await until(() => chat.exchanges.single.answer == 'Hello');
    expect(chat.exchanges.single.writing, isTrue);
    go.complete();
    await until(() => chat.state == ChatState.ready);
    final exchange = chat.exchanges.single;
    expect((exchange.answer, exchange.writing, exchange.problem), ('Hello.', false, null));
    expect(exchange.sources.single.page, 2);
    expect(system.calls.where((call) => call.startsWith('screen')), ['screen true', 'screen false']);
  });

  test('what was heard becomes the question', () async {
    answer(desk, [
      {'type': 'heard', 'text': 'spoken'},
      {'type': 'done', 'text': 'a'},
    ]);
    await chat.start();
    chat.askSpoken(Uint8List.fromList([1]));
    expect((chat.exchanges.single.question, chat.exchanges.single.spoken), ('', true));
    await until(() => chat.state == ChatState.ready);
    expect(chat.exchanges.single.question, 'spoken');
    expect((lastAsked()['audio'], lastAsked()['text']), ('AQ==', ''));
  });

  test('the photo stays for the next question until it is removed', () async {
    await chat.start();
    chat.photo = Uint8List.fromList([3]);
    for (final (question, photo) in [('one', 'Aw=='), ('two', 'Aw=='), ('three', null)]) {
      if (question == 'three') chat.photo = null;
      chat.ask(question);
      await until(() => chat.state == ChatState.ready);
      expect(lastAsked()['photo'], photo);
    }
    expect(chat.exchanges.map((exchange) => exchange.photo != null), [true, true, false]);
  });

  test('documents are asked when wanted', () async {
    await chat.start();
    chat.withDocuments = true;
    chat.ask('one');
    await until(() => chat.state == ChatState.ready);
    expect(lastAsked()['documents'], true);
  });

  test('the last six good answers go along', () async {
    await chat.start();
    for (var i = 0; i < 8; i++) {
      answer(desk, [i == 7 ? {'type': 'error', 'kind': 'other', 'message': 'm'} : {'type': 'done', 'text': 'a$i'}]);
      chat.ask('q$i');
      await until(() => chat.state == ChatState.ready);
    }
    chat.ask('last');
    await until(() => chat.state == ChatState.ready);
    expect(lastAsked()['history'], [for (var i = 1; i < 7; i++) ['q$i', 'a$i']]);
  });

  test('a busy computer can be asked again, with the same things', () async {
    await chat.start();
    answer(desk, [{'type': 'error', 'kind': 'busy', 'message': 'm'}]);
    chat.photo = Uint8List.fromList([3]);
    chat.ask('hi');
    await until(() => chat.state == ChatState.ready);
    expect(chat.exchanges.single.problem, 'busy');
    chat.photo = null;
    answer(desk, [{'type': 'done', 'text': 'now'}]);
    chat.askAgain();
    await until(() => chat.state == ChatState.ready);
    expect((chat.exchanges.single.answer, chat.exchanges.single.problem), ('now', null));
    expect((lastAsked()['text'], lastAsked()['photo']), ('hi', 'Aw=='));
  });

  test('an answer that breaks off keeps its text', () async {
    await chat.start();
    answer(desk, [{'type': 'chunk', 'text': 'half'}]);
    chat.ask('hi');
    await until(() => chat.state != ChatState.asking);
    expect((chat.exchanges.single.answer, chat.exchanges.single.problem), ('half', 'not_found'));
  });

  test('a removed phone forgets the computer', () async {
    await chat.start();
    desk.helloStatus = 401;
    await chat.search();
    expect((chat.state, store.computer), (ChatState.removed, null));
  });

  test('stop keeps what arrived', () async {
    final gone = Completer<void>();
    desk.onAsk = (response) async {
      response.write(line({'type': 'chunk', 'text': 'half'}));
      await response.flush();
      await gone.future;
    };
    await chat.start();
    chat.ask('hi');
    await until(() => chat.exchanges.single.answer == 'half');
    chat.stop();
    expect((chat.state, chat.exchanges.single.answer, chat.exchanges.single.problem), (ChatState.ready, 'half', 'stopped'));
    expect(system.calls.last, 'screen false');
    gone.complete();
  });

  test('only one question at a time', () async {
    await chat.start();
    chat.ask('one');
    chat.ask('two');
    await until(() => chat.state == ChatState.ready);
    expect(chat.exchanges.single.question, 'one');
  });

  test('a new chat is empty', () async {
    await chat.start();
    chat.photo = Uint8List.fromList([3]);
    chat.ask('hi');
    chat.newChat();
    expect((chat.exchanges.length, chat.photo, chat.state), (0, null, ChatState.ready));
    await Future<void>.delayed(const Duration(milliseconds: 100));
    expect(chat.exchanges, isEmpty);
  });

  test('unlinking forgets everything', () async {
    await chat.start();
    await chat.unlink();
    expect((chat.state, store.computer, chat.exchanges.length), (ChatState.unlinked, null, 0));
  });

  test('a search that ends late changes nothing', () async {
    final late = Completer<void>();
    await chat.start();
    desk.beforeHello = () => late.future;
    final first = chat.search();
    await until(() => desk.requests.where((asked) => asked.$1 == '/v1/hello').length == 2);
    desk.beforeHello = null;
    await chat.search();
    final go = Completer<void>();
    desk.onAsk = (response) async {
      await go.future;
      response.write(line({'type': 'done', 'text': 'a'}));
    };
    chat.ask('one');
    late.complete();
    await first;
    expect(chat.state, ChatState.asking);
    go.complete();
    await until(() => chat.state == ChatState.ready);
    expect((chat.exchanges.single.answer, chat.exchanges.single.writing), ('a', false));
  });

  test('without documents left they are no longer asked', () async {
    await chat.start();
    chat.withDocuments = true;
    desk.documents = [];
    await chat.search();
    expect(chat.withDocuments, isFalse);
  });

  test('a computer that was forgotten during the search stays forgotten', () async {
    final finder = SlowFinder();
    final port = desk.port;
    chat.dispose();
    store.computer = desk.computer(port: 1);
    chat = Chat(store: store, system: system, finder: finder);
    final search = chat.start();
    await finder.asked.future;
    await chat.unlink();
    finder.found.complete(('127.0.0.1', port));
    await search;
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect((chat.state, store.computer), (ChatState.unlinked, null));
  });

  test('another computer never gets the old chat', () async {
    await chat.start();
    chat.ask('secret');
    await until(() => chat.state == ChatState.ready);
    desk.helloStatus = 401;
    await chat.search();
    final other = await FakeComputer.start('two');
    addTearDown(other.stop);
    answer(other, [{'type': 'done', 'text': 'b'}]);
    await chat.link(other.link());
    chat.ask('hi');
    await until(() => chat.state == ChatState.ready);
    expect((jsonDecode(other.requests.last.$3) as Map)['history'], isEmpty);
    expect(chat.exchanges.single.question, 'hi');
  });

  test('the Wi-Fi is held while the app is in front', () async {
    await chat.start();
    chat.pause();
    expect(system.calls.last, 'release');
    await chat.resume();
    expect((system.calls.last, chat.state), ('hold', ChatState.ready));
  });
}
