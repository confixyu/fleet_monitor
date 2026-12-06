// GENERATED CODE - DO NOT MODIFY BY HAND

part of 'app_database.dart';

// ignore_for_file: type=lint
class $PendingPointsTable extends PendingPoints
    with TableInfo<$PendingPointsTable, PendingPoint> {
  @override
  final GeneratedDatabase attachedDatabase;
  final String? _alias;
  $PendingPointsTable(this.attachedDatabase, [this._alias]);
  static const VerificationMeta _eventIdMeta = const VerificationMeta(
    'eventId',
  );
  @override
  late final GeneratedColumn<String> eventId = GeneratedColumn<String>(
    'event_id',
    aliasedName,
    false,
    type: DriftSqlType.string,
    requiredDuringInsert: true,
  );
  static const VerificationMeta _recordedAtMeta = const VerificationMeta(
    'recordedAt',
  );
  @override
  late final GeneratedColumn<String> recordedAt = GeneratedColumn<String>(
    'recorded_at',
    aliasedName,
    false,
    type: DriftSqlType.string,
    requiredDuringInsert: true,
  );
  static const VerificationMeta _latMeta = const VerificationMeta('lat');
  @override
  late final GeneratedColumn<double> lat = GeneratedColumn<double>(
    'lat',
    aliasedName,
    false,
    type: DriftSqlType.double,
    requiredDuringInsert: true,
  );
  static const VerificationMeta _lonMeta = const VerificationMeta('lon');
  @override
  late final GeneratedColumn<double> lon = GeneratedColumn<double>(
    'lon',
    aliasedName,
    false,
    type: DriftSqlType.double,
    requiredDuringInsert: true,
  );
  static const VerificationMeta _accuracyMMeta = const VerificationMeta(
    'accuracyM',
  );
  @override
  late final GeneratedColumn<double> accuracyM = GeneratedColumn<double>(
    'accuracy_m',
    aliasedName,
    true,
    type: DriftSqlType.double,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _speedKmhMeta = const VerificationMeta(
    'speedKmh',
  );
  @override
  late final GeneratedColumn<double> speedKmh = GeneratedColumn<double>(
    'speed_kmh',
    aliasedName,
    true,
    type: DriftSqlType.double,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _headingDegMeta = const VerificationMeta(
    'headingDeg',
  );
  @override
  late final GeneratedColumn<double> headingDeg = GeneratedColumn<double>(
    'heading_deg',
    aliasedName,
    true,
    type: DriftSqlType.double,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _batteryPctMeta = const VerificationMeta(
    'batteryPct',
  );
  @override
  late final GeneratedColumn<int> batteryPct = GeneratedColumn<int>(
    'battery_pct',
    aliasedName,
    true,
    type: DriftSqlType.int,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _statusMeta = const VerificationMeta('status');
  @override
  late final GeneratedColumn<String> status = GeneratedColumn<String>(
    'status',
    aliasedName,
    false,
    type: DriftSqlType.string,
    requiredDuringInsert: false,
    defaultValue: const Constant('pending'),
  );
  static const VerificationMeta _batchIdMeta = const VerificationMeta(
    'batchId',
  );
  @override
  late final GeneratedColumn<String> batchId = GeneratedColumn<String>(
    'batch_id',
    aliasedName,
    true,
    type: DriftSqlType.string,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _attemptsMeta = const VerificationMeta(
    'attempts',
  );
  @override
  late final GeneratedColumn<int> attempts = GeneratedColumn<int>(
    'attempts',
    aliasedName,
    false,
    type: DriftSqlType.int,
    requiredDuringInsert: false,
    defaultValue: const Constant(0),
  );
  static const VerificationMeta _updatedAtMeta = const VerificationMeta(
    'updatedAt',
  );
  @override
  late final GeneratedColumn<String> updatedAt = GeneratedColumn<String>(
    'updated_at',
    aliasedName,
    false,
    type: DriftSqlType.string,
    requiredDuringInsert: true,
  );
  @override
  List<GeneratedColumn> get $columns => [
    eventId,
    recordedAt,
    lat,
    lon,
    accuracyM,
    speedKmh,
    headingDeg,
    batteryPct,
    status,
    batchId,
    attempts,
    updatedAt,
  ];
  @override
  String get aliasedName => _alias ?? actualTableName;
  @override
  String get actualTableName => $name;
  static const String $name = 'pending_points';
  @override
  VerificationContext validateIntegrity(
    Insertable<PendingPoint> instance, {
    bool isInserting = false,
  }) {
    final context = VerificationContext();
    final data = instance.toColumns(true);
    if (data.containsKey('event_id')) {
      context.handle(
        _eventIdMeta,
        eventId.isAcceptableOrUnknown(data['event_id']!, _eventIdMeta),
      );
    } else if (isInserting) {
      context.missing(_eventIdMeta);
    }
    if (data.containsKey('recorded_at')) {
      context.handle(
        _recordedAtMeta,
        recordedAt.isAcceptableOrUnknown(data['recorded_at']!, _recordedAtMeta),
      );
    } else if (isInserting) {
      context.missing(_recordedAtMeta);
    }
    if (data.containsKey('lat')) {
      context.handle(
        _latMeta,
        lat.isAcceptableOrUnknown(data['lat']!, _latMeta),
      );
    } else if (isInserting) {
      context.missing(_latMeta);
    }
    if (data.containsKey('lon')) {
      context.handle(
        _lonMeta,
        lon.isAcceptableOrUnknown(data['lon']!, _lonMeta),
      );
    } else if (isInserting) {
      context.missing(_lonMeta);
    }
    if (data.containsKey('accuracy_m')) {
      context.handle(
        _accuracyMMeta,
        accuracyM.isAcceptableOrUnknown(data['accuracy_m']!, _accuracyMMeta),
      );
    }
    if (data.containsKey('speed_kmh')) {
      context.handle(
        _speedKmhMeta,
        speedKmh.isAcceptableOrUnknown(data['speed_kmh']!, _speedKmhMeta),
      );
    }
    if (data.containsKey('heading_deg')) {
      context.handle(
        _headingDegMeta,
        headingDeg.isAcceptableOrUnknown(data['heading_deg']!, _headingDegMeta),
      );
    }
    if (data.containsKey('battery_pct')) {
      context.handle(
        _batteryPctMeta,
        batteryPct.isAcceptableOrUnknown(data['battery_pct']!, _batteryPctMeta),
      );
    }
    if (data.containsKey('status')) {
      context.handle(
        _statusMeta,
        status.isAcceptableOrUnknown(data['status']!, _statusMeta),
      );
    }
    if (data.containsKey('batch_id')) {
      context.handle(
        _batchIdMeta,
        batchId.isAcceptableOrUnknown(data['batch_id']!, _batchIdMeta),
      );
    }
    if (data.containsKey('attempts')) {
      context.handle(
        _attemptsMeta,
        attempts.isAcceptableOrUnknown(data['attempts']!, _attemptsMeta),
      );
    }
    if (data.containsKey('updated_at')) {
      context.handle(
        _updatedAtMeta,
        updatedAt.isAcceptableOrUnknown(data['updated_at']!, _updatedAtMeta),
      );
    } else if (isInserting) {
      context.missing(_updatedAtMeta);
    }
    return context;
  }

  @override
  Set<GeneratedColumn> get $primaryKey => {eventId};
  @override
  PendingPoint map(Map<String, dynamic> data, {String? tablePrefix}) {
    final effectivePrefix = tablePrefix != null ? '$tablePrefix.' : '';
    return PendingPoint(
      eventId: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}event_id'],
      )!,
      recordedAt: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}recorded_at'],
      )!,
      lat: attachedDatabase.typeMapping.read(
        DriftSqlType.double,
        data['${effectivePrefix}lat'],
      )!,
      lon: attachedDatabase.typeMapping.read(
        DriftSqlType.double,
        data['${effectivePrefix}lon'],
      )!,
      accuracyM: attachedDatabase.typeMapping.read(
        DriftSqlType.double,
        data['${effectivePrefix}accuracy_m'],
      ),
      speedKmh: attachedDatabase.typeMapping.read(
        DriftSqlType.double,
        data['${effectivePrefix}speed_kmh'],
      ),
      headingDeg: attachedDatabase.typeMapping.read(
        DriftSqlType.double,
        data['${effectivePrefix}heading_deg'],
      ),
      batteryPct: attachedDatabase.typeMapping.read(
        DriftSqlType.int,
        data['${effectivePrefix}battery_pct'],
      ),
      status: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}status'],
      )!,
      batchId: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}batch_id'],
      ),
      attempts: attachedDatabase.typeMapping.read(
        DriftSqlType.int,
        data['${effectivePrefix}attempts'],
      )!,
      updatedAt: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}updated_at'],
      )!,
    );
  }

  @override
  $PendingPointsTable createAlias(String alias) {
    return $PendingPointsTable(attachedDatabase, alias);
  }
}

class PendingPoint extends DataClass implements Insertable<PendingPoint> {
  final String eventId;
  final String recordedAt;
  final double lat;
  final double lon;
  final double? accuracyM;
  final double? speedKmh;
  final double? headingDeg;
  final int? batteryPct;
  final String status;
  final String? batchId;
  final int attempts;
  final String updatedAt;
  const PendingPoint({
    required this.eventId,
    required this.recordedAt,
    required this.lat,
    required this.lon,
    this.accuracyM,
    this.speedKmh,
    this.headingDeg,
    this.batteryPct,
    required this.status,
    this.batchId,
    required this.attempts,
    required this.updatedAt,
  });
  @override
  Map<String, Expression> toColumns(bool nullToAbsent) {
    final map = <String, Expression>{};
    map['event_id'] = Variable<String>(eventId);
    map['recorded_at'] = Variable<String>(recordedAt);
    map['lat'] = Variable<double>(lat);
    map['lon'] = Variable<double>(lon);
    if (!nullToAbsent || accuracyM != null) {
      map['accuracy_m'] = Variable<double>(accuracyM);
    }
    if (!nullToAbsent || speedKmh != null) {
      map['speed_kmh'] = Variable<double>(speedKmh);
    }
    if (!nullToAbsent || headingDeg != null) {
      map['heading_deg'] = Variable<double>(headingDeg);
    }
    if (!nullToAbsent || batteryPct != null) {
      map['battery_pct'] = Variable<int>(batteryPct);
    }
    map['status'] = Variable<String>(status);
    if (!nullToAbsent || batchId != null) {
      map['batch_id'] = Variable<String>(batchId);
    }
    map['attempts'] = Variable<int>(attempts);
    map['updated_at'] = Variable<String>(updatedAt);
    return map;
  }

  PendingPointsCompanion toCompanion(bool nullToAbsent) {
    return PendingPointsCompanion(
      eventId: Value(eventId),
      recordedAt: Value(recordedAt),
      lat: Value(lat),
      lon: Value(lon),
      accuracyM: accuracyM == null && nullToAbsent
          ? const Value.absent()
          : Value(accuracyM),
      speedKmh: speedKmh == null && nullToAbsent
          ? const Value.absent()
          : Value(speedKmh),
      headingDeg: headingDeg == null && nullToAbsent
          ? const Value.absent()
          : Value(headingDeg),
      batteryPct: batteryPct == null && nullToAbsent
          ? const Value.absent()
          : Value(batteryPct),
      status: Value(status),
      batchId: batchId == null && nullToAbsent
          ? const Value.absent()
          : Value(batchId),
      attempts: Value(attempts),
      updatedAt: Value(updatedAt),
    );
  }

  factory PendingPoint.fromJson(
    Map<String, dynamic> json, {
    ValueSerializer? serializer,
  }) {
    serializer ??= driftRuntimeOptions.defaultSerializer;
    return PendingPoint(
      eventId: serializer.fromJson<String>(json['eventId']),
      recordedAt: serializer.fromJson<String>(json['recordedAt']),
      lat: serializer.fromJson<double>(json['lat']),
      lon: serializer.fromJson<double>(json['lon']),
      accuracyM: serializer.fromJson<double?>(json['accuracyM']),
      speedKmh: serializer.fromJson<double?>(json['speedKmh']),
      headingDeg: serializer.fromJson<double?>(json['headingDeg']),
      batteryPct: serializer.fromJson<int?>(json['batteryPct']),
      status: serializer.fromJson<String>(json['status']),
      batchId: serializer.fromJson<String?>(json['batchId']),
      attempts: serializer.fromJson<int>(json['attempts']),
      updatedAt: serializer.fromJson<String>(json['updatedAt']),
    );
  }
  @override
  Map<String, dynamic> toJson({ValueSerializer? serializer}) {
    serializer ??= driftRuntimeOptions.defaultSerializer;
    return <String, dynamic>{
      'eventId': serializer.toJson<String>(eventId),
      'recordedAt': serializer.toJson<String>(recordedAt),
      'lat': serializer.toJson<double>(lat),
      'lon': serializer.toJson<double>(lon),
      'accuracyM': serializer.toJson<double?>(accuracyM),
      'speedKmh': serializer.toJson<double?>(speedKmh),
      'headingDeg': serializer.toJson<double?>(headingDeg),
      'batteryPct': serializer.toJson<int?>(batteryPct),
      'status': serializer.toJson<String>(status),
      'batchId': serializer.toJson<String?>(batchId),
      'attempts': serializer.toJson<int>(attempts),
      'updatedAt': serializer.toJson<String>(updatedAt),
    };
  }

  PendingPoint copyWith({
    String? eventId,
    String? recordedAt,
    double? lat,
    double? lon,
    Value<double?> accuracyM = const Value.absent(),
    Value<double?> speedKmh = const Value.absent(),
    Value<double?> headingDeg = const Value.absent(),
    Value<int?> batteryPct = const Value.absent(),
    String? status,
    Value<String?> batchId = const Value.absent(),
    int? attempts,
    String? updatedAt,
  }) => PendingPoint(
    eventId: eventId ?? this.eventId,
    recordedAt: recordedAt ?? this.recordedAt,
    lat: lat ?? this.lat,
    lon: lon ?? this.lon,
    accuracyM: accuracyM.present ? accuracyM.value : this.accuracyM,
    speedKmh: speedKmh.present ? speedKmh.value : this.speedKmh,
    headingDeg: headingDeg.present ? headingDeg.value : this.headingDeg,
    batteryPct: batteryPct.present ? batteryPct.value : this.batteryPct,
    status: status ?? this.status,
    batchId: batchId.present ? batchId.value : this.batchId,
    attempts: attempts ?? this.attempts,
    updatedAt: updatedAt ?? this.updatedAt,
  );
  PendingPoint copyWithCompanion(PendingPointsCompanion data) {
    return PendingPoint(
      eventId: data.eventId.present ? data.eventId.value : this.eventId,
      recordedAt: data.recordedAt.present
          ? data.recordedAt.value
          : this.recordedAt,
      lat: data.lat.present ? data.lat.value : this.lat,
      lon: data.lon.present ? data.lon.value : this.lon,
      accuracyM: data.accuracyM.present ? data.accuracyM.value : this.accuracyM,
      speedKmh: data.speedKmh.present ? data.speedKmh.value : this.speedKmh,
      headingDeg: data.headingDeg.present
          ? data.headingDeg.value
          : this.headingDeg,
      batteryPct: data.batteryPct.present
          ? data.batteryPct.value
          : this.batteryPct,
      status: data.status.present ? data.status.value : this.status,
      batchId: data.batchId.present ? data.batchId.value : this.batchId,
      attempts: data.attempts.present ? data.attempts.value : this.attempts,
      updatedAt: data.updatedAt.present ? data.updatedAt.value : this.updatedAt,
    );
  }

  @override
  String toString() {
    return (StringBuffer('PendingPoint(')
          ..write('eventId: $eventId, ')
          ..write('recordedAt: $recordedAt, ')
          ..write('lat: $lat, ')
          ..write('lon: $lon, ')
          ..write('accuracyM: $accuracyM, ')
          ..write('speedKmh: $speedKmh, ')
          ..write('headingDeg: $headingDeg, ')
          ..write('batteryPct: $batteryPct, ')
          ..write('status: $status, ')
          ..write('batchId: $batchId, ')
          ..write('attempts: $attempts, ')
          ..write('updatedAt: $updatedAt')
          ..write(')'))
        .toString();
  }

  @override
  int get hashCode => Object.hash(
    eventId,
    recordedAt,
    lat,
    lon,
    accuracyM,
    speedKmh,
    headingDeg,
    batteryPct,
    status,
    batchId,
    attempts,
    updatedAt,
  );
  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      (other is PendingPoint &&
          other.eventId == this.eventId &&
          other.recordedAt == this.recordedAt &&
          other.lat == this.lat &&
          other.lon == this.lon &&
          other.accuracyM == this.accuracyM &&
          other.speedKmh == this.speedKmh &&
          other.headingDeg == this.headingDeg &&
          other.batteryPct == this.batteryPct &&
          other.status == this.status &&
          other.batchId == this.batchId &&
          other.attempts == this.attempts &&
          other.updatedAt == this.updatedAt);
}

class PendingPointsCompanion extends UpdateCompanion<PendingPoint> {
  final Value<String> eventId;
  final Value<String> recordedAt;
  final Value<double> lat;
  final Value<double> lon;
  final Value<double?> accuracyM;
  final Value<double?> speedKmh;
  final Value<double?> headingDeg;
  final Value<int?> batteryPct;
  final Value<String> status;
  final Value<String?> batchId;
  final Value<int> attempts;
  final Value<String> updatedAt;
  final Value<int> rowid;
  const PendingPointsCompanion({
    this.eventId = const Value.absent(),
    this.recordedAt = const Value.absent(),
    this.lat = const Value.absent(),
    this.lon = const Value.absent(),
    this.accuracyM = const Value.absent(),
    this.speedKmh = const Value.absent(),
    this.headingDeg = const Value.absent(),
    this.batteryPct = const Value.absent(),
    this.status = const Value.absent(),
    this.batchId = const Value.absent(),
    this.attempts = const Value.absent(),
    this.updatedAt = const Value.absent(),
    this.rowid = const Value.absent(),
  });
  PendingPointsCompanion.insert({
    required String eventId,
    required String recordedAt,
    required double lat,
    required double lon,
    this.accuracyM = const Value.absent(),
    this.speedKmh = const Value.absent(),
    this.headingDeg = const Value.absent(),
    this.batteryPct = const Value.absent(),
    this.status = const Value.absent(),
    this.batchId = const Value.absent(),
    this.attempts = const Value.absent(),
    required String updatedAt,
    this.rowid = const Value.absent(),
  }) : eventId = Value(eventId),
       recordedAt = Value(recordedAt),
       lat = Value(lat),
       lon = Value(lon),
       updatedAt = Value(updatedAt);
  static Insertable<PendingPoint> custom({
    Expression<String>? eventId,
    Expression<String>? recordedAt,
    Expression<double>? lat,
    Expression<double>? lon,
    Expression<double>? accuracyM,
    Expression<double>? speedKmh,
    Expression<double>? headingDeg,
    Expression<int>? batteryPct,
    Expression<String>? status,
    Expression<String>? batchId,
    Expression<int>? attempts,
    Expression<String>? updatedAt,
    Expression<int>? rowid,
  }) {
    return RawValuesInsertable({
      if (eventId != null) 'event_id': eventId,
      if (recordedAt != null) 'recorded_at': recordedAt,
      if (lat != null) 'lat': lat,
      if (lon != null) 'lon': lon,
      if (accuracyM != null) 'accuracy_m': accuracyM,
      if (speedKmh != null) 'speed_kmh': speedKmh,
      if (headingDeg != null) 'heading_deg': headingDeg,
      if (batteryPct != null) 'battery_pct': batteryPct,
      if (status != null) 'status': status,
      if (batchId != null) 'batch_id': batchId,
      if (attempts != null) 'attempts': attempts,
      if (updatedAt != null) 'updated_at': updatedAt,
      if (rowid != null) 'rowid': rowid,
    });
  }

  PendingPointsCompanion copyWith({
    Value<String>? eventId,
    Value<String>? recordedAt,
    Value<double>? lat,
    Value<double>? lon,
    Value<double?>? accuracyM,
    Value<double?>? speedKmh,
    Value<double?>? headingDeg,
    Value<int?>? batteryPct,
    Value<String>? status,
    Value<String?>? batchId,
    Value<int>? attempts,
    Value<String>? updatedAt,
    Value<int>? rowid,
  }) {
    return PendingPointsCompanion(
      eventId: eventId ?? this.eventId,
      recordedAt: recordedAt ?? this.recordedAt,
      lat: lat ?? this.lat,
      lon: lon ?? this.lon,
      accuracyM: accuracyM ?? this.accuracyM,
      speedKmh: speedKmh ?? this.speedKmh,
      headingDeg: headingDeg ?? this.headingDeg,
      batteryPct: batteryPct ?? this.batteryPct,
      status: status ?? this.status,
      batchId: batchId ?? this.batchId,
      attempts: attempts ?? this.attempts,
      updatedAt: updatedAt ?? this.updatedAt,
      rowid: rowid ?? this.rowid,
    );
  }

  @override
  Map<String, Expression> toColumns(bool nullToAbsent) {
    final map = <String, Expression>{};
    if (eventId.present) {
      map['event_id'] = Variable<String>(eventId.value);
    }
    if (recordedAt.present) {
      map['recorded_at'] = Variable<String>(recordedAt.value);
    }
    if (lat.present) {
      map['lat'] = Variable<double>(lat.value);
    }
    if (lon.present) {
      map['lon'] = Variable<double>(lon.value);
    }
    if (accuracyM.present) {
      map['accuracy_m'] = Variable<double>(accuracyM.value);
    }
    if (speedKmh.present) {
      map['speed_kmh'] = Variable<double>(speedKmh.value);
    }
    if (headingDeg.present) {
      map['heading_deg'] = Variable<double>(headingDeg.value);
    }
    if (batteryPct.present) {
      map['battery_pct'] = Variable<int>(batteryPct.value);
    }
    if (status.present) {
      map['status'] = Variable<String>(status.value);
    }
    if (batchId.present) {
      map['batch_id'] = Variable<String>(batchId.value);
    }
    if (attempts.present) {
      map['attempts'] = Variable<int>(attempts.value);
    }
    if (updatedAt.present) {
      map['updated_at'] = Variable<String>(updatedAt.value);
    }
    if (rowid.present) {
      map['rowid'] = Variable<int>(rowid.value);
    }
    return map;
  }

  @override
  String toString() {
    return (StringBuffer('PendingPointsCompanion(')
          ..write('eventId: $eventId, ')
          ..write('recordedAt: $recordedAt, ')
          ..write('lat: $lat, ')
          ..write('lon: $lon, ')
          ..write('accuracyM: $accuracyM, ')
          ..write('speedKmh: $speedKmh, ')
          ..write('headingDeg: $headingDeg, ')
          ..write('batteryPct: $batteryPct, ')
          ..write('status: $status, ')
          ..write('batchId: $batchId, ')
          ..write('attempts: $attempts, ')
          ..write('updatedAt: $updatedAt, ')
          ..write('rowid: $rowid')
          ..write(')'))
        .toString();
  }
}

class $SyncStatusTable extends SyncStatus
    with TableInfo<$SyncStatusTable, SyncStatusData> {
  @override
  final GeneratedDatabase attachedDatabase;
  final String? _alias;
  $SyncStatusTable(this.attachedDatabase, [this._alias]);
  static const VerificationMeta _idMeta = const VerificationMeta('id');
  @override
  late final GeneratedColumn<int> id = GeneratedColumn<int>(
    'id',
    aliasedName,
    false,
    type: DriftSqlType.int,
    requiredDuringInsert: false,
  );
  static const VerificationMeta _lastSuccessAtMeta = const VerificationMeta(
    'lastSuccessAt',
  );
  @override
  late final GeneratedColumn<String> lastSuccessAt = GeneratedColumn<String>(
    'last_success_at',
    aliasedName,
    false,
    type: DriftSqlType.string,
    requiredDuringInsert: true,
  );
  @override
  List<GeneratedColumn> get $columns => [id, lastSuccessAt];
  @override
  String get aliasedName => _alias ?? actualTableName;
  @override
  String get actualTableName => $name;
  static const String $name = 'sync_status';
  @override
  VerificationContext validateIntegrity(
    Insertable<SyncStatusData> instance, {
    bool isInserting = false,
  }) {
    final context = VerificationContext();
    final data = instance.toColumns(true);
    if (data.containsKey('id')) {
      context.handle(_idMeta, id.isAcceptableOrUnknown(data['id']!, _idMeta));
    }
    if (data.containsKey('last_success_at')) {
      context.handle(
        _lastSuccessAtMeta,
        lastSuccessAt.isAcceptableOrUnknown(
          data['last_success_at']!,
          _lastSuccessAtMeta,
        ),
      );
    } else if (isInserting) {
      context.missing(_lastSuccessAtMeta);
    }
    return context;
  }

  @override
  Set<GeneratedColumn> get $primaryKey => {id};
  @override
  SyncStatusData map(Map<String, dynamic> data, {String? tablePrefix}) {
    final effectivePrefix = tablePrefix != null ? '$tablePrefix.' : '';
    return SyncStatusData(
      id: attachedDatabase.typeMapping.read(
        DriftSqlType.int,
        data['${effectivePrefix}id'],
      )!,
      lastSuccessAt: attachedDatabase.typeMapping.read(
        DriftSqlType.string,
        data['${effectivePrefix}last_success_at'],
      )!,
    );
  }

  @override
  $SyncStatusTable createAlias(String alias) {
    return $SyncStatusTable(attachedDatabase, alias);
  }
}

class SyncStatusData extends DataClass implements Insertable<SyncStatusData> {
  final int id;
  final String lastSuccessAt;
  const SyncStatusData({required this.id, required this.lastSuccessAt});
  @override
  Map<String, Expression> toColumns(bool nullToAbsent) {
    final map = <String, Expression>{};
    map['id'] = Variable<int>(id);
    map['last_success_at'] = Variable<String>(lastSuccessAt);
    return map;
  }

  SyncStatusCompanion toCompanion(bool nullToAbsent) {
    return SyncStatusCompanion(
      id: Value(id),
      lastSuccessAt: Value(lastSuccessAt),
    );
  }

  factory SyncStatusData.fromJson(
    Map<String, dynamic> json, {
    ValueSerializer? serializer,
  }) {
    serializer ??= driftRuntimeOptions.defaultSerializer;
    return SyncStatusData(
      id: serializer.fromJson<int>(json['id']),
      lastSuccessAt: serializer.fromJson<String>(json['lastSuccessAt']),
    );
  }
  @override
  Map<String, dynamic> toJson({ValueSerializer? serializer}) {
    serializer ??= driftRuntimeOptions.defaultSerializer;
    return <String, dynamic>{
      'id': serializer.toJson<int>(id),
      'lastSuccessAt': serializer.toJson<String>(lastSuccessAt),
    };
  }

  SyncStatusData copyWith({int? id, String? lastSuccessAt}) => SyncStatusData(
    id: id ?? this.id,
    lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
  );
  SyncStatusData copyWithCompanion(SyncStatusCompanion data) {
    return SyncStatusData(
      id: data.id.present ? data.id.value : this.id,
      lastSuccessAt: data.lastSuccessAt.present
          ? data.lastSuccessAt.value
          : this.lastSuccessAt,
    );
  }

  @override
  String toString() {
    return (StringBuffer('SyncStatusData(')
          ..write('id: $id, ')
          ..write('lastSuccessAt: $lastSuccessAt')
          ..write(')'))
        .toString();
  }

  @override
  int get hashCode => Object.hash(id, lastSuccessAt);
  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      (other is SyncStatusData &&
          other.id == this.id &&
          other.lastSuccessAt == this.lastSuccessAt);
}

class SyncStatusCompanion extends UpdateCompanion<SyncStatusData> {
  final Value<int> id;
  final Value<String> lastSuccessAt;
  const SyncStatusCompanion({
    this.id = const Value.absent(),
    this.lastSuccessAt = const Value.absent(),
  });
  SyncStatusCompanion.insert({
    this.id = const Value.absent(),
    required String lastSuccessAt,
  }) : lastSuccessAt = Value(lastSuccessAt);
  static Insertable<SyncStatusData> custom({
    Expression<int>? id,
    Expression<String>? lastSuccessAt,
  }) {
    return RawValuesInsertable({
      if (id != null) 'id': id,
      if (lastSuccessAt != null) 'last_success_at': lastSuccessAt,
    });
  }

  SyncStatusCompanion copyWith({Value<int>? id, Value<String>? lastSuccessAt}) {
    return SyncStatusCompanion(
      id: id ?? this.id,
      lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
    );
  }

  @override
  Map<String, Expression> toColumns(bool nullToAbsent) {
    final map = <String, Expression>{};
    if (id.present) {
      map['id'] = Variable<int>(id.value);
    }
    if (lastSuccessAt.present) {
      map['last_success_at'] = Variable<String>(lastSuccessAt.value);
    }
    return map;
  }

  @override
  String toString() {
    return (StringBuffer('SyncStatusCompanion(')
          ..write('id: $id, ')
          ..write('lastSuccessAt: $lastSuccessAt')
          ..write(')'))
        .toString();
  }
}

abstract class _$AppDatabase extends GeneratedDatabase {
  _$AppDatabase(QueryExecutor e) : super(e);
  $AppDatabaseManager get managers => $AppDatabaseManager(this);
  late final $PendingPointsTable pendingPoints = $PendingPointsTable(this);
  late final $SyncStatusTable syncStatus = $SyncStatusTable(this);
  late final Index pendingByStatusTime = Index(
    'pending_by_status_time',
    'CREATE INDEX pending_by_status_time ON pending_points (status, recorded_at)',
  );
  @override
  Iterable<TableInfo<Table, Object?>> get allTables =>
      allSchemaEntities.whereType<TableInfo<Table, Object?>>();
  @override
  List<DatabaseSchemaEntity> get allSchemaEntities => [
    pendingPoints,
    syncStatus,
    pendingByStatusTime,
  ];
}

typedef $$PendingPointsTableCreateCompanionBuilder =
    PendingPointsCompanion Function({
      required String eventId,
      required String recordedAt,
      required double lat,
      required double lon,
      Value<double?> accuracyM,
      Value<double?> speedKmh,
      Value<double?> headingDeg,
      Value<int?> batteryPct,
      Value<String> status,
      Value<String?> batchId,
      Value<int> attempts,
      required String updatedAt,
      Value<int> rowid,
    });
typedef $$PendingPointsTableUpdateCompanionBuilder =
    PendingPointsCompanion Function({
      Value<String> eventId,
      Value<String> recordedAt,
      Value<double> lat,
      Value<double> lon,
      Value<double?> accuracyM,
      Value<double?> speedKmh,
      Value<double?> headingDeg,
      Value<int?> batteryPct,
      Value<String> status,
      Value<String?> batchId,
      Value<int> attempts,
      Value<String> updatedAt,
      Value<int> rowid,
    });

class $$PendingPointsTableFilterComposer
    extends Composer<_$AppDatabase, $PendingPointsTable> {
  $$PendingPointsTableFilterComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  ColumnFilters<String> get eventId => $composableBuilder(
    column: $table.eventId,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<String> get recordedAt => $composableBuilder(
    column: $table.recordedAt,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<double> get lat => $composableBuilder(
    column: $table.lat,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<double> get lon => $composableBuilder(
    column: $table.lon,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<double> get accuracyM => $composableBuilder(
    column: $table.accuracyM,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<double> get speedKmh => $composableBuilder(
    column: $table.speedKmh,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<double> get headingDeg => $composableBuilder(
    column: $table.headingDeg,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<int> get batteryPct => $composableBuilder(
    column: $table.batteryPct,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<String> get status => $composableBuilder(
    column: $table.status,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<String> get batchId => $composableBuilder(
    column: $table.batchId,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<int> get attempts => $composableBuilder(
    column: $table.attempts,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<String> get updatedAt => $composableBuilder(
    column: $table.updatedAt,
    builder: (column) => ColumnFilters(column),
  );
}

class $$PendingPointsTableOrderingComposer
    extends Composer<_$AppDatabase, $PendingPointsTable> {
  $$PendingPointsTableOrderingComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  ColumnOrderings<String> get eventId => $composableBuilder(
    column: $table.eventId,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<String> get recordedAt => $composableBuilder(
    column: $table.recordedAt,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<double> get lat => $composableBuilder(
    column: $table.lat,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<double> get lon => $composableBuilder(
    column: $table.lon,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<double> get accuracyM => $composableBuilder(
    column: $table.accuracyM,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<double> get speedKmh => $composableBuilder(
    column: $table.speedKmh,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<double> get headingDeg => $composableBuilder(
    column: $table.headingDeg,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<int> get batteryPct => $composableBuilder(
    column: $table.batteryPct,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<String> get status => $composableBuilder(
    column: $table.status,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<String> get batchId => $composableBuilder(
    column: $table.batchId,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<int> get attempts => $composableBuilder(
    column: $table.attempts,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<String> get updatedAt => $composableBuilder(
    column: $table.updatedAt,
    builder: (column) => ColumnOrderings(column),
  );
}

class $$PendingPointsTableAnnotationComposer
    extends Composer<_$AppDatabase, $PendingPointsTable> {
  $$PendingPointsTableAnnotationComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  GeneratedColumn<String> get eventId =>
      $composableBuilder(column: $table.eventId, builder: (column) => column);

  GeneratedColumn<String> get recordedAt => $composableBuilder(
    column: $table.recordedAt,
    builder: (column) => column,
  );

  GeneratedColumn<double> get lat =>
      $composableBuilder(column: $table.lat, builder: (column) => column);

  GeneratedColumn<double> get lon =>
      $composableBuilder(column: $table.lon, builder: (column) => column);

  GeneratedColumn<double> get accuracyM =>
      $composableBuilder(column: $table.accuracyM, builder: (column) => column);

  GeneratedColumn<double> get speedKmh =>
      $composableBuilder(column: $table.speedKmh, builder: (column) => column);

  GeneratedColumn<double> get headingDeg => $composableBuilder(
    column: $table.headingDeg,
    builder: (column) => column,
  );

  GeneratedColumn<int> get batteryPct => $composableBuilder(
    column: $table.batteryPct,
    builder: (column) => column,
  );

  GeneratedColumn<String> get status =>
      $composableBuilder(column: $table.status, builder: (column) => column);

  GeneratedColumn<String> get batchId =>
      $composableBuilder(column: $table.batchId, builder: (column) => column);

  GeneratedColumn<int> get attempts =>
      $composableBuilder(column: $table.attempts, builder: (column) => column);

  GeneratedColumn<String> get updatedAt =>
      $composableBuilder(column: $table.updatedAt, builder: (column) => column);
}

class $$PendingPointsTableTableManager
    extends
        RootTableManager<
          _$AppDatabase,
          $PendingPointsTable,
          PendingPoint,
          $$PendingPointsTableFilterComposer,
          $$PendingPointsTableOrderingComposer,
          $$PendingPointsTableAnnotationComposer,
          $$PendingPointsTableCreateCompanionBuilder,
          $$PendingPointsTableUpdateCompanionBuilder,
          (
            PendingPoint,
            BaseReferences<_$AppDatabase, $PendingPointsTable, PendingPoint>,
          ),
          PendingPoint,
          PrefetchHooks Function()
        > {
  $$PendingPointsTableTableManager(_$AppDatabase db, $PendingPointsTable table)
    : super(
        TableManagerState(
          db: db,
          table: table,
          createFilteringComposer: () =>
              $$PendingPointsTableFilterComposer($db: db, $table: table),
          createOrderingComposer: () =>
              $$PendingPointsTableOrderingComposer($db: db, $table: table),
          createComputedFieldComposer: () =>
              $$PendingPointsTableAnnotationComposer($db: db, $table: table),
          updateCompanionCallback:
              ({
                Value<String> eventId = const Value.absent(),
                Value<String> recordedAt = const Value.absent(),
                Value<double> lat = const Value.absent(),
                Value<double> lon = const Value.absent(),
                Value<double?> accuracyM = const Value.absent(),
                Value<double?> speedKmh = const Value.absent(),
                Value<double?> headingDeg = const Value.absent(),
                Value<int?> batteryPct = const Value.absent(),
                Value<String> status = const Value.absent(),
                Value<String?> batchId = const Value.absent(),
                Value<int> attempts = const Value.absent(),
                Value<String> updatedAt = const Value.absent(),
                Value<int> rowid = const Value.absent(),
              }) => PendingPointsCompanion(
                eventId: eventId,
                recordedAt: recordedAt,
                lat: lat,
                lon: lon,
                accuracyM: accuracyM,
                speedKmh: speedKmh,
                headingDeg: headingDeg,
                batteryPct: batteryPct,
                status: status,
                batchId: batchId,
                attempts: attempts,
                updatedAt: updatedAt,
                rowid: rowid,
              ),
          createCompanionCallback:
              ({
                required String eventId,
                required String recordedAt,
                required double lat,
                required double lon,
                Value<double?> accuracyM = const Value.absent(),
                Value<double?> speedKmh = const Value.absent(),
                Value<double?> headingDeg = const Value.absent(),
                Value<int?> batteryPct = const Value.absent(),
                Value<String> status = const Value.absent(),
                Value<String?> batchId = const Value.absent(),
                Value<int> attempts = const Value.absent(),
                required String updatedAt,
                Value<int> rowid = const Value.absent(),
              }) => PendingPointsCompanion.insert(
                eventId: eventId,
                recordedAt: recordedAt,
                lat: lat,
                lon: lon,
                accuracyM: accuracyM,
                speedKmh: speedKmh,
                headingDeg: headingDeg,
                batteryPct: batteryPct,
                status: status,
                batchId: batchId,
                attempts: attempts,
                updatedAt: updatedAt,
                rowid: rowid,
              ),
          withReferenceMapper: (p0) => p0
              .map(
                (e) => (
                  e.readTable<$PendingPointsTable, PendingPoint>(table),
                  BaseReferences<
                    _$AppDatabase,
                    $PendingPointsTable,
                    PendingPoint
                  >(db, table, e),
                ),
              )
              .toList(),
          prefetchHooksCallback: null,
        ),
      );
}

typedef $$PendingPointsTableProcessedTableManager =
    ProcessedTableManager<
      _$AppDatabase,
      $PendingPointsTable,
      PendingPoint,
      $$PendingPointsTableFilterComposer,
      $$PendingPointsTableOrderingComposer,
      $$PendingPointsTableAnnotationComposer,
      $$PendingPointsTableCreateCompanionBuilder,
      $$PendingPointsTableUpdateCompanionBuilder,
      (
        PendingPoint,
        BaseReferences<_$AppDatabase, $PendingPointsTable, PendingPoint>,
      ),
      PendingPoint,
      PrefetchHooks Function()
    >;
typedef $$SyncStatusTableCreateCompanionBuilder = SyncStatusCompanion Function({
  Value<int> id,
  required String lastSuccessAt,
});
typedef $$SyncStatusTableUpdateCompanionBuilder = SyncStatusCompanion Function({
  Value<int> id,
  Value<String> lastSuccessAt,
});

class $$SyncStatusTableFilterComposer
    extends Composer<_$AppDatabase, $SyncStatusTable> {
  $$SyncStatusTableFilterComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  ColumnFilters<int> get id => $composableBuilder(
    column: $table.id,
    builder: (column) => ColumnFilters(column),
  );

  ColumnFilters<String> get lastSuccessAt => $composableBuilder(
    column: $table.lastSuccessAt,
    builder: (column) => ColumnFilters(column),
  );
}

class $$SyncStatusTableOrderingComposer
    extends Composer<_$AppDatabase, $SyncStatusTable> {
  $$SyncStatusTableOrderingComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  ColumnOrderings<int> get id => $composableBuilder(
    column: $table.id,
    builder: (column) => ColumnOrderings(column),
  );

  ColumnOrderings<String> get lastSuccessAt => $composableBuilder(
    column: $table.lastSuccessAt,
    builder: (column) => ColumnOrderings(column),
  );
}

class $$SyncStatusTableAnnotationComposer
    extends Composer<_$AppDatabase, $SyncStatusTable> {
  $$SyncStatusTableAnnotationComposer({
    required super.$db,
    required super.$table,
    super.joinBuilder,
    super.$addJoinBuilderToRootComposer,
    super.$removeJoinBuilderFromRootComposer,
  });
  GeneratedColumn<int> get id =>
      $composableBuilder(column: $table.id, builder: (column) => column);

  GeneratedColumn<String> get lastSuccessAt => $composableBuilder(
    column: $table.lastSuccessAt,
    builder: (column) => column,
  );
}

class $$SyncStatusTableTableManager
    extends
        RootTableManager<
          _$AppDatabase,
          $SyncStatusTable,
          SyncStatusData,
          $$SyncStatusTableFilterComposer,
          $$SyncStatusTableOrderingComposer,
          $$SyncStatusTableAnnotationComposer,
          $$SyncStatusTableCreateCompanionBuilder,
          $$SyncStatusTableUpdateCompanionBuilder,
          (
            SyncStatusData,
            BaseReferences<_$AppDatabase, $SyncStatusTable, SyncStatusData>,
          ),
          SyncStatusData,
          PrefetchHooks Function()
        > {
  $$SyncStatusTableTableManager(_$AppDatabase db, $SyncStatusTable table)
    : super(
        TableManagerState(
          db: db,
          table: table,
          createFilteringComposer: () =>
              $$SyncStatusTableFilterComposer($db: db, $table: table),
          createOrderingComposer: () =>
              $$SyncStatusTableOrderingComposer($db: db, $table: table),
          createComputedFieldComposer: () =>
              $$SyncStatusTableAnnotationComposer($db: db, $table: table),
          updateCompanionCallback: ({
            Value<int> id = const Value.absent(),
            Value<String> lastSuccessAt = const Value.absent(),
          }) => SyncStatusCompanion(id: id, lastSuccessAt: lastSuccessAt),
          createCompanionCallback:
              ({
                Value<int> id = const Value.absent(),
                required String lastSuccessAt,
              }) => SyncStatusCompanion.insert(
                id: id,
                lastSuccessAt: lastSuccessAt,
              ),
          withReferenceMapper: (p0) => p0
              .map(
                (e) => (
                  e.readTable<$SyncStatusTable, SyncStatusData>(table),
                  BaseReferences<
                    _$AppDatabase,
                    $SyncStatusTable,
                    SyncStatusData
                  >(db, table, e),
                ),
              )
              .toList(),
          prefetchHooksCallback: null,
        ),
      );
}

typedef $$SyncStatusTableProcessedTableManager =
    ProcessedTableManager<
      _$AppDatabase,
      $SyncStatusTable,
      SyncStatusData,
      $$SyncStatusTableFilterComposer,
      $$SyncStatusTableOrderingComposer,
      $$SyncStatusTableAnnotationComposer,
      $$SyncStatusTableCreateCompanionBuilder,
      $$SyncStatusTableUpdateCompanionBuilder,
      (
        SyncStatusData,
        BaseReferences<_$AppDatabase, $SyncStatusTable, SyncStatusData>,
      ),
      SyncStatusData,
      PrefetchHooks Function()
    >;

class $AppDatabaseManager {
  final _$AppDatabase _db;
  $AppDatabaseManager(this._db);
  $$PendingPointsTableTableManager get pendingPoints =>
      $$PendingPointsTableTableManager(_db, _db.pendingPoints);
  $$SyncStatusTableTableManager get syncStatus =>
      $$SyncStatusTableTableManager(_db, _db.syncStatus);
}
