import 'package:fleet_mobile/domain/retry_policy.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/fixed_random.dart';

void main() {
  test('first failure draws from [0, base]', () {
    expect(
      RetryPolicy(random: FixedRandom(0.999999)).delayFor(1).inMilliseconds,
      closeTo(2000, 1),
    );
    expect(RetryPolicy(random: FixedRandom(0)).delayFor(1), Duration.zero);
  });

  test('the ceiling doubles with each consecutive failure', () {
    final policy = RetryPolicy(random: FixedRandom(0.999999));
    expect(policy.delayFor(2).inMilliseconds, closeTo(4000, 1));
    expect(policy.delayFor(3).inMilliseconds, closeTo(8000, 1));
  });

  test('jitter is a fraction of the ceiling', () {
    final policy = RetryPolicy(random: FixedRandom(0.5));
    expect(policy.delayFor(3), const Duration(seconds: 4));
  });

  test('the delay never exceeds the 5 minute cap', () {
    final policy = RetryPolicy(random: FixedRandom(0.999999));
    expect(policy.delayFor(30).inSeconds, lessThanOrEqualTo(300));
    expect(policy.delayFor(30).inSeconds, greaterThanOrEqualTo(299));
  });

  test('Retry-After wins over the computed backoff', () {
    final policy = RetryPolicy(random: FixedRandom(0));
    expect(
      policy.delayFor(1, retryAfter: const Duration(seconds: 30)),
      const Duration(seconds: 30),
    );
  });

  test('Retry-After is capped at the policy cap', () {
    final policy = RetryPolicy(random: FixedRandom(0));
    expect(
      policy.delayFor(1, retryAfter: const Duration(hours: 1)),
      const Duration(minutes: 5),
    );
  });
}
