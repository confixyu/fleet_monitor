import 'package:fleet_mobile/domain/domain.dart';

class FakeClock implements Clock {
  FakeClock(this.current);

  DateTime current;

  @override
  DateTime now() => current;

  void advance(Duration d) => current = current.add(d);
}

class FakeLogger implements Logger {
  final List<String> entries = [];

  @override
  void error(String context, Object error) =>
      entries.add('$context (${error.runtimeType})');
}

class FakeIds implements IdGenerator {
  int _n = 0;

  @override
  String newId() => 'id-${_n++}';
}

/// In-memory [SyncStatusStore]; [failOnSave] and [failOnLoad] simulate a
/// broken disk.
class FakeSyncStatusStore implements SyncStatusStore {
  FakeSyncStatusStore([this.stored]);

  DateTime? stored;
  Object? failOnLoad;
  Object? failOnSave;
  int saveCalls = 0;

  @override
  Future<DateTime?> load() async {
    if (failOnLoad != null) throw failOnLoad!;
    return stored;
  }

  @override
  Future<void> save(DateTime lastSuccessAt) async {
    saveCalls += 1;
    if (failOnSave != null) throw failOnSave!;
    stored = lastSuccessAt;
  }
}

TelemetryPoint pointAt(DateTime at, String id) =>
    TelemetryPoint(eventId: id, recordedAt: at, lat: 1, lon: 2);

enum FakeStatus { pending, inFlight, quarantined }

class FakeRow {
  FakeRow(this.point, this.updatedAt);

  final TelemetryPoint point;
  FakeStatus status = FakeStatus.pending;
  String? batchId;
  int attempts = 0;
  DateTime updatedAt;
}

/// In-memory queue with the same state machine as the drift one.
class FakeQueue
    implements PointSink, PendingCounter, BatchOutbox, QueueMaintenance {
  final Map<String, FakeRow> rows = {};

  /// Errors to throw from the matching operation (null = work normally).
  Object? failOnTakeBatch;
  Object? failOnAck;
  Object? failOnDrop;

  int takeBatchCalls = 0;
  int dropCalls = 0;

  Iterable<String> idsWith(FakeStatus s) =>
      rows.entries.where((e) => e.value.status == s).map((e) => e.key);

  @override
  Future<void> enqueue(TelemetryPoint point) async {
    rows[point.eventId] = FakeRow(point, point.recordedAt);
  }

  @override
  Future<List<QueuedPoint>> takeBatch({
    required int limit,
    required String batchId,
    required DateTime now,
  }) async {
    takeBatchCalls += 1;
    if (failOnTakeBatch != null) throw failOnTakeBatch!;
    final pending =
        rows.values.where((r) => r.status == FakeStatus.pending).toList()
          ..sort((a, b) => a.point.recordedAt.compareTo(b.point.recordedAt));
    final taken = pending.take(limit).toList();
    for (final r in taken) {
      r
        ..status = FakeStatus.inFlight
        ..batchId = batchId
        ..attempts += 1
        ..updatedAt = now;
    }
    return [
      for (final r in taken) QueuedPoint(point: r.point, attempts: r.attempts),
    ];
  }

  @override
  Future<void> ack({
    required String batchId,
    required List<String> accepted,
    required List<String> rejected,
  }) async {
    if (failOnAck != null) throw failOnAck!;
    for (final id in accepted) {
      rows.remove(id);
    }
    for (final id in rejected) {
      rows[id]?.status = FakeStatus.quarantined;
    }
    await release(batchId);
  }

  @override
  Future<void> release(String batchId) async {
    for (final r in rows.values.where((r) => r.batchId == batchId)) {
      if (r.status == FakeStatus.inFlight) {
        r
          ..status = FakeStatus.pending
          ..batchId = null;
      }
    }
  }

  @override
  Future<int> recoverInFlight() async {
    final stale = rows.values.where((r) => r.status == FakeStatus.inFlight);
    for (final r in stale.toList()) {
      r
        ..status = FakeStatus.pending
        ..batchId = null;
    }
    return stale.length;
  }

  @override
  Future<int> dropOlderThan(DateTime cutoff) async {
    dropCalls += 1;
    if (failOnDrop != null) throw failOnDrop!;
    final old = rows.entries
        .where(
          (e) =>
              e.value.status == FakeStatus.pending &&
              e.value.point.recordedAt.isBefore(cutoff),
        )
        .map((e) => e.key)
        .toList();
    old.forEach(rows.remove);
    return old.length;
  }

  @override
  Future<int> purgeQuarantine(DateTime cutoff) async {
    final old = rows.entries
        .where(
          (e) =>
              e.value.status == FakeStatus.quarantined &&
              e.value.updatedAt.isBefore(cutoff),
        )
        .map((e) => e.key)
        .toList();
    old.forEach(rows.remove);
    return old.length;
  }

  @override
  Future<int> pendingCount() async => idsWith(FakeStatus.pending).length;
}

/// Gateway that replays scripted outcomes (default: accept everything).
class FakeGateway implements IngestionGateway {
  final List<List<String>> sentBatches = [];
  final List<String> batchIds = [];
  final List<BatchOutcome> script = [];
  Object? throwOnSend;

  /// When set, `send` waits for it before answering.
  Future<void>? gate;

  @override
  Future<BatchOutcome> send({
    required String batchId,
    required DateTime deviceSentAt,
    required List<QueuedPoint> points,
  }) async {
    final ids = [for (final p in points) p.point.eventId];
    sentBatches.add(ids);
    batchIds.add(batchId);
    if (gate != null) await gate;
    if (throwOnSend != null) throw throwOnSend!;
    if (script.isNotEmpty) return script.removeAt(0);
    return Accepted(accepted: ids, rejected: const []);
  }
}
