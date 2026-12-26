import 'package:flutter/material.dart';

import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../core/display_language/copy_context.dart';
import '../../core/display_language/festive_copy.dart';
import '../../core/festive_look.dart';
import '../../core/theme/mayos_colors.dart';
import '../../core/ui/festive_art.dart';
import '../../core/ui/mayos_logo.dart';
import '../../core/ui/mayos_progress.dart';
import '../../core/ui/mayos_wallpaper.dart';

/// Startup surface.
///
/// The lockup is the hero and is centred in the available space. The gym photo
/// sits behind it (issue #110), darkened by the fixed scrim and blur, so the
/// **white** lockup reads whatever the app theme is. The tagline and progress
/// indicator sit below the centre without shifting the lockup off it. Size
/// follows the smaller of width/height, clamped so it stays inside safe margins
/// on small phones and never dominates a tall one.
/// Intentionally no fabricated imagery or metrics.
class SplashScreen extends StatelessWidget {
  const SplashScreen({super.key, this.statusBanner, this.festiveSeason});

  final Widget? statusBanner;

  /// Adds the Christmas or New Year art and greeting (#1273).
  final FestiveSeason? festiveSeason;

  @override
  Widget build(BuildContext context) {
    final FestiveSeason? season = festiveSeason;
    return Theme(
      data: MayosTheme.wallpaperForLanguage(
        Localizations.localeOf(context).languageCode,
      ),
      child: Builder(
        builder: (BuildContext context) {
          final MayosThemeExtension c = MayosTheme.of(context);
          final Widget content = SafeArea(
            child: Column(
              children: <Widget>[
                if (statusBanner != null &&
                    (ModalRoute.of(context)?.isCurrent ?? true))
                  statusBanner!,
                Expanded(
                  child: LayoutBuilder(
                    builder:
                        (BuildContext context, BoxConstraints constraints) {
                      final double byWidth = constraints.maxWidth * 0.42;
                      final double byHeight = constraints.maxHeight * 0.22;
                      final double logoHeight =
                          (byWidth < byHeight ? byWidth : byHeight)
                              .clamp(0.0, 120.0);
                      // The lockup is centred on the padded canvas; the
                      // tagline stays connected below it.
                      const double verticalPadding = MayosSpacing.md;
                      final double stackHeight =
                          constraints.maxHeight - verticalPadding * 2;
                      final double taglineTop =
                          stackHeight / 2 + logoHeight / 2 + MayosSpacing.lg;
                      return Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: MayosSpacing.xl,
                          vertical: verticalPadding,
                        ),
                        child: Stack(
                          fit: StackFit.expand,
                          children: <Widget>[
                            Center(
                              child: MayosBrandLockup(
                                height: logoHeight,
                                variant: MayosBrandVariant.white,
                              ),
                            ),
                            PositionedDirectional(
                              top: taglineTop,
                              start: 0,
                              end: 0,
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: <Widget>[
                                  if (season ==
                                      FestiveSeason.newYear) ...<Widget>[
                                    const Festive2027(
                                      height: 48,
                                      numberColor: MayosPalette.darkTextPrimary,
                                      plateColor: MayosPalette.festiveGold,
                                      holeColor: MayosPalette.darkCanvas,
                                    ),
                                    const SizedBox(height: MayosSpacing.sm),
                                  ],
                                  Text(
                                    season == null
                                        ? displayCopyOf(context).brandTagline
                                        : displayCopyOf(context)
                                            .festiveSplashGreeting(season),
                                    textAlign: TextAlign.center,
                                    style: MayosTypography.of(context)
                                        .serifMedium
                                        .copyWith(
                                          fontSize: 20,
                                          height: 1.2,
                                          color: c.textSecondary,
                                        ),
                                  ),
                                  const SizedBox(height: MayosSpacing.xxl),
                                  const SizedBox(
                                    width: 120,
                                    child: MayosProgressIndicator(
                                      value: null,
                                      height: 3,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),
          );
          return MayosWallpaper(
            child: Scaffold(
              backgroundColor: Colors.transparent,
              body: season == null
                  ? content
                  : Stack(
                      fit: StackFit.expand,
                      children: <Widget>[
                        FestiveSplashArt(season: season),
                        Positioned(
                          top: MediaQuery.paddingOf(context).top,
                          left: 0,
                          right: 0,
                          child: FestiveLights(season: season, onDark: true),
                        ),
                        content,
                      ],
                    ),
            ),
          );
        },
      ),
    );
  }
}
