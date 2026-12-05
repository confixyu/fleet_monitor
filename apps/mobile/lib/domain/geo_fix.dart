/// A raw position reading from the location source.
class GeoFix {
  const GeoFix({
    required this.lat,
    required this.lon,
    required this.recordedAt,
    this.accuracyM,
    this.speedKmh,
    this.headingDeg,
  });

  final double lat;
  final double lon;
  final DateTime recordedAt;
  final double? accuracyM;
  final double? speedKmh;
  final double? headingDeg;
}
