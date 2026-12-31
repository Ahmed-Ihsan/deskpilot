import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../chat/chat.dart';
import '../link/client.dart';
import '../link/pairing.dart';
import 'theme.dart';
import 'words.dart';

/// Shows the camera, reports every code it reads, and tells if the camera cannot be used.
typedef Scanner = Widget Function(void Function(String code) onCode, VoidCallback onFailed);

/// The first page: link the phone to a computer.
class PairPage extends StatefulWidget {
  const PairPage({super.key, required this.chat, required this.words, this.scanner});

  final Chat chat;
  final Words words;

  /// Instead of the camera, for tests.
  final Scanner? scanner;

  @override
  State<PairPage> createState() => _PairPageState();
}

class _PairPageState extends State<PairPage> {
  bool _scanning = false, _linking = false;

  /// Set while the page is built: the camera cannot be used, most often for want of the permission.
  bool _cameraFailed = false;
  late final AppLifecycleListener _life;
  String _problem = '';

  Words get _words => widget.words;

  @override
  void initState() {
    super.initState();
    _life = AppLifecycleListener(onShow: () {
      // Perhaps back from the settings. The camera does not start again by itself.
      if (_cameraFailed) _stopScanning();
    });
  }

  @override
  void dispose() {
    _life.dispose();
    super.dispose();
  }

  void _stopScanning() => setState(() => _scanning = _cameraFailed = false);

  Future<void> _link(String text) async {
    if (_linking) return; // the camera reports the same code many times a second
    final link = PairLink.parse(text);
    if (link == null) return setState(() => _problem = 'not_a_link');
    setState(() {
      _linking = true;
      _scanning = false;
      _problem = '';
    });
    try {
      await widget.chat.link(link);
    } on LinkProblem catch (problem) {
      _problem = switch (problem) {
        BadCode() => 'bad_code',
        WrongComputer() => 'wrong_computer',
        NotFound() => 'pair_not_found',
        _ => 'problem_unknown',
      };
    }
    if (mounted) setState(() => _linking = false);
  }

  Future<void> _paste() async => _link((await Clipboard.getData(Clipboard.kTextPlain))?.text ?? '');

  Widget _camera() => MobileScanner(
        onDetect: (found) {
          final code = found.barcodes.firstOrNull?.rawValue;
          if (code != null) _link(code);
        },
        errorBuilder: (context, error) {
          _cameraFailed = true;
          return _NoCamera(words: _words, onSettings: widget.chat.system.openSettings);
        },
      );

  @override
  Widget build(BuildContext context) => SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    _words('pair_title'),
                    style: const TextStyle(fontFamily: Sky.display, fontSize: 30, fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 12),
                  if (widget.chat.state == ChatState.removed && _problem.isEmpty) ...[
                    Text(_words('removed'), style: const TextStyle(color: Sky.amber)),
                    const SizedBox(height: 12),
                  ],
                  Text(_words(_scanning ? 'scanning' : 'pair_how'), style: const TextStyle(color: Sky.muted)),
                  const SizedBox(height: 20),
                  if (_scanning) ...[
                    ClipRRect(
                      borderRadius: BorderRadius.circular(20),
                      child: AspectRatio(aspectRatio: 1, child: widget.scanner?.call(_link, () => _cameraFailed = true) ?? _camera()),
                    ),
                    const SizedBox(height: 20),
                  ],
                  if (_problem.isNotEmpty) ...[
                    Semantics(
                      liveRegion: true,
                      child: Text(_words(_problem), style: const TextStyle(color: Sky.red)),
                    ),
                    const SizedBox(height: 16),
                  ],
                  if (_linking)
                    Text(_words('linking'), textAlign: TextAlign.center)
                  else ...[
                    if (!_scanning)
                      FilledButton.icon(
                        style: FilledButton.styleFrom(padding: const EdgeInsets.all(16)),
                        onPressed: () => setState(() {
                          _scanning = true;
                          _problem = '';
                        }),
                        icon: const Icon(Icons.qr_code_scanner_rounded),
                        label: Text(_words('scan')),
                      ),
                    const SizedBox(height: 8),
                    TextButton.icon(
                      style: TextButton.styleFrom(padding: const EdgeInsets.all(14)),
                      onPressed: _paste,
                      icon: const Icon(Icons.content_paste_rounded),
                      label: Text(_words('paste')),
                    ),
                    if (_scanning) TextButton(onPressed: _stopScanning, child: Text(_words('cancel'))),
                  ],
                ],
              ),
            ),
          ),
        ),
      );
}

class _NoCamera extends StatelessWidget {
  const _NoCamera({required this.words, required this.onSettings});
  final Words words;
  final VoidCallback onSettings;

  @override
  Widget build(BuildContext context) => ColoredBox(
        color: Sky.panel,
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Column(
              children: [
                Text(words('no_camera'), textAlign: TextAlign.center),
                const SizedBox(height: 8),
                TextButton(onPressed: onSettings, child: Text(words('settings'))),
              ],
            ),
          ),
        ),
      );
}
