import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'client.dart';

/// Keeps the linked computer, with the token that lets this phone ask.
abstract class Store {
  Future<Computer?> load();
  Future<void> save(Computer? computer);
}

/// Encrypted with a key of the Android Keystore.
class SecureStore implements Store {
  static const _storage = FlutterSecureStorage();
  static const _key = 'computer';

  @override
  Future<Computer?> load() async {
    try {
      final text = await _storage.read(key: _key);
      return text == null ? null : Computer.fromJson(jsonDecode(text));
    } on PlatformException {
      return null; // the key is gone, for example after a restored backup: link again
    } on FormatException {
      return null;
    }
  }

  @override
  Future<void> save(Computer? computer) => computer == null
      ? _storage.delete(key: _key)
      : _storage.write(key: _key, value: jsonEncode(computer.toJson()));
}
