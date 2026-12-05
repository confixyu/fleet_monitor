import 'package:drift/drift.dart';

/// Local outbox table (offline-first.md section 3). Timestamps are ISO 8601
/// UTC text with millisecond precision, so text order equals time order.
@TableIndex(name: 'pending_by_status_time', columns: {#status, #recordedAt})
class PendingPoints extends Table {
  TextColumn get eventId => text()();
  TextColumn get recordedAt => text()();
  RealColumn get lat => real()();
  RealColumn get lon => real()();
  RealColumn get accuracyM => real().nullable()();
  RealColumn get speedKmh => real().nullable()();
  RealColumn get headingDeg => real().nullable()();
  IntColumn get batteryPct => integer().nullable()();
  TextColumn get status => text().withDefault(const Constant('pending'))();
  TextColumn get batchId => text().nullable()();
  IntColumn get attempts => integer().withDefault(const Constant(0))();
  TextColumn get updatedAt => text()();

  @override
  Set<Column<Object>> get primaryKey => {eventId};
}
