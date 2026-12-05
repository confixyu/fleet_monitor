/// Result of sending one batch, as the sync engine sees it (no HTTP here).
sealed class BatchOutcome {
  const BatchOutcome();
}

/// The server took the batch (`202`); some points may be rejected.
class Accepted extends BatchOutcome {
  const Accepted({required this.accepted, required this.rejected});

  final List<String> accepted;
  final List<String> rejected;
}

/// The batch is invalid as a whole (`422`) and must not be resent.
class Rejected extends BatchOutcome {
  const Rejected();
}

/// The device token is not valid (`401`): pause without losing points.
class Unauthorized extends BatchOutcome {
  const Unauthorized();
}

/// Transient failure (`429`, `5xx`, timeout, no network).
class RetryLater extends BatchOutcome {
  const RetryLater({this.retryAfter});

  final Duration? retryAfter;
}
