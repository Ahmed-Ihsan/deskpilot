import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:phone/link/client.dart';
import 'package:phone/link/finder.dart';
import 'package:phone/link/pairing.dart';

import 'fake_computer.dart';

class FakeFinder implements ComputerFinder {
  FakeFinder(this.answer);
  final (String, int)? answer;
  int calls = 0;

  @override
  Future<(String, int)?> find(String fingerprint, int port) async {
    calls++;
    return answer;
  }
}

void main() {
  late FakeComputer desk;
  setUp(() async => desk = await FakeComputer.start());
  tearDown(() => desk.stop());

  group('the link in the QR code', () {
    final f = 'ab' * 32;

    test('is read', () {
      final link = PairLink.parse(' deskpilot://pair?v=1&a=192.168.1.7,10.0.0.2&p=47800&f=$f&c=x-_9 ')!;
      expect(link.addresses, ['192.168.1.7', '10.0.0.2']);
      expect((link.port, link.fingerprint, link.code), (47800, f, 'x-_9'));
    });

    for (final bad in [
      '',
      'https://example.com',
      'deskpilot://pair?v=2&a=192.168.1.7&p=47800&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=192.168.1.7&p=47800&f=abc&c=x',
      'deskpilot://pair?v=1&a=192.168.1.7&p=0&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=192.168.1.7&p=x&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=evil.example&p=47800&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=8.8.8.8&p=47800&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=&p=47800&f=${'ab' * 32}&c=x',
      'deskpilot://pair?v=1&a=192.168.1.7&p=47800&f=${'ab' * 32}',
      'deskpilot://pair?v=1&a=%zz',
    ]) {
      test('is not "$bad"', () => expect(PairLink.parse(bad), isNull));
    }
  });

  group('linking', () {
    test('tries every address and keeps the one that answered', () async {
      final computer = await Client.pair(desk.link(addresses: ['127.0.0.9', '127.0.0.1']), 'Pixel');
      expect(computer.toJson(), {
        'name': 'desk', 'address': '127.0.0.1', 'port': desk.port, 'fingerprint': desk.fingerprint, 'token': 'new-token',
      });
      expect(jsonDecode(desk.requests.single.$3), {'code': 'code', 'name': 'Pixel'});
      expect(Computer.fromJson(computer.toJson())!.token, 'new-token');
    });

    test('with an old code', () {
      expect(Client.pair(desk.link(code: 'old'), 'Pixel'), throwsA(isA<BadCode>()));
    });

    test('with nobody there', () {
      expect(Client.pair(desk.link(addresses: ['127.0.0.9']), 'Pixel'), throwsA(isA<NotFound>()));
    });
  });

  test('another computer is refused before anything is sent', () async {
    final other = await FakeComputer.start('two');
    addTearDown(other.stop);
    final finder = FakeFinder(null);
    final client = Client(desk.computer(port: other.port), finder: finder);
    await expectLater(client.hello(), throwsA(isA<WrongComputer>()));
    await expectLater(client.ask(text: 'secret').toList(), throwsA(isA<WrongComputer>()));
    expect(other.requests, isEmpty);
    expect(finder.calls, 2); // it may have moved
  });

  test('hello', () async {
    final hello = await Client(desk.computer()).hello();
    expect((hello.computer, hello.hears), ('desk', true));
    expect(hello.documents, ['عقد.pdf']);
    expect(desk.requests.single.$2, 'Bearer token');
  });

  test('a removed phone', () {
    desk.helloStatus = 401;
    expect(Client(desk.computer()).hello(), throwsA(isA<UnknownPhone>()));
  });

  test('a moved computer is found once and remembered', () async {
    final finder = FakeFinder(('127.0.0.1', desk.port));
    final moved = <Computer>[];
    final client = Client(
      Computer(name: 'desk', address: '127.0.0.9', port: 1, fingerprint: desk.fingerprint, token: 't'),
      finder: finder,
      onMoved: moved.add,
    );
    await client.hello();
    await client.hello();
    expect(finder.calls, 1);
    expect((moved.single.address, moved.single.port, moved.single.token), ('127.0.0.1', desk.port, 't'));
  });

  test('a computer that is nowhere', () {
    final client = Client(desk.computer(port: 1), finder: FakeFinder(null));
    expect(client.hello(), throwsA(isA<NotFound>()));
  });

  group('asking', () {
    test('sends everything', () async {
      desk.onAsk = (response) => response.write(line({'type': 'done', 'text': 'x'}));
      await Client(desk.computer()).ask(
        text: 'كم؟', wav: Uint8List.fromList([1, 2]), photo: Uint8List.fromList([3]), documents: true,
        history: [('q', 'a')]).toList();
      expect(jsonDecode(desk.requests.single.$3), {
        'text': 'كم؟', 'audio': 'AQI=', 'photo': 'Aw==', 'documents': true,
        'history': [['q', 'a']],
      });
    });

    test('passes the lines on as they come', () async {
      final go = Completer<void>();
      desk.onAsk = (response) async {
        final word = utf8.encode(line({'type': 'chunk', 'text': 'مرحبا'}));
        response.write(line({'type': 'thinking'}));
        response.add(word.sublist(0, 28)); // in the middle of a letter
        await response.flush();
        await go.future;
        response.add(word.sublist(28));
        response.write(line({'type': 'wait'}));
        response.write(line({'type': 'new in some later version'}));
        response.write(line({'type': 'heard', 'text': 'q'}));
        response.write(line({'type': 'sources', 'items': [{'label': 'A', 'document': 'd', 'page': null}]}));
        response.write(line({'type': 'done', 'text': 'end'}));
      };
      final lines = <Line>[];
      await for (final line in Client(desk.computer()).ask(text: 'hi')) {
        lines.add(line);
        if (line is Thinking) go.complete();
      }
      expect(lines.map((line) => line.runtimeType), [Thinking, Chunk, Heard, Sources, Done]);
      expect((lines[1] as Chunk).text, 'مرحبا');
      expect((lines[3] as Sources).items.single, (label: 'A', document: 'd', page: null));
    });

    test('an error line', () async {
      desk.onAsk = (response) => response.write(line({'type': 'error', 'kind': 'busy', 'message': 'm'}));
      final failed = (await Client(desk.computer()).ask(text: 'hi').toList()).single as Failed;
      expect((failed.kind, failed.message), ('busy', 'm'));
    });

    test('an answer that breaks off', () {
      desk.onAsk = (response) => response.write(line({'type': 'chunk', 'text': 'x'}));
      expect(Client(desk.computer()).ask(text: 'hi'), emitsInOrder([isA<Chunk>(), emitsError(isA<NotFound>()), emitsDone]));
    });

    test('silence is taken as gone', () {
      desk.onAsk = (response) async {
        await response.flush();
        await Future<void>.delayed(const Duration(seconds: 2));
      };
      final client = Client(desk.computer(), silence: const Duration(milliseconds: 200));
      expect(client.ask(text: 'hi'), emitsError(isA<NotFound>()));
    });

    test('giving up closes the connection', () async {
      final gone = Completer<void>();
      desk.onAsk = (response) async {
        response.write(line({'type': 'chunk', 'text': 'x'}));
        await response.flush();
        while (!gone.isCompleted) {
          try {
            response.write(line({'type': 'wait'}));
            await response.flush();
            await Future<void>.delayed(const Duration(milliseconds: 20));
            if (response.connectionInfo == null) gone.complete();
          } on Object {
            gone.complete();
          }
        }
      };
      final first = Completer<void>();
      final listening = Client(desk.computer()).ask(text: 'hi').listen((_) {
        if (!first.isCompleted) first.complete();
      });
      await first.future;
      await listening.cancel();
      await gone.future.timeout(const Duration(seconds: 3));
    });
  });

  test('stop', () async => expect(await Client(desk.computer()).stop(), isTrue));

  test('the computer is found by its certificate', () async {
    final beacon = await RawDatagramSocket.bind('127.0.0.1', 0);
    addTearDown(beacon.close);
    final heard = <String>[];
    beacon.listen((_) {
      final packet = beacon.receive();
      if (packet == null) return;
      heard.add(utf8.decode(packet.data));
      beacon.send(utf8.encode('nonsense'), packet.address, packet.port);
      beacon.send(utf8.encode('deskpilot!1 ${'cd' * 8} 9'), packet.address, packet.port);
      beacon.send(utf8.encode('deskpilot!1 ${'ab' * 8} 4711'), packet.address, packet.port);
    });
    final finder = UdpFinder(targets: () async => ['127.0.0.1']);
    expect(await finder.find('ab' * 32, beacon.port), ('127.0.0.1', 4711));
    expect(heard.first, 'deskpilot?1 ${'ab' * 8}');
  });

  test('nobody answers the search', () async {
    final finder = UdpFinder(targets: () async => ['127.0.0.1'], patience: const Duration(milliseconds: 200));
    expect(await finder.find('ab' * 32, 9), isNull);
  });

  test('a computer that takes the question and says nothing is given up', () async {
    final desk = await FakeComputer.start();
    final never = Completer<void>();
    addTearDown(() {
      never.complete();
      return desk.stop();
    });
    desk.onAsk = (_) => never.future;
    final client = Client(desk.computer(), silence: const Duration(milliseconds: 300));
    await expectLater(client.ask(text: 'hi').timeout(const Duration(seconds: 3)), emitsError(isA<NotFound>()));
  });
}
