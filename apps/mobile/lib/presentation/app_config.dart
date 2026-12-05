/// Build-time configuration. The ingestion URL is not a secret; the device
/// token never goes through here.
abstract final class AppConfig {
  /// Host of the Android emulator's loopback, where `make up` publishes the
  /// ingestion service. The `prod` build passes its HTTPS URL instead.
  static const String ingestionUrl = String.fromEnvironment(
    'INGESTION_URL',
    defaultValue: 'http://10.0.2.2:8001',
  );

  static const String batchPath = '/v1/telemetry/batches';

  static const Duration captureInterval = Duration(seconds: 5);
  static const double captureMinDistanceMeters = 10;
  static const Duration syncTick = Duration(seconds: 15);
}
