import 'dart:math';

import 'package:drift_flutter/drift_flutter.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import '../data/database/app_database.dart';
import '../data/developer_logger.dart';
import '../data/drift_point_queue.dart';
import '../data/drift_sync_status_store.dart';
import '../data/geolocator_location_source.dart';
import '../data/http_ingestion_gateway.dart';
import '../data/secure_token_store.dart';
import '../data/system_clock.dart';
import '../data/token_store.dart';
import '../data/uuid_v7_generator.dart';
import '../domain/domain.dart';
import 'app_config.dart';

/// Composition root: every dependency is built and wired here, and tests
/// replace any of them with `ProviderScope(overrides: ...)`.

final loggerProvider = Provider<Logger>((ref) => const DeveloperLogger());

final clockProvider = Provider<Clock>((ref) => const SystemClock());

final idGeneratorProvider = Provider<IdGenerator>((ref) => UuidV7Generator());

final databaseProvider = Provider<AppDatabase>((ref) {
  final db = AppDatabase(driftDatabase(name: 'fleet_queue'));
  ref.onDispose(db.close);
  return db;
});

final _driftQueueProvider = Provider<DriftPointQueue>(
  (ref) => DriftPointQueue(ref.watch(databaseProvider)),
);

/// One provider per role port, so each consumer depends only on what it uses.
final pointSinkProvider = Provider<PointSink>(
  (ref) => ref.watch(_driftQueueProvider),
);

final pendingCounterProvider = Provider<PendingCounter>(
  (ref) => ref.watch(_driftQueueProvider),
);

final batchOutboxProvider = Provider<BatchOutbox>(
  (ref) => ref.watch(_driftQueueProvider),
);

final queueMaintenanceProvider = Provider<QueueMaintenance>(
  (ref) => ref.watch(_driftQueueProvider),
);

final syncStatusStoreProvider = Provider<SyncStatusStore>(
  (ref) => DriftSyncStatusStore(ref.watch(databaseProvider)),
);

final tokenStoreProvider = Provider<TokenStore>(
  (ref) => SecureTokenStore(const FlutterSecureStorage()),
);

final httpClientProvider = Provider<http.Client>((ref) {
  final client = http.Client();
  ref.onDispose(client.close);
  return client;
});

final ingestionGatewayProvider = Provider<IngestionGateway>(
  (ref) => HttpIngestionGateway(
    client: ref.watch(httpClientProvider),
    endpoint: Uri.parse('${AppConfig.ingestionUrl}${AppConfig.batchPath}'),
    tokens: ref.watch(tokenStoreProvider),
    logger: ref.watch(loggerProvider),
  ),
);

final locationSourceProvider = Provider<LocationSource>(
  (ref) => GeolocatorLocationSource(),
);

final syncEngineProvider = Provider<SyncEngine>((ref) {
  final engine = SyncEngine(
    outbox: ref.watch(batchOutboxProvider),
    maintenance: ref.watch(queueMaintenanceProvider),
    pending: ref.watch(pendingCounterProvider),
    status: ref.watch(syncStatusStoreProvider),
    gateway: ref.watch(ingestionGatewayProvider),
    clock: ref.watch(clockProvider),
    ids: ref.watch(idGeneratorProvider),
    retryPolicy: RetryPolicy(random: Random()),
    logger: ref.watch(loggerProvider),
  );
  ref.onDispose(engine.dispose);
  return engine;
});

final pointRecorderProvider = Provider<PointRecorder>(
  (ref) => PointRecorder(
    sink: ref.watch(pointSinkProvider),
    ids: ref.watch(idGeneratorProvider),
  ),
);
