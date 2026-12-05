import 'package:drift/drift.dart';

import 'pending_points.dart';

part 'app_database.g.dart';

@DriftDatabase(tables: [PendingPoints])
class AppDatabase extends _$AppDatabase {
  AppDatabase(super.executor);

  @override
  int get schemaVersion => 1;
}
