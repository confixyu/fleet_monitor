/// What the UI needs to know about synchronization.
class SyncState {
  const SyncState({
    this.lastSuccessAt,
    this.unauthorized = false,
    this.discardedTotal = 0,
    this.nextAttemptAt,
  });

  final DateTime? lastSuccessAt;

  /// The server rejected the device token; sync is paused.
  final bool unauthorized;

  /// Points dropped for being older than the 24 h window.
  final int discardedTotal;

  /// While set and in the future, triggers do not send.
  final DateTime? nextAttemptAt;

  SyncState copyWith({
    DateTime? lastSuccessAt,
    bool? unauthorized,
    int? discardedTotal,
    DateTime? nextAttemptAt,
    bool clearNextAttempt = false,
  }) {
    return SyncState(
      lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
      unauthorized: unauthorized ?? this.unauthorized,
      discardedTotal: discardedTotal ?? this.discardedTotal,
      nextAttemptAt: clearNextAttempt
          ? null
          : (nextAttemptAt ?? this.nextAttemptAt),
    );
  }
}
