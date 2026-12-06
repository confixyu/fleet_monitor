import 'package:drift/native.dart';
import 'package:fleet_mobile/data/database/app_database.dart';
import 'package:fleet_mobile/data/drift_point_queue.dart';
import 'package:fleet_mobile/data/point_status.dart';
import 'package:fleet_mobile/domain/domain.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';

void main() {
  final t0 = DateTime.utc(2026, 1, 1, 12);
  late AppDatabase db;
  late DriftPointQueue queue;

  setUp(() {
    db = AppDatabase(NativeDatabase.memory());
    queue = DriftPointQueue(db);
  });
  tearDown(() => db.close());

  Future<Map<String, String>> statuses() async {
    final rows = await db.select(db.pendingPoints).get();
    return {for (final r in rows) r.eventId: r.status};
  }

  Future<void> seed(List<String> ids) async {
    for (var i = 0; i < ids.length; i++) {
      await queue.enqueue(pointAt(t0.add(Duration(seconds: i)), ids[i]));
    }
  }

  test('enqueue stores a pending point with all its fields', () async {
    await queue.enqueue(
      TelemetryPoint(
        eventId: 'a',
        recordedAt: t0,
        lat: -33.45,
        lon: -70.66,
        accuracyM: 5,
        speedKmh: 40,
        headingDeg: 90,
        batteryPct: 80,
      ),
    );

    final batch = await queue.takeBatch(limit: 10, batchId: 'b', now: t0);
    final p = batch.single.point;
    expect(p.recordedAt, t0);
    expect(p.recordedAt.isUtc, isTrue);
    expect(
      [p.lat, p.lon, p.accuracyM, p.speedKmh, p.headingDeg, p.batteryPct],
      [-33.45, -70.66, 5, 40, 90, 80],
    );
  });

  test('takeBatch returns the oldest first and marks them in flight', () async {
    await queue.enqueue(pointAt(t0.add(const Duration(seconds: 5)), 'late'));
    await queue.enqueue(pointAt(t0, 'early'));
    await queue.enqueue(pointAt(t0.add(const Duration(seconds: 2)), 'mid'));

    final batch = await queue.takeBatch(limit: 2, batchId: 'b1', now: t0);

    expect(batch.map((q) => q.point.eventId), ['early', 'mid']);
    expect(batch.every((q) => q.attempts == 1), isTrue);
    expect(await statuses(), {
      'early': PointStatus.inFlight,
      'mid': PointStatus.inFlight,
      'late': PointStatus.pending,
    });
    expect(await queue.pendingCount(), 1);
  });

  test(
    'ack deletes accepted, quarantines rejected, releases the rest',
    () async {
      await seed(['a', 'b', 'c']);
      await queue.takeBatch(limit: 10, batchId: 'b1', now: t0);

      await queue.ack(batchId: 'b1', accepted: ['a'], rejected: ['b']);

      expect(await statuses(), {
        'b': PointStatus.quarantined,
        'c': PointStatus.pending,
      });
    },
  );

  test('acking every point as rejected quarantines the whole batch', () async {
    await seed(['a', 'b']);
    await queue.takeBatch(limit: 10, batchId: 'b1', now: t0);

    await queue.ack(batchId: 'b1', accepted: [], rejected: ['a', 'b']);

    expect(await statuses(), {
      'a': PointStatus.quarantined,
      'b': PointStatus.quarantined,
    });
  });

  test('release returns only that batch to pending', () async {
    await seed(['a', 'b']);
    await queue.takeBatch(limit: 1, batchId: 'b1', now: t0);
    await queue.takeBatch(limit: 1, batchId: 'b2', now: t0);

    await queue.release('b1');

    expect(await statuses(), {
      'a': PointStatus.pending,
      'b': PointStatus.inFlight,
    });
  });

  test('recoverInFlight returns every in-flight point to pending', () async {
    await seed(['old', 'fresh', 'waiting']);
    await queue.takeBatch(limit: 1, batchId: 'b1', now: t0);
    await queue.takeBatch(
      limit: 1,
      batchId: 'b2',
      now: t0.add(const Duration(minutes: 5)),
    );

    final n = await queue.recoverInFlight();

    expect(n, 2);
    expect(await statuses(), {
      'old': PointStatus.pending,
      'fresh': PointStatus.pending,
      'waiting': PointStatus.pending,
    });
  });

  test('dropOlderThan deletes only old pending points', () async {
    await seed(['a', 'b', 'c']);
    await queue.takeBatch(limit: 1, batchId: 'b1', now: t0);

    final n = await queue.dropOlderThan(t0.add(const Duration(seconds: 2)));

    expect(n, 1);
    expect(await statuses(), {
      'a': PointStatus.inFlight,
      'c': PointStatus.pending,
    });
  });

  test(
    'purgeQuarantine deletes quarantined points older than the cutoff',
    () async {
      await seed(['a', 'b']);
      await queue.takeBatch(limit: 1, batchId: 'b1', now: t0);
      await queue.ack(batchId: 'b1', accepted: [], rejected: ['a']);
      await queue.takeBatch(
        limit: 1,
        batchId: 'b2',
        now: t0.add(const Duration(days: 6)),
      );
      await queue.ack(batchId: 'b2', accepted: [], rejected: ['b']);

      final n = await queue.purgeQuarantine(t0.add(const Duration(days: 3)));

      expect(n, 1);
      expect(await statuses(), {'b': PointStatus.quarantined});
    },
  );
}
