import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/display_language/copy_context.dart';
import '../../core/external_url_launcher.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../providers.dart';

/// A slim Home banner while a newer Play build is out (#1020).
///
/// Update opens the store; X hides it until the next released build.
class AppUpdateBanner extends ConsumerWidget {
  const AppUpdateBanner({super.key});

  static const Key bannerKey = Key('app_update_banner');
  static const Key updateKey = Key('app_update_banner_update');
  static const Key hideKey = Key('app_update_banner_hide');

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final AppVersionPolicy? update = ref.watch(appUpdateAvailableProvider);
    if (update == null) return const SizedBox.shrink();
    final copy = displayCopyOf(context);
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: Material(
        key: bannerKey,
        color: c.accentSubtle,
        borderRadius: MayosRadii.mediumRadius,
        child: Padding(
          padding: const EdgeInsetsDirectional.only(
              start: MayosSpacing.md, end: MayosSpacing.xs),
          child: Row(
            children: <Widget>[
              Icon(Icons.system_update_outlined, size: 18, color: c.accent),
              const SizedBox(width: MayosSpacing.xs),
              Expanded(
                child: Text(
                  copy.updateAvailableBanner,
                  style: MayosTypography.of(context)
                      .bodySecondary
                      .copyWith(color: c.textPrimary),
                ),
              ),
              TextButton(
                key: updateKey,
                onPressed: () async {
                  final bool opened =
                      await ref.read(externalUrlLauncherProvider)(update.storeUrl);
                  if (!opened && context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(content: Text(copy.updateStoreUnavailable)),
                    );
                  }
                },
                child: Text(copy.updateAvailableButton),
              ),
              IconButton(
                key: hideKey,
                tooltip: copy.updateAvailableHide,
                icon: Icon(Icons.close, size: 18, color: c.textSecondary),
                onPressed: () =>
                    ref.read(appUpdateAvailableProvider.notifier).dismiss(),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
