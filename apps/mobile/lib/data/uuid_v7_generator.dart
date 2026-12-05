import 'package:uuid/uuid.dart';

import '../domain/domain.dart';

class UuidV7Generator implements IdGenerator {
  UuidV7Generator() : _uuid = const Uuid();

  final Uuid _uuid;

  @override
  String newId() => _uuid.v7();
}
