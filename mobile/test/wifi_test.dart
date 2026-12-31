import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:phone/link/wifi.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final calls = <String>[];

  void answer(Object? Function(MethodCall) reply) {
    calls.clear();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('deskpilot/phone'),
      (call) async {
        calls.add('${call.method} ${call.arguments}');
        return reply(call);
      },
    );
  }

  for (final bound in [true, false]) {
    test('hold tells whether there is a Wi-Fi: $bound', () async {
      answer((_) => bound);
      expect(await PhoneSystem().holdWifi(), bound);
      expect(calls, ['holdWifi null']);
    });
  }

  test('a phone that refuses is a phone without Wi-Fi', () async {
    answer((_) => throw PlatformException(code: 'x'));
    expect(await PhoneSystem().holdWifi(), isFalse);
    await PhoneSystem().releaseWifi();
    await PhoneSystem().keepScreenOn(true);
    await PhoneSystem().forgetPhotos();
    expect(calls, ['holdWifi null', 'releaseWifi null', 'keepScreenOn true', 'forgetPhotos null']);
  });
}
