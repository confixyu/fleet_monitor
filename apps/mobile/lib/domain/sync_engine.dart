import 'dart:async';

import 'batch_outcome.dart';
import 'ports/batch_outbox.dart';
import 'ports/clock.dart';
import 'ports/id_generator.dart';
import 'ports/ingestion_gateway.dart';
import 'ports/logger.dart';
import 'ports/pending_counter.dart';
import 'ports/queue_maintenance.dart';
import 'ports/sync_status_store.dart';
import 'queued_point.dart';
import 'retry_policy.dart';
import 'sync_report.dart';
import 'sync_state.dart';

/// Drains the local queue to the server in batches.
class SyncEngine {
  SyncEngine({
    required this._outbox,
    required this._maintenance,
    required this._pending,
    required this._status,
    required this._gateway,
    required this._clock,
    required this._ids,
    required this._retryPolicy,
    required this._logger,
  });

  static const int batchSize = 500;

  /// Pending points that trigger a sync right after recording one.
  static const int syncAfterPending = 50;

  /// Rejected batches in a row after which the cycle pauses with backoff.
  static const int maxConsecutiveRejected = 3;
  static const Duration maxPointAge = Duration(hours: 24);
  static const Duration quarantineRetention = Duration(days: 7);

  final BatchOutbox _outbox;
  final QueueMaintenance _maintenance;
  final PendingCounter _pending;
  final SyncStatusStore _status;
  final IngestionGateway _gateway;
  final Clock _clock;
  final IdGenerator _ids;
  final RetryPolicy _retryPolicy;
  final Logger _logger;

  final StreamController<SyncState> _states = StreamController.broadcast();
  SyncState _state = const SyncState();

  SyncState get state => _state;
  Stream<SyncState> get states => _states.stream;

  Future<SyncReport>? _running;
  int _failures = 0;
  int _consecutiveRejected = 0;

  // Tally of the running cycle; cycles never overlap.
  int _accepted = 0;
  int _rejected = 0;
  SyncOutcome? _stoppedBy;

  /// Startup housekeeping: every in-flight point returns to pending (no send
  /// survives a restart), old quarantined points are purged and the last
  /// successful sync is loaded. Never throws.
  Future<void> recover() async {
    await _loadLastSuccess();
    try {
      final now = _clock.now();
      await _maintenance.recoverInFlight();
      await _maintenance.purgeQuarantine(now.subtract(quarantineRetention));
    } on Object catch (error) {
      _logger.error('startup recovery failed', error);
    }
  }

  Future<void> _loadLastSuccess() async {
    try {
      final stored = await _status.load();
      if (stored != null) _emit(_state.copyWith(lastSuccessAt: stored));
    } on Object catch (error) {
      _logger.error('last sync load failed', error);
    }
  }

  /// A failed save only loses the persisted value; the batch is already acked.
  Future<void> _saveLastSuccess(DateTime at) async {
    try {
      await _status.save(at);
    } on Object catch (error) {
      _logger.error('last sync save failed', error);
    }
  }

  /// Clears the unauthorized pause (for example after a new token).
  void resume() => _emit(_state.copyWith(unauthorized: false));

  /// Call after a point was written to the queue: syncs once enough points
  /// are waiting. Never throws.
  Future<void> onPointRecorded() async {
    try {
      if (await _pending.pendingCount() >= syncAfterPending) await sync();
    } on Object catch (error) {
      _logger.error('pending check failed', error);
    }
  }

  /// Runs one sync cycle; concurrent calls share the running cycle. Never
  /// throws: an unexpected error is logged and the engine backs off.
  Future<SyncReport> sync() {
    final running = _running;
    if (running != null) return running;
    final cycle = _guardedCycle().whenComplete(() => _running = null);
    _running = cycle;
    return cycle;
  }

  Future<SyncReport> _guardedCycle() async {
    try {
      await _runCycle();
    } on Object catch (error) {
      _logger.error('sync cycle failed', error);
      _backOff(null);
      _stoppedBy = SyncOutcome.retryLater;
    }
    return _report();
  }

  // Points already sent count even if the cycle stopped later; a cycle that
  // only got rejections is reported as such, not as "nothing pending".
  SyncReport _report() => SyncReport(
    outcome: _accepted > 0
        ? SyncOutcome.sent
        : _stoppedBy ??
              (_rejected > 0
                  ? SyncOutcome.rejected
                  : SyncOutcome.nothingPending),
    accepted: _accepted,
    rejected: _rejected,
    retryPending: _accepted > 0 && _stoppedBy != null,
  );

  Future<void> _runCycle() async {
    _accepted = 0;
    _rejected = 0;
    _stoppedBy = null;
    if (_state.unauthorized) {
      _stoppedBy = SyncOutcome.unauthorized;
      return;
    }
    if (_inBackoff()) {
      _stoppedBy = SyncOutcome.retryLater;
      return;
    }
    _consecutiveRejected = 0;
    await _discardExpired();
    while (await _sendNextBatch()) {}
  }

  bool _inBackoff() {
    final next = _state.nextAttemptAt;
    return next != null && _clock.now().isBefore(next);
  }

  Future<void> _discardExpired() async {
    final dropped = await _maintenance.dropOlderThan(
      _clock.now().subtract(maxPointAge),
    );
    if (dropped > 0) {
      _emit(_state.copyWith(discardedTotal: _state.discardedTotal + dropped));
    }
  }

  /// Sends one batch; returns true when the next batch should follow at once.
  Future<bool> _sendNextBatch() async {
    final batchId = _ids.newId();
    final now = _clock.now();
    final batch = await _outbox.takeBatch(
      limit: batchSize,
      batchId: batchId,
      now: now,
    );
    if (batch.isEmpty) return false;

    // Any failure after takeBatch must hand the points back to pending; the
    // error itself reaches the cycle guard, which logs it and backs off.
    var settled = false;
    try {
      final outcome = await _gateway.send(
        batchId: batchId,
        deviceSentAt: now,
        points: batch,
      );
      final next = await _apply(outcome, batchId, batch);
      settled = true;
      return next;
    } finally {
      if (!settled) await _outbox.release(batchId);
    }
  }

  Future<bool> _apply(
    BatchOutcome outcome,
    String batchId,
    List<QueuedPoint> batch,
  ) async {
    switch (outcome) {
      case Accepted(:final accepted, :final rejected):
        await _outbox.ack(
          batchId: batchId,
          accepted: accepted,
          rejected: rejected,
        );
        if (accepted.isEmpty && rejected.isEmpty) {
          // No progress: avoid spinning on a batch the server did not resolve.
          _backOff(null);
          _stoppedBy = SyncOutcome.retryLater;
          return false;
        }
        _accepted += accepted.length;
        _rejected += rejected.length;
        _failures = 0;
        final at = _clock.now();
        _emit(_state.copyWith(lastSuccessAt: at, clearNextAttempt: true));
        await _saveLastSuccess(at);
        return true;
      case Rejected():
        // Rejecting every point of the batch quarantines the whole batch.
        await _outbox.ack(
          batchId: batchId,
          accepted: const [],
          rejected: [for (final q in batch) q.point.eventId],
        );
        _rejected += batch.length;
        _consecutiveRejected += 1;
        if (_consecutiveRejected < maxConsecutiveRejected) return true;
        // Something systematic is wrong: stop draining the queue into
        // quarantine and try again after a backoff.
        _consecutiveRejected = 0;
        _backOff(null);
        _stoppedBy = SyncOutcome.retryLater;
        return false;
      case Unauthorized():
        await _outbox.release(batchId);
        _stoppedBy = SyncOutcome.unauthorized;
        _emit(_state.copyWith(unauthorized: true));
        return false;
      case RetryLater(:final retryAfter):
        await _outbox.release(batchId);
        _backOff(retryAfter);
        _stoppedBy = SyncOutcome.retryLater;
        return false;
    }
  }

  void _backOff(Duration? retryAfter) {
    _failures += 1;
    final delay = _retryPolicy.delayFor(_failures, retryAfter: retryAfter);
    _emit(_state.copyWith(nextAttemptAt: _clock.now().add(delay)));
  }

  void _emit(SyncState next) {
    _state = next;
    if (!_states.isClosed) _states.add(next);
  }

  Future<void> dispose() => _states.close();
}
