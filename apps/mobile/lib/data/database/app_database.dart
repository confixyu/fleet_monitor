import 'package:drift/drift.dart';

import 'pending_points.dart';
import 'sync_status.dart';

part 'app_database.g.dart';

@DriftDatabase(tables: [PendingPoints, SyncStatus])
class AppDatabase extends _$AppDatabase {
  AppDatabase(super.executor);

  /// 1: `pending_points`. 2: adds `sync_status`.
  @override
  int get schemaVersion => 2;

  @override
  MigrationStrategy get migration => MigrationStrategy(
    onCreate: (m) => m.createAll(),
    onUpgrade: (m, from, to) async {
      if (from < 2) await m.createTable(syncStatus);
    },
  );
}
