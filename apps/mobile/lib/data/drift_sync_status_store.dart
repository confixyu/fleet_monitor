import 'package:drift/drift.dart';

import '../domain/domain.dart';
import 'database/app_database.dart';

/// [SyncStatusStore] backed by the single-row `sync_status` table.
class DriftSyncStatusStore implements SyncStatusStore {
  DriftSyncStatusStore(this._db);

  static const int _rowId = 1;

  final AppDatabase _db;

  @override
  Future<DateTime?> load() async {
    final row = await (_db.select(
      _db.syncStatus,
    )..where((r) => r.id.equals(_rowId))).getSingleOrNull();
    return row == null ? null : DateTime.parse(row.lastSuccessAt);
  }

  @override
  Future<void> save(DateTime lastSuccessAt) async {
    await _db
        .into(_db.syncStatus)
        .insertOnConflictUpdate(
          SyncStatusCompanion.insert(
            id: const Value(_rowId),
            lastSuccessAt: DateTime.fromMillisecondsSinceEpoch(
              lastSuccessAt.millisecondsSinceEpoch,
              isUtc: true,
            ).toIso8601String(),
          ),
        );
  }
}
