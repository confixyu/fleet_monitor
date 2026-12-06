import '../queued_point.dart';

/// Outbox side used while syncing:
/// `pending -> in_flight -> (deleted | pending | quarantined)`.
abstract interface class BatchOutbox {
  /// Atomically marks up to [limit] oldest pending points as in flight under
  /// [batchId] and returns them, oldest first.
  Future<List<QueuedPoint>> takeBatch({
    required int limit,
    required String batchId,
    required DateTime now,
  });

  /// Deletes [accepted], quarantines [rejected] and returns any other point of
  /// the batch to pending, in one transaction. Rejecting every point of the
  /// batch quarantines the whole batch.
  Future<void> ack({
    required String batchId,
    required List<String> accepted,
    required List<String> rejected,
  });

  /// Returns the whole batch to pending.
  Future<void> release(String batchId);
}
