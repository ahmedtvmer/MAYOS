import 'package:flutter/material.dart';

import '../../../core/theme/mayos_colors.dart';

Color mealPartColor(String part, bool dark) => switch (part) {
  'protein' => dark ? MayosPalette.proteinDark : MayosPalette.proteinLight,
  'carb' => dark ? MayosPalette.carbDark : MayosPalette.carbLight,
  'fat' => dark ? MayosPalette.fatDark : MayosPalette.fatLight,
  _ => dark ? MayosPalette.fiberDark : MayosPalette.fiberLight,
};

/// A small outlined label naming a food's part of the meal (#974).
class MealPartTag extends StatelessWidget {
  const MealPartTag({super.key, required this.part, required this.label});

  final String part;
  final String label;

  @override
  Widget build(BuildContext context) {
    final Color color = mealPartColor(
      part,
      Theme.of(context).brightness == Brightness.dark,
    );
    return Container(
      key: Key('meal_part_$part'),
      padding: const EdgeInsets.symmetric(horizontal: 7),
      decoration: BoxDecoration(
        border: Border.all(color: color),
        borderRadius: BorderRadius.circular(999),
      ),
      // One line always: a narrow cell shrinks the tag, never wraps it
      // letter by letter (Thomas, 2026-12-06).
      child: Text(
        label,
        maxLines: 1,
        softWrap: false,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
          color: color,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }
}
