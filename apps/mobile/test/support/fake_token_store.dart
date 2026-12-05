import 'package:fleet_mobile/data/token_store.dart';

class FakeTokenStore implements TokenStore {
  FakeTokenStore([this.token]);

  String? token;

  @override
  Future<String?> read() async => token;

  @override
  Future<void> save(String token) async => this.token = token.trim();

  @override
  Future<void> clear() async => token = null;
}
