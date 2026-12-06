import 'package:drift/native.dart';
import 'package:fleet_mobile/data/database/app_database.dart';
import 'package:fleet_mobile/data/drift_point_queue.dart';
import 'package:fleet_mobile/data/drift_sync_status_store.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('upgrading from schema 1 to 2 keeps the pending points', () async {
    // An in-memory database left at schema 1: only `pending_points`, with a
    // queued point, and `user_version` = 1. Drift then opens it as schema 2.
    final db = AppDatabase(
      NativeDatabase.memory(
        setup: (raw) {
          raw.execute('''
            CREATE TABLE pending_points (
              event_id TEXT NOT NULL,
              recorded_at TEXT NOT NULL,
              lat REAL NOT NULL,
              lon REAL NOT NULL,
              accuracy_m REAL NULL,
              speed_kmh REAL NULL,
              heading_deg REAL NULL,
              battery_pct INTEGER NULL,
              status TEXT NOT NULL DEFAULT 'pending',
              batch_id TEXT NULL,
              attempts INTEGER NOT NULL DEFAULT 0,
              updated_at TEXT NOT NULL,
              PRIMARY KEY (event_id)
            )''');
          raw.execute(
            'CREATE INDEX pending_by_status_time ON pending_points '
            '(status, recorded_at)',
          );
          raw.execute(
            'INSERT INTO pending_points (event_id, recorded_at, lat, lon, '
            'updated_at) VALUES (\'kept\', \'2026-01-01T10:00:00.000Z\', 1, 2, '
            '\'2026-01-01T10:00:00.000Z\')',
          );
          raw.execute('PRAGMA user_version = 1');
        },
      ),
    );
    addTearDown(db.close);

    expect(await DriftPointQueue(db).pendingCount(), 1);
    final store = DriftSyncStatusStore(db);
    expect(await store.load(), isNull);
    await store.save(DateTime.utc(2026, 1, 1, 11));
    expect(await store.load(), DateTime.utc(2026, 1, 1, 11));
  });
}
