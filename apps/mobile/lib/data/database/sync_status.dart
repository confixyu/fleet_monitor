import 'package:drift/drift.dart';

/// Single-row table (`id` is always 1) holding the last successful sync as
/// ISO 8601 UTC text.
class SyncStatus extends Table {
  IntColumn get id => integer()();
  TextColumn get lastSuccessAt => text()();

  @override
  Set<Column<Object>> get primaryKey => {id};
}
