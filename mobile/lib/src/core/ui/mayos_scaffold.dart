import 'package:flutter/material.dart';

import '../app_mode.dart';
import '../connectivity.dart';
import '../theme/mayos_spacing.dart';
import '../theme/mayos_theme.dart';
import 'is_desktop_layout.dart';
import 'mayos_app_header.dart';
import 'mayos_app_mode_scope.dart';
import 'mayos_bottom_navigation.dart';
import 'mayos_player_column.dart';

/// The shared MAYOS screen frame: a themed canvas with an optional
/// [MayosAppHeader] (logo and actions, or a titled sub-page header) and an
/// optional bottom bar.
///
/// Screens use this instead of a raw [Scaffold] so headers, safe areas, and
/// background treatment stay consistent.
class MayosScaffold extends StatelessWidget {
  /// Stable body bounds for responsive shell and pushed-screen layout checks.
  static const Key bodyContentKey = ValueKey<String>('mayos_scaffold_body');

  const MayosScaffold({
    super.key,
    required this.body,
    this.title,
    this.showLogo = false,
    this.showBack = false,
    this.actions = const <Widget>[],
    this.bottomBar,
    this.wrapBottomBar,
    this.header,
    this.resizeToAvoidBottomInset = true,
    this.safeBottom = true,
    this.showOfflineBanner = true,
  });

  final Widget body;
  final String? title;
  final bool showLogo;
  final bool showBack;
  final List<Widget> actions;
  final Widget? bottomBar;

  /// Wraps the bottom bar where it is drawn. [bottomBar] itself must stay the
  /// bar, because a wide screen turns it into the side rail.
  final Widget Function(Widget bar)? wrapBottomBar;

  /// Replaces the default header entirely (the shell supplies its own).
  final Widget? header;
  final bool resizeToAvoidBottomInset;
  final bool safeBottom;
  final bool showOfflineBanner;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final bool desktop = isDesktopLayout(context);
    final Widget? rail = desktop ? _rail() : null;
    // Player mode reads as a phone-width column on desktop; Coach mode uses
    // the full width (#133).
    final bool playerColumn =
        desktop && MayosAppModeScope.maybeOf(context) == AppMode.player;
    return Scaffold(
      backgroundColor: c.canvas,
      resizeToAvoidBottomInset: resizeToAvoidBottomInset,
      body: SafeArea(
        bottom: safeBottom && (bottomBar == null || rail != null),
        // The rail slot and the content wrapper stay in the tree at every
        // width, so resizing across the breakpoint keeps tab state.
        child: Row(
          children: <Widget>[
            SizedBox(
              width: rail == null ? 0 : MayosLayout.navigationRailWidth,
              child: rail,
            ),
            Expanded(
              child: MayosPlayerColumn(
                constrained: playerColumn,
                child: _buildContentColumn(),
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: rail == null ? _bottomBar() : null,
    );
  }

  Widget? _bottomBar() {
    final Widget? bar = bottomBar;
    return bar == null ? null : wrapBottomBar?.call(bar) ?? bar;
  }

  /// The desktop rail for this screen's tabs, or null when it has none.
  Widget? _rail() {
    final Widget? tabs = bottomBar;
    if (tabs is! MayosBottomNavigation) {
      return null;
    }
    return MayosNavigationRail(
      items: tabs.items,
      index: tabs.index,
      onSelected: tabs.onSelected,
    );
  }

  Widget _buildContentColumn() => Column(
        children: <Widget>[
          header ??
              MayosAppHeader(
                title: title,
                showLogo: showLogo,
                showBack: showBack,
                actions: actions,
              ),
          if (showOfflineBanner) const OfflineBannerSlot(),
          Expanded(
            child: SizedBox(
              key: bodyContentKey,
              width: double.infinity,
              child: body,
            ),
          ),
        ],
      );
}
