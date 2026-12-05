import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Guards the device-security controls M2 and M3 and the foreground-only
/// location rule by reading the platform files (`flutter test` runs from
/// apps/mobile).
void main() {
  // A missing file reads as empty so the assertions below fail clearly.
  String read(String path) {
    final file = File(path);
    return file.existsSync() ? file.readAsStringSync() : '';
  }

  final manifest = read('android/app/src/main/AndroidManifest.xml');
  final devNetwork = read(
    'android/app/src/dev/res/xml/network_security_config.xml',
  );
  final prodNetwork = read(
    'android/app/src/prod/res/xml/network_security_config.xml',
  );

  test('backups are disabled (M3)', () {
    expect(manifest, contains('android:allowBackup="false"'));
  });

  test('only foreground location is requested', () {
    expect(manifest, contains('android.permission.ACCESS_FINE_LOCATION'));
    expect(manifest, contains('android.permission.ACCESS_COARSE_LOCATION'));
    expect(manifest, isNot(contains('ACCESS_BACKGROUND_LOCATION')));
  });

  test('the app can reach the network in every build type', () {
    expect(manifest, contains('android.permission.INTERNET'));
  });

  test('both flavors use a network security config', () {
    expect(
      manifest,
      contains('android:networkSecurityConfig="@xml/network_security_config"'),
    );
  });

  test('prod never allows cleartext traffic (M2)', () {
    expect(prodNetwork, contains('cleartextTrafficPermitted="false"'));
    expect(prodNetwork, isNot(contains('cleartextTrafficPermitted="true"')));
  });

  test('dev allows cleartext only towards the emulator host (M2)', () {
    expect(devNetwork, contains('<domain includeSubdomains="false">10.0.2.2'));
    final allowed = RegExp('cleartextTrafficPermitted="true"')
        .allMatches(devNetwork);
    expect(allowed, hasLength(1));
    expect(
      devNetwork,
      matches(
        RegExp(
          r'<base-config[^>]*cleartextTrafficPermitted="false"',
          dotAll: true,
        ),
      ),
    );
  });

  test('iOS allows only local networking and explains the location use', () {
    final plist = read('ios/Runner/Info.plist');
    expect(plist, contains('NSAllowsLocalNetworking'));
    expect(plist, isNot(contains('NSAllowsArbitraryLoads')));
    expect(plist, contains('NSLocationWhenInUseUsageDescription'));
    expect(
      plist,
      isNot(contains('NSLocationAlwaysAndWhenInUseUsageDescription')),
    );
  });
}
