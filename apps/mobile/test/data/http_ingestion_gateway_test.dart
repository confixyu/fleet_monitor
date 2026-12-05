import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:fleet_mobile/data/http_ingestion_gateway.dart';
import 'package:fleet_mobile/data/token_store.dart';
import 'package:fleet_mobile/domain/domain.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import '../support/fakes.dart';

class _Token implements TokenReader {
  _Token(this.value);

  final String? value;

  @override
  Future<String?> read() async => value;
}

void main() {
  final t0 = DateTime.utc(2026, 1, 1, 12);
  final points = [
    QueuedPoint(point: pointAt(t0, 'e1')),
    QueuedPoint(point: pointAt(t0.add(const Duration(seconds: 1)), 'e2')),
  ];
  final endpoint = Uri.parse('http://10.0.2.2:8001/v1/telemetry/batches');

  final logger = FakeLogger();

  Future<BatchOutcome> sendWith(
    http.Response Function(http.Request) handler, {
    String? token = 'secret-token',
    Duration timeout = const Duration(seconds: 15),
  }) {
    final gateway = HttpIngestionGateway(
      client: MockClient((r) async => handler(r)),
      endpoint: endpoint,
      tokens: _Token(token),
      logger: logger,
      timeout: timeout,
    );
    return gateway.send(batchId: 'b1', deviceSentAt: t0, points: points);
  }

  String body202(List<String> accepted, [List<String> rejected = const []]) =>
      jsonEncode({
        'batch_id': 'b1',
        'accepted': accepted,
        'rejected': [
          for (final id in rejected) {'event_id': id, 'reason': 'out_of_range'},
        ],
      });

  test('sends auth, idempotency and gzip headers to the endpoint', () async {
    late http.Request seen;
    await sendWith((r) {
      seen = r;
      return http.Response(body202(['e1', 'e2']), 202);
    });

    expect(seen.url, endpoint);
    expect(seen.method, 'POST');
    expect(seen.headers['Authorization'], 'Bearer secret-token');
    expect(seen.headers['Idempotency-Key'], 'b1');
    expect(seen.headers['Content-Encoding'], 'gzip');
    expect(seen.headers['Content-Type'], startsWith('application/json'));
  });

  test('the gzip body decodes to the batch and has no vehicle_id', () async {
    late http.Request seen;
    await sendWith((r) {
      seen = r;
      return http.Response(body202(['e1', 'e2']), 202);
    });

    final json = jsonDecode(
      utf8.decode(gzip.decode(seen.bodyBytes)),
    ) as Map<String, Object?>;
    expect(json['batch_id'], 'b1');
    expect(json['device_sent_at'], '2026-01-01T12:00:00.000Z');
    expect(json.containsKey('vehicle_id'), isFalse);
    final sent = json['points']! as List<Object?>;
    expect(sent, hasLength(2));
    expect((sent.first! as Map<String, Object?>)['event_id'], 'e1');
    expect(
      (sent.first! as Map<String, Object?>)['recorded_at'],
      '2026-01-01T12:00:00.000Z',
    );
  });

  test('202 maps accepted and rejected event ids', () async {
    final outcome = await sendWith(
      (_) => http.Response(body202(['e1'], ['e2']), 202),
    );

    expect(outcome, isA<Accepted>());
    final a = outcome as Accepted;
    expect(a.accepted, ['e1']);
    expect(a.rejected, ['e2']);
  });

  test('an unreadable 202 body is retried later, never lost', () async {
    final outcome = await sendWith((_) => http.Response('not json', 202));
    expect(outcome, isA<RetryLater>());
    expect(logger.entries, ['unreadable batch response (FormatException)']);
  });

  test('422 maps to Rejected', () async {
    expect(await sendWith((_) => http.Response('', 422)), isA<Rejected>());
  });

  test('other validation errors (400, 413, 415) map to Rejected', () async {
    for (final code in [400, 413, 415]) {
      expect(await sendWith((_) => http.Response('', code)), isA<Rejected>());
    }
  });

  test('401 and 403 map to Unauthorized', () async {
    for (final code in [401, 403]) {
      expect(
        await sendWith((_) => http.Response('', code)),
        isA<Unauthorized>(),
      );
    }
  });

  test(
    '404, 408 and other client errors are RetryLater, not Rejected',
    () async {
      for (final code in [404, 408, 409, 418]) {
        expect(
          await sendWith((_) => http.Response('', code)),
          isA<RetryLater>(),
          reason: 'status $code',
        );
      }
    },
  );

  test('a missing token is Unauthorized and nothing is sent', () async {
    var called = false;
    final outcome = await sendWith((_) {
      called = true;
      return http.Response('', 202);
    }, token: null);

    expect(outcome, isA<Unauthorized>());
    expect(called, isFalse);
  });

  test('429 and 503 carry Retry-After', () async {
    for (final code in [429, 503]) {
      final outcome = await sendWith(
        (_) => http.Response('', code, headers: {'retry-after': '30'}),
      );
      expect(outcome, isA<RetryLater>());
      expect((outcome as RetryLater).retryAfter, const Duration(seconds: 30));
    }
  });

  test('other 5xx is RetryLater without Retry-After', () async {
    final outcome = await sendWith((_) => http.Response('', 500));
    expect(outcome, isA<RetryLater>());
    expect((outcome as RetryLater).retryAfter, isNull);
  });

  test('a timeout is RetryLater', () async {
    final gateway = HttpIngestionGateway(
      client: MockClient((_) => Completer<http.Response>().future),
      endpoint: endpoint,
      tokens: _Token('t'),
      logger: logger,
      timeout: const Duration(milliseconds: 10),
    );
    final outcome = await gateway.send(
      batchId: 'b1',
      deviceSentAt: t0,
      points: points,
    );
    expect(outcome, isA<RetryLater>());
  });

  test('a network error is RetryLater', () async {
    final gateway = HttpIngestionGateway(
      client: MockClient((_) async => throw const SocketException('down')),
      endpoint: endpoint,
      tokens: _Token('t'),
      logger: logger,
    );
    final outcome = await gateway.send(
      batchId: 'b1',
      deviceSentAt: t0,
      points: points,
    );
    expect(outcome, isA<RetryLater>());
  });

  test('a TLS handshake failure is RetryLater', () async {
    final outcome = await sendWith(
      (_) => throw const HandshakeException('bad cert'),
    );
    expect(outcome, isA<RetryLater>());
  });

  test('an unexpected error reaches the engine instead of being hidden', () {
    expect(
      sendWith((_) => throw StateError('bug')),
      throwsA(isA<StateError>()),
    );
  });
}
