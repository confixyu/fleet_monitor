import 'package:drift/native.dart';
import 'package:fleet_mobile/data/database/app_database.dart';
import 'package:fleet_mobile/data/drift_sync_status_store.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  late AppDatabase db;
  late DriftSyncStatusStore store;

  setUp(() {
    db = AppDatabase(NativeDatabase.memory());
    store = DriftSyncStatusStore(db);
  });
  tearDown(() => db.close());

  test('load is null before any sync', () async {
    expect(await store.load(), isNull);
  });

  test('save then load round-trips in UTC', () async {
    final at = DateTime.utc(2026, 1, 1, 10, 15, 30, 250);

    await store.save(at);

    final loaded = await store.load();
    expect(loaded, at);
    expect(loaded!.isUtc, isTrue);
  });

  test('saving again keeps a single row with the latest value', () async {
    await store.save(DateTime.utc(2026, 1, 1, 10));
    await store.save(DateTime.utc(2026, 1, 1, 11));

    expect(await store.load(), DateTime.utc(2026, 1, 1, 11));
    expect(await db.select(db.syncStatus).get(), hasLength(1));
  });
}
