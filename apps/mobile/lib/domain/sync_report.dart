/// How a sync cycle ended.
enum SyncOutcome {
  /// The queue had nothing to send.
  nothingPending,

  /// At least one point was accepted by the server.
  sent,

  /// A transient failure or a backoff in force: the points stay pending.
  retryLater,

  /// The device token is not valid: sync is paused.
  unauthorized,

  /// The server rejected every point of the cycle (they are quarantined).
  rejected,
}

/// Result of one sync cycle, summed over all its batches.
class SyncReport {
  const SyncReport({
    required this.outcome,
    this.accepted = 0,
    this.rejected = 0,
    this.retryPending = false,
  });

  final SyncOutcome outcome;
  final int accepted;
  final int rejected;

  /// Some points were sent but the cycle stopped early: the rest will be retried.
  final bool retryPending;
}
