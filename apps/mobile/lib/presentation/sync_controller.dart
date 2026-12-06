import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../domain/domain.dart';
import 'app_config.dart';
import 'providers.dart';

/// What the main screen shows about the queue and the last sync.
class SyncView {
  const SyncView({
    this.pending = 0,
    this.lastSuccessAt,
    this.unauthorized = false,
    this.discarded = 0,
    this.syncing = false,
  });

  final int pending;
  final DateTime? lastSuccessAt;
  final bool unauthorized;
  final int discarded;

  /// A sync cycle is running.
  final bool syncing;

  SyncView copyWith({
    int? pending,
    DateTime? lastSuccessAt,
    bool? unauthorized,
    int? discarded,
    bool? syncing,
  }) {
    return SyncView(
      pending: pending ?? this.pending,
      lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
      unauthorized: unauthorized ?? this.unauthorized,
      discarded: discarded ?? this.discarded,
      syncing: syncing ?? this.syncing,
    );
  }
}

class SyncController extends Notifier<SyncView> {
  Timer? _timer;

  @override
  SyncView build() {
    final engine = ref.watch(syncEngineProvider);
    final subscription = engine.states.listen(_onEngineState);
    ref.onDispose(subscription.cancel);
    ref.onDispose(stop);
    Future.microtask(refreshPending);
    return _fromEngine(const SyncView(), engine.state);
  }

  SyncView _fromEngine(SyncView view, SyncState s) => SyncView(
    pending: view.pending,
    lastSuccessAt: s.lastSuccessAt,
    unauthorized: s.unauthorized,
    discarded: s.discardedTotal,
    syncing: view.syncing,
  );

  void _onEngineState(SyncState s) {
    state = _fromEngine(state, s);
  }

  /// Never throws: a failed count keeps the previous number on screen.
  Future<void> refreshPending() async {
    try {
      final count = await ref.read(pendingCounterProvider).pendingCount();
      state = state.copyWith(pending: count);
    } on Object catch (error) {
      ref.read(loggerProvider).error('pending count failed', error);
    }
  }

  /// Runs the startup recovery of stale in-flight points, and only then
  /// starts the periodic sync (every [AppConfig.syncTick]) and a first sync,
  /// so no cycle can take a batch that the recovery is about to release.
  Future<void> start() async {
    _timer?.cancel();
    await ref.read(syncEngineProvider).recover();
    _timer = Timer.periodic(AppConfig.syncTick, (_) => unawaited(syncNow()));
    await syncNow();
  }

  /// Stops the periodic sync.
  void stop() {
    _timer?.cancel();
    _timer = null;
  }

  /// The app returned to the foreground: syncs without waiting for the timer.
  Future<void> onResumed() => syncNow();

  /// After a point was recorded: refreshes the counter and lets the engine
  /// decide whether it is time to sync. Never throws.
  Future<void> onPointRecorded() async {
    await refreshPending();
    await ref.read(syncEngineProvider).onPointRecorded();
    await refreshPending();
  }

  /// Runs a sync cycle (or joins the running one) and returns its report.
  Future<SyncReport> syncNow() async {
    state = state.copyWith(syncing: true);
    try {
      return await ref.read(syncEngineProvider).sync();
    } finally {
      state = state.copyWith(syncing: false);
      await refreshPending();
    }
  }
}

final syncControllerProvider = NotifierProvider<SyncController, SyncView>(
  SyncController.new,
);
