import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:phone/link/client.dart';
import 'package:phone/link/pairing.dart';

/// A DeskPilot that says what a test tells it to.
class FakeComputer {
  FakeComputer._(this._server, this.fingerprint) {
    _server.listen(_answer, onError: (_) {});
  }

  final HttpServer _server;
  final String fingerprint;
  final requests = <(String, String?, String)>[]; // path, authorization, body
  int helloStatus = 200;
  bool hears = true;
  List<String> documents = ['عقد.pdf'];
  Future<void> Function()? beforeHello;
  FutureOr<void> Function(HttpResponse)? onAsk;

  int get port => _server.port;

  static Future<FakeComputer> start([String name = 'one', int port = 0]) async {
    final context = SecurityContext()
      ..useCertificateChain('test/certs/$name.pem')
      ..usePrivateKey('test/certs/$name.key');
    final server = await HttpServer.bindSecure('127.0.0.1', port, context);
    return FakeComputer._(server, fingerprintOf(name));
  }

  static String fingerprintOf(String name) {
    final pem = File('test/certs/$name.pem').readAsLinesSync().where((line) => !line.startsWith('-'));
    return sha256.convert(base64.decode(pem.join())).toString();
  }

  Computer computer({String token = 'token', int? port}) =>
      Computer(name: 'desk', address: '127.0.0.1', port: port ?? this.port, fingerprint: fingerprint, token: token);

  PairLink link({List<String> addresses = const ['127.0.0.1'], String code = 'code'}) =>
      PairLink(addresses, port, fingerprint, code);

  Future<void> _answer(HttpRequest request) async {
    final body = await utf8.decodeStream(request);
    requests.add((request.uri.path, request.headers.value('authorization'), body));
    final response = request.response;
    void json(int status, Object data) {
      response
        ..statusCode = status
        ..headers.contentType = ContentType.json
        ..write(jsonEncode(data));
    }

    switch (request.uri.path) {
      case '/v1/pair':
        final good = (jsonDecode(body) as Map)['code'] == 'code';
        json(good ? 200 : 403, good ? {'id': '1', 'token': 'new-token', 'computer': 'desk'} : {'error': 'bad_code'});
      case '/v1/hello':
        await beforeHello?.call();
        json(helloStatus, helloStatus == 200
            ? {'api': 1, 'version': 'x', 'computer': 'desk', 'hears': hears, 'documents': documents}
            : {'error': helloStatus == 401 ? 'unknown_phone' : 'other'});
      case '/v1/stop':
        json(200, {'stopped': true});
      case '/v1/ask':
        response.bufferOutput = false;
        await onAsk?.call(response);
    }
    try {
      await response.close();
    } on Object {
      // The phone is gone.
    }
  }

  Future<void> stop() => _server.close(force: true);
}

String line(Map<String, Object?> data) => '${jsonEncode(data)}\n';
