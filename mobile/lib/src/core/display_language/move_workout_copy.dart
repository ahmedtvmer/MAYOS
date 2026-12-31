/// Wording for moving today's workout to the next day and back (#1320,
/// approved 2026-12-30). The day is always named: after midnight "tomorrow"
/// can be read as the day the Player wakes up to.
class MoveWorkoutCopy {
  const MoveWorkoutCopy({required this.isArabic});

  final bool isArabic;

  static const List<String> _en = <String>[
    'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday',
  ];
  static const List<String> _ar = <String>[
    'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد',
  ];

  String day(DateTime date) => weekday(date.weekday);

  /// The full day name; 1 is Monday, as in [DateTime.weekday].
  String weekday(int day) => (isArabic ? _ar : _en)[day - 1];

  /// "للخميس": the article joins the Arabic "to".
  String _toArabicDay(DateTime date) => 'لل${day(date).substring(2)}';

  static DateTime dayAfter(DateTime date) =>
      DateTime(date.year, date.month, date.day + 1);

  String moveTo(DateTime to) =>
      isArabic ? 'انقله ${_toArabicDay(to)}' : 'Move to ${day(to)}';

  String busyDays(DateTime today) => isArabic
      ? '20 دقيقة سريعين لسه بيتحسبوا الأسبوع ده، أو انقل تمرين '
          '${day(today)} ليوم ${day(dayAfter(today))}.'
      : "A quick 20 minutes still counts this week, or move ${day(today)}'s "
          'workout to ${day(dayAfter(today))}.';

  String todayIs(DateTime today) =>
      isArabic ? 'النهارده ${day(today)}.' : 'Today is ${day(today)}.';

  /// The message right after the move.
  String moved(DateTime from, DateTime to) => isArabic
      ? 'تمرين ${day(from)} اتنقل ${_toArabicDay(to)}.'
      : "${day(from)}'s workout moved to ${day(to)}.";

  /// The line that stays on Home for the rest of the day.
  String isMoved(DateTime from, DateTime to) => isArabic
      ? moved(from, to)
      : "${day(from)}'s workout is moved to ${day(to)}.";

  String back(DateTime from) => isArabic
      ? 'تمرين ${day(from)} رجع مكانه.'
      : "${day(from)}'s workout is back.";

  /// The move is already gone: undone elsewhere, or its day is over.
  String get nothingToUndo => isArabic
      ? 'مفيش تمرين منقول دلوقتي.'
      : 'There is no moved workout to undo now.';

  String get undoFailed => isArabic
      ? 'معرفناش نرجّعه دلوقتي. جرّب تاني من الرئيسية.'
      : "Couldn't undo it now. Try again from Home.";

  String get undo => isArabic ? 'تراجع' : 'Undo';
}
