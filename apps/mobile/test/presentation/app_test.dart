import 'dart:async';

import 'package:fleet_mobile/domain/domain.dart';
import 'package:fleet_mobile/presentation/app.dart';
import 'package:fleet_mobile/presentation/app_config.dart';
import 'package:fleet_mobile/presentation/providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fake_location_source.dart';
import '../support/fake_token_store.dart';
import '../support/fakes.dart';

/// Like `testWidgets`, but unmounts the app at the end: that stops the
/// periodic sync timer, which a widget test cannot leave pending.
void appTest(String description, Future<void> Function(WidgetTester) body) {
  testWidgets(description, (tester) async {
    await body(tester);
    await tester.pumpWidget(const SizedBox());
  });
}

void main() {
  late FakeQueue queue;
  late FakeGateway gateway;
  late FakeClock clock;
  late FakeTokenStore tokens;
  late FakeLocationSource location;
  late FakeLogger logger;
  late FakeSyncStatusStore syncStatus;

  setUp(() {
    queue = FakeQueue();
    gateway = FakeGateway();
    clock = FakeClock(DateTime.now().toUtc());
    tokens = FakeTokenStore();
    location = FakeLocationSource(LocationPermission.granted);
    logger = FakeLogger();
    syncStatus = FakeSyncStatusStore();
  });

  Future<void> pumpApp(WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          pointSinkProvider.overrideWithValue(queue),
          pendingCounterProvider.overrideWithValue(queue),
          batchOutboxProvider.overrideWithValue(queue),
          queueMaintenanceProvider.overrideWithValue(queue),
          ingestionGatewayProvider.overrideWithValue(gateway),
          clockProvider.overrideWithValue(clock),
          idGeneratorProvider.overrideWithValue(FakeIds()),
          tokenStoreProvider.overrideWithValue(tokens),
          locationSourceProvider.overrideWithValue(location),
          loggerProvider.overrideWithValue(logger),
          syncStatusStoreProvider.overrideWithValue(syncStatus),
        ],
        child: const FleetApp(),
      ),
    );
    await tester.pumpAndSettle();
  }

  appTest('without a token the setup screen is shown', (tester) async {
    await queue.enqueue(pointAt(clock.current, 'queued'));
    await pumpApp(tester);

    expect(find.text('Configurar dispositivo'), findsOneWidget);
    expect(find.byType(TextField), findsOneWidget);
    expect(find.textContaining('pendientes'), findsNothing);
    expect(gateway.sentBatches, isEmpty);
    expect(queue.takeBatchCalls, 0);
    expect(await queue.pendingCount(), 1);
  });

  appTest('saving a token moves to the main screen', (tester) async {
    await pumpApp(tester);

    await tester.enterText(find.byType(TextField), ' my-token ');
    await tester.tap(find.text('Guardar'));
    await tester.pumpAndSettle();

    expect(tokens.token, 'my-token');
    expect(find.textContaining('pendientes'), findsOneWidget);
  });

  appTest('shows the pending count and the last successful sync', (
    tester,
  ) async {
    tokens.token = 't';
    // One successful sync at 10:15 local time, then 37 points that stay queued.
    clock.current = DateTime(2026, 1, 1, 10, 15).toUtc();
    await queue.enqueue(pointAt(clock.current, 'seed'));
    await pumpApp(tester);

    for (var i = 0; i < 37; i++) {
      await queue.enqueue(pointAt(clock.current, 'p$i'));
    }
    gateway.script.add(const RetryLater(retryAfter: Duration(hours: 1)));
    await tester.tap(find.text('Sincronizar ahora'));
    await tester.pumpAndSettle();

    expect(find.text('37 pendientes'), findsOneWidget);
    expect(find.text('último sync 10:15'), findsOneWidget);
  });

  appTest('a denied permission is explained and nothing is captured', (
    tester,
  ) async {
    tokens.token = 't';
    location = FakeLocationSource(LocationPermission.denied);

    await pumpApp(tester);
    location.controller.add(GeoFix(lat: 1, lon: 2, recordedAt: clock.current));
    await tester.pumpAndSettle();

    expect(
      find.textContaining('Sin permiso de ubicación no se captura'),
      findsOneWidget,
    );
    expect(await queue.pendingCount(), 0);
  });

  appTest('captured positions grow the pending counter', (tester) async {
    tokens.token = 't';
    gateway.script.add(const RetryLater(retryAfter: Duration(hours: 1)));
    await pumpApp(tester);

    location.controller.add(GeoFix(lat: 1, lon: 2, recordedAt: clock.current));
    await tester.pumpAndSettle();

    expect(find.text('1 pendiente'), findsOneWidget);
  });

  appTest('a failing sync does not stop the capture', (tester) async {
    tokens.token = 't';
    for (var i = 0; i < 49; i++) {
      await queue.enqueue(pointAt(clock.current, 'p$i'));
    }
    queue.failOnTakeBatch = StateError('db down');
    await pumpApp(tester);
    // Past the backoff the failed startup sync left behind.
    clock.advance(const Duration(minutes: 10));

    // The 50th pending point triggers a sync that fails.
    location.controller.add(GeoFix(lat: 1, lon: 2, recordedAt: clock.current));
    await tester.pumpAndSettle();
    location.controller.add(GeoFix(lat: 1, lon: 2, recordedAt: clock.current));
    await tester.pumpAndSettle();

    expect(find.text('Captura activa'), findsOneWidget);
    expect(find.text('51 pendientes'), findsOneWidget);
    expect(logger.entries, contains('sync cycle failed (StateError)'));
  });

  appTest('an unauthorized device is reported and keeps its points', (
    tester,
  ) async {
    tokens.token = 't';
    await queue.enqueue(pointAt(clock.current, 'a'));
    gateway.script.add(const Unauthorized());

    await pumpApp(tester);

    expect(find.textContaining('Dispositivo no autorizado'), findsOneWidget);
    expect(await queue.pendingCount(), 1);
  });

  appTest('an unauthorized device can change its token and keeps its points', (
    tester,
  ) async {
    tokens.token = 't';
    await queue.enqueue(pointAt(clock.current, 'a'));
    gateway.script.add(const Unauthorized());
    await pumpApp(tester);

    await tester.tap(find.text('Cambiar token'));
    await tester.pumpAndSettle();

    expect(find.text('Configurar dispositivo'), findsOneWidget);
    expect(tokens.token, isNull);
    expect(await queue.pendingCount(), 1);
  });

  appTest('discarded points are announced', (tester) async {
    tokens.token = 't';
    await queue.enqueue(
      pointAt(clock.current.subtract(const Duration(hours: 25)), 'old'),
    );

    await pumpApp(tester);

    expect(find.textContaining('1 punto descartado'), findsOneWidget);
  });

  appTest('the last sync is still shown after the app restarts', (
    tester,
  ) async {
    tokens.token = 't';
    clock.current = DateTime(2026, 1, 1, 10, 15).toUtc();
    await queue.enqueue(pointAt(clock.current, 'a'));
    await pumpApp(tester);
    expect(find.text('último sync 10:15'), findsOneWidget);

    // Restart: a new tree and engine over the same persisted status, with an
    // empty queue, so nothing can sync again.
    await tester.pumpWidget(const SizedBox());
    clock.advance(const Duration(hours: 3));
    await pumpApp(tester);

    expect(find.text('último sync 10:15'), findsOneWidget);
  });

  group('manual sync feedback', () {
    appTest('nothing pending shows "Nada pendiente"', (tester) async {
      tokens.token = 't';
      await pumpApp(tester);

      await tester.tap(find.text('Sincronizar ahora'));
      await tester.pumpAndSettle();

      expect(find.text('Nada pendiente'), findsOneWidget);
    });

    appTest('the button reads "Sincronizando…" and is disabled while sending', (
      tester,
    ) async {
      tokens.token = 't';
      await pumpApp(tester);
      for (var i = 0; i < 3; i++) {
        await queue.enqueue(pointAt(clock.current, 'p$i'));
      }
      final gate = Completer<void>();
      gateway.gate = gate.future;

      await tester.tap(find.text('Sincronizar ahora'));
      await tester.pump();

      expect(find.text('Sincronizando…'), findsOneWidget);
      final button = tester.widget<FilledButton>(find.byType(FilledButton));
      expect(button.onPressed, isNull);

      gate.complete();
      await tester.pumpAndSettle();

      expect(find.text('Sincronizar ahora'), findsOneWidget);
      expect(find.text('3 puntos enviados'), findsOneWidget);
    });

    appTest('no connection shows "Sin conexión, se reintentará"', (
      tester,
    ) async {
      tokens.token = 't';
      await pumpApp(tester);
      await queue.enqueue(pointAt(clock.current, 'a'));
      gateway.script.add(const RetryLater());

      await tester.tap(find.text('Sincronizar ahora'));
      await tester.pumpAndSettle();

      expect(find.text('Sin conexión, se reintentará'), findsOneWidget);
      expect(await queue.pendingCount(), 1);
    });

    appTest('automatic syncs show no notice', (tester) async {
      tokens.token = 't';
      await queue.enqueue(pointAt(clock.current, 'a'));
      // The startup sync sends the point and must stay silent.
      await pumpApp(tester);
      expect(gateway.sentBatches, hasLength(1));
      expect(find.byType(SnackBar), findsNothing);

      // The periodic timer and the foreground return stay silent too.
      await queue.enqueue(pointAt(clock.current, 'b'));
      await tester.pump(AppConfig.syncTick);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();

      expect(gateway.sentBatches.length, greaterThan(1));
      expect(find.byType(SnackBar), findsNothing);
    });

    appTest('a point recorded past the threshold syncs without a notice', (
      tester,
    ) async {
      tokens.token = 't';
      for (var i = 0; i < 49; i++) {
        await queue.enqueue(pointAt(clock.current, 'p$i'));
      }
      gateway.script.add(const RetryLater());
      await pumpApp(tester);
      clock.advance(const Duration(minutes: 10));
      final before = gateway.sentBatches.length;

      location.controller.add(
        GeoFix(lat: 1, lon: 2, recordedAt: clock.current),
      );
      await tester.pumpAndSettle();

      expect(gateway.sentBatches.length, greaterThan(before));
      expect(find.byType(SnackBar), findsNothing);
    });
  });
}
