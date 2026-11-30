import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// The iOS project's App Store settings (#918). Builds run on Codemagic, so
/// these file checks are the guard between them.
void main() {
  // Windows checkouts may turn line endings into CRLF.
  String read(String path) => File(path).readAsStringSync().replaceAll('\r\n', '\n');

  test('the app is MAYOS, iPhone only, with a valid bundle id and iOS 15', () {
    final String project = read('ios/Runner.xcodeproj/project.pbxproj');
    expect(project, contains('PRODUCT_BUNDLE_IDENTIFIER = com.mayos.mayosMobile;'));
    expect(project, isNot(contains('mayos_mobile;')), reason: 'Apple bundle ids cannot contain _');
    expect(project, isNot(contains('TARGETED_DEVICE_FAMILY = "1,2"')));
    expect(project, contains('TARGETED_DEVICE_FAMILY = 1;'));
    expect(project, contains('IPHONEOS_DEPLOYMENT_TARGET = 15.0;'));
    final String info = read('ios/Runner/Info.plist');
    expect(info, contains('<key>CFBundleDisplayName</key>\n\t<string>MAYOS</string>'));
  });

  test('permission texts and export compliance are declared, in English and Arabic', () {
    final String info = read('ios/Runner/Info.plist');
    for (final String key in <String>['NSCameraUsageDescription', 'NSPhotoLibraryUsageDescription']) {
      expect(info, contains('<key>$key</key>'));
      expect(read('ios/Runner/en.lproj/InfoPlist.strings'), contains('"$key"'));
      expect(read('ios/Runner/ar.lproj/InfoPlist.strings'), contains('"$key"'));
    }
    expect(info, contains('<key>ITSAppUsesNonExemptEncryption</key>\n\t<false/>'));
    expect(info, contains('<string>ar</string>'));
    expect(read('ios/Runner.xcodeproj/project.pbxproj'), contains('ar.lproj/InfoPlist.strings'));
  });

  test('the privacy manifest ships in the app and declares no tracking', () {
    final String manifest = read('ios/Runner/PrivacyInfo.xcprivacy');
    expect(manifest, contains('<key>NSPrivacyTracking</key>\n\t<false/>'));
    expect(manifest, isNot(contains('NSPrivacyCollectedDataTypeTracking</key>\n\t\t\t<true/>')));
    for (final String type in <String>['Health', 'Fitness', 'EmailAddress', 'CrashData', 'ProductInteraction']) {
      expect(manifest, contains('NSPrivacyCollectedDataType$type'));
    }
    expect(read('ios/Runner.xcodeproj/project.pbxproj'), contains('PrivacyInfo.xcprivacy in Resources'));
  });

  test('Sign in with Apple is entitled for every Runner build (#919)', () {
    expect(read('ios/Runner/Runner.entitlements'), contains('com.apple.developer.applesignin'));
    expect('CODE_SIGN_ENTITLEMENTS = Runner/Runner.entitlements;'.allMatches(
        read('ios/Runner.xcodeproj/project.pbxproj')), hasLength(3));
  });

  test('Google sign-in is set up for the iOS bundle (#920)', () {
    // The "MAYOS iOS" OAuth client in Google Cloud project mayos1. A client
    // id is public; Firebase's GoogleService-Info.plist (which also names it)
    // carries an API key, so it is provided at build time, never committed.
    const String clientId = '861223163331-v8rrum42m3e08frimes8q0u4p6lj3ra3';
    final String info = read('ios/Runner/Info.plist');
    expect(info, contains('<key>GIDClientID</key>\n\t<string>$clientId.apps.googleusercontent.com</string>'));
    expect(info, contains('<string>com.googleusercontent.apps.$clientId</string>'));
    expect(read('ios/Runner.xcodeproj/project.pbxproj'), contains('GoogleService-Info.plist in Resources'));
    expect(read('../.gitignore'), contains('mobile/ios/Runner/GoogleService-Info.plist'));
  });

  test('universal links cover the API host (#922)', () {
    expect(read('ios/Runner/Runner.entitlements'), contains('applinks:api.mayos.online'));
  });

  test('the icon is one opaque 1024 px image, as Apple asks', () {
    final String contents = read('ios/Runner/Assets.xcassets/AppIcon.appiconset/Contents.json');
    expect(contents, contains('"size": "1024x1024"'));
    final List<int> png = File('ios/Runner/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png').readAsBytesSync();
    // IHDR colour type 2 is RGB: no alpha channel.
    expect(png[25], 2);
  });
}
