import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/theme/mayos_spacing.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/ui/mayos_bottom_navigation.dart';
import 'package:native_glass_navbar/native_glass_navbar.dart';

const List<MayosNavItem> _english = <MayosNavItem>[
  MayosNavItem(label: 'Home', icon: Icons.home_outlined, selectedIcon: Icons.home),
  MayosNavItem(label: 'Program', icon: Icons.article_outlined, selectedIcon: Icons.article),
  MayosNavItem(
      label: 'AI Assistant',
      icon: Icons.chat_bubble_outline,
      selectedIcon: Icons.chat_bubble),
  MayosNavItem(
      label: 'Nutrition',
      icon: Icons.restaurant_menu_outlined,
      selectedIcon: Icons.restaurant_menu),
  MayosNavItem(
      label: 'Progress',
      icon: Icons.insights_outlined,
      selectedIcon: Icons.insights,
      dot: true,
      dotLabel: 'Checkpoint review ready'),
];

const List<MayosNavItem> _arabic = <MayosNavItem>[
  MayosNavItem(label: 'الرئيسية', icon: Icons.home_outlined, selectedIcon: Icons.home),
  MayosNavItem(
      label: 'البرنامج التدريبي',
      icon: Icons.article_outlined,
      selectedIcon: Icons.article),
  MayosNavItem(
      label: 'المساعد الذكي',
      icon: Icons.chat_bubble_outline,
      selectedIcon: Icons.chat_bubble),
  MayosNavItem(
      label: 'التغذية',
      icon: Icons.restaurant_menu_outlined,
      selectedIcon: Icons.restaurant_menu),
  MayosNavItem(label: 'التقدم', icon: Icons.insights_outlined, selectedIcon: Icons.insights),
];

const List<MayosNavItem> _withSymbols = <MayosNavItem>[
  MayosNavItem(
      label: 'Home',
      icon: Icons.home_outlined,
      selectedIcon: Icons.home,
      iosSymbol: 'house',
      iosSelectedSymbol: 'house.fill'),
  MayosNavItem(
      label: 'Program',
      icon: Icons.article_outlined,
      selectedIcon: Icons.article,
      dot: true,
      iosSymbol: 'doc.text'),
  MayosNavItem(
      label: 'Alerts',
      icon: Icons.notifications_none,
      selectedIcon: Icons.notifications,
      badge: 3,
      iosSymbol: 'bell'),
];

Future<void> _pumpBar(
  WidgetTester tester, {
  required List<MayosNavItem> items,
  required int index,
  TextDirection direction = TextDirection.ltr,
  double width = 360,
  double textScale = 1.0,
  bool disableAnimations = false,
  double bottomInset = 0,
  ValueChanged<int>? onSelected,
}) async {
  tester.view.physicalSize = Size(width, 640);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: MayosTheme.light,
      home: MediaQuery(
        data: MediaQueryData(
          size: Size(width, 640),
          textScaler: TextScaler.linear(textScale),
          disableAnimations: disableAnimations,
          padding: EdgeInsets.only(bottom: bottomInset),
          viewPadding: EdgeInsets.only(bottom: bottomInset),
        ),
        child: Directionality(
          textDirection: direction,
          child: Scaffold(
            bottomNavigationBar: MayosBottomNavigation(
              items: items,
              index: index,
              onSelected: onSelected ?? (_) {},
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

Rect _pill(WidgetTester tester) =>
    tester.getRect(find.byKey(MayosBottomNavigation.indicatorKey));

void main() {
  testWidgets('the pill sits behind the selected icon and slides to the next',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _english, index: 0);
    final Rect home = _pill(tester);
    expect(home.center.dx, closeTo(tester.getCenter(find.byIcon(Icons.home)).dx, 0.5));
    expect(home.contains(tester.getCenter(find.byIcon(Icons.home))), isTrue);

    await _pumpBar(tester, items: _english, index: 3);
    // Mid-slide the pill is between Home and Nutrition ...
    await tester.pump(const Duration(milliseconds: 60));
    final double mid = _pill(tester).center.dx;
    final double nutrition =
        tester.getCenter(find.byIcon(Icons.restaurant_menu)).dx;
    expect(mid, greaterThan(home.center.dx));
    expect(mid, lessThan(nutrition));
    // ... and it lands on Nutrition.
    await tester.pump(const Duration(milliseconds: 200));
    expect(_pill(tester).center.dx, closeTo(nutrition, 0.5));
  });

  testWidgets('reduced motion moves the pill without a slide',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _english, index: 0, disableAnimations: true);
    await _pumpBar(tester, items: _english, index: 4, disableAnimations: true);
    expect(
      _pill(tester).center.dx,
      closeTo(tester.getCenter(find.byIcon(Icons.insights)).dx, 0.5),
    );
  });

  testWidgets('right-to-left puts the pill on the mirrored destination',
      (WidgetTester tester) async {
    await _pumpBar(
      tester,
      items: _arabic,
      index: 0,
      direction: TextDirection.rtl,
    );
    final double homeIcon = tester.getCenter(find.byIcon(Icons.home)).dx;
    expect(homeIcon, greaterThan(300), reason: 'Home is the rightmost in RTL');
    expect(_pill(tester).center.dx, closeTo(homeIcon, 0.5));
  });

  for (final List<MayosNavItem> items in <List<MayosNavItem>>[_english, _arabic]) {
    for (final double scale in <double>[1.0, 2.0]) {
      testWidgets(
          '${items[2].label} labels fit a 360 px bar at ${scale}x text without overflow',
          (WidgetTester tester) async {
        await _pumpBar(tester, items: items, index: 2, textScale: scale);
        expect(tester.takeException(), isNull);
        final double cell = 360 / items.length;
        for (final MayosNavItem item in items) {
          final Rect label = tester.getRect(find.text(item.label));
          expect(label.width, lessThanOrEqualTo(cell + 0.5),
              reason: '${item.label} must stay inside its cell');
          expect(label.height, lessThanOrEqualTo(16.5),
              reason: '${item.label} must stay on one line');
        }
      });
    }
  }

  testWidgets('the dot is announced with the destination and taps select it',
      (WidgetTester tester) async {
    int? tapped;
    await _pumpBar(
      tester,
      items: _english,
      index: 0,
      onSelected: (int value) => tapped = value,
    );
    expect(find.bySemanticsLabel('Progress, Checkpoint review ready'),
        findsOneWidget);
    await tester.tap(find.text('AI Assistant'));
    expect(tapped, 2);
  });

  testWidgets('a count badge still shows and wins over the dot',
      (WidgetTester tester) async {
    await _pumpBar(
      tester,
      items: const <MayosNavItem>[
        MayosNavItem(label: 'Roster', icon: Icons.people_outline, selectedIcon: Icons.people),
        MayosNavItem(
            label: 'Alerts',
            icon: Icons.notifications_none,
            selectedIcon: Icons.notifications,
            badge: 3,
            dot: true),
      ],
      index: 0,
    );
    expect(find.text('3'), findsOneWidget);
    expect(find.bySemanticsLabel('Alerts'), findsOneWidget);
  });

  testWidgets('an iPhone 15 home indicator adds only half its inset under the bar',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _english, index: 0, width: 393, bottomInset: 34);
    final Rect bar = tester.getRect(find.byType(MayosBottomNavigation));
    expect(bar.height, MayosLayout.phoneBottomNavigationHeight + 17);
    expect(bar.bottom, 640);
    final double labelBottom = tester.getRect(find.text('Home')).bottom;
    expect(640 - labelBottom, lessThan(30),
        reason: 'no tall empty strip under the labels');
    expect(tester.takeException(), isNull);
  }, variant: TargetPlatformVariant.only(TargetPlatform.iOS));

  testWidgets('Android keeps the whole gesture-bar inset under the labels',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _english, index: 0, width: 412, bottomInset: 34);
    final Rect bar = tester.getRect(find.byType(MayosBottomNavigation));
    expect(bar.height, MayosLayout.phoneBottomNavigationHeight + 34);
    expect(bar.bottom, 640);
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets('Android never builds the native glass bar',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _withSymbols, index: 0);
    expect(find.byType(NativeGlassNavBar), findsNothing);
    expect(find.byKey(MayosBottomNavigation.indicatorKey), findsOneWidget);
  }, variant: TargetPlatformVariant.only(TargetPlatform.android));

  testWidgets('the iOS app hands its tabs, badges and selection to the glass bar',
      (WidgetTester tester) async {
    tester.platformDispatcher.localeTestValue = const Locale('en');
    addTearDown(tester.platformDispatcher.clearLocaleTestValue);
    final List<int> selected = <int>[];
    await _pumpBar(tester, items: _withSymbols, index: 1, onSelected: selected.add);

    final NativeGlassNavBar glass =
        tester.widget(find.byType(NativeGlassNavBar));
    expect(glass.tabs.map((NativeGlassNavBarItem t) => t.label),
        <String>['Home', 'Program', 'Alerts']);
    expect(glass.tabs.map((NativeGlassNavBarItem t) => t.symbol),
        <String>['house', 'doc.text', 'bell']);
    expect(glass.tabs.first.selectedSymbol, 'house.fill');
    expect(glass.tabs.map((NativeGlassNavBarItem t) => t.badgeValue),
        <String?>[null, '', '3'],
        reason: 'a dot is an empty badge, a count is its number');
    expect(glass.currentIndex, 1);
    glass.onTap(2);
    expect(selected, <int>[2]);
  }, variant: TargetPlatformVariant.only(TargetPlatform.iOS));

  testWidgets('Arabic MAYOS on an English iPhone reverses the native tabs',
      (WidgetTester tester) async {
    tester.platformDispatcher.localeTestValue = const Locale('en');
    addTearDown(tester.platformDispatcher.clearLocaleTestValue);
    final List<int> selected = <int>[];
    await _pumpBar(
      tester,
      items: _withSymbols,
      index: 0,
      direction: TextDirection.rtl,
      onSelected: selected.add,
    );

    final NativeGlassNavBar glass =
        tester.widget(find.byType(NativeGlassNavBar));
    expect(glass.tabs.map((NativeGlassNavBarItem t) => t.label),
        <String>['Alerts', 'Program', 'Home']);
    expect(glass.currentIndex, 2, reason: 'Home stays selected');
    glass.onTap(0);
    expect(selected, <int>[2], reason: 'the left tab is Alerts');
  }, variant: TargetPlatformVariant.only(TargetPlatform.iOS));

  testWidgets('Arabic MAYOS on an Arabic iPhone keeps the tab order',
      (WidgetTester tester) async {
    tester.platformDispatcher.localeTestValue = const Locale('ar');
    addTearDown(tester.platformDispatcher.clearLocaleTestValue);
    await _pumpBar(
      tester,
      items: _withSymbols,
      index: 0,
      direction: TextDirection.rtl,
    );
    final NativeGlassNavBar glass =
        tester.widget(find.byType(NativeGlassNavBar));
    expect(glass.tabs.map((NativeGlassNavBarItem t) => t.label),
        <String>['Home', 'Program', 'Alerts']);
    expect(glass.currentIndex, 0);
  }, variant: TargetPlatformVariant.only(TargetPlatform.iOS));

  testWidgets('without a system inset the bar keeps its own height',
      (WidgetTester tester) async {
    await _pumpBar(tester, items: _english, index: 0);
    final Rect bar = tester.getRect(find.byType(MayosBottomNavigation));
    expect(bar.height, MayosLayout.phoneBottomNavigationHeight);
  });

  for (final TargetPlatform platform in <TargetPlatform>[TargetPlatform.iOS, TargetPlatform.android]) {
    testWidgets('switching tabs ticks on an iPhone only ($platform)',
        (WidgetTester tester) async {
      final List<String> haptics = <String>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          SystemChannels.platform, (MethodCall call) async {
        if (call.method == 'HapticFeedback.vibrate') haptics.add('${call.arguments}');
        return null;
      });
      addTearDown(() => tester.binding.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null));
      final List<int> selected = <int>[];
      await _pumpBar(tester, items: _english, index: 0, onSelected: selected.add);
      await tester.tap(find.text('Home'));
      await tester.tap(find.text('Program'));
      expect(selected, <int>[0, 1]);
      expect(haptics, platform == TargetPlatform.iOS
          ? <String>['HapticFeedbackType.selectionClick']
          : isEmpty);
    }, variant: TargetPlatformVariant.only(platform));
  }
}
