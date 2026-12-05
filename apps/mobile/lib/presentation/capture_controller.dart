import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../domain/domain.dart';
import 'app_config.dart';
import 'providers.dart';
import 'sync_controller.dart';

enum CaptureStatus {
  idle,
  active,
  permissionDenied,
  permissionDeniedForever,
  serviceDisabled,
  error,
}

class CaptureController extends Notifier<CaptureStatus> {
  StreamSubscription<GeoFix>? _subscription;

  @override
  CaptureStatus build() {
    ref.onDispose(() => _subscription?.cancel());
    return CaptureStatus.idle;
  }

  /// Asks for permission and, if granted, records every position locally.
  /// Without permission nothing is captured.
  Future<void> start() async {
    if (state == CaptureStatus.active) return;
    final source = ref.read(locationSourceProvider);
    final LocationPermission permission;
    try {
      permission = await source.ensurePermission();
    } on Object catch (error) {
      ref.read(loggerProvider).error('permission check failed', error);
      state = CaptureStatus.error;
      return;
    }
    if (permission != LocationPermission.granted) {
      state = switch (permission) {
        LocationPermission.deniedForever =>
          CaptureStatus.permissionDeniedForever,
        LocationPermission.serviceDisabled => CaptureStatus.serviceDisabled,
        _ => CaptureStatus.permissionDenied,
      };
      return;
    }
    _subscription = source
        .positions(
          interval: AppConfig.captureInterval,
          minDistanceMeters: AppConfig.captureMinDistanceMeters,
        )
        .listen(_onFix, onError: _onStreamError);
    state = CaptureStatus.active;
  }

  Future<void> stop() async {
    await _subscription?.cancel();
    _subscription = null;
    state = CaptureStatus.idle;
  }

  Future<void> _onFix(GeoFix fix) async {
    try {
      await ref.read(pointRecorderProvider).record(fix);
    } on Object catch (error) {
      ref.read(loggerProvider).error('recording a position failed', error);
      _fail();
      return;
    }
    // Syncing never affects the capture: it is not awaited and cannot throw.
    unawaited(ref.read(syncControllerProvider.notifier).onPointRecorded());
  }

  void _onStreamError(Object error) {
    ref.read(loggerProvider).error('location stream failed', error);
    _fail();
  }

  void _fail() {
    unawaited(_subscription?.cancel());
    _subscription = null;
    state = CaptureStatus.error;
  }
}

final captureControllerProvider =
    NotifierProvider<CaptureController, CaptureStatus>(CaptureController.new);
