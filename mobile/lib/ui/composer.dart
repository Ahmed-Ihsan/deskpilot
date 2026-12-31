import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

import '../chat/chat.dart';
import '../chat/recorder.dart';
import 'theme.dart';
import 'words.dart';

typedef PickPhoto = Future<Uint8List?> Function({required bool camera});

/// Where questions are written, spoken and given a photo.
class Composer extends StatefulWidget {
  const Composer({
    super.key,
    required this.chat,
    required this.words,
    required this.recorder,
    required this.pickPhoto,
  });

  final Chat chat;
  final Words words;
  final Recorder recorder;
  final PickPhoto pickPhoto;

  @override
  State<Composer> createState() => _ComposerState();
}

class _ComposerState extends State<Composer> {
  final _text = TextEditingController();

  /// A press this short was a tap by someone who does not know that the button is held.
  static const _shortest = Duration(milliseconds: 400);
  static const _awayFrom = 90.0;

  bool _held = false, _listening = false, _away = false;
  Offset _from = Offset.zero;
  Timer? _shortPress;

  Chat get _chat => widget.chat;
  Words get _words => widget.words;

  @override
  void initState() {
    super.initState();
    _text.addListener(() => setState(() {}));
  }

  @override
  void dispose() {
    _shortPress?.cancel();
    if (_listening) widget.recorder.cancel().ignore();
    _held = _listening = false; // the finger may still be down
    _text.dispose();
    super.dispose();
  }

  bool get _hasSomething => _text.text.trim().isNotEmpty || _chat.photo != null;

  void _send() {
    if (!_chat.canAsk || !_hasSomething) return;
    _chat.ask(_text.text.trim().isEmpty ? _words('photo_question') : _text.text);
    _text.clear();
  }

  // ------------------------------------------------------------ the microphone

  Future<void> _press(Offset at) async {
    if (_held || !_chat.canAsk) return;
    _held = true;
    _from = at;
    _shortPress?.cancel();
    _shortPress = Timer(_shortest, () {});
    bool allowed;
    try {
      allowed = await widget.recorder.start(onLimit: () => unawaited(_release()));
    } on Exception {
      allowed = false;
    }
    if (!mounted) {
      if (allowed) widget.recorder.cancel().ignore();
      return;
    }
    if (!allowed) {
      _held = false;
      return _tell('no_mic', action: ('settings', _chat.system.openSettings));
    }
    if (!_held) return _discard(); // released while the system was asking for the permission
    setState(() {
      _listening = true;
      _away = false;
    });
  }

  void _move(Offset at) {
    final away = (at - _from).distance > _awayFrom;
    if (_listening && away != _away) setState(() => _away = away);
  }

  Future<void> _release({bool cancel = false}) async {
    if (!_held) return;
    _held = false;
    final short = _shortPress?.isActive ?? false;
    if (!_listening) return; // _press goes on and finds that it was let go
    final away = _away || cancel;
    setState(() => _listening = false);
    if (away || short) return _discard(short: short && !away);
    final wav = await widget.recorder.stop();
    if (wav != null) _chat.askSpoken(wav);
  }

  Future<void> _discard({bool short = true}) async {
    await widget.recorder.cancel();
    if (short && mounted) _tell('mic_hint');
  }

  void _tell(String key, {(String, VoidCallback)? action}) => ScaffoldMessenger.of(context)
    ..clearSnackBars()
    ..showSnackBar(SnackBar(
      content: Text(_words(key)),
      action: action == null ? null : SnackBarAction(label: _words(action.$1), onPressed: action.$2),
    ));

  // ------------------------------------------------------------ the photo

  Future<void> _addPhoto() async {
    final camera = await showModalBottomSheet<bool>(
      context: context,
      backgroundColor: Sky.sky,
      builder: (context) => SafeArea(
        child: Wrap(
          children: [
            for (final (camera, sign, key) in [
              (true, Icons.photo_camera_outlined, 'photo_take'),
              (false, Icons.photo_library_outlined, 'photo_choose'),
            ])
              ListTile(
                leading: Icon(sign),
                title: Text(_words(key)),
                onTap: () => Navigator.pop(context, camera),
              ),
          ],
        ),
      ),
    );
    if (camera == null) return;
    try {
      final photo = await widget.pickPhoto(camera: camera);
      if (photo != null) _chat.photo = photo;
    } on Exception {
      if (mounted) _tell('photo_failed', action: ('settings', _chat.system.openSettings));
    }
  }

  // ------------------------------------------------------------ what is shown

  @override
  Widget build(BuildContext context) {
    final asking = _chat.state == ChatState.asking;
    return Container(
      margin: const EdgeInsets.fromLTRB(12, 4, 12, 12),
      padding: const EdgeInsets.all(6),
      decoration: BoxDecoration(
        color: const Color(0xF03D3163),
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: Sky.edge),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (_chat.photo != null || _chat.documents.isNotEmpty) _extras(),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              if (!_listening)
                IconButton(
                  tooltip: _words('photo'),
                  onPressed: asking ? null : _addPhoto,
                  icon: const Icon(Icons.photo_camera_outlined),
                ),
              Expanded(child: _listening ? _live() : _field()),
              if (asking)
                IconButton.filled(
                  tooltip: _words('stop'),
                  style: IconButton.styleFrom(backgroundColor: Sky.red),
                  onPressed: _chat.stop,
                  icon: const Icon(Icons.stop_rounded),
                )
              else if (_text.text.trim().isEmpty && _chat.hears)
                ...[if (_chat.photo != null && !_listening) _sendButton(), _microphone()]
              else
                _sendButton(),
            ],
          ),
          if (!_chat.hears)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 2, 12, 6),
              child: Text(_words('deaf'), style: const TextStyle(color: Sky.muted, fontSize: 12)),
            ),
        ],
      ),
    );
  }

  Widget _extras() => Padding(
        padding: const EdgeInsets.fromLTRB(6, 2, 6, 2),
        child: Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            if (_chat.photo case final photo?)
              InputChip(
                avatar: ClipOval(
                  child: Image.memory(photo,
                      width: 28,
                      height: 28,
                      cacheWidth: 84,
                      fit: BoxFit.cover,
                      excludeFromSemantics: true,
                      errorBuilder: (_, _, _) => const Icon(Icons.image_outlined, size: 18)),
                ),
                label: Text(_words('photo_on')),
                deleteButtonTooltipMessage: _words('photo_remove'),
                onDeleted: () => _chat.photo = null,
              ),
            if (_chat.documents.isNotEmpty)
              FilterChip(
                label: Text(_words('documents')),
                selected: _chat.withDocuments,
                onSelected: (on) => _chat.withDocuments = on,
              ),
          ],
        ),
      );

  Widget _field() => TextField(
        controller: _text,
        minLines: 1,
        maxLines: 5,
        maxLength: 8000,
        textInputAction: TextInputAction.newline,
        textDirection: _text.text.isEmpty ? null : (isRtl(_text.text) ? TextDirection.rtl : TextDirection.ltr),
        decoration: InputDecoration(
          hintText: _words('type_here'),
          hintStyle: const TextStyle(color: Sky.muted),
          border: InputBorder.none,
          counterText: '',
          contentPadding: const EdgeInsets.symmetric(horizontal: 6, vertical: 12),
        ),
      );

  Widget _live() => Semantics(
        liveRegion: true,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
          child: Text(
            _words(_away ? 'mic_leave' : 'mic_live'),
            style: TextStyle(color: _away ? Sky.red : Sky.green),
          ),
        ),
      );

  Widget _sendButton() => IconButton.filled(
        tooltip: _words('send'),
        onPressed: _chat.canAsk && _hasSomething ? _send : null,
        icon: const Icon(Icons.arrow_upward_rounded),
      );

  Widget _microphone() => Semantics(
        button: true,
        label: _words('mic'),
        // A screen reader cannot hold a button: a double tap starts, the next one sends.
        onTap: () => unawaited(_held ? _release() : _press(Offset.zero)),
        excludeSemantics: true,
        child: Tooltip(
          message: _words('mic'),
          triggerMode: TooltipTriggerMode.manual,
          child: Listener(
            onPointerDown: (event) => unawaited(_press(event.position)),
            onPointerMove: (event) => _move(event.position),
            onPointerUp: (_) => unawaited(_release()),
            onPointerCancel: (_) => unawaited(_release(cancel: true)),
            child: Container(
              width: 48,
              height: 48,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: _listening ? (_away ? Sky.red : Sky.green) : Colors.transparent,
              ),
              child: Icon(Icons.mic_none_rounded, color: _listening ? Sky.ink : Sky.text),
            ),
          ),
        ),
      );
}
