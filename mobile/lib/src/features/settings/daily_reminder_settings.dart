import 'package:flutter/material.dart';

/// Notification language, water and supplement reminder settings, shared by
/// the web and Android reminder cards (#975, #1052). Saving goes through the
/// card's own preference save.
class DailyReminderSettings extends StatelessWidget {
  const DailyReminderSettings({
    super.key,
    required this.prefs,
    required this.arabic,
    required this.busy,
    required this.onSave,
  });

  final Map<String, dynamic> prefs;
  final bool arabic;
  final bool busy;
  final Future<void> Function(String key, Object value) onSave;

  static const List<int> intervals = <int>[60, 90, 120, 180];

  String _copy(String en, String ar) => arabic ? ar : en;

  String _interval(int minutes) {
    final String hours = minutes % 60 == 0
        ? '${minutes ~/ 60}'
        : (minutes / 60).toStringAsFixed(1);
    return arabic ? '$hours س' : '$hours h';
  }

  @override
  Widget build(BuildContext context) {
    final int water = (prefs['water_interval_minutes'] as num?)?.toInt() ?? 0;
    // Notifications speak Egyptian Arabic unless the Player picks English,
    // whatever the app's language (#1052).
    final String language =
        prefs['notification_language'] == 'en' ? 'en' : 'ar';
    return Column(
      key: const Key('daily_reminder_settings'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        ListTile(
          key: const Key('notification_language'),
          contentPadding: EdgeInsets.zero,
          title: Text(_copy('Notification language', 'لغة الإشعارات')),
          subtitle: Text(_copy(
            'Separate from the app language',
            'منفصلة عن لغة التطبيق',
          )),
        ),
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Wrap(
            spacing: 8,
            children: <Widget>[
              for (final (String code, String label) in <(String, String)>[
                ('ar', 'العربي'),
                ('en', 'English'),
              ])
                ChoiceChip(
                  key: Key('notification_language_$code'),
                  label: Text(label),
                  selected: language == code,
                  onSelected: busy || language == code
                      ? null
                      : (_) => onSave('notification_language', code),
                ),
            ],
          ),
        ),
        SwitchListTile(
          key: const Key('water_reminders_switch'),
          contentPadding: EdgeInsets.zero,
          title: Text(_copy('Water', 'الماية')),
          subtitle: Text(
            _copy(
              "Stops when you reach today's target",
              'بيقف لما توصل لهدف النهارده',
            ),
          ),
          value: water > 0,
          onChanged: busy
              ? null
              : (bool on) => onSave('water_interval_minutes', on ? 120 : 0),
        ),
        if (water > 0)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Wrap(
              spacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                Text(_copy('Every', 'كل')),
                for (final int minutes in intervals)
                  ChoiceChip(
                    key: Key('water_interval_$minutes'),
                    label: Text(_interval(minutes)),
                    selected: water == minutes,
                    onSelected: busy || water == minutes
                        ? null
                        : (_) => onSave('water_interval_minutes', minutes),
                  ),
              ],
            ),
          ),
        SwitchListTile(
          key: const Key('supplement_reminders_switch'),
          contentPadding: EdgeInsets.zero,
          title: Text(_copy('Supplements', 'المكملات')),
          subtitle: Text(
            _copy(
              "At each supplement's own times",
              'في مواعيد كل مكمل',
            ),
          ),
          value: prefs['supplement_reminders'] != false,
          onChanged: busy ? null : (bool on) => onSave('supplement_reminders', on),
        ),
      ],
    );
  }
}

/// The Sleep hours rows: no reminder of any kind fires inside them (#975).
List<(String, String, String)> sleepHourRows() => <(String, String, String)>[
      ('quiet_start', 'Sleep hours start', 'بداية ساعات النوم'),
      ('quiet_end', 'Sleep hours end', 'نهاية ساعات النوم'),
    ];
