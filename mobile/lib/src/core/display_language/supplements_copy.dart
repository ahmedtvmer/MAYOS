/// Supplements card, add/edit sheet and reminder link copy (#975).
class SupplementsCopy {
  const SupplementsCopy(this.language);
  final String language;
  bool get arabic => language.startsWith('ar');

  String get title => arabic ? 'المكملات' : 'Supplements';
  String takenCount(int taken, int total) =>
      arabic ? '$taken من $total النهارده' : '$taken of $total today';
  String get add => arabic ? '+ أضف مكمل' : '+ Add supplement';
  String get empty => arabic
      ? 'سجّل المكملات اللي بتاخدها وعلّم عليها كل يوم.'
      : 'Record the supplements you take and tick them each day.';
  String takenAt(String clock) => arabic ? 'اتاخد $clock' : 'Taken $clock';
  String doseProgress(int taken, int total) =>
      arabic ? '$taken من $total' : '$taken of $total';
  String tick(String name) => arabic ? 'علّم $name' : 'Tick $name';
  String untick(String name) => arabic ? 'شيل علامة $name' : 'Untick $name';
  String get loadFailed => arabic
      ? 'تعذّر تحميل المكملات.'
      : 'Could not load supplements.';
  String get saveFailed => arabic
      ? 'تعذّر الحفظ. حاول تاني.'
      : 'Could not save. Please try again.';
  String get retry => arabic ? 'إعادة المحاولة' : 'Retry';

  // Add / edit sheet.
  String get addTitle => arabic ? 'أضف مكمل' : 'Add supplement';
  String get editTitle => arabic ? 'عدّل المكمل' : 'Edit supplement';
  String get name => arabic ? 'الاسم' : 'Name';
  String get amount => arabic ? 'الكمية' : 'Amount';
  String get unitLabel => arabic ? 'الوحدة' : 'Unit';
  String unit(String unit) => switch (unit) {
        'capsule' => arabic ? 'كبسولة' : 'capsule',
        'tablet' => arabic ? 'قرص' : 'tablet',
        'g' => arabic ? 'جم' : 'g',
        'scoop' => arabic ? 'سكوب' : 'scoop',
        'ml' => arabic ? 'مل' : 'ml',
        _ => unit,
      };
  String get timesLabel => arabic ? 'المواعيد كل يوم' : 'Times each day';
  String get addTime => arabic ? '+ ميعاد' : '+ Time';
  String removeTime(String clock) =>
      arabic ? 'شيل ميعاد $clock' : 'Remove $clock';
  String cue(String cue) => switch (cue) {
        'after_training' => arabic ? 'بعد التمرين' : 'After training',
        'with_meal' => arabic ? 'مع الأكل' : 'With a meal',
        _ => cue,
      };
  String get daysLabel => arabic ? 'الأيام' : 'Days';
  String get everyDay => arabic ? 'كل يوم' : 'Every day';
  String get trainingDays => arabic ? 'أيام التمرين' : 'Training days';
  String get remind => arabic ? 'فكّرني' : 'Remind me';
  String get remindDetail => arabic
      ? 'في كل ميعاد، ومش في ساعات النوم'
      : 'At each time, never in sleep hours';
  String get countInFoodLog =>
      arabic ? 'احسبه في سجل الأكل' : 'Count in Food log';
  String get countInFoodLogDetail => arabic
      ? 'للواي بروتين والـ mass gainer: كل علامة بتضيف سعراته وبروتينه. راجع الأرقام من العبوة.'
      : 'For whey or a mass gainer: each tick adds its calories and protein. Check the numbers on your label.';
  String get kcal => arabic ? 'سعرات' : 'kcal';
  String get protein => arabic ? 'بروتين (جم)' : 'Protein (g)';
  String get carbs => arabic ? 'نشويات (جم)' : 'Carbs (g)';
  String get fat => arabic ? 'دهون (جم)' : 'Fat (g)';
  String get noDoses => arabic
      ? 'MAYOS بيسجّل اللي بتاخده بس. مش بيقترح جرعات.'
      : 'MAYOS records what you take. It does not suggest doses.';
  String get needWhen => arabic
      ? 'اختار ميعاد أو إمتى بتاخده.'
      : 'Choose a time or when you take it.';
  String get save => arabic ? 'حفظ' : 'Save';
  String get remove => arabic ? 'شيل المكمل' : 'Remove supplement';
  String get cancel => arabic ? 'إلغاء' : 'Cancel';

  // Water reminders link under the water row.
  String get waterReminders => arabic ? 'تذكير الماية' : 'Water reminders';
  String get remindersTitle => arabic ? 'التذكيرات' : 'Reminders';
}

/// Quick picks fill the name and a usual unit only; the Player sets the amount.
const List<(String, String)> supplementQuickPicks = <(String, String)>[
  ('Creatine', 'g'),
  ('Whey protein', 'scoop'),
  ('Vitamin D', 'capsule'),
  ('Omega-3', 'capsule'),
  ('Magnesium', 'tablet'),
  ('Multivitamin', 'tablet'),
];
