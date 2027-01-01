import 'package:flutter/material.dart';

import '../../../core/display_language/assistant_welcome_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';

/// What a Player can tap to start a chat (#1350). [id] is what analytics
/// counts; the text itself is never sent there.
enum AssistantExample {
  todaysWorkout(
    'todays_workout',
    Icons.fitness_center,
    labelEn: 'Your training',
    textEn: "What's my workout today, and why?",
    labelAr: 'تمرينك',
    textAr: 'تمريني إيه النهارده، وليه؟',
  ),
  trainingDays(
    'training_days',
    Icons.calendar_today_outlined,
    labelEn: 'Getting started',
    textEn: 'How many days a week should I train?',
    labelAr: 'البداية',
    textAr: 'أتمرن كام يوم في الأسبوع؟',
  ),
  gymMachine(
    'gym_machine',
    Icons.precision_manufacturing_outlined,
    labelEn: 'Gym machines',
    textEn: 'How do I use the leg press, and what can I do instead?',
    labelAr: 'أجهزة الجيم',
    textAr: 'أستعمل جهاز الـ leg press إزاي، وإيه بدايله؟',
  ),
  logFood(
    'log_food',
    Icons.restaurant_outlined,
    labelEn: 'Food',
    textEn: 'Log my lunch: 200 g chicken and rice',
    labelAr: 'الأكل',
    textAr: 'سجل غدايا: 200 جرام فراخ و150 جرام رز',
  ),
  swapExercise(
    'swap_exercise',
    Icons.swap_horiz,
    labelEn: 'Your program',
    textEn: 'Swap an exercise I don’t like',
    labelAr: 'برنامجك',
    textAr: 'عايز أبدل تمرين مش عاجبني',
  ),
  physiquePhoto(
    'physique_photo',
    Icons.photo_camera_outlined,
    labelEn: 'Photos',
    textEn: 'Rate my physique from a photo',
    labelAr: 'الصور',
    textAr: 'قيّم جسمي من صورة',
  );

  const AssistantExample(
    this.id,
    this.icon, {
    required this.labelEn,
    required this.textEn,
    required this.labelAr,
    required this.textAr,
  });

  final String id;
  final IconData icon;
  final String labelEn;
  final String textEn;
  final String labelAr;
  final String textAr;

  String label({required bool arabic}) => arabic ? labelAr : labelEn;
  String text({required bool arabic}) => arabic ? textAr : textEn;
}

/// The examples this Player can really use.
List<AssistantExample> assistantExamples({
  required bool hasProgram,
  required bool photos,
}) =>
    <AssistantExample>[
      if (hasProgram)
        AssistantExample.todaysWorkout
      else
        AssistantExample.trainingDays,
      AssistantExample.gymMachine,
      AssistantExample.logFood,
      if (hasProgram) AssistantExample.swapExercise,
      if (photos) AssistantExample.physiquePhoto,
    ];

/// The greeting on an empty chat, written by the app: no model call and no
/// message used.
class AssistantWelcome extends StatelessWidget {
  const AssistantWelcome({
    required this.copy,
    required this.name,
    required this.hasProgram,
    required this.photos,
    required this.messagesLeft,
    required this.onPick,
    super.key,
  });

  final AssistantWelcomeCopy copy;
  final String? name;
  final bool hasProgram;
  final bool photos;
  final int? messagesLeft;
  final ValueChanged<AssistantExample> onPick;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.all(MayosSpacing.md),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.end,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Semantics(
            header: true,
            child: Text(copy.hello(name), style: text.headlineSmall),
          ),
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.intro(hasProgram: hasProgram),
            style: text.bodyLarge?.copyWith(color: c.textSecondary),
          ),
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.languages,
            key: const Key('assistant_welcome_languages'),
            style: text.bodyLarge?.copyWith(color: c.textSecondary),
          ),
          const SizedBox(height: MayosSpacing.md),
          AssistantExampleList(
            copy: copy,
            hasProgram: hasProgram,
            photos: photos,
            messagesLeft: messagesLeft,
            onPick: onPick,
          ),
        ],
      ),
    );
  }
}

/// The tappable examples and the limits line, on the empty chat and in the
/// "What can you do?" sheet.
class AssistantExampleList extends StatelessWidget {
  const AssistantExampleList({
    required this.copy,
    required this.hasProgram,
    required this.photos,
    required this.messagesLeft,
    required this.onPick,
    super.key,
  });

  final AssistantWelcomeCopy copy;
  final bool hasProgram;
  final bool photos;
  final int? messagesLeft;
  final ValueChanged<AssistantExample> onPick;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        for (final AssistantExample example
            in assistantExamples(hasProgram: hasProgram, photos: photos))
          Padding(
            padding: const EdgeInsets.only(bottom: MayosSpacing.xs),
            child: Material(
              color: c.surface,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
                side: BorderSide(color: c.border),
              ),
              clipBehavior: Clip.antiAlias,
              child: InkWell(
                key: Key('assistant_example_${example.id}'),
                onTap: () => onPick(example),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(minHeight: 64),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 10,
                    ),
                    child: Row(
                      children: <Widget>[
                        Icon(example.icon, color: c.textSecondary),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              Text(
                                example.label(arabic: copy.arabic),
                                style: text.bodyMedium
                                    ?.copyWith(color: c.textSecondary),
                              ),
                              Text(
                                example.text(arabic: copy.arabic),
                                style: text.bodyLarge
                                    ?.copyWith(color: c.textPrimary),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        const SizedBox(height: MayosSpacing.xs),
        Text(
          copy.limits(messagesLeft),
          key: const Key('assistant_welcome_limits'),
          style: text.bodyMedium?.copyWith(color: c.textSecondary),
        ),
      ],
    );
  }
}
