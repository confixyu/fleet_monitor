import 'package:fleet_mobile/domain/domain.dart';
import 'package:fleet_mobile/presentation/sync_report_text.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  String text(SyncOutcome outcome, {int accepted = 0}) =>
      syncReportText(SyncReport(outcome: outcome, accepted: accepted));

  test('nothing pending', () {
    expect(text(SyncOutcome.nothingPending), 'Nada pendiente');
  });

  test('sent points are counted, with singular and plural', () {
    expect(text(SyncOutcome.sent, accepted: 3), '3 puntos enviados');
    expect(text(SyncOutcome.sent, accepted: 1), '1 punto enviado');
  });

  test('retry later', () {
    expect(text(SyncOutcome.retryLater), 'Sin conexión, se reintentará');
  });

  test('unauthorized', () {
    expect(text(SyncOutcome.unauthorized), 'Dispositivo no autorizado');
  });

  test('sent with a retry pending says the rest will be retried', () {
    expect(
      syncReportText(
        const SyncReport(
          outcome: SyncOutcome.sent,
          accepted: 500,
          retryPending: true,
        ),
      ),
      '500 puntos enviados, el resto se reintentará',
    );
  });

  test('only rejected points', () {
    expect(
      syncReportText(
        const SyncReport(outcome: SyncOutcome.rejected, rejected: 2),
      ),
      '2 puntos rechazados por el servidor',
    );
  });
}
