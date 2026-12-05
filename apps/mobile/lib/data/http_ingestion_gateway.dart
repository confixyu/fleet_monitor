import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../domain/domain.dart';
import 'batch_serializer.dart';
import 'token_store.dart';

/// Sends batches to `POST /v1/telemetry/batches` and maps the HTTP result to
/// a [BatchOutcome]. This is the only place that knows about status codes.
class HttpIngestionGateway implements IngestionGateway {
  HttpIngestionGateway({
    required this._client,
    required this._endpoint,
    required this._tokens,
    required this._logger,
    this.timeout = const Duration(seconds: 15),
  });

  final http.Client _client;
  final Uri _endpoint;
  final TokenReader _tokens;
  final Logger _logger;
  final Duration timeout;

  @override
  Future<BatchOutcome> send({
    required String batchId,
    required DateTime deviceSentAt,
    required List<QueuedPoint> points,
  }) async {
    final token = await _tokens.read();
    if (token == null || token.isEmpty) return const Unauthorized();

    final body = gzip.encode(
      utf8.encode(
        jsonEncode(
          serializeBatch(
            batchId: batchId,
            deviceSentAt: deviceSentAt,
            points: points,
          ),
        ),
      ),
    );
    try {
      final response = await _client
          .post(
            _endpoint,
            headers: {
              'Authorization': 'Bearer $token',
              'Content-Type': 'application/json',
              'Content-Encoding': 'gzip',
              'Idempotency-Key': batchId,
            },
            body: body,
          )
          .timeout(timeout);
      return _map(response);
    } on TimeoutException {
      return const RetryLater();
    } on http.ClientException {
      return const RetryLater();
    } on SocketException {
      return const RetryLater();
    } on HandshakeException {
      return const RetryLater();
    }
    // Any other error is unexpected: it reaches the sync engine, which logs
    // it and backs off.
  }

  BatchOutcome _map(http.Response response) {
    final code = response.statusCode;
    if (code == 202) return _parseAccepted(response.body);
    if (code == 401 || code == 403) return const Unauthorized();
    if (code == 429 || code == 503) {
      return RetryLater(retryAfter: _retryAfter(response));
    }
    if (code >= 500) return const RetryLater();
    if (_rejectedStatuses.contains(code)) return const Rejected();
    // 404, 408 and any other status say nothing about the batch itself.
    return const RetryLater();
  }

  /// The only statuses that say the batch is invalid: resending cannot help.
  static const Set<int> _rejectedStatuses = {400, 413, 415, 422};

  BatchOutcome _parseAccepted(String body) {
    try {
      final json = jsonDecode(body) as Map<String, Object?>;
      final accepted = (json['accepted']! as List<Object?>).cast<String>();
      final rejected = [
        for (final r in json['rejected']! as List<Object?>)
          (r! as Map<String, Object?>)['event_id']! as String,
      ];
      return Accepted(accepted: accepted, rejected: rejected);
    } on FormatException catch (error) {
      return _unreadable(error);
    } on TypeError catch (error) {
      return _unreadable(error);
    }
  }

  /// The server took the batch but the answer is unreadable: resend, the
  /// server deduplicates by event_id.
  BatchOutcome _unreadable(Object error) {
    _logger.error('unreadable batch response', error);
    return const RetryLater();
  }

  Duration? _retryAfter(http.Response response) {
    final seconds = int.tryParse(response.headers['retry-after'] ?? '');
    return seconds == null || seconds < 0 ? null : Duration(seconds: seconds);
  }
}
