import 'dart:io';

import 'package:geolocator/geolocator.dart' as geo;

import '../domain/domain.dart';

/// Foreground-only location through `geolocator`. Positions are never logged.
class GeolocatorLocationSource implements LocationSource {
  static const double _metersPerSecondToKmh = 3.6;
  static const double _maxSpeedKmh = 300;
  static const double _maxAccuracyM = 10000;
  static const double _fullCircleDeg = 360;

  @override
  Future<LocationPermission> ensurePermission() async {
    if (!await geo.Geolocator.isLocationServiceEnabled()) {
      return LocationPermission.serviceDisabled;
    }
    var permission = await geo.Geolocator.checkPermission();
    if (permission == geo.LocationPermission.denied) {
      permission = await geo.Geolocator.requestPermission();
    }
    return switch (permission) {
      geo.LocationPermission.always ||
      geo.LocationPermission.whileInUse => LocationPermission.granted,
      geo.LocationPermission.deniedForever => LocationPermission.deniedForever,
      _ => LocationPermission.denied,
    };
  }

  @override
  Stream<GeoFix> positions({
    required Duration interval,
    required double minDistanceMeters,
  }) {
    final distance = minDistanceMeters.round();
    final settings = Platform.isAndroid
        ? geo.AndroidSettings(
            accuracy: geo.LocationAccuracy.high,
            // Android's own LocationManager: the fused provider asks for Google "Location
            // Accuracy" consent and ends the stream with an error when the driver declines it.
            forceLocationManager: true,
            distanceFilter: distance,
            intervalDuration: interval,
          )
        : geo.AppleSettings(
            accuracy: geo.LocationAccuracy.high,
            distanceFilter: distance,
            allowBackgroundLocationUpdates: false,
          );
    return geo.Geolocator.getPositionStream(locationSettings: settings)
        .map(_toFix);
  }

  GeoFix _toFix(geo.Position p) {
    // The plugin reports unknown speed and heading as negative numbers.
    final speedKmh = p.speed * _metersPerSecondToKmh;
    return GeoFix(
      lat: p.latitude,
      lon: p.longitude,
      recordedAt: p.timestamp.toUtc(),
      accuracyM: p.accuracy >= 0 && p.accuracy <= _maxAccuracyM
          ? p.accuracy
          : null,
      speedKmh: speedKmh >= 0 && speedKmh <= _maxSpeedKmh ? speedKmh : null,
      headingDeg: p.heading >= 0 && p.heading < _fullCircleDeg
          ? p.heading
          : null,
    );
  }
}
