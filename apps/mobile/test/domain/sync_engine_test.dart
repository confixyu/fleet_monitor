import 'dart:async';

import 'package:fleet_mobile/domain/domain.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';
import '../support/fixed_random.dart';

class _ThrowingRecoverQueue extends FakeQueue {
  @override
  Future<int> recoverInFlight() async => throw StateError('db down');
}

void main() {
  final t0 = DateTime.utc(2026, 1, 1, 12);
  late FakeClock clock;
  late FakeQueue queue;
  late FakeGateway gateway;
  late FakeLogger logger;
  late FakeSyncStatusStore status;
  late SyncEngine engine;

  setUp(() {
    clock = FakeClock(t0);
    queue = FakeQueue();
    gateway = FakeGateway();
    logger = FakeLogger();
    status = FakeSyncStatusStore();
    engine = SyncEngine(
      outbox: queue,
      maintenance: queue,
      pending: queue,
      status: status,
      gateway: gateway,
      clock: clock,
      ids: FakeIds(),
      retryPolicy: RetryPolicy(random: FixedRandom(0.5)),
      logger: logger,
    );
  });

  Future<void> seed(int n, {Duration age = const Duration(hours: 1)}) async {
    for (var i = 0; i < n; i++) {
      final id = 'p${i.toString().padLeft(5, '0')}';
      await queue.enqueue(
        pointAt(t0.subtract(age).add(Duration(seconds: i)), id),
      );
    }
  }

  test(
    '1200 pending points go out as batches of 500, 500 and 200 in order',
    () async {
      await seed(1200);

      await engine.sync();

      expect(gateway.sentBatches.map((b) => b.length), [500, 500, 200]);
      final flat = gateway.sentBatches.expand((b) => b).toList();
      expect(flat, [...flat]..sort());
      expect(flat.first, 'p00000');
      expect(flat.last, 'p01199');
      expect(await queue.pendingCount(), 0);
      expect(queue.rows, isEmpty);
      expect(engine.state.lastSuccessAt, t0);
    },
  );

  test('each batch gets a fresh batch id', () async {
    await seed(600);
    await engine.sync();
    expect(gateway.batchIds.toSet().length, 2);
  });

  test(
    'Accepted deletes accepted points and quarantines rejected ones',
    () async {
      await seed(4);
      gateway.script.add(
        const Accepted(
          accepted: ['p00000', 'p00001', 'p00002'],
          rejected: ['p00003'],
        ),
      );

      await engine.sync();

      expect(queue.rows.keys, ['p00003']);
      expect(queue.idsWith(FakeStatus.quarantined), ['p00003']);
    },
  );

  test(
    'an empty Accepted returns the batch to pending and backs off',
    () async {
      await seed(2);
      gateway.script.add(const Accepted(accepted: [], rejected: []));

      await engine.sync();

      expect(await queue.pendingCount(), 2);
      expect(queue.idsWith(FakeStatus.inFlight), isEmpty);
      expect(engine.state.nextAttemptAt, isNotNull);
    },
  );

  test('a partial Accepted returns the unresolved points to pending', () async {
    await seed(4);
    gateway.script
      ..add(const Accepted(accepted: ['p00000'], rejected: ['p00001']))
      // Stops the cycle after the first batch.
      ..add(const RetryLater());

    await engine.sync();

    expect(queue.idsWith(FakeStatus.quarantined), ['p00001']);
    expect(queue.idsWith(FakeStatus.pending), ['p00002', 'p00003']);
    expect(queue.rows.containsKey('p00000'), isFalse);
  });

  test('Rejected quarantines the whole batch and never resends it', () async {
    await seed(3);
    gateway.script.add(const Rejected());

    await engine.sync();
    await engine.sync();

    expect(gateway.sentBatches, hasLength(1));
    expect(queue.idsWith(FakeStatus.quarantined), hasLength(3));
  });

  test('Unauthorized pauses without losing points until resumed', () async {
    await seed(3);
    gateway.script.add(const Unauthorized());

    await engine.sync();
    await engine.sync();

    expect(gateway.sentBatches, hasLength(1));
    expect(engine.state.unauthorized, isTrue);
    expect(await queue.pendingCount(), 3);

    engine.resume();
    await engine.sync();

    expect(gateway.sentBatches, hasLength(2));
    expect(engine.state.unauthorized, isFalse);
    expect(queue.rows, isEmpty);
  });

  test(
    'RetryLater returns points to pending and waits for Retry-After',
    () async {
      await seed(3);
      gateway.script.add(const RetryLater(retryAfter: Duration(seconds: 30)));

      await engine.sync();
      expect(await queue.pendingCount(), 3);
      expect(gateway.sentBatches, hasLength(1));

      clock.advance(const Duration(seconds: 29));
      await engine.sync();
      expect(gateway.sentBatches, hasLength(1));

      clock.advance(const Duration(seconds: 2));
      await engine.sync();
      expect(gateway.sentBatches, hasLength(2));
      expect(queue.rows, isEmpty);
    },
  );

  test('RetryLater without Retry-After uses the jittered backoff', () async {
    await seed(1);
    gateway.script.add(const RetryLater());

    await engine.sync();

    // First failure, jitter 0.5 of a 2 s ceiling.
    expect(engine.state.nextAttemptAt, t0.add(const Duration(seconds: 1)));
  });

  test('a gateway that throws releases the batch and backs off', () async {
    await seed(2);
    gateway.throwOnSend = StateError('boom');

    await engine.sync();

    expect(await queue.pendingCount(), 2);
    expect(engine.state.nextAttemptAt, isNotNull);
  });

  test('two simultaneous triggers run a single cycle', () async {
    await seed(10);
    final gate = Completer<void>();
    gateway.gate = gate.future;

    final first = engine.sync();
    final second = engine.sync();
    await Future<void>.delayed(Duration.zero);
    gate.complete();
    await Future.wait([first, second]);

    expect(gateway.sentBatches, hasLength(1));
    expect(queue.rows, isEmpty);
    // Without the lock the second call would start its own cycle.
    expect(identical(first, second), isTrue);
    expect(queue.dropCalls, 1);
  });

  group('sync report', () {
    test(
      'points sent before a RetryLater are still reported as sent',
      () async {
        await seed(600);
        gateway.script.add(const RetryLater());
        gateway.script.insert(
          0,
          Accepted(
            accepted: [
              for (var i = 0; i < 500; i++) 'p${i.toString().padLeft(5, '0')}',
            ],
            rejected: const [],
          ),
        );

        final report = await engine.sync();

        expect(report.outcome, SyncOutcome.sent);
        expect(report.accepted, 500);
        expect(report.retryPending, isTrue);
      },
    );

    test('a cycle that only rejects points reports rejected', () async {
      await seed(2);
      gateway.script.add(
        const Accepted(accepted: [], rejected: ['p00000', 'p00001']),
      );

      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.rejected);
      expect(report.rejected, 2);
    });

    test('no pending points report nothingPending', () async {
      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.nothingPending);
      expect(report.accepted, 0);
    });

    test('accepted points are reported as sent', () async {
      await seed(3);

      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.sent);
      expect(report.accepted, 3);
      expect(report.rejected, 0);
    });

    test('accepted and rejected points are summed over all batches', () async {
      await seed(1200);
      gateway.script.add(
        Accepted(
          accepted: [
            for (var i = 0; i < 499; i++) 'p${i.toString().padLeft(5, '0')}',
          ],
          rejected: const ['p00499'],
        ),
      );

      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.sent);
      expect(report.accepted, 1199);
      expect(report.rejected, 1);
    });

    test('RetryLater reports retryLater', () async {
      await seed(3);
      gateway.script.add(const RetryLater());

      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.retryLater);
      expect(report.accepted, 0);
    });

    test('a backoff in force reports retryLater without sending', () async {
      await seed(3);
      gateway.script.add(const RetryLater(retryAfter: Duration(hours: 1)));
      await engine.sync();

      final report = await engine.sync();

      expect(report.outcome, SyncOutcome.retryLater);
      expect(gateway.sentBatches, hasLength(1));
    });

    test('Unauthorized reports unauthorized, also while paused', () async {
      await seed(3);
      gateway.script.add(const Unauthorized());

      expect((await engine.sync()).outcome, SyncOutcome.unauthorized);
      expect((await engine.sync()).outcome, SyncOutcome.unauthorized);
    });

    test(
      'an unexpected failure reports retryLater and does not throw',
      () async {
        await seed(3);
        gateway.throwOnSend = StateError('boom');

        final report = await engine.sync();

        expect(report.outcome, SyncOutcome.retryLater);
      },
    );

    test('a call during a running cycle gets the same report', () async {
      await seed(3);
      final gate = Completer<void>();
      gateway.gate = gate.future;

      final first = engine.sync();
      final second = engine.sync();
      await Future<void>.delayed(Duration.zero);
      gate.complete();

      expect(identical(first, second), isTrue);
      expect(identical(await first, await second), isTrue);
      expect((await first).accepted, 3);
    });
  });

  test('recover returns old in-flight points to pending', () async {
    await seed(3);
    await queue.takeBatch(limit: 500, batchId: 'old', now: t0);
    clock.advance(const Duration(minutes: 5));

    await engine.recover();

    expect(await queue.pendingCount(), 3);
  });

  test('recover returns even fresh in-flight points to pending', () async {
    // On startup no send is alive, however recent the in-flight mark is.
    await seed(3);
    await queue.takeBatch(limit: 500, batchId: 'fresh', now: t0);
    clock.advance(const Duration(seconds: 5));

    await engine.recover();

    expect(await queue.pendingCount(), 3);
    expect(queue.idsWith(FakeStatus.inFlight), isEmpty);
  });

  test('a failing ack returns the batch to pending', () async {
    await seed(3);
    queue.failOnAck = StateError('db down');

    await expectLater(engine.sync(), completes);

    expect(await queue.pendingCount(), 3);
    expect(queue.idsWith(FakeStatus.inFlight), isEmpty);
  });

  test('a failing takeBatch is logged and the cycle backs off', () async {
    await seed(3);
    queue.failOnTakeBatch = StateError('db down');

    await expectLater(engine.sync(), completes);

    expect(engine.state.nextAttemptAt, isNotNull);
    expect(logger.entries, ['sync cycle failed (StateError)']);
  });

  test('an unexpected gateway error is logged without its message', () async {
    await seed(2);
    gateway.throwOnSend = StateError('lat=1.0 token=secret');

    await engine.sync();

    expect(logger.entries, ['sync cycle failed (StateError)']);
    expect(logger.entries.single, isNot(contains('secret')));
    expect(await queue.pendingCount(), 2);
  });

  test('onPointRecorded syncs only from 50 pending points', () async {
    await seed(49);
    await engine.onPointRecorded();
    expect(gateway.sentBatches, isEmpty);

    await queue.enqueue(pointAt(t0.subtract(const Duration(minutes: 1)), 'x'));
    await engine.onPointRecorded();
    expect(gateway.sentBatches, hasLength(1));
  });

  test('onPointRecorded never throws', () async {
    queue.failOnTakeBatch = StateError('db down');
    await seed(60);

    await expectLater(engine.onPointRecorded(), completes);
    expect(logger.entries, isNotEmpty);
  });

  test('a failing recover is logged and does not throw', () async {
    final failing = _ThrowingRecoverQueue();
    final other = SyncEngine(
      outbox: failing,
      maintenance: failing,
      pending: failing,
      status: status,
      gateway: gateway,
      clock: clock,
      ids: FakeIds(),
      retryPolicy: RetryPolicy(random: FixedRandom(0.5)),
      logger: logger,
    );

    await expectLater(other.recover(), completes);

    expect(logger.entries, ['startup recovery failed (StateError)']);
  });

  test('a failing discard does not escape the cycle', () async {
    await seed(3);
    queue.failOnDrop = StateError('db down');

    await expectLater(engine.sync(), completes);

    expect(engine.state.nextAttemptAt, isNotNull);
  });

  test(
    'three rejected batches in a row pause the cycle with backoff',
    () async {
      await seed(2000);
      gateway.script.addAll(const [Rejected(), Rejected(), Rejected()]);

      await engine.sync();

      expect(gateway.sentBatches, hasLength(3));
      expect(engine.state.nextAttemptAt, isNotNull);
      expect(queue.idsWith(FakeStatus.quarantined), hasLength(1500));
      expect(await queue.pendingCount(), 500);

      // Still in backoff: a trigger sends nothing; after it, the queue drains.
      await engine.sync();
      expect(gateway.sentBatches, hasLength(3));
      clock.advance(const Duration(minutes: 6));
      await engine.sync();
      expect(await queue.pendingCount(), 0);
    },
  );

  test('recover purges quarantined points after 7 days', () async {
    await seed(1);
    gateway.script.add(const Rejected());
    await engine.sync();
    clock.advance(const Duration(days: 8));

    await engine.recover();

    expect(queue.rows, isEmpty);
  });

  test('points older than 24 h are discarded and counted', () async {
    await seed(2, age: const Duration(hours: 25));
    await queue.enqueue(
      pointAt(t0.subtract(const Duration(hours: 1)), 'fresh'),
    );

    await engine.sync();

    expect(engine.state.discardedTotal, 2);
    expect(gateway.sentBatches.single, ['fresh']);
  });

  group('last successful sync', () {
    test('recover loads the stored last sync into the state', () async {
      final stored = t0.subtract(const Duration(hours: 2));
      status.stored = stored;

      await engine.recover();

      expect(engine.state.lastSuccessAt, stored);
    });

    test('recover without a stored value leaves the state empty', () async {
      await engine.recover();

      expect(engine.state.lastSuccessAt, isNull);
    });

    test('a failing load is logged and recovery still completes', () async {
      status.failOnLoad = StateError('db down');

      await expectLater(engine.recover(), completes);

      expect(logger.entries, ['last sync load failed (StateError)']);
    });

    test('a successful batch saves the last sync', () async {
      await seed(3);

      await engine.sync();

      expect(status.stored, t0);
    });

    test('a batch with no progress does not save', () async {
      await seed(1);
      gateway.script.add(const Accepted(accepted: [], rejected: []));

      await engine.sync();

      expect(status.saveCalls, 0);
    });

    test('a failing save is logged and does not stop the cycle', () async {
      await seed(3);
      status.failOnSave = StateError('db down');

      await engine.sync();

      expect(engine.state.lastSuccessAt, t0);
      expect(await queue.pendingCount(), 0);
      expect(logger.entries, ['last sync save failed (StateError)']);
    });
  });
}
