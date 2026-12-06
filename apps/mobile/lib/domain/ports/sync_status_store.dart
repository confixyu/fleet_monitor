/// Keeps the last successful sync across app restarts.
abstract interface class SyncStatusStore {
  /// The last successful sync, or null when there has been none.
  Future<DateTime?> load();

  Future<void> save(DateTime lastSuccessAt);
}
