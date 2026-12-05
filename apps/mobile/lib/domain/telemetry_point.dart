/// One captured position. `recordedAt` is always UTC.
class TelemetryPoint {
  const TelemetryPoint({
    required this.eventId,
    required this.recordedAt,
    required this.lat,
    required this.lon,
    this.accuracyM,
    this.speedKmh,
    this.headingDeg,
    this.batteryPct,
  });

  final String eventId;
  final DateTime recordedAt;
  final double lat;
  final double lon;
  final double? accuracyM;
  final double? speedKmh;
  final double? headingDeg;
  final int? batteryPct;
}
