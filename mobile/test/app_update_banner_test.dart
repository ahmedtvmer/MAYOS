import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_update_required.dart';
import 'package:mayos_mobile/src/core/display_language/catalog.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/external_url_launcher.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/shared/app_update_banner.dart';
import 'package:mayos_mobile/src/features/shared/app_update_required_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/auth_harness.dart';
import 'support/fake_mayos_api.dart';

const String _store = 'https://play.example.test/mayos';

AppVersionPolicy _policy({int min = 0, int latest = 0}) =>
    AppVersionPolicy.tryParse(min, _store, latestBuild: latest)!;

AppUpdateAvailableController _controller(int? build, UpdateBannerStore store) =>
    AppUpdateAvailableController(androidBuildNumber: () => build, store: store);

void main() {
  group('update banner state (#1020)', () {
    test('shows when a newer build is out and this one is still allowed',
        () async {
      final AppUpdateAvailableController controller =
          _controller(12, InMemoryUpdateBannerStore());
      await controller.consider(_policy(min: 11, latest: 13));
      expect(controller.state?.latestBuild, 13);
    });

    test('hidden when current, on web, or below the minimum', () async {
      for (final (int? build, AppVersionPolicy policy) in <(int?, AppVersionPolicy)>[
        (13, _policy(min: 11, latest: 13)),
        (14, _policy(min: 11, latest: 13)),
        (null, _policy(min: 11, latest: 13)),
        (9, _policy(min: 11, latest: 13)),
        (12, _policy(min: 0, latest: 0)),
      ]) {
        final AppUpdateAvailableController controller =
            _controller(build, InMemoryUpdateBannerStore());
        await controller.consider(policy);
        expect(controller.state, isNull, reason: 'build $build');
      }
    });

    test('a dismissal hides it until the next released build', () async {
      final InMemoryUpdateBannerStore store = InMemoryUpdateBannerStore();
      final AppUpdateAvailableController controller = _controller(12, store);
      await controller.consider(_policy(min: 11, latest: 13));
      await controller.dismiss();
      expect(controller.state, isNull);
      expect(store.value, 13);

      final AppUpdateAvailableController again = _controller(12, store);
      await again.consider(_policy(min: 11, latest: 13));
      expect(again.state, isNull);
      await again.consider(_policy(min: 11, latest: 14));
      expect(again.state?.latestBuild, 14);
    });

    test('a policy without latest_build means no banner', () {
      final AppVersionPolicy? old = AppVersionPolicy.tryParse(9, _store);
      expect(old?.latestBuild, 0);
      expect(
        AppVersionPolicy.tryParse(9, _store, latestBuild: 'x')?.latestBuild,
        0,
      );
    });
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('banner opens the store and hides in $language', (tester) async {
      final List<String> opened = <String>[];
      final InMemoryUpdateBannerStore store = InMemoryUpdateBannerStore();
      final ProviderContainer container = ProviderContainer(
        overrides: <Override>[
          androidBuildNumberProvider.overrideWithValue(12),
          updateBannerStoreProvider.overrideWithValue(store),
          externalUrlLauncherProvider.overrideWithValue((String url) async {
            opened.add(url);
            return true;
          }),
          displayLanguageStoreProvider.overrideWithValue(
              InMemoryDisplayLanguageStore()..value = language),
          systemDisplayLanguageProvider.overrideWithValue(language),
        ],
      );
      addTearDown(container.dispose);
      await container
          .read(appUpdateAvailableProvider.notifier)
          .consider(_policy(min: 11, latest: 13));

      await tester.pumpWidget(UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          locale: Locale(language),
          home: Directionality(
            textDirection:
                language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
            child: const Scaffold(body: AppUpdateBanner()),
          ),
        ),
      ));
      await tester.pump();

      final MayosCopy copy = MayosCopy(language);
      expect(find.text(copy.updateAvailableBanner), findsOneWidget);
      await tester.tap(find.byKey(AppUpdateBanner.updateKey));
      await tester.pump();
      expect(opened, <String>[_store]);

      await tester.tap(find.byKey(AppUpdateBanner.hideKey));
      await tester.pump();
      expect(find.byKey(AppUpdateBanner.bannerKey), findsNothing);
      expect(store.value, 13);
    });
  }

  testWidgets('launch policy feeds the banner; the blocking screen still wins',
      (tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..appMinBuild = 11
      ..appLatestBuild = 13;
    late ProviderContainer container;
    await tester.pumpWidget(authApp(
      fake,
      InMemoryTokenStore(),
      extraOverrides: <Override>[
        androidBuildNumberProvider.overrideWithValue(12),
      ],
    ));
    container = ProviderScope.containerOf(
        tester.element(find.byType(Navigator).first));
    for (int i = 0;
        i < 50 && container.read(appUpdateAvailableProvider) == null;
        i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(fake.appVersionPolicyRequests, greaterThan(0));
    expect(container.read(appUpdateAvailableProvider)?.latestBuild, 13);
    expect(find.byKey(AppUpdateRequiredScreen.storeButtonKey), findsNothing);

    final FakeMayosApi blocked = FakeMayosApi()
      ..appMinBuild = 13
      ..appLatestBuild = 13;
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(authApp(
      blocked,
      InMemoryTokenStore(),
      extraOverrides: <Override>[
        androidBuildNumberProvider.overrideWithValue(12),
      ],
    ));
    for (int i = 0; i < 30; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(find.byKey(AppUpdateRequiredScreen.storeButtonKey), findsOneWidget);
    container = ProviderScope.containerOf(
        tester.element(find.byKey(AppUpdateRequiredScreen.storeButtonKey)));
    expect(container.read(appUpdateAvailableProvider), isNull);
  });
}
