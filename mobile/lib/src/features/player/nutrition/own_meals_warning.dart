import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/display_language/controller.dart';
import '../../../core/display_language/meal_edit_copy.dart';
import '../../../providers.dart';

/// Asks before new meals replace the ones the Player changed for good (#1271).
/// True at once when there are none.
Future<bool> confirmReplacingOwnMeals(
    BuildContext context, WidgetRef ref) async {
  if (!ref.read(hasOwnMealsProvider)) return true;
  final MealEditCopy copy = MealEditCopy(ref.read(displayLanguageProvider));
  final bool? replace = await showDialog<bool>(
    context: context,
    builder: (BuildContext context) => Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: AlertDialog(
        title: Text(copy.replaceTitle),
        content: Text(copy.replaceBody),
        actions: <Widget>[
          TextButton(
            key: const Key('own_meals_keep'),
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(copy.replaceKeep),
          ),
          FilledButton(
            key: const Key('own_meals_replace'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(copy.replaceContinue),
          ),
        ],
      ),
    ),
  );
  return replace == true;
}
