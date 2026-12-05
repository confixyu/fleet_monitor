import 'telemetry_point.dart';

/// A point read back from the local queue.
class QueuedPoint {
  const QueuedPoint({required this.point, this.attempts = 0});

  final TelemetryPoint point;
  final int attempts;
}
