import 'package:drift/native.dart';
import 'package:fleet_mobile/data/database/app_database.dart';
import 'package:fleet_mobile/data/drift_point_queue.dart';
import 'package:fleet_mobile/data/secure_token_store.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';

void main() {
  const token = 'eyJhbGciOiJFZERTQSJ9.super-secret-device-token.sig';

  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test('the token round-trips through secure storage', () async {
    final store = SecureTokenStore(const FlutterSecureStorage());

    expect(await store.read(), isNull);
    await store.save('  $token  ');
    expect(await store.read(), token);
    await store.clear();
    expect(await store.read(), isNull);
  });

  test('the token is not written to the local database', () async {
    final db = AppDatabase(NativeDatabase.memory());
    addTearDown(db.close);
    final store = SecureTokenStore(const FlutterSecureStorage());
    final queue = DriftPointQueue(db);

    await store.save(token);
    await queue.enqueue(pointAt(DateTime.utc(2026), 'e1'));
    await queue.takeBatch(limit: 10, batchId: 'b', now: DateTime.utc(2026));

    final dump = StringBuffer();
    final tables = await db
        .customSelect("SELECT name FROM sqlite_master WHERE type = 'table'")
        .get();
    for (final t in tables) {
      final name = t.read<String>('name');
      final rows = await db.customSelect('SELECT * FROM "$name"').get();
      for (final r in rows) {
        dump.write(r.data.values.join('|'));
      }
    }

    expect(await store.read(), token);
    expect(dump.toString(), isNot(contains('super-secret')));
    expect(dump.toString(), isNotEmpty);
  });
}
