import 'package:flutter/services.dart';

/// What the app needs from Android itself. A phone that refuses only lacks the comfort: nothing here throws.
class PhoneSystem {
  static const _channel = MethodChannel('deskpilot/phone');

  /// Keeps the app's traffic on the Wi-Fi, also when that has no internet and mobile data is on.
  /// False without a Wi-Fi, for example while the phone is the hotspot.
  Future<bool> holdWifi() async => await _call<bool>('holdWifi') ?? false;

  Future<void> releaseWifi() => _call<void>('releaseWifi');

  Future<void> keepScreenOn(bool on) => _call<void>('keepScreenOn', on);

  /// The page of this app in the system settings, for a permission that was refused for good.
  Future<void> openSettings() => _call<void>('openSettings');

  /// Deletes the copies that the camera and the gallery leave in the app's cache.
  Future<void> forgetPhotos() => _call<void>('forgetPhotos');

  /// How the phone calls itself, such as "Pixel 9".
  Future<String> name() async => await _call<String>('name') ?? '';

  Future<T?> _call<T>(String method, [Object? argument]) async {
    try {
      return await _channel.invokeMethod<T>(method, argument);
    } on PlatformException {
      return null;
    } on MissingPluginException {
      return null;
    }
  }
}
