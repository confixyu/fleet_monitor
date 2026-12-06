/// Read-only view of how many points still wait to be sent.
abstract interface class PendingCounter {
  Future<int> pendingCount();
}
