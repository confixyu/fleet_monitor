/// Housekeeping of the local queue.
abstract interface class QueueMaintenance {
  /// Returns every in-flight point to pending. Only valid at startup, when no
  /// send can be alive.
  Future<int> recoverInFlight();

  /// Deletes pending points recorded before [cutoff]; returns how many.
  Future<int> dropOlderThan(DateTime cutoff);

  /// Deletes quarantined points last touched before [cutoff].
  Future<int> purgeQuarantine(DateTime cutoff);
}
