import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app_config.dart';
import 'capture_controller.dart';
import 'sync_controller.dart';
import 'token_controller.dart';

/// Capture status, pending points and last successful sync. Syncing starts on
/// open, every 15 s and when the app returns to the foreground.
class HomeScreen extends ConsumerStatefulWidget {
  const HomeScreen({super.key});

  @override
  ConsumerState<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends ConsumerState<HomeScreen>
    with WidgetsBindingObserver {
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _timer = Timer.periodic(
      AppConfig.syncTick,
      (_) => unawaited(ref.read(syncControllerProvider.notifier).syncNow()),
    );
    // Providers must not be modified while the tree is building.
    Future.microtask(() async {
      await ref.read(captureControllerProvider.notifier).start();
      await ref.read(syncControllerProvider.notifier).start();
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(ref.read(syncControllerProvider.notifier).syncNow());
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final status = ref.watch(captureControllerProvider);
    final sync = ref.watch(syncControllerProvider);
    final last = sync.lastSuccessAt?.toLocal();
    return Scaffold(
      appBar: AppBar(title: const Text('Fleet Monitor')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Text(_captureText(status)),
            const SizedBox(height: 16),
            Text(
              sync.pending == 1 ? '1 pendiente' : '${sync.pending} pendientes',
              style: Theme.of(context).textTheme.headlineMedium,
            ),
            Text(
              last == null
                  ? 'sin sincronizar aún'
                  : 'último sync ${_hhmm(last)}',
            ),
            if (sync.unauthorized) ...[
              const SizedBox(height: 16),
              const _Warning(
                'Dispositivo no autorizado. Revisa el token; los puntos se '
                'conservan.',
              ),
              // Clears only the token: the queued points stay and are sent with the new one.
              TextButton(
                onPressed: () =>
                    ref.read(tokenControllerProvider.notifier).clear(),
                child: const Text('Cambiar token'),
              ),
            ],
            if (sync.discarded > 0) ...[
              const SizedBox(height: 16),
              _Warning(_discardedText(sync.discarded)),
            ],
            const SizedBox(height: 24),
            FilledButton(
              onPressed: () =>
                  ref.read(syncControllerProvider.notifier).syncNow(),
              child: const Text('Sincronizar ahora'),
            ),
            if (status != CaptureStatus.active) ...[
              const SizedBox(height: 8),
              OutlinedButton(
                onPressed: () =>
                    ref.read(captureControllerProvider.notifier).start(),
                child: const Text('Iniciar captura'),
              ),
            ],
          ],
        ),
      ),
    );
  }

  static String _hhmm(DateTime t) =>
      '${t.hour.toString().padLeft(2, '0')}:'
      '${t.minute.toString().padLeft(2, '0')}';

  static String _discardedText(int n) {
    final points = n == 1 ? '1 punto descartado' : '$n puntos descartados';
    return '$points por superar 24 h sin red.';
  }

  static String _captureText(CaptureStatus s) => switch (s) {
    CaptureStatus.active => 'Captura activa',
    CaptureStatus.idle => 'Captura en pausa',
    CaptureStatus.permissionDenied =>
      'Sin permiso de ubicación no se captura. Concede el permiso e '
          'inténtalo de nuevo.',
    CaptureStatus.permissionDeniedForever =>
      'Sin permiso de ubicación no se captura. Actívalo en los ajustes del '
          'teléfono.',
    CaptureStatus.serviceDisabled =>
      'La ubicación del teléfono está desactivada; no se captura.',
    CaptureStatus.error => 'La captura se detuvo por un error.',
  };
}

class _Warning extends StatelessWidget {
  const _Warning(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Card(
      color: colors.errorContainer,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Text(text, style: TextStyle(color: colors.onErrorContainer)),
      ),
    );
  }
}
