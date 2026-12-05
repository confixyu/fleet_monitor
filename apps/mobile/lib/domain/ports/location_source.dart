import '../geo_fix.dart';

enum LocationPermission { granted, denied, deniedForever, serviceDisabled }

abstract interface class LocationSource {
  /// Asks for (or checks) the foreground location permission.
  Future<LocationPermission> ensurePermission();

  /// Position stream while the app is in the foreground.
  Stream<GeoFix> positions({
    required Duration interval,
    required double minDistanceMeters,
  });
}
