import 'package:flutter/material.dart';

/// The kind-push settings (#983): the coach voice, nudges on or off, and the
/// way back once nudges went quieter. Shared by the web and Android cards.
class KindPushSettings extends StatelessWidget {
  const KindPushSettings({
    super.key,
    required this.prefs,
    required this.arabic,
    required this.busy,
    required this.onSave,
    required this.onVoice,
  });

  static const Key voiceKey = Key('push_voice');
  static const Key nudgesKey = Key('push_nudges_switch');
  static const Key backToNormalKey = Key('push_nudges_back_to_normal');

  final Map<String, dynamic> prefs;
  final bool arabic;
  final bool busy;
  final Future<void> Function(String key, Object value) onSave;
  final Future<void> Function(String voice) onVoice;

  String _copy(String en, String ar) => arabic ? ar : en;

  @override
  Widget build(BuildContext context) {
    final String voice = switch (prefs['voice']) {
      'buddy' => 'buddy',
      'strict' => 'strict',
      _ => 'gentle',
    };
    final bool trial = voice == 'strict' && prefs['voice_trial_started'] != null;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        const SizedBox(height: 12),
        Text(
          _copy('How reminders talk to you', 'أسلوب التذكيرات'),
          style: Theme.of(context).textTheme.titleSmall,
        ),
        const SizedBox(height: 8),
        SegmentedButton<String>(
          key: voiceKey,
          showSelectedIcon: false,
          segments: <ButtonSegment<String>>[
            ButtonSegment<String>(value: 'gentle', label: Text(_copy('Gentle', 'هادي'))),
            ButtonSegment<String>(value: 'buddy', label: Text(_copy('Buddy', 'صاحبك'))),
            ButtonSegment<String>(value: 'strict', label: Text(_copy('Strict', 'حازم'))),
          ],
          selected: <String>{voice},
          onSelectionChanged: busy
              ? null
              : (Set<String> selected) => onVoice(selected.first),
        ),
        const SizedBox(height: 4),
        Text(
          trial
              ? _copy(
                  'Strict for 2 weeks, then we ask if you want to keep it.',
                  'حازم لمدة أسبوعين، وبعدها هنسألك تكمّل بيه ولا لأ.',
                )
              : switch (voice) {
                  'buddy' => _copy('Like a gym friend: light and fun.', 'زي صاحبك في الجيم: خفيف وهزار.'),
                  'strict' => _copy('Short and firm, never rude.', 'قصير وحازم، من غير قلة ذوق.'),
                  _ => _copy('Calm and encouraging.', 'هادي ومشجّع.'),
                },
          style: Theme.of(context).textTheme.bodySmall,
        ),
        SwitchListTile(
          key: nudgesKey,
          contentPadding: EdgeInsets.zero,
          title: Text(_copy('Nudges', 'التنبيهات اللطيفة')),
          subtitle: Text(_copy(
            'When a workout doesn\'t happen or the Food log stays empty: at most 3 a week, always with a way forward, and the Needs attention card on Home.',
            'لما تمرينة متتعملش أو سجل الأكل يفضل فاضي: 3 في الأسبوع بالكتير، ودايمًا معاها حل، وكارت "محتاج انتباهك" في الرئيسية.',
          )),
          value: prefs['slip_alerts'] != false,
          onChanged: busy ? null : (bool value) => onSave('slip_alerts', value),
        ),
        if (prefs['nudges_quiet'] == true)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(_copy('Nudges are quieter', 'التنبيهات بقت أقل')),
            subtitle: Text(_copy(
              'At most 1 a week, since the last few went by.',
              'واحدة في الأسبوع بالكتير، عشان آخر كام واحدة عدّوا.',
            )),
            trailing: TextButton(
              key: backToNormalKey,
              onPressed: busy ? null : () => onSave('nudges_quiet', false),
              child: Text(_copy('Back to normal', 'رجّعها زي الأول')),
            ),
          ),
      ],
    );
  }
}
