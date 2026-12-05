import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'token_store.dart';

/// Device token in Keychain (iOS) or Keystore-backed storage (Android).
/// The token is never written to SQLite, preferences or logs (control M1).
class SecureTokenStore implements TokenStore {
  SecureTokenStore(this._storage);

  static const String _key = 'device_token';

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read() => _storage.read(key: _key);

  @override
  Future<void> save(String token) =>
      _storage.write(key: _key, value: token.trim());

  @override
  Future<void> clear() => _storage.delete(key: _key);
}
