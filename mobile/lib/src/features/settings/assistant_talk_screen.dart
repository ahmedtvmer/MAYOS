import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../core/display_language/controller.dart';
import '../../core/display_language/settings_copy.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../router.dart';
import 'assistant_preferences_screen.dart';
import 'personalization_screen.dart';

/// One page for how the assistant talks to the Player (#1023): the style
/// presets, the language and tone learned from chat, and the preferences the
/// Player asked it to remember. Same API calls as the three old pages.
class AssistantTalkScreen extends ConsumerWidget {
  const AssistantTalkScreen({super.key});

  static const Key surfaceKey = Key('assistant_talk_surface');

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final SettingsCopy copy = SettingsCopy(ref.watch(displayLanguageProvider));
    // One scrolling column, not a lazy list: the three parts stay built, so
    // an edit dialog or a loading part never drops another part's state.
    return SingleChildScrollView(
      key: surfaceKey,
      padding: MayosSpacing.screen,
      child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        const PersonalizationScreen(embedded: true),
        const SizedBox(height: MayosSpacing.lg),
        const PlayerToneCard(),
        const SizedBox(height: MayosSpacing.lg),
        const AssistantPreferencesScreen(embedded: true),
        const SizedBox(height: MayosSpacing.lg),
        Text(copy.reminderVoicePointer),
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: TextButton(
            key: const Key('assistant_talk_open_notifications'),
            onPressed: () => context.push(playerNotificationsPath),
            child: Text(copy.openNotifications),
          ),
        ),
      ],
      ),
    );
  }
}
