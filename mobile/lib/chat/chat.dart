import 'dart:async';

import 'package:flutter/foundation.dart';

import '../link/client.dart';
import '../link/finder.dart';
import '../link/pairing.dart';
import '../link/store.dart';
import '../link/wifi.dart';

enum ChatState {
  /// Before [Chat.start].
  starting,
  unlinked,

  /// The computer removed this phone.
  removed,
  searching,
  notFound,
  ready,
  asking,
}

/// A question and its answer.
class Exchange {
  Exchange({required this.question, this.wav, this.photo, this.documents = false});

  /// Empty until a spoken question was heard.
  String question;
  final Uint8List? wav, photo;
  final bool documents;

  String answer = '';
  List<Source> sources = const [];
  bool writing = true;

  /// Why there is no whole answer: a kind of error of the computer, or "not_found".
  String? problem;

  /// What the computer says about a problem of the kind "other".
  String detail = '';

  bool get spoken => wav != null;
}

/// The chat with the linked computer. It is kept in memory only.
class Chat extends ChangeNotifier {
  Chat({required this.store, required this.system, this.finder});

  final Store store;
  final PhoneSystem system;
  final ComputerFinder? finder;

  static const _historyKept = 6;

  ChatState _state = ChatState.starting;
  ChatState get state => _state;

  final List<Exchange> exchanges = [];
  bool hears = true;
  List<String> documents = const [];
  String computerName = '';

  Client? _client;

  /// Certificate of the computer that the exchanges belong to.
  String? _fingerprint;

  /// Number of the latest search; an earlier one that ends later is ignored.
  int _searches = 0;
  StreamSubscription<Line>? _answering;
  bool _disposed = false;

  Uint8List? _photo;

  /// Goes along with every question until it is removed.
  Uint8List? get photo => _photo;
  set photo(Uint8List? photo) {
    _photo = photo;
    notifyListeners();
  }

  bool _withDocuments = false;
  bool get withDocuments => _withDocuments;
  set withDocuments(bool on) {
    _withDocuments = on;
    notifyListeners();
  }

  bool get canAsk => _state == ChatState.ready || _state == ChatState.notFound;

  // ------------------------------------------------------------ the computer

  Future<void> start() async {
    final computer = await store.load();
    if (computer == null) return _become(ChatState.unlinked);
    _use(computer);
    await search();
  }

  /// Throws a [LinkProblem].
  Future<void> link(PairLink link) async {
    await system.holdWifi();
    final computer = await Client.pair(link, await system.name());
    if (computer.fingerprint != _fingerprint) newChat();
    await store.save(computer);
    _use(computer);
    await search();
  }

  /// Greets the computer, and looks for it if it has moved.
  Future<void> search() async {
    final client = _client;
    if (client == null || _state == ChatState.asking) return;
    final number = ++_searches;
    bool latest() => client == _client && number == _searches;
    _become(ChatState.searching);
    await system.holdWifi();
    try {
      final hello = await client.hello();
      if (!latest()) return;
      hears = hello.hears;
      documents = hello.documents;
      if (documents.isEmpty) _withDocuments = false; // its switch is hidden then
      computerName = hello.computer;
      _become(ChatState.ready);
    } on UnknownPhone {
      if (latest()) await _forget(ChatState.removed);
    } on LinkProblem {
      if (latest()) _become(ChatState.notFound);
    }
  }

  Future<void> unlink() async {
    newChat();
    await _forget(ChatState.unlinked);
  }

  /// The app is no longer in front.
  void pause() {
    if (_state != ChatState.asking) unawaited(system.releaseWifi());
  }

  Future<void> resume() async {
    if (_client != null && _state != ChatState.asking) await search();
  }

  void _use(Computer computer) {
    computerName = computer.name;
    _fingerprint = computer.fingerprint;
    late final Client client;
    client = Client(computer, finder: finder, onMoved: (moved) {
      if (client == _client) unawaited(store.save(moved));
    });
    _client = client;
  }

  Future<void> _forget(ChatState state) async {
    _client = null;
    await store.save(null);
    _become(state);
  }

  // ------------------------------------------------------------ questions

  void ask(String text) => _ask(Exchange(question: text.trim(), photo: photo, documents: withDocuments));

  void askSpoken(Uint8List wav) => _ask(Exchange(question: '', wav: wav, photo: photo, documents: withDocuments));

  /// Repeats the last question if it got no whole answer.
  void askAgain() {
    final last = exchanges.lastOrNull;
    if (last?.problem == null || !canAsk) return;
    exchanges.removeLast();
    _ask(Exchange(
        question: last!.spoken ? '' : last.question, wav: last.wav, photo: last.photo, documents: last.documents));
  }

  void stop() {
    if (_answering == null) return;
    _end(problem: 'stopped');
  }

  void newChat() {
    stop();
    exchanges.clear();
    photo = null;
  }

  void _ask(Exchange exchange) {
    final client = _client;
    if (client == null || !canAsk) return;
    final good = exchanges.where((past) => past.problem == null && past.question.isNotEmpty).toList();
    final history = [
      for (final past in good.skip(good.length > _historyKept ? good.length - _historyKept : 0))
        (past.question, past.answer),
    ];
    exchanges.add(exchange);
    unawaited(system.keepScreenOn(true));
    _become(ChatState.asking);
    _answering = client
        .ask(
          text: exchange.question,
          wav: exchange.wav,
          photo: exchange.photo,
          documents: exchange.documents,
          history: history,
        )
        .listen((line) => _hear(exchange, line), onError: _fail);
  }

  void _hear(Exchange exchange, Line line) {
    switch (line) {
      case Thinking():
        return;
      case Heard(:final text):
        exchange.question = text;
      case Chunk(:final text):
        exchange.answer += text;
      case Sources(:final items):
        exchange.sources = items;
      case Done(:final text):
        exchange.answer = text;
        return _end();
      case Failed(:final kind, :final message):
        exchange.detail = message;
        return _end(problem: kind);
    }
    notifyListeners();
  }

  void _fail(Object problem) {
    switch (problem) {
      case UnknownPhone():
        _end(problem: 'removed');
        unawaited(_forget(ChatState.removed));
      case Refused(:final kind):
        _end(problem: kind);
      default:
        _end(problem: 'not_found', state: ChatState.notFound);
    }
  }

  void _end({String? problem, ChatState state = ChatState.ready}) {
    unawaited(_answering?.cancel());
    _answering = null;
    exchanges.last
      ..writing = false
      ..problem = problem;
    unawaited(system.keepScreenOn(false));
    _become(state);
  }

  void _become(ChatState state) {
    _state = state;
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(_answering?.cancel());
    super.dispose();
  }
}
