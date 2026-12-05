import 'package:drift/drift.dart';

import '../domain/domain.dart';
import 'database/app_database.dart';
import 'point_status.dart';

/// [PointQueue] backed by SQLite through drift.
class DriftPointQueue implements PointQueue {
  DriftPointQueue(this._db);

  final AppDatabase _db;

  $PendingPointsTable get _t => _db.pendingPoints;

  @override
  Future<void> enqueue(TelemetryPoint point) async {
    await _db
        .into(_t)
        .insert(
          PendingPointsCompanion.insert(
            eventId: point.eventId,
            recordedAt: _iso(point.recordedAt),
            lat: point.lat,
            lon: point.lon,
            accuracyM: Value(point.accuracyM),
            speedKmh: Value(point.speedKmh),
            headingDeg: Value(point.headingDeg),
            batteryPct: Value(point.batteryPct),
            updatedAt: _iso(point.recordedAt),
          ),
          mode: InsertMode.insertOrIgnore,
        );
  }

  @override
  Future<List<QueuedPoint>> takeBatch({
    required int limit,
    required String batchId,
    required DateTime now,
  }) {
    return _db.transaction(() async {
      final rows =
          await (_db.select(_t)
                ..where((r) => r.status.equals(PointStatus.pending))
                ..orderBy([(r) => OrderingTerm.asc(r.recordedAt)])
                ..limit(limit))
              .get();
      if (rows.isEmpty) return <QueuedPoint>[];
      await (_db.update(
        _t,
      )..where((r) => r.eventId.isIn(rows.map((r) => r.eventId)))).write(
        PendingPointsCompanion.custom(
          status: const Constant(PointStatus.inFlight),
          batchId: Variable(batchId),
          attempts: _t.attempts + const Constant(1),
          updatedAt: Variable(_iso(now)),
        ),
      );
      return [
        for (final r in rows)
          QueuedPoint(point: _toPoint(r), attempts: r.attempts + 1),
      ];
    });
  }

  @override
  Future<void> ack({
    required String batchId,
    required List<String> accepted,
    required List<String> rejected,
  }) {
    return _db.transaction(() async {
      await (_db.delete(
            _t,
          )..where((r) => r.batchId.equals(batchId) & r.eventId.isIn(accepted)))
          .go();
      await (_db.update(
            _t,
          )..where((r) => r.batchId.equals(batchId) & r.eventId.isIn(rejected)))
          .write(
            const PendingPointsCompanion(
              status: Value(PointStatus.quarantined),
            ),
          );
      await release(batchId);
    });
  }

  @override
  Future<void> quarantine(String batchId) =>
      _moveBatch(batchId, PointStatus.quarantined);

  @override
  Future<void> release(String batchId) =>
      _moveBatch(batchId, PointStatus.pending);

  Future<void> _moveBatch(String batchId, String to) async {
    await (_db.update(_t)..where(
          (r) =>
              r.batchId.equals(batchId) & r.status.equals(PointStatus.inFlight),
        ))
        .write(
          PendingPointsCompanion(
            status: Value(to),
            // A released point is no longer part of any batch.
            batchId: to == PointStatus.pending
                ? const Value(null)
                : const Value.absent(),
          ),
        );
  }

  @override
  Future<int> recoverInFlight() {
    return (_db.update(
      _t,
    )..where((r) => r.status.equals(PointStatus.inFlight))).write(
      const PendingPointsCompanion(
        status: Value(PointStatus.pending),
        batchId: Value(null),
      ),
    );
  }

  @override
  Future<int> dropOlderThan(DateTime cutoff) {
    return (_db.delete(_t)..where(
          (r) =>
              r.status.equals(PointStatus.pending) &
              r.recordedAt.isSmallerThanValue(_iso(cutoff)),
        ))
        .go();
  }

  @override
  Future<int> purgeQuarantine(DateTime cutoff) {
    return (_db.delete(_t)..where(
          (r) =>
              r.status.equals(PointStatus.quarantined) &
              r.updatedAt.isSmallerThanValue(_iso(cutoff)),
        ))
        .go();
  }

  @override
  Future<int> pendingCount() async {
    final count = _t.eventId.count();
    final query = _db.selectOnly(_t)
      ..addColumns([count])
      ..where(_t.status.equals(PointStatus.pending));
    return await query.map((r) => r.read(count)).getSingle() ?? 0;
  }

  TelemetryPoint _toPoint(PendingPoint r) => TelemetryPoint(
    eventId: r.eventId,
    recordedAt: DateTime.parse(r.recordedAt),
    lat: r.lat,
    lon: r.lon,
    accuracyM: r.accuracyM,
    speedKmh: r.speedKmh,
    headingDeg: r.headingDeg,
    batteryPct: r.batteryPct,
  );

  /// Fixed-width ISO 8601 UTC (milliseconds), so text order is time order.
  static String _iso(DateTime t) => DateTime.fromMillisecondsSinceEpoch(
    t.millisecondsSinceEpoch,
    isUtc: true,
  ).toIso8601String();
}
