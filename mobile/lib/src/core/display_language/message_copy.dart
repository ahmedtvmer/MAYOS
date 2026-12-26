import 'arabic_count.dart';
import 'ai_allowance_copy.dart';
import 'intake_copy.dart';

const Map<String, String> _specificEnglishErrors = <String, String>{
  'coach.roster_ai_unavailable.v1':
      'Roster questions are unavailable right now.',
  'coach.roster_ai_pro_required.v1':
      'Coach Pro is required to ask questions about the roster.',
  'program.edit.invalid_set_count.v1':
      'Working sets must be from 1 to 4.',
  'program.edit.exercise_not_available.v1':
      'That exercise is not available in the Exercise library.',
  'program.edit.day_limit.v1':
      'A training day can have at most 10 working-set exercises.',
  'program.movement_restricted.v1':
      'That exercise conflicts with a Movement restriction in your profile.',
  'food_swap.breakfast_needs_eggs.v1':
      'Breakfast needs eggs and cannot include meat, chicken, or fish. Choose eggs.',
  'food_swap.breakfast_needs_dairy.v1':
      'Breakfast needs dairy and cannot include meat, chicken, or fish. Choose milk, yogurt, or cheese.',
  'food_swap.main_meal_needs_animal_protein.v1':
      'Lunch and dinner need an animal protein. Choose meat, chicken, fish, eggs, or dairy.',
  'food_swap.doctor_protein_limit.v1':
      "This food would take the day over your doctor's protein limit. Choose a different food.",
  'food_swap.plan_changed.v1':
      'The Nutrition plan changed. Refresh meals and try again.',
  'food_swap.day_type_changed.v1':
      'The day type changed. Refresh meals and try again.',
  'food_swap.restrictions_or_library_changed.v1':
      'Food restrictions or the Food library changed. Refresh meals and try again.',
  'food_swap.food_not_allowed.v1':
      'This food is restricted, hidden, or is not a reviewed Staple food.',
  'food_swap.wrong_meal_part.v1':
      'Choose a food for this part of the meal.',
  'food_swap.same_food.v1':
      'Choose a different food for the Food swap.',
  'food_swap.only_for_today.v1':
      "Today's swap can only be made for today.",
  'food_swap.not_own_plan.v1':
      'Food swaps require your own Nutrition plan and Nutrition authority.',
  'food_swap.meals_unavailable.v1':
      "Meals aren't available yet.",
  'food_swap.last_animal_meal.v1':
      'At least one meal a day needs animal protein, and this is the only one. Choose another animal protein that fits it.',
  'food_swap.breakfast_no_meat.v1':
      'Breakfast cannot include meat, chicken, or fish. Choose another food.',
  'food_swap.not_for_breakfast.v1':
      'This food is not for breakfast. Choose another food.',
  'meal_edit.pro_required.v1':
      'Editing meals is part of Lifter Pro.',
  'nutrition_budget.pro_required.v1':
      'The food budget is part of Lifter Pro.',
  'nutrition_budget.coach_plan.v1':
      'Your Coach sets your meals.',
  'nutrition_budget.no_plan.v1':
      'Set up your Nutrition plan first.',
  'nutrition_budget.plan_on_hold.v1':
      'Your Nutrition plan is on hold.',
  'nutrition_budget.meals_off.v1':
      'Turn on planned meals first.',
  'nutrition_budget.no_prices.v1':
      'There are no food prices for this plan yet.',
  'nutrition_budget.meals_unavailable.v1':
      "MAYOS couldn't build these meals, so your plan stays as it was.",
  'nutrition_budget.not_available.v1':
      "The food budget isn't available right now.",
  'meal_offer.changed.v1':
      'Your Nutrition plan changed. Refresh and try again.',
  'meal_offer.unavailable.v1':
      "New meals don't fit your targets and Food restrictions yet, so your meals stay as they are.",
};

const Map<String, ({String english, String arabic})> _programImportMessages =
    <String, ({String english, String arabic})>{
  'program_import.file_too_large.v1': (
    english: 'This file is too large. Trim the sheet or remove extra rows, then try again.',
    arabic: 'الملف كبير جدًا. قلّل حجم الورقة أو احذف الصفوف الزائدة ثم أعد المحاولة.',
  ),
  'program_import.file_type.v1': (
    english: 'The file could not be read. Choose a valid XLSX or CSV file.',
    arabic: 'تعذر قراءة الملف. اختر ملف XLSX أو CSV صالحًا.',
  ),
  'program_import.file_invalid.v1': (
    english: 'The file could not be read. Choose a valid XLSX or CSV file.',
    arabic: 'تعذر قراءة الملف. اختر ملف XLSX أو CSV صالحًا.',
  ),
  'program_import.too_many_tabs.v1': (
    english: 'The workbook has too many sheets. Remove sheets and try again.',
    arabic: 'يحتوي الملف على أوراق كثيرة. قلّل عدد الأوراق ثم أعد المحاولة.',
  ),
  'program_import.sheet_empty.v1': (
    english: 'The file could not be read. Choose a valid XLSX or CSV file.',
    arabic: 'تعذر قراءة الملف. اختر ملف XLSX أو CSV صالحًا.',
  ),
  'program_import.tab_invalid.v1': (
    english: 'Choose a non-empty sheet from the workbook.',
    arabic: 'اختر ورقة عمل غير فارغة من الملف.',
  ),
  'program_import.too_many_rows.v1': (
    english: 'The sheet has more than 500 rows. Remove the extra rows and try again.',
    arabic: 'تحتوي الورقة على أكثر من 500 صف. احذف الصفوف الزائدة ثم أعد المحاولة.',
  ),
  'program_import.too_many_columns.v1': (
    english: 'The sheet has too many columns. Remove extra columns and try again.',
    arabic: 'تحتوي الورقة على أعمدة كثيرة. احذف الأعمدة الزائدة ثم أعد المحاولة.',
  ),
  'program_import.template_columns.v1': (
    english: 'Required columns are missing. Download the MAYOS template and add your data.',
    arabic: 'الأعمدة المطلوبة غير موجودة. نزّل قالب MAYOS وأضف بياناتك إليه.',
  ),
  'program_import.freeform_disabled.v1': (
    english: 'Free-form import is unavailable right now. Use the MAYOS template.',
    arabic: 'الاستيراد بالتنسيق الحر غير متاح الآن. استخدم قالب MAYOS.',
  ),
  'program_import.input_required.v1': (
    english: 'Provide either a file or pasted program text.',
    arabic: 'أرفق ملفًا أو الصق نص البرنامج.',
  ),
  'program_import.text_disabled.v1': (
    english: 'Plain-text import is unavailable right now.',
    arabic: 'استيراد النص غير متاح الآن.',
  ),
  'program_import.text_empty.v1': (
    english: 'Enter or upload program text.',
    arabic: 'أدخل نص البرنامج أو ارفع ملفًا نصيًا.',
  ),
  'program_import.text_encoding.v1': (
    english: 'Text files must use UTF-8 encoding.',
    arabic: 'يجب أن تكون الملفات النصية بترميز UTF-8.',
  ),
  'program_import.text_too_large.v1': (
    english: 'Shorten the program to 20,000 characters or fewer.',
    arabic: 'اجعل نص البرنامج 20,000 حرف أو أقل.',
  ),
  'program_import.interpretation_failed.v1': (
    english: 'The sheet could not be interpreted. Try the MAYOS template or simplify the layout.',
    arabic: 'تعذر فهم الورقة. جرّب قالب MAYOS أو بسّط تنسيق الورقة.',
  ),
  'program_import.model_busy.v1': (
    english: 'The import assistant is busy with another request. Try again in a minute.',
    arabic: 'مساعد الاستيراد مشغول بطلب آخر. حاول مرة أخرى بعد دقيقة.',
  ),
  'program_import.too_many_cells.v1': (
    english: 'The selected sheet is too large to interpret. Trim it to {max_cells} non-empty cells or fewer.',
    arabic: 'الورقة المحددة كبيرة جدًا لفهمها. قلّلها إلى {max_cells} خلية غير فارغة أو أقل.',
  ),
  'program_import.week_invalid.v1': (
    english: 'Enter a week number from 1 to 12.',
    arabic: 'أدخل رقم أسبوع من 1 إلى 12.',
  ),
  'program_import.unsupported_preserved_as_note.v1': (
    english: 'This prescription was approximated and its original text was kept in the exercise notes.',
    arabic: 'تم تقريب هذا الوصف مع إبقاء نصه الأصلي في ملاحظات التمرين.',
  ),
  'program_import.suggestions_unavailable.v1': (
    english: 'Automated exercise suggestions are unavailable. Search the library or create a Coach exercise.',
    arabic: 'اقتراحات التمارين غير متاحة الآن. ابحث في المكتبة أو أنشئ تمرينًا للمدرب.',
  ),
  'program_import.no_rows.v1': (
    english: 'There are no valid rows ready to import.',
    arabic: 'لا توجد صفوف صالحة للاستيراد بعد.',
  ),
  'program_import.exercise_invalid.v1': (
    english: 'Choose an Exercise library item or your own Coach exercise.',
    arabic: 'اختر تمرينًا من المكتبة أو تمرينًا أنشأته أنت.',
  ),
  'program_import.too_many_exercises.v1': (
    english: 'A training day can contain at most 14 exercises.',
    arabic: 'لا يمكن أن يزيد عدد التمارين في اليوم عن 14.',
  ),
  'program_import.invalid_day.v1': (
    english: 'Choose a training day from 1 to 5.',
    arabic: 'اختر يومًا تدريبيًا من 1 إلى 5.',
  ),
  'program_import.invalid_order.v1': (
    english: 'Enter an exercise order from 1 to 500.',
    arabic: 'أدخل ترتيبًا للتمرين من 1 إلى 500.',
  ),
  'program_import.invalid_sets.v1': (
    english: 'Working sets must be from 1 to 4.',
    arabic: 'يجب أن تكون مجموعات التدريب من 1 إلى 4.',
  ),
  'program_import.invalid_reps.v1': (
    english: 'Enter repetitions from 4 to 30.',
    arabic: 'أدخل تكرارات من 4 إلى 30.',
  ),
  'program_import.reps_required.v1': (
    english: 'Enter a repetition target or range.',
    arabic: 'أدخل هدفًا أو نطاقًا للتكرارات.',
  ),
  'program_import.reps_as_date.v1': (
    english: 'This looks like a date. Format the reps column as text and type the value again.',
    arabic: 'تبدو هذه القيمة تاريخًا. نسّق عمود التكرارات كنص ثم أعد كتابة القيمة.',
  ),
  'program_import.reps_approximated.v1': (
    english: 'The repetition prescription was approximated; check the note.',
    arabic: 'تم تقريب وصف التكرارات؛ راجع الملاحظة.',
  ),
  'program_import.invalid_effort.v1': (
    english: 'Enter a numeric RIR or RPE value.',
    arabic: 'أدخل قيمة رقمية لـ RIR أو RPE.',
  ),
  'program_import.rpe_converted.v1': (
    english: 'RPE was converted to RIR; check the note.',
    arabic: 'تم تحويل RPE إلى RIR؛ راجع الملاحظة.',
  ),
  'program_import.effort_approximated.v1': (
    english: 'Effort was approximated using the midpoint, then clamped to the supported range.',
    arabic: 'تم تقريب الجهد باستخدام المتوسط ثم حصره في النطاق المدعوم.',
  ),
  'program_import.conflicting_effort.v1': (
    english: 'The RIR and RPE values do not agree.',
    arabic: 'قيمة RIR لا تتفق مع قيمة RPE.',
  ),
  'program_import.invalid_rest.v1': (
    english: 'Rest must be from 0 to 3600 seconds.',
    arabic: 'يجب أن تكون الراحة من 0 إلى 3600 ثانية.',
  ),
  'program_import.exercise_required.v1': (
    english: 'Enter an exercise name.',
    arabic: 'أدخل اسم التمرين.',
  ),
  'program_import.exercise_name_too_long.v1': (
    english: 'Exercise names must be 120 characters or fewer.',
    arabic: 'يجب ألا يتجاوز اسم التمرين 120 حرفًا.',
  ),
  'program_import.day_name_too_long.v1': (
    english: 'Day names must be 100 characters or fewer.',
    arabic: 'يجب ألا يتجاوز اسم اليوم 100 حرف.',
  ),
  'program_import.tempo_too_long.v1': (
    english: 'Tempo must be 50 characters or fewer.',
    arabic: 'يجب ألا يتجاوز الإيقاع 50 حرفًا.',
  ),
  'program_import.notes_too_long.v1': (
    english: 'Notes must be 2000 characters or fewer.',
    arabic: 'يجب ألا تتجاوز الملاحظات 2000 حرف.',
  ),
  'program_import.conflicting_day_name.v1': (
    english: 'Use the same day name for each row with this day number.',
    arabic: 'استخدم اسم اليوم نفسه لكل الصفوف التي تحمل رقم اليوم هذا.',
  ),
  'program_import.load_preserved_as_note.v1': (
    english: 'Load is not supported yet; it was kept in the exercise notes.',
    arabic: 'وصف الحمل غير مدعوم بعد؛ أُبقي في ملاحظات التمرين.',
  ),
  'program_import.exercise_unresolved.v1': (
    english: 'No exact exercise match was found. Choose a suggestion or create your exercise.',
    arabic: 'لم يُعثر على تمرين مطابق تمامًا. اختر اقتراحًا أو أنشئ تمرينك.',
  ),
  'program_import.exercise_ambiguous.v1': (
    english: 'Several exercises match. Choose the correct suggestion.',
    arabic: 'تطابق عدة تمارين. اختر الاقتراح الصحيح.',
  ),
  // #323
  'program_import.group_invalid.v1': (
    english: 'Row {row}, column {column}: enter a positive whole number for the set group.',
    arabic: 'الصف {row}، العمود {column}: أدخل رقمًا صحيحًا موجبًا لمجموعة التمرين.',
  ),
};

class MessageCopy {
  const MessageCopy(this.languageCode);

  final String languageCode;
  bool get isArabic => languageCode == 'ar';
  AiAllowanceCopy get _allowanceCopy => AiAllowanceCopy(languageCode);

  String get unavailable =>
      isArabic ? 'تعذر عرض الرسالة.' : 'Message unavailable.';

  String get programFinalWeekStartedAlert => isArabic
      ? 'ينتهي البرنامج بعد هذا الأسبوع.'
      : 'Program ends after this week.';
  String get programFinalWeekCompletedAlert => isArabic
      ? 'اكتمل البرنامج التدريبي.'
      : 'The program block is complete.';

  String get badRequest => isArabic
      ? 'تعذر تنفيذ الطلب. راجع البيانات وحاول مجددًا.'
      : 'The request could not be completed.';

  String get unauthorized => isArabic
      ? 'تعذر التحقق من تسجيل الدخول. سجّل الدخول مجددًا.'
      : 'The request was not authorized.';

  String get forbidden => isArabic
      ? 'لا تملك صلاحية تنفيذ هذا الإجراء.'
      : 'You do not have permission to do that.';

  String get appUpdateRequired => isArabic
      ? 'يلزم تحديث MAYOS للمتابعة.'
      : 'Update MAYOS to continue.';

  String get notFound => isArabic ? 'لم يُعثر على المطلوب.' : 'Not found.';

  String get conflict => isArabic
      ? 'تعذر إتمام الطلب بسبب تعارض مع الحالة الحالية.'
      : 'The request conflicts with the current state.';

  String get invalidRequest => isArabic
      ? 'راجع البيانات المدخلة وحاول مرة أخرى.'
      : 'The request contains invalid fields.';

  String inputTooLong(int limit) => isArabic
      ? 'يجب ألا يتجاوز هذا الحقل ${arabicCountPhrase(
          limit,
          ArabicCountNoun.character,
          isolateCount: true,
        )}'
      : 'The field must be no longer than $limit characters.';

  String get rateLimited => isArabic
      ? 'وصل الطلب إلى الحد المسموح. حاول مرة أخرى لاحقًا.'
      : 'Too many requests. Please try again later.';

  String get aiRequestRateLimited => isArabic
      ? 'أرسلت طلبات كثيرة إلى المساعد. انتظر دقيقة ثم أعد المحاولة.'
      : 'Too many AI requests. Please wait a minute and try again.';

  String get aiDailyLimit => isArabic
      ? 'وصلت إلى حد استخدام المساعد اليوم. أعد المحاولة غدًا.'
      : 'You have reached your daily AI usage limit. Please try again tomorrow.';

  String aiAllowanceResourceCutoff(int remaining, String resetAt) =>
      _allowanceCopy.resourceCutoffError(remaining, resetAt);

  String aiAllowanceRequestsExhausted(String resetAt) =>
      _allowanceCopy.requestsExhausted(resetAt);

  String aiAllowanceRequestInProgress(int remaining, String resetAt) =>
      _allowanceCopy.requestInProgress(remaining, resetAt);

  String get aiAnswerTruncated => _allowanceCopy.answerTruncated;

  String get requestUnavailable => isArabic
      ? 'تعذر إكمال الطلب. حاول مجددًا.'
      : 'The service is unavailable. Please retry.';

  String get requestFailed => isArabic
      ? 'تعذر تنفيذ الطلب. حاول مجددًا.'
      : 'The request failed. Please try again.';

  String get chatFailure => isArabic
      ? 'تعذر على المساعد إكمال الرد. يُرجى إعادة المحاولة.'
      : 'The assistant is temporarily unavailable.';

  String get googleAlreadyLinked => isArabic
      ? 'حساب Google هذا مرتبط بالفعل بحساب MAYOS.'
      : 'This Google account is already linked to a MAYOS account.';

  String get programVersionMismatch => isArabic
      ? 'سُجلت هذه الحصة على إصدار أقدم من البرنامج.'
      : 'This workout was logged against an older program version.';

  String unrecognizedSplitOverride(List<String> acceptedValues) {
    final String values = acceptedValues.join(isArabic ? '، ' : ', ');
    return isArabic
        ? 'تقسيمة البرنامج التدريبي غير معروفة. التقسيمات المقبولة: ${_ltr(values)}.'
        : 'Unrecognized split override. Accepted split values: $values.';
  }

  String? programImportMessage(String code, {int? maxCells, int? row, String? column}) {
    final message = _programImportMessages[code];
    if (message == null) return null;
    final String text = isArabic ? message.arabic : message.english;
    if (code == 'program_import.too_many_cells.v1') {
      final String limit = maxCells == null
          ? (isArabic ? 'الحد المسموح' : 'the allowed limit')
          : (isArabic
              ? _ltr(_groupLimit(maxCells))
              : _groupLimit(maxCells));
      return text.replaceAll('{max_cells}', limit);
    }
    if (code == 'program_import.group_invalid.v1') {
      final String columnLabel = isArabic && column == 'group' ? 'المجموعة' : column ?? 'group';
      return text
          .replaceAll('{row}', row == null ? '—' : isArabic ? _ltr('$row') : '$row')
          .replaceAll('{column}', columnLabel);
    }
    return text;
  }

  String? specificError(String code, {int? limit}) {
    if (!isArabic) return _specificEnglishErrors[code];
    if (code == 'http.input_too_long.v1') {
      return limit == null
          ? null
          : 'يجب ألا يتجاوز هذا الحقل ${arabicCountPhrase(
              limit,
              ArabicCountNoun.character,
              isolateCount: true,
            )}';
    }
    final String? translation = _specificArabicErrors[code];
    if (translation == null) return null;
    if (translation.contains(_limitPlaceholder)) {
      if (limit == null) return null;
      return translation.replaceAll(
        _limitPlaceholder,
        arabicCountPhrase(
          limit,
          ArabicCountNoun.character,
          isolateCount: true,
        ),
      );
    }
    return translation;
  }

  String _groupLimit(int value) {
    final String digits = value.toString();
    final StringBuffer grouped = StringBuffer();
    for (int index = 0; index < digits.length; index++) {
      if (index > 0 && (digits.length - index) % 3 == 0) grouped.write(',');
      grouped.write(digits[index]);
    }
    return grouped.toString();
  }

  String? intakeCopy(String code) =>
      isArabic ? arabicIntakeCopy[code] : null;

  String missedExpectedDays(int count, String start, String end) {
    if (!isArabic) return missedExpectedDaysFallback(count, start, end);
    return 'فات اللاعب ${arabicCountPhrase(count, ArabicCountNoun.day)} '
        'من أيام التدريب المتوقعة (${_ltr(start)} إلى ${_ltr(end)})';
  }

  String missedExpectedDaysFallback(int count, String? start, String? end) =>
      'Missed $count expected training ${count == 1 ? 'day' : 'days'} '
      '(${start ?? '?'} to ${end ?? '?'})';

  String followUpDue(String date) => isArabic
      ? 'حان موعد المتابعة منذ ${_ltr(date)}'
      : 'Follow-up due since $date';

  String followUpDueFallback(String? date) =>
      'Follow-up due since ${date ?? 'an earlier date'}';

  String stalledSessions(int count, String? startDate) {
    if (!isArabic) {
      return 'Stalling — $count sessions without a personal record '
          '(since ${startDate ?? 'an earlier date'})';
    }
    final String since =
        startDate == null ? 'منذ تاريخ سابق' : 'منذ ${_ltr(startDate)}';
    return 'توقف التقدم: '
        '${arabicCountPhrase(count, ArabicCountNoun.trainingSession)} '
        'دون رقم قياسي شخصي ($since)';
  }

  String rollingReadinessDeload(double average) =>
      isArabic
          ? 'يوصى بتخفيف التدريب بسبب انخفاض الاستعداد في آخر 3 حصص تدريبية '
              '(المتوسط ${_ltr(average.toStringAsFixed(1))}/5)'
          : 'Deload recommended — Rolling readiness crash '
              '(avg ${average.toStringAsFixed(1)}/5)';

  String acuteReadinessDeload() =>
      isArabic
          ? 'يوصى بتخفيف التدريب بعد تسجيل الاستعداد بدرجة 1/5'
          : 'Deload recommended — Acute readiness floor (1/5 logged)';

  String highExertionDeload() =>
      isArabic
          ? 'يوصى بتخفيف التدريب بسبب ارتفاع نسبة مجموعات التدريب عند '
              'RIR 0.5 أو أقل مع انخفاض الاستعداد'
          : 'Deload recommended — High exertion density';

  String deloadChoice(String message, String? choice) {
    if (choice == 'apply') {
      return isArabic
          ? '$message · اختار اللاعب تطبيقه في الحصة التدريبية التالية فقط'
          : '$message · Player chose to apply it for the next workout only';
    }
    if (choice == 'undo') {
      return isArabic
          ? '$message · اختار اللاعب التراجع عنه للحصة التدريبية التالية فقط'
          : '$message · Player chose to undo it for the next workout only';
    }
    return message;
  }

  String deloadFallback(String? reason, Object? choice) {
    final String base =
        'Deload recommended — ${reason ?? 'Systemic fatigue'}';
    return switch (choice) {
      'apply' => '$base · Player chose to apply it for the next workout only',
      'undo' => '$base · Player chose to undo it for the next workout only',
      _ => base,
    };
  }

  String performanceRegression(String name, double delta, String badge) {
    final String sign = delta < 0 ? '−' : '+';
    if (!isArabic) {
      return 'Performance regression — $name: e1RM '
          '$sign${delta.abs().toStringAsFixed(1)} kg ($badge)';
    }
    return 'تراجع الأداء — ${_ltr(name)}: e1RM '
        '$sign${delta.abs().toStringAsFixed(1)} kg (${_ltr(badge)})';
  }

  String performanceRegressionFallback(
    String? name,
    double? delta,
    String? badge,
  ) {
    final String sign = delta == null ? '?' : delta < 0 ? '−' : '+';
    final String amount = delta == null ? '' : delta.abs().toStringAsFixed(1);
    return 'Performance regression — ${name ?? 'Exercise'}: e1RM '
        '$sign$amount kg (${badge ?? 'regression'})';
  }

  String get volumeReviewFallback => isArabic
      ? 'تتوفر مراجعة جديدة لمجموعات التدريب لهذا اللاعب.'
      : 'A new Volume review is ready for this player.';

  String profileChange(List<String> fields) {
    final List<String> labels = fields.map((String field) {
      return switch (field) {
        'injuries_or_limitations' =>
          isArabic ? 'الإصابات أو القيود' : 'Injuries or limitations',
        'equipment_access' =>
          isArabic ? 'المعدات المتاحة' : 'Equipment access',
        'movement_restrictions' =>
          isArabic ? 'قيود الحركة' : 'Movement restrictions',
        _ => '',
      };
    }).where((String label) => label.isNotEmpty).toList(growable: false);
    return isArabic
        ? 'تغير الملف التدريبي: ${labels.join('، ')}'
        : 'Training profile changed: ${labels.join(', ')}';
  }

  String assignmentNoticeRedeemed(String playerName) =>
      'قبل ${_ltr(playerName)} دعوتك للتدريب، وبدأت علاقة التدريب.';

  String assignmentNoticePause(
    String playerName,
    String startDate,
    String endDate,
  ) =>
      'حدّد ${_ltr(playerName)} فترة توقف عن التدريب من '
      '${_ltr(startDate)} إلى ${_ltr(endDate)}.';

  String assignmentNoticeMissedDays(
    String playerName,
    int count,
    String startDate,
    String endDate,
  ) =>
      'لم يتدرب ${_ltr(playerName)} في '
      '${arabicCountPhrase(
        count,
        ArabicCountNoun.day,
        afterPreposition: true,
      )} '
      'من أيام التدريب المتوقعة (${_ltr(startDate)} إلى '
      '${_ltr(endDate)}). راجع التنبيه في قائمة اللاعبين.';

  String assignmentNoticeFollowUp(String playerName, String dueOn) =>
      'حان موعد المتابعة مع ${_ltr(playerName)} منذ ${_ltr(dueOn)}. '
      'راجع التنبيه في قائمة اللاعبين.';

  String assignmentNoticeStall(String playerName) =>
      'يحتاج ${_ltr(playerName)} إلى الانتباه بسبب ثبات الأداء. '
      'راجع التنبيه في قائمة اللاعبين.';

  String assignmentNoticeDeload(String playerName) =>
      'يوصى بتخفيف التدريب للاعب ${_ltr(playerName)}. '
      'راجع التنبيه في قائمة اللاعبين.';

  String assignmentNoticeRegression(String playerName, String? exerciseName) {
    final String exerciseLabel =
        exerciseName == null ? 'تمرين' : _ltr(exerciseName);
    return 'تراجع الأداء لدى ${_ltr(playerName)} في $exerciseLabel. '
        'راجع التنبيه في قائمة اللاعبين.';
  }

  String assignmentNoticeProfileChange(String playerName) =>
      'غيّر ${_ltr(playerName)} الملف التدريبي. '
      'راجع التنبيه في قائمة اللاعبين.';

  String assignmentNoticePublished(int version) =>
      'نشر مدربك البرنامج التدريبي، الإصدار ${_ltr(version)}.';

  String assignmentNoticeRequestReceived(String playerName) =>
      'أرسل ${_ltr(playerName)} طلبًا لتغيير البرنامج التدريبي. '
      'راجعه في قائمة اللاعبين.';

  String assignmentNoticeDirectRequestApplied(int? version) {
    final String versionLabel = _assignmentNoticeVersionLabel(version);
    return 'طبّق مدربك التغيير على البرنامج التدريبي$versionLabel.';
  }

  String assignmentNoticePublishedRequestApplied(int? version) {
    final String versionLabel = _assignmentNoticeVersionLabel(version);
    return 'تم تنفيذ طلبك في البرنامج التدريبي الجديد$versionLabel.';
  }

  String _assignmentNoticeVersionLabel(int? version) => version == null
      ? ''
      : ' (الإصدار ${_ltr(version)})';

  String assignmentNoticeRequestDeclined(String reason) =>
      'رفض مدربك طلب تغيير البرنامج التدريبي: ${_bidiIsolate(reason)}';

  String profileChangeEvidence(
    Map<String, Map<String, String?>>? profileChanges,
    Map<String, Map<String, dynamic>>? injuryChanges,
    [List<Map<String, dynamic>> movementRestrictionConflicts = const <Map<String, dynamic>>[]]
  ) {
    const Map<String, String> englishLabels = <String, String>{
      'injuries_or_limitations': 'Injuries or limitations',
      'equipment_access': 'Equipment access',
      'movement_restrictions': 'Movement restrictions',
    };
    const Map<String, String> arabicLabels = <String, String>{
      'injuries_or_limitations': 'الإصابات أو القيود',
      'equipment_access': 'المعدات المتاحة',
      'movement_restrictions': 'قيود الحركة',
    };
    final Map<String, String> labels = isArabic ? arabicLabels : englishLabels;
    final List<String> profileEvidence = (profileChanges ?? const <String, Map<String, String?>>{})
        .entries
        .where((MapEntry<String, Map<String, String?>> entry) =>
            labels.containsKey(entry.key))
        .map((MapEntry<String, Map<String, String?>> entry) {
          final String before = _profileValue(entry.value['before']);
          final String after = _profileValue(entry.value['after']);
          return '${labels[entry.key]}: $before → $after';
        })
        .toList(growable: false);
    const Map<String, String> englishAreas = <String, String>{
      'knee': 'Knee', 'hip': 'Hip', 'lower_back': 'Lower back',
      'shoulder': 'Shoulder', 'elbow': 'Elbow', 'wrist': 'Wrist',
      'ankle': 'Ankle', 'neck': 'Neck',
    };
    const Map<String, String> arabicAreas = <String, String>{
      'knee': 'الركبة', 'hip': 'الورك', 'lower_back': 'أسفل الظهر',
      'shoulder': 'الكتف', 'elbow': 'الكوع', 'wrist': 'الرسغ',
      'ankle': 'الكاحل', 'neck': 'الرقبة',
    };
    const Map<String, String> englishStatuses = <String, String>{
      'reported': 'Reported', 'physician_seen': 'Physician seen', 'resolved': 'Resolved',
    };
    const Map<String, String> arabicStatuses = <String, String>{
      'reported': 'تم الإبلاغ', 'physician_seen': 'تمت مراجعة طبيب', 'resolved': 'تم التعافي',
    };
    final Map<String, String> areas = isArabic ? arabicAreas : englishAreas;
    final Map<String, String> statuses = isArabic ? arabicStatuses : englishStatuses;
    final List<String> injuryEvidence = (injuryChanges ?? const <String, Map<String, dynamic>>{})
        .values
        .map((Map<String, dynamic> item) {
          final String area = '${item['body_area'] ?? ''}';
          final String status = '${item['status'] ?? ''}';
          final String areaLabel = areas[area] ?? (isArabic ? 'منطقة غير محددة' : 'Unknown area');
          if (item['change'] == 'deleted') {
            return isArabic
                ? '$areaLabel: تم حذف سجل الإصابة'
                : '$areaLabel: Injury record removed';
          }
          final String statusLabel = statuses[status] ?? status;
          return '$areaLabel: $statusLabel';
        })
        .toList(growable: false);
    final List<String> conflictEvidence = movementRestrictionConflicts.map((Map<String, dynamic> item) {
      final String restriction = '${item['restriction'] ?? ''}';
      final String exercise = '${item['exercise_name'] ?? ''}';
      final String localizedRestriction = isArabic ? switch (restriction) {
        'Knee flexion' => 'ثني الركبة',
        'Loaded knee extension' => 'بسط الركبة مع حمل',
        'Hip adduction' => 'تقريب الورك',
        'Hip abduction' => 'إبعاد الورك',
        'Deep hip flexion' => 'ثني الورك العميق',
        'Spinal loading / flexion' => 'تحميل أو ثني العمود الفقري',
        'Overhead pressing' => 'الضغط فوق الرأس',
        'Pressing / fly (shoulder horizontal adduction under load)' => 'الضغط أو التفتيح تحت حمل',
        'Wrist loading' => 'تحميل الرسغ',
        _ => restriction,
      } : restriction;
      return isArabic
          ? 'تمرين متعارض: $exercise (قيد الحركة: $localizedRestriction)'
          : 'Conflicting exercise: $exercise (restriction: $localizedRestriction)';
    }).toList(growable: false);
    return <String>[...profileEvidence, ...injuryEvidence, ...conflictEvidence].join('\n');
  }

  String weightTrendEvidence(List<String> points, double? targetWeightKg) {
    final String evidence = points.map(_ltr).join(isArabic ? '، ' : '; ');
    final String target = targetWeightKg == null
        ? (isArabic ? 'غير متاح' : 'not available')
        : _ltr('${_formatMessageNumber(targetWeightKg)} kg');
    return isArabic
        ? 'نقاط الوزن المؤرخة: $evidence. الوزن المستهدف: $target.'
        : 'Dated weight points: $evidence. Target weight: $target.';
  }

  String weightTrendPoint(String date, String weight) =>
      isArabic ? _ltr('$date: $weight kg') : '$date: $weight kg';

  String weightOffTargetTrend(
    double changeKg,
    double targetWeightKg,
    int windowDays,
    double thresholdKg,
  ) =>
      isArabic
          ? 'ابتعد الوزن عن الهدف بمقدار '
              '${_ltr('${_formatMessageNumber(changeKg)} kg')} خلال آخر ${_ltr('$windowDays')} يومًا '
              '(حد التنبيه ${_ltr('${_formatMessageNumber(thresholdKg)} kg')}؛ '
              'الهدف ${_ltr('${_formatMessageNumber(targetWeightKg)} kg')}).'
          : 'Weight moved away from the target by '
              '${_formatMessageNumber(changeKg)} kg over $windowDays days '
              '(alert threshold ${_formatMessageNumber(thresholdKg)} kg; '
              'target ${_formatMessageNumber(targetWeightKg)} kg).';

  String _profileValue(String? value) {
    if (value == null || value.isEmpty) {
      return isArabic ? 'غير محدد' : 'Not set';
    }
    return isArabic ? _ltr(value) : value;
  }
}

const Map<String, String> _specificArabicErrors = <String, String>{
  'auth.invalid_credentials.v1': 'بيانات تسجيل الدخول غير صحيحة.',
  'auth.username_taken.v1': 'اسم المستخدم مستخدم بالفعل.',
  'auth.privacy_policy_required.v1': 'وافق على سياسة الخصوصية عشان تعمل حساب. لو مش شايف خانة الموافقة، حدّث التطبيق.',
  'auth.invalid_or_expired_token.v1': 'انتهت صلاحية تسجيل الدخول أو لم يعد صالحًا.',
  'auth.invalid_signup_ticket.v1': 'انتهت صلاحية التسجيل عبر Google أو لم يعد صالحًا.',
  'auth.signup_ticket_missing.v1': 'تعذر العثور على تذكرة التسجيل.',
  'assignment.none_active.v1': 'لا توجد علاقة تدريب نشطة.',
  'assignment.invite_invalid.v1': 'رمز الدعوة للتدريب مع مدرب غير صالح أو انتهت صلاحيته.',
  'assignment.self_assignment.v1': 'لا يمكنك تعيين نفسك مدربًا لك.',
  'assignment.already_assigned.v1': 'لديك علاقة تدريب نشطة بالفعل.',
  'assignment.consent_required.v1': 'اقبل علاقة التدريب صراحةً للمتابعة.',
  'assignment.roster_full.v1': 'قائمة اللاعبين لدى المدرب ممتلئة. اطلب دعوة جديدة لاحقًا.',
  'assignment.coach_roster_full.v1':
      'قائمة اللاعبين ممتلئة. أنهِ علاقة تدريب قبل إصدار دعوة أخرى.',
  'assignment.coach_capability_required.v1': 'تتطلب هذه العملية صلاحية المدرب.',
  'assignment.coach_profile_required.v1': 'أكمل إعداد ملف المدرب قبل إصدار الدعوات.',
  'assignment.invite_lifetime_invalid.v1': 'يجب أن تكون مدة الدعوة بالدقائق أكبر من صفر.',
  'assignment.not_participant.v1': 'لا تملك صلاحية إدارة علاقة التدريب هذه.',
  'assignment.already_ended.v1': 'انتهت علاقة التدريب هذه بالفعل.',
  'assignment.program_draft_exists.v1': 'توجد مسودة برنامج تدريبي مفتوحة لعلاقة التدريب هذه بالفعل.',
  'assignment.program_draft_changed.v1': 'تغيرت مسودة البرنامج أثناء إنشائها. أعد المحاولة.',
  'assignment.program_draft_invalid.v1': 'راجع تفاصيل البرنامج التدريبي وحاول مجددًا.',
  'assignment.check_in_invalid.v1': 'تعذر تسجيل التواصل. راجع البيانات وحاول مجددًا.',
  'assignment.not_found.v1': 'لم يُعثر على الإسناد.',
  'assignment.program_draft_not_found.v1': 'لم يُعثر على مسودة البرنامج التدريبي.',
  'assignment.notice_not_found.v1': 'لم يُعثر على الإشعار.',
  'assignment.request_invalid.v1': 'تعذر تنفيذ طلب علاقة التدريب. راجع البيانات وحاول مجددًا.',
  'program.no_active.v1': 'لا يوجد برنامج تدريبي نشط.',
  'program.template_not_found.v1': 'لم يُعثر على قالب البرنامج التدريبي.',
  'program.template_invalid.v1': 'راجع تفاصيل قالب البرنامج التدريبي وحاول مجددًا.',
  'program.source_changed.v1': 'تغيّر البرنامج منذ مراجعته. أعد التحميل وراجع مرة أخرى.',
  'program.coach_controls.v1': 'يتحكم مدربك في برنامجك التدريبي. اطلب منه إجراء التغييرات.',
  'program.substitution.day_not_found.v1': 'هذا اليوم غير موجود في برنامجك التدريبي الحالي.',
  'program.substitution.source_not_on_day.v1': 'هذا التمرين غير موجود في ذلك اليوم من برنامجك الحالي.',
  'program.substitution.replacement_is_source.v1': 'اختر تمرينًا بديلًا مختلفًا.',
  'program.substitution.replacement_not_found.v1': 'لم يُعثر على التمرين البديل.',
  'program.substitution.replacement_already_on_day.v1': 'التمرين البديل موجود بالفعل في اليوم المستهدف.',
  'program.substitution.restore_version_not_found.v1': 'لم يُعثر على إصدار البرنامج المطلوب استعادته.',
  'program.substitution.changed.v1': 'تغير البرنامج منذ هذا الاستبدال. حدّث البرنامج ثم أعد المحاولة.',
  'program.edit.day_not_found.v1': 'هذا اليوم غير موجود في برنامجك التدريبي الحالي.',
  'program.edit.exercise_not_on_day.v1': 'هذا التمرين غير موجود في ذلك اليوم من برنامجك الحالي.',
  'program.edit.duplicate_exercise.v1': 'لا يمكن أن يظهر أي تمرين من اليوم أكثر من مرة في تعديل البرنامج.',
  'program.edit.empty_day.v1': 'يجب أن يحتفظ اليوم التدريبي بتمرين واحد على الأقل ضمن مجموعات التدريب.',
  'program.edit.invalid_set_count.v1': 'يجب أن يكون عدد مجموعات التدريب من 1 إلى 4.',
  'program.edit.exercise_not_available.v1': 'هذا التمرين غير متاح في مكتبة التمارين.',
  'program.edit.day_limit.v1': 'يمكن أن يضم اليوم التدريبي 10 تمارين كحد أقصى ضمن مجموعات التدريب.',
  'program.movement_restricted.v1': 'هذا التمرين يتعارض مع حركة ممنوعة في ملفك التدريبي.',
  'program.edit.changed.v1': 'تغير البرنامج منذ بدء التعديل. حدّث البرنامج ثم حاول مرة أخرى.',
  'program_request.invalid_kind.v1': 'اختر استبدال تمرين أو تغيير تقسيم التدريب.',
  'program_request.reason_required.v1': 'أضف سببًا للطلب.',
  'program_request.reason_too_long.v1': 'يجب ألا يتجاوز سبب الطلب $_limitPlaceholder.',
  'program_request.direct_change.v1': 'يتحكم مدربك في برنامجك التدريبي. أرسل طلب تغيير إليه.',
  'program_request.no_active_program.v1': 'لا يوجد برنامج تدريبي نشط لتغييره.',
  'program_request.target_incomplete.v1': 'اختر اليوم والتمرين والتمرين البديل.',
  'program_request.same_replacement.v1': 'اختر تمرينًا بديلًا مختلفًا.',
  'program_request.day_not_in_program.v1': 'هذا اليوم غير موجود في برنامجك التدريبي الحالي.',
  'program_request.exercise_not_in_day.v1': 'هذا التمرين غير موجود في ذلك اليوم من برنامجك الحالي.',
  'program_request.replacement_not_found.v1': 'لم يُعثر على التمرين البديل.',
  'program_request.frequency_invalid.v1': 'يجب أن يتراوح عدد أيام التدريب أسبوعيًا بين 1 و5.',
  'program_request.split_too_long.v1': 'يجب ألا يتجاوز تفضيل تقسيم التدريب $_limitPlaceholder.',
  'program_request.not_found.v1': 'لم يُعثر على الطلب.',
  'program_request.not_pending.v1': 'لم يعد هذا الطلب قيد الانتظار.',
  'program_request.stale.v1': 'تغير البرنامج منذ إنشاء هذا الطلب. اطلب من اللاعب تحديثه.',
  'program_request.response_required.v1': 'أضف ردًا على الطلب.',
  'program_request.response_too_long.v1': 'يجب ألا يتجاوز الرد $_limitPlaceholder.',
  'program_request.selection_invalid.v1': 'تعذر اعتماد بعض طلبات تغيير البرنامج المحددة.',
  'intake.structured_active.v1': 'يوجد تسجيل منظم جارٍ بالفعل. أكمله قبل بدء تسجيل آخر.',
  'intake.in_progress.v1': 'يجري إنشاء البرنامج التدريبي لهذا التسجيل. انتظر ثم حاول مجددًا.',
  'coach.ai_unavailable.v1': 'مساعد المدرب غير متاح حاليًا.',
  'coach.roster_ai_unavailable.v1':
      'أسئلة قائمة اللاعبين غير متاحة حاليًا.',
  'coach.roster_ai_pro_required.v1':
      'تتطلب الأسئلة عن قائمة اللاعبين Coach Pro.',
  'media.unavailable.v1': 'تعذر تحميل الوسائط حاليًا. حاول مجددًا.',
  'media.not_found.v1': 'لم يُعثر على الوسائط المطلوبة.',
  'google.invalid_token.v1': 'تعذر التحقق من بيانات Google.',
  'apple.invalid_token.v1': 'تعذر التحقق من تسجيل الدخول عبر Apple.',
  'google.linked_elsewhere.v1': 'حساب Google هذا مرتبط بالفعل بحساب MAYOS آخر.',
  'google.different_account.v1': 'يوجد حساب Google مختلف مرتبط بهذا الحساب. افصله أولًا.',
  'google.unlink_password_required.v1':
      'عيّن كلمة مرور قبل فصل Google لتتمكن من تسجيل الدخول.',
  'recovery.invalid_or_expired_code.v1': 'رمز التحقق غير صالح أو انتهت صلاحيته.',
  'recovery.code_send_limit.v1': 'تعذر إرسال رمز التحقق الآن. حاول مجددًا لاحقًا.',
  'recovery.invalid_or_expired_token.v1':
      'رابط إعادة تعيين كلمة المرور غير صالح أو انتهت صلاحيته.',
  'coach_invite.invalid_code.v1': 'رمز دعوة تفعيل دور المدرب غير صالح أو انتهت صلاحيته.',
  'food_swap.breakfast_needs_eggs.v1':
      'الفطار لازم يكون فيه بيض ومينفعش يكون فيه لحمة أو فراخ أو سمك. اختار بيض.',
  'food_swap.breakfast_needs_dairy.v1':
      'الفطار لازم يكون فيه ألبان ومينفعش يكون فيه لحمة أو فراخ أو سمك. اختار لبن أو زبادي أو جبنة.',
  'food_swap.main_meal_needs_animal_protein.v1':
      'الغدا والعشا لازم يكون فيهم بروتين حيواني. اختار لحمة أو فراخ أو سمك أو بيض أو ألبان.',
  'food_swap.doctor_protein_limit.v1':
      'الأكلة دي هتعدّي حد البروتين اللي الدكتور حدده لليوم. اختار أكلة تانية.',
  'food_swap.plan_changed.v1':
      'خطة التغذية اتغيرت. حدّث الوجبات وجرّب تاني.',
  'food_swap.day_type_changed.v1':
      'نوع اليوم اتغير. حدّث الوجبات وجرّب تاني.',
  'food_swap.restrictions_or_library_changed.v1':
      'قيود الأكل أو مكتبة الأكلات اتغيرت. حدّث الوجبات وجرّب تاني.',
  'food_swap.food_not_allowed.v1':
      'الأكلة دي مش مسموحة في التبديل أو عليها قيد غذائي.',
  'food_swap.wrong_meal_part.v1':
      'اختار أكلة مناسبة للجزء ده من الوجبة.',
  'food_swap.same_food.v1':
      'اختار أكلة مختلفة للتبديل.',
  'food_swap.only_for_today.v1':
      'تبديل النهارده ينفع لليوم ده بس.',
  'food_swap.not_own_plan.v1':
      'التبديل متاح بس لما تكون إنت اللي بتتحكم في خطة التغذية بتاعتك.',
  'food_swap.meals_unavailable.v1':
      'الوجبات مش متاحة دلوقتي.',
  'food_swap.last_animal_meal.v1':
      'لازم وجبة واحدة على الأقل في اليوم يكون فيها بروتين حيواني، ودي الوجبة الوحيدة. اختار بروتين حيواني تاني يناسبها.',
  'food_swap.breakfast_no_meat.v1':
      'الفطار مينفعش يكون فيه لحمة أو فراخ أو سمك. اختار أكلة تانية.',
  'food_swap.not_for_breakfast.v1':
      'الأكلة دي مش للفطار. اختار أكلة تانية.',
  'meal_edit.pro_required.v1':
      'تعديل الوجبات جزء من Lifter Pro.',
  'nutrition_budget.pro_required.v1':
      'ميزانية الأكل جزء من Lifter Pro.',
  'nutrition_budget.coach_plan.v1':
      'الكوتش بتاعك هو اللي بيحدد وجباتك.',
  'nutrition_budget.no_plan.v1':
      'جهّز خطة التغذية بتاعتك الأول.',
  'nutrition_budget.plan_on_hold.v1':
      'خطة التغذية بتاعتك واقفة دلوقتي.',
  'nutrition_budget.meals_off.v1':
      'شغّل الوجبات المخططة الأول.',
  'nutrition_budget.no_prices.v1':
      'لسه مفيش أسعار للأكل اللي في الخطة دي.',
  'nutrition_budget.meals_unavailable.v1':
      'مقدرناش نجهّز الوجبات دي، فخطتك زي ما هي.',
  'nutrition_budget.not_available.v1':
      'ميزانية الأكل مش متاحة دلوقتي.',
  'meal_offer.changed.v1':
      'خطة التغذية بتاعتك اتغيرت. حدّث الصفحة وجرّب تاني.',
  'meal_offer.unavailable.v1':
      'مفيش وجبات جديدة مناسبة لأهدافك وقيودك الغذائية دلوقتي، فوجباتك هتفضل زي ما هي.',
};

const String _limitPlaceholder = 'الحد المحدد';

String _ltr(Object value) => '\u2066$value\u2069';

String _bidiIsolate(Object text) => '\u2068$text\u2069';

String _formatMessageNumber(double value) {
  final String fixed = value.toStringAsFixed(1);
  return fixed.endsWith('.0') ? fixed.substring(0, fixed.length - 2) : fixed;
}
