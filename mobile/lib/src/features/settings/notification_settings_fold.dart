import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/display_language/controller.dart';
import '../../core/display_language/settings_copy.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../core/ui/mayos_card.dart';
import '../../providers.dart';
import 'push_settings_card.dart';

/// The reminder and push settings, folded at the top of Notifications (#1023):
/// a one-line summary and a Change button that opens every existing control
/// in place (web push card or the Android reminder card).
class NotificationSettingsFold extends ConsumerStatefulWidget {
  const NotificationSettingsFold({super.key, this.initiallyOpen = false});

  static const Key changeKey = Key('notification_settings_change');
  static const Key summaryKey = Key('notification_settings_summary');

  final bool initiallyOpen;

  @override
  ConsumerState<NotificationSettingsFold> createState() =>
      _NotificationSettingsFoldState();
}

class _NotificationSettingsFoldState
    extends ConsumerState<NotificationSettingsFold> {
  late bool _open = widget.initiallyOpen;

  String _summary(SettingsCopy copy) {
    final Map<String, dynamic>? status =
        ref.watch(pushStatusCacheProvider)?.status;
    final Object? raw = status?['preferences'];
    if (raw is! Map) return copy.notificationSettingsGeneric;
    final Map<String, dynamic> prefs = Map<String, dynamic>.from(raw);
    return copy.notificationSettingsSummary(
      on: prefs['workout_reminders'] == true,
      voice: prefs['voice'] as String? ?? 'gentle',
      sleepStart: prefs['quiet_start'] as String?,
      sleepEnd: prefs['quiet_end'] as String?,
    );
  }

  @override
  Widget build(BuildContext context) {
    final SettingsCopy copy = SettingsCopy(ref.watch(displayLanguageProvider));
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        MayosCard(
          child: Row(
            children: <Widget>[
              Icon(Icons.notifications_active_outlined, color: c.accent),
              const SizedBox(width: MayosSpacing.sm),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      copy.notificationSettingsTitle,
                      style: MayosTypography.of(context).body,
                    ),
                    Text(
                      _summary(copy),
                      key: NotificationSettingsFold.summaryKey,
                      style: MayosTypography.of(context)
                          .bodySecondary
                          .copyWith(color: c.textSecondary),
                    ),
                  ],
                ),
              ),
              TextButton(
                key: NotificationSettingsFold.changeKey,
                onPressed: () => setState(() => _open = !_open),
                child: Text(_open
                    ? copy.notificationSettingsDone
                    : copy.notificationSettingsChange),
              ),
            ],
          ),
        ),
        if (_open) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          const PushSettingsCard(),
        ],
      ],
    );
  }
}

/// The newest [limit] of [items], then "Show all (N)" that expands in place.
class CappedList extends StatefulWidget {
  const CappedList({
    required this.items,
    required this.copy,
    this.limit = 3,
    this.listKey,
    super.key,
  });

  final List<Widget> items;
  final SettingsCopy copy;
  final int limit;
  final String? listKey;

  @override
  State<CappedList> createState() => _CappedListState();
}

class _CappedListState extends State<CappedList> {
  bool _all = false;

  @override
  Widget build(BuildContext context) {
    final int total = widget.items.length;
    final bool capped = total > widget.limit;
    final List<Widget> shown =
        capped && !_all ? widget.items.take(widget.limit).toList() : widget.items;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        ...shown,
        if (capped)
          TextButton(
            key: Key('${widget.listKey ?? 'list'}_show_all'),
            onPressed: () => setState(() => _all = !_all),
            child: Text(_all ? widget.copy.showLess : widget.copy.showAll(total)),
          ),
      ],
    );
  }
}
