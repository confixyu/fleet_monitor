import 'dart:math';

/// Backoff with full jitter: the delay is uniform in [0, min(cap, base * 2^n)].
/// A server-provided `Retry-After` wins over the backoff but never exceeds
/// [cap].
class RetryPolicy {
  RetryPolicy({
    required this._random,
    this.base = const Duration(seconds: 2),
    this.cap = const Duration(minutes: 5),
  });

  final Random _random;
  final Duration base;
  final Duration cap;

  static const int _maxExponent = 20;

  /// [failures] is the number of consecutive failures so far (>= 1).
  Duration delayFor(int failures, {Duration? retryAfter}) {
    if (retryAfter != null) {
      return retryAfter > cap ? cap : retryAfter;
    }
    // Past 2^20 the cap always applies; clamping avoids integer overflow.
    final exponent = (failures - 1).clamp(0, _maxExponent);
    final ceilingMs = min(
      cap.inMilliseconds,
      base.inMilliseconds * (1 << exponent),
    );
    return Duration(milliseconds: (_random.nextDouble() * ceilingMs).floor());
  }
}
