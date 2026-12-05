/// Values stored in `pending_points.status`.
abstract final class PointStatus {
  static const String pending = 'pending';
  static const String inFlight = 'in_flight';
  static const String quarantined = 'quarantined';
}
