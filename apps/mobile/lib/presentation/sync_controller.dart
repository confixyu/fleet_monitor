import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../domain/domain.dart';
import 'providers.dart';

/// What the main screen shows about the queue and the last sync.
class SyncView {
  const SyncView({
    this.pending = 0,
    this.lastSuccessAt,
    this.unauthorized = false,
    this.discarded = 0,
  });

  final int pending;
  final DateTime? lastSuccessAt;
  final bool unauthorized;
  final int discarded;

  SyncView copyWith({
    int? pending,
    DateTime? lastSuccessAt,
    bool? unauthorized,
    int? discarded,
  }) {
    return SyncView(
      pending: pending ?? this.pending,
      lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
      unauthorized: unauthorized ?? this.unauthorized,
      discarded: discarded ?? this.discarded,
    );
  }
}

class SyncController extends Notifier<SyncView> {
  @override
  SyncView build() {
    final engine = ref.watch(syncEngineProvider);
    final subscription = engine.states.listen(_onEngineState);
    ref.onDispose(subscription.cancel);
    Future.microtask(refreshPending);
    return _fromEngine(const SyncView(), engine.state);
  }

  SyncView _fromEngine(SyncView view, SyncState s) => SyncView(
    pending: view.pending,
    lastSuccessAt: s.lastSuccessAt,
    unauthorized: s.unauthorized,
    discarded: s.discardedTotal,
  );

  void _onEngineState(SyncState s) {
    state = _fromEngine(state, s);
  }

  /// Never throws: a failed count keeps the previous number on screen.
  Future<void> refreshPending() async {
    try {
      final count = await ref.read(pointQueueProvider).pendingCount();
      state = state.copyWith(pending: count);
    } on Object catch (error) {
      ref.read(loggerProvider).error('pending count failed', error);
    }
  }

  /// Startup recovery of stale in-flight points, then a first sync.
  Future<void> start() async {
    await ref.read(syncEngineProvider).recover();
    await syncNow();
  }

  /// After a point was recorded: refreshes the counter and lets the engine
  /// decide whether it is time to sync. Never throws.
  Future<void> onPointRecorded() async {
    await refreshPending();
    await ref.read(syncEngineProvider).onPointRecorded();
    await refreshPending();
  }

  Future<void> syncNow() async {
    await ref.read(syncEngineProvider).sync();
    await refreshPending();
  }
}

final syncControllerProvider = NotifierProvider<SyncController, SyncView>(
  SyncController.new,
);
