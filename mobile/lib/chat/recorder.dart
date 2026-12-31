import 'dart:async';
import 'dart:typed_data';

import 'package:record/record.dart';

/// Records a spoken question. It stays in memory and never becomes a file.
abstract class Recorder {
  /// False without the permission. [onLimit] is called when the longest recording is reached.
  Future<bool> start({required void Function() onLimit});

  /// The recording as WAV, or null if nothing was recorded.
  Future<Uint8List?> stop();
  Future<void> cancel();
  void dispose();
}

class MicrophoneRecorder implements Recorder {
  final _microphone = AudioRecorder();
  final _samples = BytesBuilder(copy: false);
  StreamSubscription<Uint8List>? _listening;
  Timer? _limit;

  static const _rate = 16000;

  /// What the computer accepts.
  static const longest = Duration(minutes: 2);

  @override
  Future<bool> start({required void Function() onLimit}) async {
    if (!await _microphone.hasPermission()) return false;
    _samples.clear();
    final sound = await _microphone.startStream(
      const RecordConfig(encoder: AudioEncoder.pcm16bits, sampleRate: _rate, numChannels: 1),
    );
    _listening = sound.listen(_samples.add);
    _limit = Timer(longest, onLimit);
    return true;
  }

  @override
  Future<Uint8List?> stop() async {
    await _end();
    final samples = _samples.takeBytes();
    return samples.isEmpty ? null : toWav(samples, _rate);
  }

  @override
  Future<void> cancel() async {
    await _end();
    _samples.clear();
  }

  Future<void> _end() async {
    _limit?.cancel();
    await _microphone.stop();
    await _listening?.cancel();
    _listening = null;
  }

  @override
  void dispose() {
    _limit?.cancel();
    unawaited(_listening?.cancel());
    unawaited(_microphone.dispose());
  }
}

/// 16-bit mono samples with the header that makes them a WAV file.
Uint8List toWav(Uint8List samples, int rate) {
  final size = samples.length - samples.length % 2;
  final header = ByteData(44);
  void word(int at, String text) {
    for (var i = 0; i < 4; i++) {
      header.setUint8(at + i, text.codeUnitAt(i));
    }
  }

  word(0, 'RIFF');
  header.setUint32(4, 36 + size, Endian.little);
  word(8, 'WAVE');
  word(12, 'fmt ');
  header
    ..setUint32(16, 16, Endian.little)
    ..setUint16(20, 1, Endian.little) // PCM
    ..setUint16(22, 1, Endian.little) // mono
    ..setUint32(24, rate, Endian.little)
    ..setUint32(28, rate * 2, Endian.little)
    ..setUint16(32, 2, Endian.little)
    ..setUint16(34, 16, Endian.little);
  word(36, 'data');
  header.setUint32(40, size, Endian.little);
  return Uint8List.fromList([...header.buffer.asUint8List(), ...Uint8List.sublistView(samples, 0, size)]);
}
