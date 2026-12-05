import '../queued_point.dart';
import '../telemetry_point.dart';

/// Local outbox: `pending -> in_flight -> (deleted | pending | quarantined)`.
abstract interface class PointQueue {
  Future<void> enqueue(TelemetryPoint point);

  /// Atomically marks up to [limit] oldest pending points as in flight under
  /// [batchId] and returns them, oldest first.
  Future<List<QueuedPoint>> takeBatch({
    required int limit,
    required String batchId,
    required DateTime now,
  });

  /// Deletes [accepted], quarantines [rejected] and returns any other point of
  /// the batch to pending, in one transaction.
  Future<void> ack({
    required String batchId,
    required List<String> accepted,
    required List<String> rejected,
  });

  /// Moves the whole batch to quarantine.
  Future<void> quarantine(String batchId);

  /// Returns the whole batch to pending.
  Future<void> release(String batchId);

  /// Returns every in-flight point to pending. Only valid at startup, when no
  /// send can be alive.
  Future<int> recoverInFlight();

  /// Deletes pending points recorded before [cutoff]; returns how many.
  Future<int> dropOlderThan(DateTime cutoff);

  /// Deletes quarantined points last touched before [cutoff].
  Future<int> purgeQuarantine(DateTime cutoff);

  Future<int> pendingCount();
}
