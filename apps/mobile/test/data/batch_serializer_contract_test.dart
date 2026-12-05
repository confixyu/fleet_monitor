import 'dart:convert';
import 'dart:io';

import 'package:fleet_mobile/data/batch_serializer.dart';
import 'package:fleet_mobile/domain/domain.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';

void main() {
  // `flutter test` runs from apps/mobile.
  final schema = jsonDecode(
    File('../../contracts/telemetry-batch.v1.schema.json').readAsStringSync(),
  ) as Map<String, Object?>;
  final pointSchema =
      (schema['definitions']! as Map<String, Object?>)['point']!
          as Map<String, Object?>;

  Set<String> keysOf(Object? props) =>
      (props! as Map<String, Object?>).keys.toSet();
  Set<String> listOf(Object? l) => (l! as List<Object?>).cast<String>().toSet();

  final full = QueuedPoint(
    point: TelemetryPoint(
      eventId: 'e1',
      recordedAt: DateTime.utc(2026, 1, 1),
      lat: 1,
      lon: 2,
      accuracyM: 3,
      speedKmh: 4,
      headingDeg: 5,
      batteryPct: 6,
    ),
  );
  final minimal = QueuedPoint(point: pointAt(DateTime.utc(2026, 1, 1), 'e2'));

  Map<String, Object?> batch(List<QueuedPoint> pts) => serializeBatch(
    batchId: 'b1',
    deviceSentAt: DateTime.utc(2026, 1, 1),
    points: pts,
  );

  test(
    'the batch uses only contract fields and includes the required ones',
    () {
      final json = batch([full]);
      expect(json.keys.toSet(), keysOf(schema['properties']));
      expect(json.keys.toSet(), containsAll(listOf(schema['required'])));
    },
  );

  test('a fully populated point uses exactly the contract fields', () {
    final p =
        (batch([full])['points']! as List<Object?>).single!
            as Map<String, Object?>;
    expect(p.keys.toSet(), keysOf(pointSchema['properties']));
  });

  test('a minimal point has the required fields and no nulls', () {
    final p =
        (batch([minimal])['points']! as List<Object?>).single!
            as Map<String, Object?>;
    expect(p.keys.toSet(), listOf(pointSchema['required']));
  });
}
