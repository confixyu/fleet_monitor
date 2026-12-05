import 'dart:async';

import 'package:fleet_mobile/domain/domain.dart';

class FakeLocationSource implements LocationSource {
  FakeLocationSource(this.permission);

  final LocationPermission permission;
  final StreamController<GeoFix> controller = StreamController.broadcast();

  @override
  Future<LocationPermission> ensurePermission() async => permission;

  @override
  Stream<GeoFix> positions({
    required Duration interval,
    required double minDistanceMeters,
  }) => controller.stream;
}
