abstract interface class Logger {
  /// Records a failure. [context] says what was being done and [error] is
  /// reduced to its type: callers must never pass coordinates, payloads or
  /// tokens, and implementations must not print the error message.
  void error(String context, Object error);
}
