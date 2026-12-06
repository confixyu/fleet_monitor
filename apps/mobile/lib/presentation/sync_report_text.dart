import '../domain/domain.dart';

/// The short notice shown after a manual sync.
String syncReportText(SyncReport report) => switch (report.outcome) {
  SyncOutcome.nothingPending => 'Nada pendiente',
  SyncOutcome.sent =>
    (report.accepted == 1
            ? '1 punto enviado'
            : '${report.accepted} puntos enviados') +
        (report.retryPending ? ', el resto se reintentará' : ''),
  SyncOutcome.retryLater => 'Sin conexión, se reintentará',
  SyncOutcome.unauthorized => 'Dispositivo no autorizado',
  SyncOutcome.rejected =>
    report.rejected == 1
        ? '1 punto rechazado por el servidor'
        : '${report.rejected} puntos rechazados por el servidor',
};
