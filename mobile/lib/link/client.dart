import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

import 'finder.dart';
import 'pairing.dart';

/// A linked computer.
class Computer {
  const Computer({
    required this.name,
    required this.address,
    required this.port,
    required this.fingerprint,
    required this.token,
  });

  final String name, address, fingerprint, token;
  final int port;

  Computer at(String address, int port) =>
      Computer(name: name, address: address, port: port, fingerprint: fingerprint, token: token);

  Map<String, Object> toJson() =>
      {'name': name, 'address': address, 'port': port, 'fingerprint': fingerprint, 'token': token};

  static Computer? fromJson(Object? data) => switch (data) {
        {
          'name': final String name,
          'address': final String address,
          'port': final int port,
          'fingerprint': final String fingerprint,
          'token': final String token,
        } =>
          Computer(name: name, address: address, port: port, fingerprint: fingerprint, token: token),
        _ => null,
      };
}

class Hello {
  const Hello(this.computer, this.hears, this.documents);
  final String computer;

  /// Its model understands speech.
  final bool hears;
  final List<String> documents;
}

sealed class LinkProblem implements Exception {
  const LinkProblem();
}

/// Nobody answers, or not any longer.
class NotFound extends LinkProblem {
  const NotFound();
}

/// The computer does not know this phone, or no longer.
class UnknownPhone extends LinkProblem {
  const UnknownPhone();
}

/// Another computer than the linked one.
class WrongComputer extends LinkProblem {
  const WrongComputer();
}

class BadCode extends LinkProblem {
  const BadCode();
}

class Refused extends LinkProblem {
  const Refused(this.kind);
  final String kind;
}

typedef Source = ({String label, String document, int? page});

/// One line of an answer. The last one is [Done] or [Failed].
sealed class Line {
  const Line();
}

class Thinking extends Line {
  const Thinking();
}

class Heard extends Line {
  const Heard(this.text);
  final String text;
}

class Chunk extends Line {
  const Chunk(this.text);
  final String text;
}

class Sources extends Line {
  const Sources(this.items);
  final List<Source> items;
}

class Done extends Line {
  const Done(this.text);
  final String text;
}

class Failed extends Line {
  const Failed(this.kind, this.message);
  final String kind, message;
}

/// Asks one computer, and accepts no other.
class Client {
  Client(this._computer, {this.finder, this.onMoved, this.silence = const Duration(seconds: 15)});

  Computer _computer;
  final ComputerFinder? finder;
  final void Function(Computer)? onMoved;

  /// The computer takes what is sent and says something every 5 seconds; after this long it is taken as gone.
  final Duration silence;

  static const _connecting = Duration(seconds: 3);
  static const _replying = Duration(seconds: 10);
  static const _piece = 64 * 1024;

  /// Links this phone. Throws a [LinkProblem].
  static Future<Computer> pair(PairLink link, String phoneName) async {
    LinkProblem problem = const NotFound();
    for (final address in link.addresses) {
      final computer =
          Computer(name: '', address: address, port: link.port, fingerprint: link.fingerprint, token: '');
      try {
        final data = await Client(computer)._json('POST', '/v1/pair', {'code': link.code, 'name': phoneName});
        if (data case {'token': final String token, 'computer': final String name}) {
          return Computer(name: name, address: address, port: link.port, fingerprint: link.fingerprint, token: token);
        }
        problem = const Refused('other');
      } on BadCode {
        rethrow;
      } on LinkProblem catch (exc) {
        problem = exc;
      }
    }
    throw problem;
  }

  Future<Hello> hello() async => switch (await _json('GET', '/v1/hello')) {
        {'computer': final String name, 'hears': final bool hears, 'documents': final List<Object?> documents} =>
          Hello(name, hears, documents.whereType<String>().toList()),
        _ => throw const Refused('other'),
      };

  /// Ends the question of this phone.
  Future<bool> stop() async => (await _json('POST', '/v1/stop'))['stopped'] == true;

  /// The answer as it is written. Errors are [LinkProblem]s; cancelling stops the question.
  Stream<Line> ask({
    String text = '',
    Uint8List? wav,
    Uint8List? photo,
    bool documents = false,
    List<(String, String)> history = const [],
  }) {
    final http = _http();
    late final StreamController<Line> told;
    Future<void> run() async {
      try {
        final response = await _send(http, 'POST', '/v1/ask', {
          'text': text,
          if (wav != null) 'audio': base64.encode(wav),
          if (photo != null) 'photo': base64.encode(photo),
          'documents': documents,
          'history': [for (final (asked, answered) in history) [asked, answered]],
        });
        if (response.statusCode != 200) _refuse(response.statusCode, await _read(response));
        var ended = false;
        await for (final line in response.timeout(silence).transform(utf8.decoder).transform(const LineSplitter())) {
          final parsed = _line(jsonDecode(line));
          if (parsed == null) continue;
          if (told.isClosed) return;
          told.add(parsed);
          ended = parsed is Done || parsed is Failed;
        }
        if (!ended) throw const NotFound();
      } on Object catch (exc) {
        if (!told.isClosed) told.addError(_problem(exc));
      } finally {
        http.close(force: true);
        if (!told.isClosed) unawaited(told.close());
      }
    }

    told = StreamController(onListen: run, onCancel: () => http.close(force: true));
    return told.stream;
  }

  // ------------------------------------------------------------ requests

  Future<Map<String, Object?>> _json(String method, String path, [Object? body]) async {
    final http = _http();
    try {
      final response = await _send(http, method, path, body).timeout(_replying);
      final data = await _read(response).timeout(_replying);
      if (response.statusCode != 200) _refuse(response.statusCode, data);
      return data;
    } on Object catch (exc) {
      throw _problem(exc);
    } finally {
      http.close(force: true);
    }
  }

  /// Sends once. Only a connection that never came about is tried again, at the computer's new address.
  Future<HttpClientResponse> _send(HttpClient http, String method, String path, Object? body) async {
    HttpClientRequest request;
    try {
      request = await _open(http, method, path);
    } on Object {
      final found = await finder?.find(_computer.fingerprint, _computer.port);
      if (found == null) rethrow;
      final moved = _computer.at(found.$1, found.$2);
      final before = _computer;
      _computer = moved;
      try {
        request = await _open(http, method, path);
      } on Object {
        _computer = before;
        rethrow;
      }
      onMoved?.call(moved);
    }
    if (_computer.token.isNotEmpty) request.headers.set('Authorization', 'Bearer ${_computer.token}');
    if (body != null) {
      final content = utf8.encode(jsonEncode(body));
      request.headers.contentType = ContentType.json;
      request.contentLength = content.length;
      // In pieces, so that a slow Wi-Fi has time for a large photo and a dead one is noticed.
      for (var at = 0; at < content.length; at += _piece) {
        request.add(Uint8List.sublistView(content, at, min(at + _piece, content.length)));
        await request.flush().timeout(silence);
      }
    }
    return request.close().timeout(silence);
  }

  Future<HttpClientRequest> _open(HttpClient http, String method, String path) =>
      http.openUrl(method, Uri(scheme: 'https', host: _computer.address, port: _computer.port, path: path));

  HttpClient _http() => HttpClient()
    ..findProxy = ((_) => 'DIRECT')
    ..connectionFactory = (uri, _, _) async {
      final socket = _connect(uri.host, uri.port);
      return ConnectionTask.fromSocket(socket, () => socket.then((it) => it.destroy(), onError: (_) {}));
    };

  /// Nobody vouches for the certificate but the QR code. It is compared before a single byte is sent.
  Future<SecureSocket> _connect(String host, int port) async {
    var wrong = false;
    bool isOurs(X509Certificate? certificate) =>
        certificate != null && sha256.convert(certificate.der).toString() == _computer.fingerprint;
    try {
      final socket = await SecureSocket.connect(
        host,
        port,
        context: SecurityContext(withTrustedRoots: false),
        onBadCertificate: (certificate) => isOurs(certificate) || !(wrong = true),
        timeout: _connecting,
      ).timeout(_connecting * 2);
      if (isOurs(socket.peerCertificate)) return socket;
      socket.destroy();
    } on HandshakeException {
      if (!wrong) rethrow;
    }
    throw const WrongComputer();
  }

  static Future<Map<String, Object?>> _read(HttpClientResponse response) async =>
      switch (jsonDecode(await utf8.decodeStream(response))) {
        final Map<String, Object?> data => data,
        _ => const {},
      };

  static Never _refuse(int status, Map<String, Object?> data) => throw switch ((status, data['error'])) {
        (401, _) => const UnknownPhone(),
        (_, 'bad_code') => const BadCode(),
        (_, final String kind) => Refused(kind),
        _ => const Refused('other'),
      };

  static LinkProblem _problem(Object exc) => switch (exc) {
        LinkProblem() => exc,
        FormatException() => const Refused('other'),
        _ => const NotFound(),
      };

  static Line? _line(Object? data) => switch (data) {
        {'type': 'thinking'} => const Thinking(),
        {'type': 'heard', 'text': final String text} => Heard(text),
        {'type': 'chunk', 'text': final String text} => Chunk(text),
        {'type': 'done', 'text': final String text} => Done(text),
        {'type': 'error', 'kind': final String kind, 'message': final String message} => Failed(kind, message),
        {'type': 'sources', 'items': final List<Object?> items} => Sources([
            for (final item in items)
              if (item case {'label': final String label, 'document': final String document, 'page': final int? page})
                (label: label, document: document, page: page),
          ]),
        _ => null,
      };
}
