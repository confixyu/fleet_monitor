import 'dart:async';

import 'batch_outcome.dart';
import 'ports/clock.dart';
import 'ports/id_generator.dart';
import 'ports/ingestion_gateway.dart';
import 'ports/logger.dart';
import 'ports/point_queue.dart';
import 'retry_policy.dart';
import 'sync_state.dart';

/// Drains the local queue to the server in batches.
class SyncEngine {
  SyncEngine({
    required this._queue,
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

  final PointQueue _queue;
  final IngestionGateway _gateway;
  final Clock _clock;
  final IdGenerator _ids;
  final RetryPolicy _retryPolicy;
  final Logger _logger;

  final StreamController<SyncState> _states = StreamController.broadcast();
  SyncState _state = const SyncState();

  SyncState get state => _state;
  Stream<SyncState> get states => _states.stream;

  Future<void>? _running;
  int _failures = 0;
  int _consecutiveRejected = 0;

  /// Startup housekeeping: every in-flight point returns to pending (no send
  /// survives a restart) and old quarantined points are purged. Never throws.
  Future<void> recover() async {
    try {
      final now = _clock.now();
      await _queue.recoverInFlight();
      await _queue.purgeQuarantine(now.subtract(quarantineRetention));
    } on Object catch (error) {
      _logger.error('startup recovery failed', error);
    }
  }

  /// Clears the unauthorized pause (for example after a new token).
  void resume() => _emit(_state.copyWith(unauthorized: false));

  /// Call after a point was written to the queue: syncs once enough points
  /// are waiting. Never throws.
  Future<void> onPointRecorded() async {
    try {
      if (await _queue.pendingCount() >= syncAfterPending) await sync();
    } on Object catch (error) {
      _logger.error('pending check failed', error);
    }
  }

  /// Runs one sync cycle; concurrent calls share the running cycle. Never
  /// throws: an unexpected error is logged and the engine backs off.
  Future<void> sync() {
    final running = _running;
    if (running != null) return running;
    final cycle = _guardedCycle().whenComplete(() => _running = null);
    _running = cycle;
    return cycle;
  }

  Future<void> _guardedCycle() async {
    try {
      await _runCycle();
    } on Object catch (error) {
      _logger.error('sync cycle failed', error);
      _backOff(null);
    }
  }

  Future<void> _runCycle() async {
    if (_state.unauthorized || _inBackoff()) return;
    _consecutiveRejected = 0;
    await _discardExpired();
    while (await _sendNextBatch()) {}
  }

  bool _inBackoff() {
    final next = _state.nextAttemptAt;
    return next != null && _clock.now().isBefore(next);
  }

  Future<void> _discardExpired() async {
    final dropped = await _queue.dropOlderThan(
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
    final batch = await _queue.takeBatch(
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
      final next = await _apply(outcome, batchId);
      settled = true;
      return next;
    } finally {
      if (!settled) await _queue.release(batchId);
    }
  }

  Future<bool> _apply(BatchOutcome outcome, String batchId) async {
    switch (outcome) {
      case Accepted(:final accepted, :final rejected):
        await _queue.ack(
          batchId: batchId,
          accepted: accepted,
          rejected: rejected,
        );
        if (accepted.isEmpty && rejected.isEmpty) {
          // No progress: avoid spinning on a batch the server did not resolve.
          _backOff(null);
          return false;
        }
        _failures = 0;
        _emit(
          _state.copyWith(lastSuccessAt: _clock.now(), clearNextAttempt: true),
        );
        return true;
      case Rejected():
        await _queue.quarantine(batchId);
        _consecutiveRejected += 1;
        if (_consecutiveRejected < maxConsecutiveRejected) return true;
        // Something systematic is wrong: stop draining the queue into
        // quarantine and try again after a backoff.
        _consecutiveRejected = 0;
        _backOff(null);
        return false;
      case Unauthorized():
        await _queue.release(batchId);
        _emit(_state.copyWith(unauthorized: true));
        return false;
      case RetryLater(:final retryAfter):
        await _queue.release(batchId);
        _backOff(retryAfter);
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
