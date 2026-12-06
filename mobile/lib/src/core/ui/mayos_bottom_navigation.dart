import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show HapticFeedback;
import 'package:native_glass_navbar/native_glass_navbar.dart';

import '../theme/mayos_spacing.dart';
import '../theme/mayos_theme.dart';

/// One destination in [MayosBottomNavigation].
class MayosNavItem {
  const MayosNavItem({
    required this.label,
    required this.icon,
    required this.selectedIcon,
    this.badge = 0,
    this.dot = false,
    this.dotLabel,
    this.key,
    this.decorateIcon,
    this.iosSymbol,
    this.iosSelectedSymbol,
  });

  final String label;
  final IconData icon;
  final IconData selectedIcon;

  /// A count badge shown on the icon (0 hides it), used by the coach shell's
  /// new-alerts count (#119).
  final int badge;

  /// A small unlabelled dot on the icon, e.g. the Player's Progress tab while a
  /// Checkpoint review waits (#789). Ignored while [badge] shows a count.
  final bool dot;

  /// What the dot means, appended to the destination's semantics label.
  final String? dotLabel;

  /// Key on the tappable destination, for tests and tour lookups.
  final Key? key;

  /// Wraps the destination's icon, e.g. in a tour target, without the core UI
  /// depending on the feature that does the wrapping.
  final Widget Function(Widget icon)? decorateIcon;

  /// SF Symbol for the native iOS glass tab bar, e.g. `house`. The native bar
  /// is used only when every destination has one.
  final String? iosSymbol;

  /// SF Symbol for the selected tab, e.g. `house.fill`; defaults to
  /// [iosSymbol].
  final String? iosSelectedSymbol;
}

/// A restrained bottom bar: a thin top border over the surface, equal
/// destinations, and the selected one marked by a soft pill behind its icon
/// that slides between destinations (#789). No blur, translucency or shadow,
/// so it costs no more to draw than a plain bar; the slide is instant when the
/// platform asks for reduced motion.
class MayosBottomNavigation extends StatelessWidget {
  const MayosBottomNavigation({
    super.key,
    required this.items,
    required this.index,
    required this.onSelected,
  });

  /// Key on the sliding pill, exposed for layout tests.
  static const Key indicatorKey = Key('mayos.bottomNav.indicator');

  /// Share of the system bottom inset kept under the destinations: all of it
  /// on Android, where labels otherwise sit on the gesture bar, and half on an
  /// iPhone, where the home indicator needs less (#963).
  static double bottomInsetShare(TargetPlatform platform) =>
      platform == TargetPlatform.iOS ? 0.5 : 1.0;

  /// Whether the iOS app may use the native Liquid Glass tab bar. On iOS
  /// before 26 the package falls back to the Flutter bar by itself; the web
  /// app, even on an iPhone, always draws the Flutter bar.
  static bool get _nativeGlassPlatform =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.iOS;

  static const double _iconTop = 6;
  static const double _pillWidth = 56;
  static const double _pillHeight = 30;

  final List<MayosNavItem> items;
  final int index;
  final ValueChanged<int> onSelected;

  /// Selects tab [i]; on an iPhone a tab change gives the light tick iOS
  /// apps give (#6 of the iPhone list), Android stays as it was.
  void _select(int i) {
    if (i != index && defaultTargetPlatform == TargetPlatform.iOS) {
      unawaited(HapticFeedback.selectionClick());
    }
    onSelected(i);
  }

  @override
  Widget build(BuildContext context) {
    final Widget flutterBar = _flutterBar(context);
    final bool symbolsReady =
        items.every((MayosNavItem item) => item.iosSymbol != null);
    if (!_nativeGlassPlatform || !symbolsReady) return flutterBar;
    return _NativeGlassBottomBar(
      items: items,
      index: index,
      onSelected: _select,
      fallback: flutterBar,
    );
  }

  Widget _flutterBar(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    final bool reduceMotion =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    final bool rtl = Directionality.of(context) == TextDirection.rtl;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: c.surface,
        border: Border(top: BorderSide(color: c.border)),
      ),
      child: SafeArea(
        top: false,
        bottom: false,
        child: Padding(
          padding: EdgeInsets.only(
            bottom: MediaQuery.paddingOf(context).bottom *
                bottomInsetShare(defaultTargetPlatform),
          ),
          child: SizedBox(
          height: MayosLayout.phoneBottomNavigationHeight,
          child: LayoutBuilder(
            builder: (BuildContext context, BoxConstraints constraints) {
              final double cell = constraints.maxWidth / items.length;
              final bool hasSelection = index >= 0 && index < items.length;
              final int visual = rtl ? items.length - 1 - index : index;
              return Stack(
                children: <Widget>[
                  if (hasSelection)
                    AnimatedPositioned(
                      key: indicatorKey,
                      duration:
                          reduceMotion ? Duration.zero : MayosMotion.fast,
                      curve: MayosMotion.standard,
                      top: _iconTop,
                      left: cell * visual + (cell - _pillWidth) / 2,
                      width: _pillWidth,
                      height: _pillHeight,
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          color: c.selectedSurface,
                          borderRadius:
                              BorderRadius.circular(_pillHeight / 2),
                        ),
                      ),
                    ),
                  Row(
                    children: <Widget>[
                      for (int i = 0; i < items.length; i++)
                        Expanded(
                          child: _Destination(
                            key: items[i].key,
                            item: items[i],
                            selected: i == index,
                            onTap: () => _select(i),
                            labelStyle: text,
                          ),
                        ),
                    ],
                  ),
                ],
              );
            },
          ),
        ),
        ),
      ),
    );
  }
}

/// The native iOS Liquid Glass tab bar (UITabBar) for the iOS app, with the
/// Flutter bar as its fallback on iOS before 26.
class _NativeGlassBottomBar extends StatelessWidget {
  const _NativeGlassBottomBar({
    required this.items,
    required this.index,
    required this.onSelected,
    required this.fallback,
  });

  final List<MayosNavItem> items;
  final int index;
  final ValueChanged<int> onSelected;
  final Widget fallback;

  /// Screen slot, counted from the left, of UIKit's tab [nativeIndex].
  int _leftToRightSlot(int nativeIndex, bool phoneRtl) =>
      phoneRtl ? items.length - 1 - nativeIndex : nativeIndex;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    // UIKit lays the tabs out in the phone's own language direction, while
    // MAYOS can show Arabic on an English phone and the reverse. When the two
    // differ, hand UIKit the tabs reversed so Home still sits at the start.
    final bool phoneRtl =
        View.of(context).platformDispatcher.locale.languageCode == 'ar';
    final bool appRtl = Directionality.of(context) == TextDirection.rtl;
    final List<int> order = <int>[
      for (int i = 0; i < items.length; i++) i,
    ];
    final List<int> nativeOrder =
        phoneRtl == appRtl ? order : order.reversed.toList();
    return Stack(
      children: <Widget>[
        NativeGlassNavBar(
          currentIndex: nativeOrder.indexOf(index),
          onTap: (int nativeIndex) => onSelected(nativeOrder[nativeIndex]),
          tintColor: c.accent,
          fallback: fallback,
          tabs: <NativeGlassNavBarItem>[
            for (final int i in nativeOrder)
              NativeGlassNavBarItem(
                label: items[i].label,
                symbol: items[i].iosSymbol!,
                selectedSymbol: items[i].iosSelectedSymbol,
                // An empty badge is UIKit's small dot.
                badgeValue: items[i].badge > 0
                    ? '${items[i].badge}'
                    : (items[i].dot ? '' : null),
              ),
          ],
        ),
        // Tour spotlights need a Flutter widget where a tab sits; the native
        // bar has none, so an invisible target marks the tab's place.
        for (int i = 0; i < items.length; i++)
          if (items[i].decorateIcon != null)
            Positioned.fill(
              child: IgnorePointer(
                child: Align(
                  alignment: Alignment(
                    -1 + (2 * _leftToRightSlot(nativeOrder.indexOf(i), phoneRtl) + 1) /
                        items.length,
                    -1,
                  ),
                  child: items[i].decorateIcon!(
                    const SizedBox(width: 44, height: 44),
                  ),
                ),
              ),
            ),
      ],
    );
  }
}

/// Desktop counterpart to [MayosBottomNavigation], using the same items and
/// badge presentation.
class MayosNavigationRail extends StatelessWidget {
  const MayosNavigationRail({
    super.key,
    required this.items,
    required this.index,
    required this.onSelected,
  });

  final List<MayosNavItem> items;
  final int index;
  final ValueChanged<int> onSelected;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: c.surface,
        border: BorderDirectional(end: BorderSide(color: c.border)),
      ),
      child: SizedBox(
        width: MayosLayout.navigationRailWidth,
        child: _buildRail(context, c),
      ),
    );
  }

  Widget _buildRail(BuildContext context, MayosThemeExtension c) {
    final TextTheme text = Theme.of(context).textTheme;
    return NavigationRail(
      backgroundColor: c.surface,
      indicatorColor: c.selectedSurface,
      selectedIndex: index,
      onDestinationSelected: onSelected,
      minWidth: MayosLayout.navigationRailWidth,
      labelType: NavigationRailLabelType.all,
      groupAlignment: -1,
      selectedIconTheme: IconThemeData(color: c.accent),
      unselectedIconTheme: IconThemeData(color: c.textMuted),
      selectedLabelTextStyle: text.labelSmall?.copyWith(
        color: c.accent,
        fontWeight: FontWeight.w600,
      ),
      unselectedLabelTextStyle: text.labelSmall?.copyWith(
        color: c.textMuted,
        fontWeight: FontWeight.w500,
      ),
      destinations: _destinations(c),
    );
  }

  static Widget _decorated(MayosNavItem item, Widget icon) =>
      item.decorateIcon?.call(icon) ?? icon;

  List<NavigationRailDestination> _destinations(MayosThemeExtension c) =>
      <NavigationRailDestination>[
        for (final MayosNavItem item in items)
          NavigationRailDestination(
            icon: _decorated(
              item,
              _NavigationItemIcon(
                item: item,
                selected: false,
                color: c.textMuted,
              ),
            ),
            selectedIcon: _decorated(
              item,
              _NavigationItemIcon(
                item: item,
                selected: true,
                color: c.accent,
              ),
            ),
            label: Text(item.label),
          ),
      ];
}

class _Destination extends StatelessWidget {
  const _Destination({
    super.key,
    required this.item,
    required this.selected,
    required this.onTap,
    required this.labelStyle,
  });

  final MayosNavItem item;
  final bool selected;
  final VoidCallback onTap;
  final TextTheme labelStyle;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final Color color = selected ? c.accent : c.textMuted;
    final Widget icon =
        _NavigationItemIcon(item: item, selected: selected, color: color);
    final String semanticsLabel =
        item.dot && item.badge == 0 && item.dotLabel != null
            ? '${item.label}, ${item.dotLabel}'
            : item.label;
    return Semantics(
      button: true,
      selected: selected,
      label: semanticsLabel,
      excludeSemantics: true,
      child: InkResponse(
        onTap: onTap,
        radius: 44,
        containedInkWell: true,
        highlightShape: BoxShape.rectangle,
        child: Column(
          children: <Widget>[
            const SizedBox(height: MayosBottomNavigation._iconTop),
            SizedBox(
              height: MayosBottomNavigation._pillHeight,
              child: Center(child: item.decorateIcon?.call(icon) ?? icon),
            ),
            const SizedBox(height: 3),
            // Five destinations make narrow cells, and large text scales could
            // wrap or overflow a label. Keep it on one line in a fixed-height
            // box and shrink it to fit both ways.
            SizedBox(
              height: 16,
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  item.label,
                  maxLines: 1,
                  softWrap: false,
                  style: labelStyle.labelSmall?.copyWith(
                    color: color,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _NavigationItemIcon extends StatelessWidget {
  const _NavigationItemIcon({
    required this.item,
    required this.selected,
    required this.color,
  });

  final MayosNavItem item;
  final bool selected;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final Widget glyph = AnimatedSwitcher(
      duration: MayosMotion.fast,
      child: Icon(
        selected ? item.selectedIcon : item.icon,
        key: ValueKey<bool>(selected),
        size: MayosIconSizes.navigation,
        color: color,
      ),
    );
    if (item.badge == 0 && item.dot) {
      return Badge(
        smallSize: 8,
        backgroundColor: c.accent,
        child: glyph,
      );
    }
    return Badge(
      isLabelVisible: item.badge > 0,
      label: Directionality(
        textDirection: TextDirection.ltr,
        child: Text('${item.badge}'),
      ),
      backgroundColor: c.danger,
      child: glyph,
    );
  }
}
