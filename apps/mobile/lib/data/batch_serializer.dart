import '../domain/domain.dart';

/// Builds the `telemetry-batch.v1` body. It never carries `vehicle_id`: the
/// server takes the vehicle from the device token. Optional fields that are
/// null are omitted (the contract does not allow null).
Map<String, Object?> serializeBatch({
  required String batchId,
  required DateTime deviceSentAt,
  required List<QueuedPoint> points,
}) {
  return {
    'batch_id': batchId,
    'device_sent_at': deviceSentAt.toUtc().toIso8601String(),
    'points': [for (final q in points) _serializePoint(q.point)],
  };
}

Map<String, Object?> _serializePoint(TelemetryPoint p) {
  return {
    'event_id': p.eventId,
    'recorded_at': p.recordedAt.toUtc().toIso8601String(),
    'lat': p.lat,
    'lon': p.lon,
    if (p.accuracyM != null) 'accuracy_m': p.accuracyM,
    if (p.speedKmh != null) 'speed_kmh': p.speedKmh,
    if (p.headingDeg != null) 'heading_deg': p.headingDeg,
    if (p.batteryPct != null) 'battery_pct': p.batteryPct,
  };
}
