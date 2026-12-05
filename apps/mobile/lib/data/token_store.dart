/// Read side of the device token store.
abstract interface class TokenReader {
  /// The device token, or null when none is configured.
  Future<String?> read();
}

/// Full device token store (read, save, clear).
abstract interface class TokenStore implements TokenReader {
  Future<void> save(String token);

  Future<void> clear();
}
