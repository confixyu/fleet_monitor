import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'providers.dart';

/// Whether a device token is configured. The token itself is never held in
/// UI state.
class TokenController extends AsyncNotifier<bool> {
  @override
  Future<bool> build() async {
    final token = await ref.watch(tokenStoreProvider).read();
    return token != null && token.isNotEmpty;
  }

  Future<void> save(String token) async {
    await ref.read(tokenStoreProvider).save(token);
    ref.read(syncEngineProvider).resume();
    state = const AsyncData(true);
  }

  Future<void> clear() async {
    await ref.read(tokenStoreProvider).clear();
    state = const AsyncData(false);
  }
}

final tokenControllerProvider = AsyncNotifierProvider<TokenController, bool>(
  TokenController.new,
);
