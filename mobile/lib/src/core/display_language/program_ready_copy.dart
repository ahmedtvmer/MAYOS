import 'move_workout_copy.dart';

/// Copy for "Your program is ready" after setup (#1359, approved 2026-12-30).
class ProgramReadyCopy {
  const ProgramReadyCopy(this.language);

  final String language;
  bool get arabic => language == 'ar';

  String title(String? name) {
    final String clean = name?.trim() ?? '';
    if (clean.isEmpty) {
      return arabic ? 'برنامجك جاهز' : 'Your program is ready';
    }
    return arabic ? 'برنامجك جاهز يا $clean' : 'Your program is ready, $clean';
  }

  String subtitle(String program, int days) {
    if (!arabic) {
      final String week = days == 1 ? '1 day a week' : '$days days a week';
      return '$program, $week. Built from your answers.';
    }
    final String week = switch (days) {
      1 => 'يوم واحد في الأسبوع',
      2 => 'يومين في الأسبوع',
      _ => '$days أيام في الأسبوع',
    };
    return '$program، $week. معمول على إجاباتك.';
  }

  String earned(int xp) =>
      arabic ? 'كسبت أول $xp XP' : "You've earned your first $xp XP";
  String get earnMore => arabic
      ? 'تمرينك الجاي هيكسبك 5 كمان على الأقل.'
      : 'Your next workout earns at least 5 more.';

  /// [weekday] is null when the first workout is today.
  String firstWorkout(String day, {int? weekday}) {
    if (weekday == null) {
      return arabic
          ? 'أول تمرين ليك النهاردة: $day'
          : 'Your first workout is today: $day';
    }
    final String name = MoveWorkoutCopy(isArabic: arabic).weekday(weekday);
    return arabic
        ? 'أول تمرين ليك $day، يوم $name'
        : 'Your first workout is $day, on $name';
  }

  String get seeToday =>
      arabic ? 'شوف تمرين النهاردة' : "See today's workout";
  String get seeFirst => arabic ? 'شوف أول تمرين' : 'See my first workout';
}
