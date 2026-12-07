// Sentry MAYOS-APP-3 (build 11, Play pre-launch robot, 2026-12-07): the
// Nutrition tab closed while its plan was still loading, then the weekly-cost
// load read `ref` after dispose and crashed the app.

import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

/// Holds the `/nutrition` response until [gate] completes.
class _GatedAdapter implements HttpClientAdapter {
  _GatedAdapter(this.inner, this.gate);

  final HttpClientAdapter inner;
  final Completer<void> gate;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (options.uri.path == '/nutrition') await gate.future;
    return inner.fetch(options, requestStream, cancelFuture);
  }

  @override
  void close({bool force = false}) => inner.close(force: force);
}

void main() {
  testWidgets('closing Nutrition while its plan loads never reads ref afterwards', (
    WidgetTester tester,
  ) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'dispose-token'
      ..tokenValid = true
      ..currentUsername = 'dispose-player';
    final Completer<void> gate = Completer<void>();
    final ValueNotifier<bool> showTab = ValueNotifier<bool>(true);
    addTearDown(showTab.dispose);

    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWith((ref) {
            final InMemoryTokenStore tokens = InMemoryTokenStore();
            tokens.save('dispose-token');
            return ApiClient(
              tokens: tokens,
              baseUrl: 'http://test.local',
              adapter: _GatedAdapter(fake.adapter, gate),
            );
          }),
          systemDisplayLanguageProvider.overrideWithValue('en'),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: ValueListenableBuilder<bool>(
              valueListenable: showTab,
              builder: (BuildContext context, bool show, Widget? child) =>
                  show ? const NutritionTab() : const SizedBox.shrink(),
            ),
          ),
        ),
      ),
    );
    await tester.pump();

    // The Player leaves the tab before the plan arrives.
    showTab.value = false;
    await tester.pump();
    expect(find.byType(NutritionTab), findsNothing);

    gate.complete();
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
  });
}
