import 'geo_fix.dart';
import 'ports/id_generator.dart';
import 'ports/point_queue.dart';
import 'telemetry_point.dart';

/// The only way a position enters the system: always written to the local
/// queue first, whether or not there is network.
class PointRecorder {
  PointRecorder({required this._queue, required this._ids});

  final PointQueue _queue;
  final IdGenerator _ids;

  Future<void> record(GeoFix fix) {
    return _queue.enqueue(
      TelemetryPoint(
        eventId: _ids.newId(),
        recordedAt: fix.recordedAt.toUtc(),
        lat: fix.lat,
        lon: fix.lon,
        accuracyM: fix.accuracyM,
        speedKmh: fix.speedKmh,
        headingDeg: fix.headingDeg,
      ),
    );
  }
}
