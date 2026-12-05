import 'dart:developer' as developer;

import '../domain/domain.dart';

/// [Logger] backed by `dart:developer`. It writes the context and the error
/// type only, never the error message, which could carry request data.
class DeveloperLogger implements Logger {
  const DeveloperLogger();

  @override
  void error(String context, Object error) {
    developer.log(
      '$context (${error.runtimeType})',
      name: 'fleet_mobile',
      level: _severe,
    );
  }

  /// `Level.SEVERE` of `package:logging`, the scale `dart:developer` expects.
  static const int _severe = 1000;
}
