import '../telemetry_point.dart';

/// Where captured points are written first, with or without network.
abstract interface class PointSink {
  Future<void> enqueue(TelemetryPoint point);
}
