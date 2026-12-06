import 'dart:async';

import 'package:fleet_mobile/presentation/app_config.dart';
import 'package:fleet_mobile/presentation/providers.dart';
import 'package:fleet_mobile/presentation/sync_controller.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';

class _SlowRecoverQueue extends FakeQueue {
  Completer<void>? gate;

  @override
  Future<int> recoverInFlight() async {
    await gate?.future;
    return super.recoverInFlight();
  }
}

void main() {
  late _SlowRecoverQueue queue;
  late FakeClock clock;
  late ProviderContainer container;

  setUp(() {
    queue = _SlowRecoverQueue();
    clock = FakeClock(DateTime.utc(2026, 1, 1, 12));
    container = ProviderContainer(
      overrides: [
        pointSinkProvider.overrideWithValue(queue),
        pendingCounterProvider.overrideWithValue(queue),
        batchOutboxProvider.overrideWithValue(queue),
        queueMaintenanceProvider.overrideWithValue(queue),
        syncStatusStoreProvider.overrideWithValue(FakeSyncStatusStore()),
        ingestionGatewayProvider.overrideWithValue(FakeGateway()),
        clockProvider.overrideWithValue(clock),
        idGeneratorProvider.overrideWithValue(FakeIds()),
        loggerProvider.overrideWithValue(FakeLogger()),
      ],
    );
    addTearDown(container.dispose);
  });

  SyncController controller() =>
      container.read(syncControllerProvider.notifier);

  // Each sync cycle takes a batch once, so this counts cycles.
  Future<void> tick(WidgetTester tester, Duration d) => tester.pump(d);

  testWidgets('start() syncs at once and then every 15 s', (tester) async {
    await controller().start();
    expect(queue.takeBatchCalls, 1);

    await tick(tester, AppConfig.syncTick);
    expect(queue.takeBatchCalls, 2);

    await tick(tester, AppConfig.syncTick);
    expect(queue.takeBatchCalls, 3);
    controller().stop();
  });

  testWidgets('stop() cancels the timer', (tester) async {
    await controller().start();
    await tick(tester, AppConfig.syncTick);
    final before = queue.takeBatchCalls;

    controller().stop();
    await tick(tester, AppConfig.syncTick * 3);

    expect(queue.takeBatchCalls, before);
  });

  testWidgets('start() twice keeps a single timer', (tester) async {
    await controller().start();
    await controller().start();
    final before = queue.takeBatchCalls;

    await tick(tester, AppConfig.syncTick);

    expect(queue.takeBatchCalls, before + 1);
    controller().stop();
  });

  testWidgets('onResumed() syncs without waiting for the timer', (
    tester,
  ) async {
    await controller().onResumed();

    expect(queue.takeBatchCalls, 1);
  });

  testWidgets('disposing the container cancels the timer', (tester) async {
    await controller().start();
    final before = queue.takeBatchCalls;

    container.dispose();
    await tick(tester, AppConfig.syncTick * 3);

    expect(queue.takeBatchCalls, before);
  });

  testWidgets('no sync takes a batch while the startup recovery runs', (
    tester,
  ) async {
    queue.gate = Completer<void>();
    final started = controller().start();

    await tick(tester, AppConfig.syncTick * 2);
    expect(queue.takeBatchCalls, 0);

    queue.gate!.complete();
    await started;
    expect(queue.takeBatchCalls, 1);
    controller().stop();
  });
}
