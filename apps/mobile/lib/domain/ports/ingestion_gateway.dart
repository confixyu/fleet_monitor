import '../batch_outcome.dart';
import '../queued_point.dart';

abstract interface class IngestionGateway {
  /// Sends one batch. Implementations map every failure to a [BatchOutcome].
  Future<BatchOutcome> send({
    required String batchId,
    required DateTime deviceSentAt,
    required List<QueuedPoint> points,
  });
}
