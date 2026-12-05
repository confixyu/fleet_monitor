import 'package:fleet_mobile/domain/domain.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fakes.dart';

void main() {
  test('every fix lands in the queue as pending with a new event id', () async {
    final queue = FakeQueue();
    final recorder = PointRecorder(queue: queue, ids: FakeIds());
    final at = DateTime.utc(2026, 1, 1);

    for (var i = 0; i < 100; i++) {
      await recorder.record(
        GeoFix(lat: 1, lon: 2, recordedAt: at.add(Duration(seconds: i * 5))),
      );
    }

    expect(await queue.pendingCount(), 100);
    expect(queue.rows.keys.toSet(), hasLength(100));
    expect(queue.rows['id-0']!.point.recordedAt, at);
  });
}
