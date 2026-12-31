import '../app_failure.dart';
import '../password_policy.dart';
import '../checkpoint_ordinal.dart';
import '../effort.dart';
import '../exercise_filters.dart';
import '../personal_records.dart';
import '../program_load.dart';
import 'arabic_count.dart';
import 'ai_allowance_copy.dart';
import 'nutrition_copy.dart';
import 'message_resolver.dart';

/// Small hand-written app catalog entry point. Product copy is added here as
/// each surface joins the account Display language workflow.
const supportedDisplayLanguages = <String>{'en', 'ar'};

bool isSupportedDisplayLanguage(Object? value) =>
    value is String && supportedDisplayLanguages.contains(value);

String normalizeDisplayLanguage(Object? value) =>
    isSupportedDisplayLanguage(value) ? value! as String : 'en';

String exerciseNameOrFallback(String? name, String languageCode) {
  final String? normalizedName = name?.trim();
  if (normalizedName != null && normalizedName.isNotEmpty) return normalizedName;
  return MayosCopy(languageCode).exerciseFallbackName;
}

class MayosCopy {
  const MayosCopy(this.languageCode);
  final String languageCode;
  bool get isArabic => languageCode == 'ar';
  NutritionCopy get nutrition => NutritionCopy(languageCode);
  AiAllowanceCopy get _allowanceCopy => AiAllowanceCopy(languageCode);
  String get brandName => isArabic ? 'ميوس' : 'MAYOS';
  String get home => isArabic ? 'الرئيسية' : 'Home';
  String get offlineSavedData => isArabic
      ? 'أنت غير متصل، نعرض البيانات المحفوظة'
      : 'Offline, showing saved data';
  String get serviceUnavailable => isArabic
      ? 'واجهت MAYOS مشكلة. حاول مرة أخرى.'
      : 'MAYOS had a problem; try again.';
  String get program => isArabic ? 'البرنامج التدريبي' : 'Program';
  String get progress => isArabic ? 'التقدم' : 'Progress';
  String get nutritionTab => nutrition.tab;
  String get assistant => isArabic ? 'المساعد' : 'Assistant';
  String get aiAssistant => isArabic ? 'المساعد الذكي' : 'AI Assistant';
  String get profileLabel => isArabic ? 'الملف الشخصي' : 'Profile';
  String get checkpointReviewWaiting =>
      isArabic ? 'مراجعة محطة التقدم جاهزة' : 'Checkpoint review ready';
  String get tourSkip => isArabic ? 'تخطي' : 'Skip';
  String get featureGuideTitle => isArabic ? 'دليل الميزات' : 'Feature guide';
  String get whatsNewTitle => isArabic ? 'ما الجديد' : "What's new";
  String whatsNewRelease(int release) => switch (release) {
        1 || 4 => isArabic ? 'أكتوبر 2026' : 'October 2026',
        6 || 7 || 8 || 9 || 10 || 11 || 12 => isArabic ? 'نوفمبر 2026' : 'November 2026',
        13 || 14 || 15 || 16 || 17 || 18 || 19 || 20 || 21 || 22 || 23 => isArabic ? 'ديسمبر 2026' : 'December 2026',
        24 || 25 => isArabic ? 'يناير 2027' : 'January 2027',
        _ => isArabic ? 'إصدار $release' : 'Release $release',
      };
  String get whatsNewProfile => whatsNewTitle;
  String get whatsNewSinceLastVisit => isArabic ? 'منذ زيارتك الأخيرة' : 'Since your last visit';
  String get gotIt => isArabic ? 'حسنًا' : 'Got it';
  String get close => isArabic ? 'إغلاق' : 'Close';
  String get showMe => isArabic ? 'أرني' : 'Show me';
  String get tourBack => isArabic ? 'السابق' : 'Back';
  String get tourNext => isArabic ? 'التالي' : 'Next';
  String tourStepLabel(int step, int count) => isArabic
      ? '${_arabicDigits(step)} من ${_arabicDigits(count)}'
      : '$step OF $count';

  String _arabicDigits(int value) => value.toString().replaceAllMapped(
      RegExp(r'\d'),
      (Match match) => '٠١٢٣٤٥٦٧٨٩'[int.parse(match[0]!)]);
  String get requestFromCoach =>
      isArabic ? 'طلب من المدرب' : 'Request from coach';
  String get askAssistant => isArabic ? 'اسأل المساعد' : 'Ask the assistant';
  String get weakPoints => isArabic ? 'نقاط الضعف' : 'Weak points';
  String get weakPointsLead => isArabic ? 'اختر حتى نقطتي ضعف لتحسينهما.' : 'Choose up to two Weak points to improve.';
  String weakPointMuscle(String key) => switch (key) {
        'chest' => isArabic ? 'الصدر' : 'Chest',
        'upper_chest' => isArabic ? 'أعلى الصدر' : 'Upper chest',
        'back' || 'lats' => isArabic ? 'اللاتس (الظهر العريض)' : 'Lats',
        'traps' => isArabic ? 'الترابيس' : 'Traps',
        'rear_delts' => isArabic ? 'الأكتاف الخلفية' : 'Rear delts',
        'shoulders' => isArabic ? 'الأكتاف' : 'Shoulders',
        'side_delts' => isArabic ? 'الأكتاف الجانبية' : 'Side delts',
        'biceps' => isArabic ? 'العضلة ذات الرأسين' : 'Biceps',
        'triceps' => isArabic ? 'العضلة ثلاثية الرؤوس' : 'Triceps',
        'forearms' => isArabic ? 'الساعدان' : 'Forearms',
        'quads' => isArabic ? 'العضلة رباعية الرؤوس' : 'Quads',
        'hamstrings' => isArabic ? 'أوتار الركبة' : 'Hamstrings',
        'glutes' => isArabic ? 'عضلات المؤخرة' : 'Glutes',
        'adductors' => isArabic ? 'العضلات المقربة' : 'Adductors',
        'calves' => isArabic ? 'السمانة' : 'Calves',
        'abs' => isArabic ? 'عضلات البطن' : 'Abs',
        _ => key,
      };
  String focusExtraTag(String muscle, {required bool isWeeklySession}) {
    final String name = weakPointMuscle(muscle);
    if (isArabic) {
      return isWeeklySession
          ? 'تركيز: $name · حصة إضافية في الأسبوع'
          : 'تركيز: $name · مجموعات إضافية';
    }
    return isWeeklySession
        ? 'Focus: $name · extra weekly session'
        : 'Focus: $name · extra sets';
  }

  String get openAssistant => isArabic ? 'فتح المساعد' : 'Open assistant';
  String get wantDifferentProgramAskAssistant => isArabic
      ? 'هل تريد برنامجًا تدريبيًا مختلفًا؟ اسأل المساعد.'
      : 'Want a different program? Ask the assistant.';
  String get coachManagesProgram => isArabic
      ? 'يدير مدربك هذا البرنامج التدريبي.'
      : 'Your coach manages this program.';
  String coachPreparingProgram(String coachName) => isArabic
      ? 'مدربك $coachName يُعدّ برنامجك التدريبي. ستتدرب على برنامج مبدئي حتى ذلك الحين.'
      : "Your coach, $coachName, is preparing your program. You're on a starting program until then.";
  String get programChangeRequestSent => isArabic
      ? 'أُرسل طلب تغيير البرنامج التدريبي إلى مدربك.'
      : 'Your program change request was sent to your coach.';
  String get editDay => isArabic ? 'تعديل اليوم' : 'Edit day';
  String get addProgramExercise => isArabic ? 'إضافة تمرين إلى البرنامج' : 'Add exercise';
  String get equipmentAccessFilter => isArabic ? 'حسب المعدات المتاحة' : 'Equipment access';
  String get showAllEquipment => isArabic ? 'عرض كل المعدات' : 'Show all equipment';
  String get programVolumeWarningTitle => isArabic ? 'تنبيه بشأن حجم التدريب' : 'Volume warning';
  String get saveProgramEditAnyway => isArabic ? 'حفظ على أي حال' : 'Save anyway';
  String programVolumeWarning(String muscle, int sets, int ceiling) {
    const Map<String, String> arabicMuscles = <String, String>{
      'chest': 'الصدر', 'pectorals': 'الصدر', 'quads': 'العضلات الرباعية',
      'back': 'اللاتس (الظهر العريض)', 'lats': 'اللاتس (الظهر العريض)',
      'traps': 'الترابيس', 'upper back': 'الترابيس', 'mid back': 'الترابيس',
      'middle back': 'الترابيس', 'upper-back': 'الترابيس', 'mid-back': 'الترابيس',
      'middle-back': 'الترابيس', 'upper traps': 'الترابيس', 'mid traps': 'الترابيس',
      'middle traps': 'الترابيس', 'lower traps': 'الترابيس',
      'upper trapezius': 'الترابيس', 'mid trapezius': 'الترابيس',
      'middle trapezius': 'الترابيس', 'lower trapezius': 'الترابيس',
      'rhomboids': 'الترابيس', 'trapezius': 'الترابيس',
      'shoulders': 'الكتفين', 'glutes': 'الأرداف',
      'hamstrings': 'أوتار الركبة', 'calves': 'السمانة', 'abs': 'البطن',
      'biceps': 'العضلة ذات الرأسين', 'triceps': 'العضلة ثلاثية الرؤوس',
      'forearms': 'الساعدان', 'adductors': 'العضلات المقربة',
      'upper chest': 'أعلى الصدر',
      'front delts': 'الأكتاف الأمامية', 'side delts': 'الأكتاف الجانبية',
      'rear delts': 'الأكتاف الخلفية',
    };
    const Map<String, String> englishMuscles = <String, String>{
      'back': 'Lats', 'lats': 'Lats', 'traps': 'Traps',
      'upper back': 'Traps', 'mid back': 'Traps', 'middle back': 'Traps',
      'upper-back': 'Traps', 'mid-back': 'Traps', 'middle-back': 'Traps',
      'upper traps': 'Traps', 'mid traps': 'Traps', 'middle traps': 'Traps',
      'lower traps': 'Traps', 'upper trapezius': 'Traps', 'mid trapezius': 'Traps',
      'middle trapezius': 'Traps', 'lower trapezius': 'Traps',
      'rhomboids': 'Traps', 'trapezius': 'Traps',
    };
    final String normalized = muscle.toLowerCase();
    final String label = isArabic
        ? (arabicMuscles[normalized] ?? muscle)
        : (englishMuscles[normalized] ?? muscle);
    return isArabic
        ? 'سيصل تدريب $label إلى ${_ltr('$sets')} مجموعات أسبوعية، متجاوزًا الحد ${_ltr('$ceiling')}.'
        : '$label will reach $sets weekly working sets, above the $ceiling-set review ceiling.';
  }
  // #323
  String get amrapLabel => isArabic ? 'أكبر عدد ممكن من التكرارات' : 'AMRAP';
  String cardioMachineName(String machine) => (isArabic
      ? const <String, String>{
          'treadmill': 'جهاز المشي', 'stairmaster': 'جهاز الدرج',
          'bike': 'دراجة', 'elliptical': 'جهاز إليبتيكال',
          'rower': 'جهاز التجديف', 'outdoor_walk_run': 'مشي أو جري بالخارج',
          'outdoor': 'مشي أو جري بالخارج', 'other': 'أخرى',
        }
      : const <String, String>{
          'treadmill': 'Treadmill', 'stairmaster': 'Stairmaster',
          'bike': 'Bike', 'elliptical': 'Elliptical', 'rower': 'Rower',
          'outdoor_walk_run': 'Outdoor walk or run',
          'outdoor': 'Outdoor walk or run', 'other': 'Other',
        })[machine] ?? machine;
  String get cardioMachineLabel => isArabic ? 'جهاز الكارديو' : 'Cardio machine';
  String get cardioNone => isArabic ? 'بدون كارديو' : 'No cardio';
  String get cardioMinutesLabel => isArabic ? 'الدقائق' : 'Minutes';
  String get cardioMinutesMaxLabel => isArabic ? 'الحد الأقصى للدقائق' : 'Maximum minutes';
  String get cardioSpeedLabel => isArabic ? 'السرعة (كم/ساعة)' : 'Speed (km/h)';
  String get cardioInclineLabel => isArabic ? 'الميل (%)' : 'Incline (%)';
  String get cardioLevelLabel => isArabic ? 'المستوى' : 'Level';
  String get cardioWattsLabel => isArabic ? 'القدرة (واط)' : 'Watts';
  String get cardioDistanceLabel => isArabic ? 'المسافة (م)' : 'Distance (m)';
  String get cardioRangeError => isArabic
      ? 'أدخل قيمة ضمن النطاق المسموح.'
      : 'Enter a value within the allowed range.';
  String get cardioMinuteUnit => isArabic ? 'دقيقة' : 'min';
  String cardioMinutes(int minutes, {int? maximum}) {
    final String duration = '$minutes${maximum == null ? '' : '–$maximum'}';
    return isArabic ? '${_ltr(duration)} $cardioMinuteUnit' : '$duration $cardioMinuteUnit';
  }
  String cardioSpeedValue(num value) =>
      '${isArabic ? _ltr('$value') : value} ${isArabic ? 'كم/ساعة' : 'km/h'}';
  String cardioInclineValue(num value) =>
      '${isArabic ? _ltr('$value') : value}% ${isArabic ? 'ميل' : 'incline'}';
  String cardioLevelValue(num value) =>
      '${isArabic ? 'المستوى' : 'level'} ${isArabic ? _ltr('$value') : value}';
  String cardioWattsValue(num value) =>
      '${isArabic ? _ltr('$value') : value} ${isArabic ? 'واط' : 'W'}';
  String cardioDistanceValue(num value) =>
      '${isArabic ? _ltr('$value') : value} ${isArabic ? 'م' : 'm'}';
  String cardioSessionDuration(int? minutes) {
    if (!isArabic) return 'Cardio: $minutes min';
    return 'تمارين اللياقة: ${minutes == null ? 'غير محددة' : arabicCountPhrase(minutes, ArabicCountNoun.minute)}';
  }
  String get rirPerSetGroup => isArabic ? 'حسب مجموعة التدريب' : 'By set group';
  String removeExerciseNamed(String name) =>
      isArabic ? 'إزالة $name' : 'Remove $name';
  String decreaseProgramExerciseSets(String name) => isArabic
      ? 'تقليل مجموعات التدريب لتمرين $name'
      : 'Decrease working sets for $name';
  String increaseProgramExerciseSets(String name) => isArabic
      ? 'زيادة مجموعات التدريب لتمرين $name'
      : 'Increase working sets for $name';
  String programExerciseSetCount(String name, int count) => isArabic
      ? 'عدد مجموعات التدريب لتمرين $name: '
          '${arabicCountPhrase(count, ArabicCountNoun.trainingSet, isolateCount: true)}'
      : '$name: $count ${count == 1 ? 'working set' : 'working sets'}';
  String reorderProgramExercise(String name) =>
      isArabic ? 'إعادة ترتيب $name' : 'Reorder $name';
  String get programEditSaved => isArabic
      ? 'تم تحديث اليوم التدريبي في برنامجك.'
      : 'Training day updated in your program.';
  String programEditExerciseRefused(String name, String reason) => isArabic
      ? 'تعذّر حفظ $name: $reason'
      : "Couldn't save $name: $reason";
  String get programEditChanged => isArabic
      ? 'تغير برنامجك أثناء التعديل. لم تُحفظ تغييراتك.'
      : 'Your program changed while you were editing. Your changes were not saved.';
  String get programEditAuthorityChanged => isArabic
      ? 'يتحكم مدربك الآن في هذا البرنامج. لم تُحفظ تغييراتك.'
      : 'Your coach now controls this program. Your changes were not saved.';
  // #233 one-time offer to regenerate with the current program design.
  String get regenerateProgramOfferTitle => isArabic
      ? 'برنامج تدريبي بتصميم جديد'
      : 'A program with the new design';
  String get regenerateProgramOfferBody => isArabic
      ? 'يمكنك إنشاء نسخة جديدة من برنامجك باستخدام تصميم البرامج الحالي. سيبقى برنامجك الحالي محفوظًا.'
      : 'You can create a new version of your program with the current design. Your existing program will stay in your history.';
  String get focusMusclesRegenerateOfferBody => isArabic
      ? 'تغيّرت نقاط ضعفك. أعد إنشاء برنامجك التدريبي ليركّز عليها؟'
      : 'Your Weak points changed — rebuild your program to focus on them?';
  String get experienceRegenerateOfferBody => isArabic
      ? 'مستواك اتغيّر. نعيد إنشاء برنامجك عشان يناسبه؟'
      : 'Your level changed — rebuild your program to match it?';
  String get easierStartFinishedOfferBody => isArabic
      ? 'أول 4 أسابيع الأسهل خلصوا. نعيد إنشاء برنامجك على مستواك؟'
      : 'Your easier first 4 weeks are done — rebuild your program for your level?';
  String get designV3RegenerateOfferBody => isArabic
      ? 'أصبح تمرين Push يستهدف أعلى الصدر، ويمكنك الآن تحديد نقاط ضعفك.'
      : 'Push now trains upper chest; you can now set Weak points.';
  String get weakPointStepTitle => isArabic ? 'حدد نقاط ضعفك' : 'Set your Weak points';
  String get skipWeakPoints => isArabic ? 'تخطي' : 'Skip';
  String get regenerateProgramOfferAccept => isArabic
      ? 'إنشاء برنامج جديد'
      : 'Regenerate program';
  String get regenerateProgramOfferDismiss => isArabic ? 'إخفاء' : 'Dismiss';
  String get regenerateProgramOfferConfirmTitle => isArabic
      ? 'إنشاء نسخة جديدة من البرنامج؟'
      : 'Create a new program version?';
  String get regenerateProgramOfferConfirmBody => isArabic
      ? 'سيصبح البرنامج الجديد نشطًا، وسيظل برنامجك الحالي محفوظًا في السجل.'
      : 'The new program will become active, and your current program will remain in your history.';
  String get back => isArabic ? 'رجوع' : 'Back';
  String get retry => isArabic ? 'إعادة المحاولة' : 'Retry';
  String get cancel => isArabic ? 'إلغاء' : 'Cancel';
  String get clear => isArabic ? 'مسح' : 'Clear';
  String get send => isArabic ? 'إرسال' : 'Send';
  String get understood => isArabic ? 'فهمت' : 'I understand';
  String get recoveryEmailReminderTitle =>
      isArabic ? 'تحقق من البريد الإلكتروني للاسترداد' : 'Verify your recovery email';
  String get recoveryEmailReminderBody => isArabic
      ? 'لم يتم التحقق من البريد الإلكتروني للاسترداد. يلزم التحقق منه لاستعادة كلمة المرور.'
      : 'Your recovery email is not verified. Password recovery needs a verified email address.';
  String get addRecoveryEmailReminderTitle =>
      isArabic ? 'ضيف بريد إلكتروني للاسترداد' : 'Add a recovery email';
  String get addRecoveryEmailReminderBody => isArabic
      ? 'من غير بريد إلكتروني للاسترداد مش هتقدر ترجّع كلمة المرور لو نسيتها.'
      : "Without a recovery email you can't reset your password if you forget it.";
  String get later => isArabic ? 'لاحقًا' : 'Later';
  String get verifyNow => isArabic ? 'تحقق الآن' : 'Verify now';
  String get addEmail => isArabic ? 'ضيف البريد' : 'Add email';
  String get beforeYouStart => isArabic ? 'قبل أن تبدأ' : 'Before you start';
  String get clearChatHistory =>
      isArabic ? 'مسح سجل المحادثة' : 'Clear chat history';
  String get clearChatHistoryQuestion =>
      isArabic ? 'هل تريد مسح سجل المحادثة؟' : 'Clear chat history?';
  String get clearChatHistoryConfirmation => isArabic
      ? 'سيؤدي هذا إلى حذف سجل محادثتك مع المساعد نهائيًا.'
      : 'This permanently deletes your assistant chat history.';
  String get sessionDebrief => isArabic ? 'ملخص الحصة' : 'Session debrief';
  String get messageAssistant =>
      isArabic ? 'أرسل رسالة إلى المساعد' : 'Message your assistant';
  // Chat photo attachments (#901).
  String get chatAddPhotos => isArabic ? 'أضف صور' : 'Add photos';
  String get chatPhotoCamera => isArabic ? 'الكاميرا' : 'Camera';
  String get chatPhotoGallery => isArabic ? 'من المعرض' : 'Gallery';
  String get chatRemovePhoto => isArabic ? 'شيل الصورة' : 'Remove photo';
  String get chatPhoto => isArabic ? 'صورة' : 'Photo';
  String get chatPhotoUnsupported => isArabic
      ? 'تعذّر قراءة الصورة دي. جرّب صورة تانية.'
      : "This photo can't be read. Try another one.";
  String get chatPhotoTooLarge => isArabic
      ? 'الصورة دي كبيرة أوي وماينفعش تتبعت.'
      : 'This photo is too large to send.';
  String chatCharactersLeft(int count) => isArabic
      ? 'المتبقي: ${arabicCountPhrase(
          count,
          ArabicCountNoun.character,
          isolateCount: true,
        )}'
      : '$count character${count == 1 ? '' : 's'} left';
  String get assistantFeedbackUp =>
      isArabic ? 'إجابة مفيدة' : 'Good reply';
  String get assistantFeedbackDown =>
      isArabic ? 'إجابة غير مفيدة' : 'Bad reply';
  String get assistantFeedbackMenu =>
      isArabic ? 'خيارات الإجابة' : 'Reply options';
  String get assistantFeedbackCopy =>
      isArabic ? 'نسخ' : 'Copy';
  String get assistantFeedbackCopied =>
      isArabic ? 'تم النسخ' : 'Copied';
  String get assistantFeedbackReport =>
      isArabic ? 'إبلاغ' : 'Report';
  String get assistantFeedbackReportTitle => isArabic
      ? 'ما الخطأ في هذه الإجابة؟'
      : 'What was wrong with this reply?';
  String get assistantFeedbackReportRequired => isArabic
      ? 'اختر سببًا واحدًا على الأقل لإرسال الإبلاغ.'
      : 'Choose at least one reason to send the report.';
  String get assistantFeedbackReportNote =>
      isArabic ? 'أضف ملاحظة (اختياري)' : 'Add a note (optional)';
  String get assistantFeedbackReportSend =>
      isArabic ? 'إرسال الإبلاغ' : 'Send report';
  String get assistantFeedbackReportSent =>
      isArabic ? 'تم إرسال الإبلاغ' : 'Report sent';
  String get assistantFeedbackReported =>
      isArabic ? 'أبلغت عن هذه الإجابة' : 'You reported this reply';
  String get assistantFeedbackShowAnyway =>
      isArabic ? 'إظهار على أي حال' : 'Show anyway';
  String assistantFeedbackReason(String reason) => switch (reason) {
        'offensive' => isArabic ? 'مسيء' : 'Offensive',
        'unsafe_advice' => isArabic ? 'نصيحة غير آمنة' : 'Unsafe advice',
        'wrong_information' => isArabic ? 'معلومات خاطئة' : 'Wrong information',
        'not_helpful' => isArabic ? 'غير مفيد' : 'Not helpful',
        'didnt_understand' => isArabic ? 'لم يفهم سؤالي' : "Didn't understand me",
        _ => isArabic ? 'سبب آخر' : 'Other',
      };
  String lifterDailyAllowance(int? requestLimit) =>
      _allowanceCopy.lifterDailyAllowance(requestLimit);
  String coachDailyAllowance(int? requestLimit) =>
      _allowanceCopy.coachDailyAllowance(requestLimit);
  String get aiResourceSafeguardDisclosure =>
      _allowanceCopy.resourceSafeguardDisclosure;
  String lifterAllowanceSummary(int remaining, String resetAt) =>
      _allowanceCopy.allowanceSummary(remaining, resetAt);
  String lifterAllowanceExhausted(String resetAt) =>
      _allowanceCopy.requestsExhausted(resetAt);
  String coachAllowanceSummary(int remaining, String resetAt) =>
      _allowanceCopy.coachAllowanceSummary(remaining, resetAt);
  String coachAllowanceExhausted(String resetAt) =>
      _allowanceCopy.coachRequestsExhausted(resetAt);
  String coachAllowanceWarning(int remaining, String resetAt) =>
      _allowanceCopy.coachResourceWarning(remaining, resetAt);
  String coachAllowanceCutoff(int remaining, String resetAt) =>
      _allowanceCopy.coachResourceCutoff(remaining, resetAt);
  String aiAllowanceWarning(int remaining, String resetAt) =>
      _allowanceCopy.resourceWarning(remaining, resetAt);
  String aiAllowanceCutoff(int remaining, String resetAt) =>
      _allowanceCopy.resourceCutoff(remaining, resetAt);
  String get aiAnswerTruncated => _allowanceCopy.answerTruncated;
  String get offline => isArabic ? 'غير متصل' : 'Offline';
  String get offlineBanner =>
      isArabic ? 'أنت غير متصل بالإنترنت' : "You're offline";
  String get updateRequiredTitle =>
      isArabic ? 'حدّث MAYOS' : 'Update MAYOS';
  String get updateRequiredMessage => isArabic
      ? 'يلزم تحديث MAYOS للمتابعة. ستبقى حصصك التدريبية المحفوظة على هذا الهاتف، وستتم مزامنتها تلقائيًا بعد التحديث.'
      : 'Update MAYOS to continue. Your saved workouts will stay on this phone and sync automatically after the update.';
  String get updateRequiredButton =>
      isArabic ? 'التحديث من Google Play' : 'Update on Google Play';
  String get updateAvailableBanner =>
      isArabic ? 'فيه تحديث جديد لـ MAYOS' : 'New MAYOS update available';
  String get updateAvailableButton => isArabic ? 'حدّث' : 'Update';
  String get updateAvailableHide => isArabic ? 'إخفاء' : 'Hide';
  String get updateStoreUnavailable =>
      isArabic ? 'تعذّر فتح Google Play.' : 'Could not open Google Play.';
  String get offlineChatSaved => isArabic
      ? 'غير متصل — يعرض سجل المحادثة المحفوظ. يتطلب الإرسال اتصالًا بالإنترنت.'
      : 'Offline — showing saved chat history. Sending needs a connection.';
  String get chatNeedsConnection => isArabic
      ? 'يتطلب استخدام المحادثة اتصالًا بالإنترنت.'
      : 'Chat needs a connection.';
  String get chatReconnectRetry => isArabic
      ? 'المحادثة تتطلب اتصالًا. اتصل بالإنترنت ثم أعد المحاولة.'
      : 'Chat needs a connection. Reconnect and retry.';
  String get assistantDidNotFinish => isArabic
      ? 'لم يكمل المساعد الرد. يُرجى إعادة المحاولة.'
      : 'The assistant did not finish. Please retry.';
  String get clearingHistoryNeedsConnection => isArabic
      ? 'يتطلب مسح السجل اتصالًا بالإنترنت.'
      : 'Clearing history needs a connection.';
  String get askAssistantAboutTraining => isArabic
      ? 'اسأل المساعد عن التدريب أو الأسلوب أو برنامجك التدريبي.'
      : 'Ask your assistant about training, technique, or your program.';
  String get acceptDisclosureToStartChatting => isArabic
      ? 'وافق على الإفصاح لبدء المحادثة.'
      : 'Accept the disclosure to start chatting.';
  String get hostedChatDisclosure => isArabic
      ? 'يستخدم المساعد نموذج ذكاء اصطناعي مستضاف. مع كل رسالة تُرسل إلى مزوده رسالتك وآخر 10 رسائل واسمك المفضل وإعدادات المساعد، وملخص قصير لبيانات تدريبك: ملفك وإصاباتك وبرنامجك وآخر تمارينك وتغذية اليوم والتفضيلات والمعلومات التي حفظتها. تُرسل أيضًا أي تفاصيل إضافية يبحث عنها في هذه الرسالة، بما فيها سجل الطعام وأسماء أطعمتك الخاصة. قد يكشف النص الحر هويتك؛ تجنب كتابة ما لا ترغب في معالجته هناك.'
      : 'Chat uses a hosted AI model. Every message sends it your message, last 10 chat messages, preferred name, assistant settings and a short summary of your training data: profile, injuries, program, recent workouts, today’s Nutrition, and the preferences and facts you saved. More details it looks up for this turn, including Food log entries and your Personal food names, are sent too. Free text can identify you; avoid details you do not want processed there.';
  String get acceptDisclosureToEnableChat => isArabic
      ? 'وافق على الإفصاح أعلاه لتفعيل المحادثة.'
      : 'Accept the disclosure above to enable chat.';
  String get enableCoaching => isArabic ? 'تفعيل التدريب' : 'Enable coaching';
  String get coachCode => isArabic ? 'رمز المدرب من MAYOS' : 'MAYOS coach code';
  String get enterCoachCode => isArabic
      ? 'أنا مدرب — أدخل رمز المدرب'
      : "I'm a coach — enter coach code";
  String get skipForNow => isArabic ? 'تخطي الآن' : 'Skip for now';
  String get createMyProgram =>
      isArabic ? 'إنشاء برنامجي التدريبي' : 'Create my program';
  String get aboutYou => isArabic ? 'عنك' : 'About you';
  String get training => isArabic ? 'التدريب' : 'Training';
  String get healthAndRecovery =>
      isArabic ? 'الصحة والتعافي' : 'Health & recovery';
  String get startIntake => isArabic ? 'بدء الإجابة' : 'Start intake';
  String get setupOwnTraining =>
      isArabic ? 'إعداد تدريبك' : 'Set up your own training';
  String get setupLead => isArabic
      ? 'يحتاج وضع اللاعب إلى إجابات قصيرة لإعداد برنامجك التدريبي. ستبقى مهامك التدريبية كما هي.'
      : 'Player mode needs a short intake before it can build your program. Your coaching stays as it is.';
  String get backToCoachMode =>
      isArabic ? 'العودة إلى وضع المدرب' : 'Back to Coach mode';
  String get playerMode => isArabic ? 'وضع اللاعب' : 'Player mode';
  String get coachMode => isArabic ? 'وضع المدرب' : 'Coach mode';
  String get switchMode => isArabic ? 'تبديل الوضع' : 'Switch mode';
  String get ownTraining => isArabic ? 'تدريبك الشخصي' : 'Your own training';
  String get rosterAlertsProfile => isArabic
      ? 'قائمة اللاعبين والتنبيهات والطلبات والمساعد والملف الشخصي'
      : 'Your roster, alerts, requests, assistant, and profile';
  String accountMode(bool coach) => isArabic
      ? 'الحساب والوضع. الوضع الحالي: ${coach ? 'وضع المدرب' : 'وضع اللاعب'}'
      : 'Account and mode. Current: ${coach ? 'Coach' : 'Player'} mode';
  String get checkpointReview =>
      isArabic ? 'مراجعة محطة التقدم' : 'Checkpoint review';
  String get checkpointLabel => isArabic ? 'محطة تقدم' : 'Checkpoint';
  String checkpointAt(int number) => isArabic
      ? '$checkpointLabel ${_ltr('$number')}'
      : '$checkpointLabel $number';
  String get openYourReview => isArabic ? 'افتح المراجعة' : 'Open your review';
  String checkpointRatingPart(String? code, String fallback) => switch (code) {
        'consistency' => isArabic ? 'الاتساق' : 'Consistency',
        'progression' => isArabic ? 'التقدم' : 'Progression',
        'volume_trend' => isArabic ? 'اتجاه حجم التدريب' : 'Volume trend',
        _ => fallback,
      };
  String checkpointRatingLabel(String? code, String fallback) =>
      switch (code) {
        'strong' => isArabic ? 'قوي' : 'Strong',
        'steady' => isArabic ? 'مستقر' : 'Steady',
        'needs_attention' =>
          isArabic ? 'يحتاج إلى اهتمام' : 'Needs attention',
        'not_enough_weeks' =>
          isArabic ? 'لا توجد أسابيع كافية بعد' : 'Not enough weeks yet',
        'holding' => isArabic ? 'ثابت' : 'Holding',
        'not_enough_data' =>
          isArabic ? 'لا توجد بيانات كافية' : 'Not enough data',
        'rising' => isArabic ? 'متزايد' : 'Rising',
        'falling' => isArabic ? 'متناقص' : 'Falling',
        _ => fallback,
      };
  String originalReviewTextLanguage(String language) => isArabic
      ? 'لغة النص الأصلي: ${language == 'ar' ? 'العربية' : 'الإنجليزية'}'
      : 'Original text language: ${language == 'ar' ? 'Arabic' : 'English'}';
  String get noActiveProgram =>
      isArabic ? 'لا يوجد برنامج تدريبي نشط' : 'No active program';
  String get generateProgramForNextSession => isArabic
      ? 'أنشئ برنامجًا تدريبيًا لعرض حصتك التالية هنا.'
      : 'Generate a program to see your next session here.';
  String get goToProgram =>
      isArabic ? 'الانتقال إلى البرنامج التدريبي' : 'Go to Program';
  String get thisWeek => isArabic ? 'هذا الأسبوع' : 'This week';
  // Home (#790).
  static const List<String> _englishWeekdaysShort = <String>[
    'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun',
  ];
  static const List<String> _arabicWeekdays = <String>[
    'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد',
  ];
  String weekdayShort(int weekday) =>
      (isArabic ? _arabicWeekdays : _englishWeekdaysShort)[weekday - 1];
  String homeTodayLabel(int weekday) =>
      isArabic ? 'اليوم · ${weekdayShort(weekday)}' : 'Today · ${weekdayShort(weekday)}';
  String homeExerciseCount(int count) {
    if (!isArabic) return count == 1 ? '1 exercise' : '$count exercises';
    if (count == 1) return 'تمرين واحد';
    if (count == 2) return 'تمرينان';
    return count <= 10 ? '${_ltr('$count')} تمارين' : '${_ltr('$count')} تمرينًا';
  }
  String homeMoreExercises(int count) =>
      isArabic ? '+ ${_ltr('$count')} أخرى' : '+ $count more';
  String get homeRestDay => isArabic ? 'يوم راحة' : 'Rest day';
  String homeNextDayOn(String dayName, int? weekday) =>
      weekday == null ? dayName : '$dayName · ${weekdayShort(weekday)}';
  String get homePreview => isArabic ? 'معاينة' : 'Preview';
  String homeLastSession(String splitName, {required bool today}) => isArabic
      ? 'آخر حصة: $splitName · ${today ? 'اليوم' : 'أمس'}'
      : 'Last session: $splitName · ${today ? 'today' : 'yesterday'}';
  String get homeNutritionToday =>
      isArabic ? 'التغذية اليوم' : 'Nutrition today';
  String homeCalories(double eaten, num? target) {
    final String value = _groupedWhole(eaten);
    if (target == null) {
      return isArabic ? '${_ltr(value)} سعرة' : '$value kcal';
    }
    final String goal = _groupedWhole(target.toDouble());
    return isArabic ? '${_ltr('$value / $goal')} سعرة' : '$value / $goal kcal';
  }
  String homeProtein(double eaten, num? target) {
    final String value = _groupedWhole(eaten);
    if (target == null) {
      return isArabic ? 'بروتين ${_ltr(value)} جم' : 'Protein $value g';
    }
    final String goal = _groupedWhole(target.toDouble());
    return isArabic
        ? 'بروتين ${_ltr('$value / $goal')} جم'
        : 'Protein $value / $goal g';
  }
  String get homeSetNutritionTargets => isArabic
      ? 'حدّد أهداف التغذية لترى تقدّمك اليومي'
      : 'Set Nutrition targets to see daily progress';
  String homeProgramLine(String name, int currentWeek, int weekCount, int weeklyFrequency) =>
      weekCount > 1
          ? (isArabic
              ? '$name · الأسبوع ${_ltr('$currentWeek')} من ${_ltr('$weekCount')}'
              : '$name · week $currentWeek of $weekCount')
          : '$name · ${programFrequency(weeklyFrequency)}';
  String homeMostTrained(String muscle) =>
      isArabic ? 'الأكثر: $muscle' : 'Most: $muscle';
  String get homeLatestPr => isArabic ? 'آخر رقم قياسي' : 'Latest PR';
  String get homeNoPrYet => isArabic ? 'لا يوجد بعد' : 'None yet';
  String get homeNoSetsYet => isArabic ? 'لا مجموعات بعد' : 'No sets yet';
  static String _groupedWhole(double value) {
    final String digits = value.round().abs().toString();
    final StringBuffer out = StringBuffer(value < 0 ? '-' : '');
    for (int i = 0; i < digits.length; i++) {
      if (i > 0 && (digits.length - i) % 3 == 0) out.write(',');
      out.write(digits[i]);
    }
    return out.toString();
  }
  String get personalRecords =>
      isArabic ? 'الأرقام القياسية الشخصية' : 'Personal records';
  String get logWorkout => isArabic ? 'تسجيل حصة تدريبية' : 'Log workout';
  // #297 Program load and the current e1RM estimate when one is available.
  String programLoadLine(String kind, double value, {double? estimatedKg}) {
    final String amount = ProgramLoad.formatValue(value);
    if (kind == 'kg') {
      return isArabic ? '\u2066$amount kg\u2069' : '$amount kg';
    }
    final String estimate = estimatedKg == null
        ? ''
        : ' ≈ ${ProgramLoad.formatValue(estimatedKg)} kg';
    return isArabic
        ? '\u2066$amount% e1RM$estimate\u2069'
        : '$amount% e1RM$estimate';
  }
  String get substituteExercise =>
      isArabic ? 'تبديل تمرين في البرنامج' : 'Substitute exercise';
  String get substituteExerciseQuestion =>
      isArabic ? 'هل تريد تبديل تمرين في البرنامج؟' : 'Substitute exercise?';
  String get substitute => isArabic ? 'تبديل' : 'Substitute';
  String get substitutionUndone =>
      isArabic
          ? 'تم التراجع عن تبديل التمرين في البرنامج.'
          : 'Substitution undone.';
  String get undo => isArabic ? 'تراجع' : 'Undo';
  String get moreExerciseActions =>
      isArabic ? 'المزيد من الخيارات للتمرين' : 'More actions for exercise';
  String get checkpoints => isArabic ? 'محطات التقدم' : 'Checkpoints';
  String get noCheckpointsYet =>
      isArabic ? 'لا توجد محطات تقدم بعد.' : 'No Checkpoints yet.';
  String get strength => isArabic ? 'القوة' : 'Strength';
  String get volume => isArabic ? countedSets : 'Volume';
  String get estimatedOneRepMax =>
      isArabic ? 'الحد الأقصى التقديري لتكرار واحد' : 'Estimated 1RM';
  String get recentSessions => isArabic ? 'الحصص الأخيرة' : 'Recent sessions';
  String get viewExercise => isArabic ? 'عرض التمرين' : 'View exercise';
  String get countedSets =>
      isArabic ? 'مجموعات محسوبة لكل عضلة' : 'Weighted sets';
  String get days => isArabic ? 'أيام' : 'days';
  String get day => isArabic ? 'يوم' : 'day';
  String alsoReplaceOnOtherDays(int count) => isArabic
      ? 'استبدل أيضًا في ${arabicCountPhrase(count, ArabicCountNoun.day, afterPreposition: true)} ${count == 2 ? 'آخرين' : count >= 11 ? 'آخر' : count == 1 ? 'آخر' : 'أخرى'}'
      : 'Also replace on $count other days';
  String lastDaysCountedSetsPerMuscle(int count) => isArabic
      ? 'آخر ${arabicCountPhrase(count, ArabicCountNoun.day, afterPreposition: true)} · $workingSetsPerMuscle'
      : 'Last $count days · $workingSetsPerMuscle';
  String get allLoggedSessions =>
      isArabic ? 'كل الحصص المسجلة' : 'all logged sessions';
  String get backTooltip => isArabic ? 'رجوع' : 'Back';
  String get connectionFailure => isArabic
      ? 'يتطلب هذا اتصالًا بالإنترنت. لم يتغير شيء.'
      : 'This needs a connection. Nothing was changed.';
  String get unavailableLink => isArabic
      ? 'تعذر فتح هذا الرابط في المتصفح.'
      : 'Could not open this link in your browser.';
  String get watchExerciseVideo => isArabic ? 'مشاهدة فيديو التمرين' : 'Watch exercise video';
  String get unavailablePrivacyPolicy => isArabic
      ? 'تعذر فتح سياسة الخصوصية في المتصفح.'
      : 'Could not open the privacy policy in your browser.';
  String get omittedImage => isArabic ? 'صورة محذوفة' : 'Image omitted';
  String get pageNotFound => isArabic ? 'الصفحة غير موجودة' : 'Page not found';
  String get pageMissingLead => isArabic
      ? 'الصفحة التي تبحث عنها غير موجودة أو نُقلت.'
      : 'The page you are looking for does not exist or has moved.';
  String get goToHome => isArabic ? 'الانتقال إلى الرئيسية' : 'Go to home';
  String get brandTagline =>
      isArabic ? 'تقدّمٌ مدروس.' : 'Progress, Engineered.';
  String get noPlanAvailable => isArabic
      ? 'لا تتوفر خطة لهذا الحساب.'
      : 'No plan is available for this account.';
  String get playerPlanLabel => isArabic ? 'اللاعب' : 'Lifter';
  String get coachPlanLabel => isArabic ? 'المدرب' : 'Coach';
  String get ongoingPlanNotTrial => isArabic
      ? 'خطة مستمرة — ليست فترة تجريبية.'
      : 'Ongoing plan — not a trial.';
  String get includedFeatures =>
      isArabic ? 'ما الذي تتضمنه' : "What's included";
  String get automaticTrainingProgram =>
      isArabic ? 'برنامج تدريبي تلقائي' : 'Automatic training program';
  String get weeklyVolumeAndRecords => isArabic
      ? 'لوحة مجموعات التدريب والأرقام القياسية الأسبوعية'
      : 'Weekly volume and personal-record dashboard';
  String get coachingAssignmentBenefit =>
      isArabic ? 'علاقة تدريب مع مدربك' : 'Coaching assignment with your coach';
  String get coachProfileAndInvites => isArabic
      ? 'الملف الشخصي للمدرب ودعوات اللاعبين'
      : 'Coach profile and player invites';
  String get activeRosterWithStatus => isArabic
      ? 'قائمة اللاعبين النشطة وحالة علاقات التدريب'
      : 'Active roster with assignment status';
  String get canEndAssignments => isArabic
      ? 'إنهاء علاقات التدريب في أي وقت'
      : 'End or revoke assignments at any time';

  /// Renders typed app failures in one place and preserves server details.
  String failureMessage(FailureMessage failure) => switch (failure) {
        ServerFailureMessage serverFailure => resolveStructuredMessage(
            messageCode: serverFailure.messageCode,
            messageParams: serverFailure.messageParams,
            englishFallback: serverFailure.safeEnglishFallback,
            displayLanguage: languageCode,
          ),
        AppFailureMessage(:final id, :final englishMessage, :final value) =>
          !isArabic
              ? englishMessage
              : switch (id) {
                  AppFailureId.cannotReachService =>
                    'أنت غير متصل بالإنترنت. سنعيد المحاولة عند عودة الاتصال.',
                  AppFailureId.serviceUnavailable =>
                    serviceUnavailable,
                  AppFailureId.requestFailed =>
                    'فشل الطلب (\u2066$value\u2069).',
                  AppFailureId.serviceRejected => 'رفضت الخدمة هذا الطلب.',
                  AppFailureId.mutationNeedsConnection => connectionFailure,
                  AppFailureId.invalidServiceData =>
                    'أعادت الخدمة بيانات بصيغة غير صالحة.',
                  AppFailureId.recoveryEmailNotConfirmed =>
                    'تعذر تأكيد البريد الإلكتروني للاسترداد. حاول مجددًا.',
                  AppFailureId.programVersionMismatch =>
                    'سُجلت هذه الحصة على إصدار أقدم من البرنامج.',
                  AppFailureId.coachProgramChanged =>
                    'تغيّر برنامج اللاعب. راجعه ثم أعد اعتماده.',
                  AppFailureId.invalidCheckInData =>
                    'أعادت الخدمة بيانات سجلات التواصل بصيغة غير صالحة.',
                  AppFailureId.invalidAssignmentNotices =>
                    'أعادت الخدمة بيانات الإشعارات بصيغة غير صالحة.',
                  AppFailureId.invalidProgramRequestData =>
                    'أعادت الخدمة بيانات طلبات البرنامج التدريبي بصيغة غير صالحة.',
                  AppFailureId.invalidProfileData =>
                    'أعادت الخدمة بيانات الملف الشخصي بصيغة غير صالحة.',
                  AppFailureId.invalidTrainingScheduleData =>
                    'أعادت الخدمة بيانات جدول التدريب بصيغة غير صالحة.',
                  AppFailureId.profileUpdateRequired =>
                    'تحتاج الخدمة إلى تحديث قبل تعديل هذا الملف. حاول مجددًا لاحقًا.',
                  AppFailureId.passwordResetFallback => resetPasswordFallback,
                  AppFailureId.chatAccountNotSignedIn => youAreNotSignedIn,
                  AppFailureId.chatReconnectRetry => chatReconnectRetry,
                  AppFailureId.assistantDidNotFinish => assistantDidNotFinish,
                  AppFailureId.clearingHistoryNeedsConnection =>
                    clearingHistoryNeedsConnection,
                  AppFailureId.draftNotSignedIn => 'لم تسجل الدخول.',
                  AppFailureId.draftUnavailable => 'لم تعد هذه الحصة متاحة.',
                  AppFailureId.draftMustBeSynced =>
                    'لا يمكن تصحيح إلا الحصص المتزامنة.',
                  AppFailureId.unexpectedSyncStatus =>
                    'أعادت الخدمة حالة غير متوقعة (\u2066$value\u2069).',
                  AppFailureId.googleUseWebButton =>
                    'استخدم زر تسجيل الدخول عبر Google للمتابعة.',
                  AppFailureId.googleNotConfigured =>
                    'تسجيل الدخول عبر Google غير مهيأ في هذا الإصدار.',
                  AppFailureId.googleUnavailable =>
                    'تسجيل الدخول عبر Google غير متاح على هذا الجهاز.',
                  AppFailureId.googleFailed =>
                    'فشل تسجيل الدخول عبر Google. حاول مجددًا.',
                  AppFailureId.googleMissingToken =>
                    'لم يُعِد Google رمز تسجيل الدخول. حاول مجددًا.',
                  AppFailureId.googleCannotReach =>
                    'تعذر الاتصال بـ Google. تحقق من اتصالك وحاول مجددًا.',
                  AppFailureId.googleDeleteCancelled =>
                    'أُلغي تسجيل الدخول عبر Google. لم يُحذف حسابك.',
                },
      };
  String warmupPrescription(int sets, int reps, int restSeconds) => isArabic
      ? '${_ltr('$sets × $reps')} · ${restTime(restSeconds)}'
      : '$sets × $reps · rest ${restSeconds}s';
  String get deloadApplied =>
      isArabic ? 'تم تطبيق تخفيف التدريب' : 'Deload applied';
  String get deloadSuggested =>
      isArabic ? 'اقتُرح تخفيف التدريب' : 'Deload suggested';
  String get fatigueSignalDetected =>
      isArabic ? 'ظهرت إشارة إلى الإرهاق.' : 'Fatigue signal detected.';
  String deloadChangeSummary({
    required bool applied,
    required bool suggested,
    required double volumeMultiplier,
    required double? intensityCapRpe,
  }) {
    final List<String> changes = <String>[];
    if (volumeMultiplier < 1.0) {
      final int targetVolume = (volumeMultiplier * 100).round();
      changes.add('خُفضت المجموعات إلى ${_ltr('$targetVolume%')} من البرنامج');
    }
    if (intensityCapRpe != null) {
      changes.add(
        'ضُبط الجهد عند RIR ${_ltr(minRirLabel(intensityCapRpe))}',
      );
    }
    if (changes.isEmpty) {
      return applied
          ? 'لم تُطبق تغييرات على المجموعات أو RIR.'
          : 'لم تُقترح تغييرات على المجموعات أو RIR. أُبلغ مدربك.';
    }
    final String action = applied ? 'تم التطبيق' : 'عند التطبيق';
    final String coachNote = suggested ? ' أُبلغ مدربك.' : '';
    return '$action: ${changes.join(' · ')}.$coachNote';
  }

  String pendingWorkoutDrafts(int count) => isArabic
      ? '${arabicCountPhrase(count, ArabicCountNoun.workoutDraft)} بانتظار المزامنة'
      : '$count ${count == 1 ? 'workout draft' : 'workout drafts'} waiting to sync';
  String daysInWeek(int value) => isArabic
      ? '${arabicCountPhrase(value, ArabicCountNoun.day)} في الأسبوع'
      : '$value ${value == 1 ? 'day' : 'days'} per week';
  String moreActionsForExercise(String exerciseName) => isArabic
      ? 'المزيد من الخيارات للتمرين $exerciseName'
      : 'More actions for $exerciseName';
  String onboardingProgress(int answered, int total) => isArabic
      ? 'التقدم: أُجيب عن $answered من $total'
      : 'Progress: $answered of $total answered';
  String dayCount(int count) =>
      isArabic ? arabicCountPhrase(count, ArabicCountNoun.day) : '$count days';
  String programFrequency(int count) => isArabic
      ? '${arabicCountPhrase(count, ArabicCountNoun.day)} في الأسبوع'
      : '$count ${count == 1 ? 'day' : 'days'}/week';
  String programWeekLabel(int current, int total) => isArabic
      ? 'الأسبوع ${_ltr('$current')} من ${_ltr('$total')}'
      : 'Week $current of $total';
  String get programDayNext => isArabic ? 'التالي' : 'Next';
  String get programDayDone => isArabic ? 'تم' : 'Done';
  String get previousProgramWeek =>
      isArabic ? 'الأسبوع السابق' : 'Previous week';
  String get nextProgramWeek => isArabic ? 'الأسبوع التالي' : 'Next week';
  String programDayCounts(int exercises, int sets) => isArabic
      ? '${arabicCountPhrase(exercises, ArabicCountNoun.exercise)} · ${arabicCountPhrase(sets, ArabicCountNoun.group)}'
      : '$exercises ${exercises == 1 ? 'exercise' : 'exercises'} · $sets ${sets == 1 ? 'set' : 'sets'}';
  String programWarmupSummary(int count) => isArabic
      ? '$warmup · ${arabicCountPhrase(count, ArabicCountNoun.movement)}'
      : '$warmup · $count ${count == 1 ? 'move' : 'moves'}';
  String get programFinalWeek => isArabic
      ? 'الأسبوع الأخير في برنامجك التدريبي'
      : "Your program's final week";
  String programFromTemplate(String name) => isArabic
      ? 'من القالب: ${_ltr(name)}'
      : 'From template: $name';
  String get waitingForCoachNextBlock => isArabic
      ? 'بانتظار المرحلة التالية من مدربك'
      : "Waiting for your coach's next block";
  String get programBlockCompleteChooseNext => isArabic
      ? 'اكتملت مرحلة البرنامج. اختر ما تريد فعله بعد ذلك.'
      : 'Your program block is complete. Choose what comes next.';
  String get repeatFromWeekOne => isArabic
      ? 'كرّر من الأسبوع ${_ltr('1')}'
      : 'Repeat from week 1';
  String get generateNewProgram => isArabic
      ? 'أنشئ برنامجًا تدريبيًا جديدًا'
      : 'Generate a new program';
  String get reviewing => isArabic ? 'مراجعة' : 'Review';
  String get continueAction => isArabic ? 'متابعة' : 'Continue';
  String greetingFor(DateTime now) => isArabic
      ? (now.hour < 5
          ? 'مساء الخير'
          : now.hour < 12
              ? 'صباح الخير'
              : now.hour < 17
                  ? 'طاب يومك'
                  : 'مساء الخير')
      : (now.hour < 5
          ? 'Good evening'
          : now.hour < 12
              ? 'Good morning'
              : now.hour < 17
                  ? 'Good afternoon'
                  : 'Good evening');
  String get noSetsLastWeek => isArabic
      ? 'لم تُسجل مجموعات خلال آخر ${arabicCountPhrase(7, ArabicCountNoun.day)}.'
      : 'No sets logged in the last 7 days.';
  String get noPersonalRecords =>
      isArabic ? 'لا توجد أرقام قياسية شخصية بعد.' : 'No personal records yet.';
  String personalRecordType(String type) =>
      switch (PrRecordKind.fromRecordType(type)) {
        PrRecordKind.weight => isArabic ? 'أثقل وزن' : 'Heaviest weight',
        PrRecordKind.e1rm => isArabic ? 'أفضل e1RM' : 'Best e1RM',
        PrRecordKind.mostReps =>
          isArabic ? 'أكبر عدد من التكرارات' : 'Most reps',
        null => type,
      };
  String personalRecordReps(int count) => isArabic
      ? arabicCountPhrase(count, ArabicCountNoun.repetition, isolateCount: true)
      : '$count reps';
  String get loadHomeFailed =>
      isArabic ? 'تعذر تحميل الصفحة الرئيسية.' : 'Could not load your home.';
  String get savedProgramNote => isArabic
      ? 'يعرض البرنامج التدريبي المحفوظ.'
      : 'Showing your saved program.';
  String get noSetsRecordedForExercise => isArabic
      ? 'لا توجد مجموعات مسجلة لهذا التمرين بعد. سجّل حصة تدريبية لبدء متابعة التقدم.'
      : 'No sets recorded for this exercise yet. Log a workout to start a trend.';
  String countedSetsMetric(
    num total, {
    bool roundNearInteger = false,
  }) {
    final num displayTotal =
        roundNearInteger && (total - total.roundToDouble()).abs() < 0.05
            ? total.roundToDouble()
            : total;
    final String count = _formatCount(displayTotal);
    if (!isArabic) return '$count weighted sets';
    if (displayTotal == displayTotal.roundToDouble()) {
      final int integerCount = displayTotal.round();
      if (integerCount == 1) return 'مجموعة محسوبة واحدة لكل عضلة';
      if (integerCount == 2) return 'مجموعتان محسوبتان لكل عضلة';
      return '${arabicCountPhrase(integerCount, ArabicCountNoun.group, isolateCount: true)} محسوبة لكل عضلة';
    }
    return '${_ltr(count)} مجموعة محسوبة لكل عضلة';
  }

  String get noTrainingHistory =>
      isArabic ? 'لا يوجد سجل تدريب بعد' : 'No training history yet';
  String get homeHistoryLead => isArabic
      ? 'سجّل حصة تدريبية لعرض تقدم القوة ومجموعات التدريب لكل تمرين هنا.'
      : 'Log a workout and your strength trend, volume, and per-exercise history will show here.';
  String get noActiveProgramYet => isArabic
      ? 'لا يوجد برنامج تدريبي نشط بعد. أكمل إعدادك لإنشاء برنامج.'
      : 'No active program yet. Complete onboarding to build one.';
  String get everyExerciseMatchInDay => isArabic
      ? 'كل النتائج موجودة بالفعل في هذا اليوم.'
      : 'Every match is already in this day.';
  String get everyExerciseMatchInWorkout => isArabic
      ? 'كل النتائج موجودة بالفعل في هذه الحصة.'
      : 'Every match is already in this workout.';
  String get savedProgramBanner => isArabic
      ? 'يعرض البرنامج التدريبي المحفوظ'
      : 'Showing saved program';
  String get warmup => isArabic ? 'الإحماء' : 'Warm-up';
  String get workingSets => isArabic ? 'مجموعات التدريب' : 'Working sets';
  String get cardio => isArabic ? 'تمارين اللياقة' : 'Cardio';
  String get formerCoach => isArabic ? 'المدرب السابق' : 'Former coach';
  String get publishedByCoach =>
      isArabic ? 'نشره مدربك' : 'Published by your coach';
  String get suggestedSubstitutes =>
      isArabic ? 'التمارين البديلة المقترحة' : 'Suggested substitutes';
  String get searchExerciseCatalog =>
      isArabic ? 'ابحث في مكتبة التمارين' : 'Search the exercise catalog';
  String get primaryMuscle => isArabic ? 'العضلة الأساسية' : 'Primary muscle';
  String primaryMuscleFilterLabel(int selectedCount) => selectedCount == 0
      ? primaryMuscle
      : '$primaryMuscle ($selectedCount)';
  String primaryMuscleLabel(String muscle) {
    switch (muscle.trim().toLowerCase()) {
      case 'shoulders':
        return isArabic ? 'الأكتاف' : 'Shoulders';
      case 'core':
        return isArabic ? 'عضلات الجذع' : 'Core';
    }
    for (final PrimaryMuscle primaryMuscle in primaryMuscles) {
      if (primaryMuscle.apiValue.toLowerCase() == muscle.trim().toLowerCase()) {
        return isArabic ? primaryMuscle.arabicLabel : primaryMuscle.apiValue;
      }
    }
    return muscle;
  }
  String get primaryAction => isArabic ? 'الحركة الأساسية' : 'Primary action';
  String primaryActionFilterLabel(int selectedCount) => selectedCount == 0
      ? primaryAction
      : '$primaryAction ($selectedCount)';

  String get secondaryActions =>
      isArabic ? 'الحركات الثانوية' : 'Secondary actions';
  String primaryActionLabel(String action) {
    for (final PrimaryAction item in primaryActions) {
      if (item.apiValue == action) {
        return isArabic ? item.arabicLabel : action;
      }
    }
    return action;
  }

  String get equipmentCategory => isArabic ? 'فئة المعدات' : 'Equipment category';
  String get equipmentCategoryFilterShort => isArabic ? 'الفئة' : 'Category';

  String equipmentCategoryLabel(String category) {
    for (final EquipmentCategory item in equipmentCategories) {
      if (item.apiValue == category) {
        return isArabic ? item.arabicLabel : item.apiValue;
      }
    }
    return category;
  }

  String get loadType => isArabic ? 'نوع التحميل' : 'Load type';
  String get loadTypeFilterShort => isArabic ? 'التحميل' : 'Load';

  String loadTypeLabel(String value) {
    for (final LoadType item in loadTypes) {
      if (item.apiValue == value) {
        if (isArabic) return item.arabicLabel;
        switch (value) {
          case 'selectorized':
            return 'Pin-loaded';
          case 'plate_loaded':
            return 'Plate-loaded';
          case 'unknown':
            return 'Unknown';
        }
      }
    }
    return value;
  }

  String get done => isArabic ? 'تم' : 'Done';
  String get addUnplannedExercise =>
      isArabic ? 'إضافة تمرين غير مخطط' : 'Add unplanned exercise';
  String get search => isArabic ? 'بحث' : 'Search';
  String get typeExerciseName =>
      isArabic ? 'أدخل اسم تمرين للبحث.' : 'Type an exercise name to search.';
  String get noMatchingExercise =>
      isArabic ? 'لم يُعثر على تمرين مطابق.' : 'No matching exercise found.';
  String noMuscleExerciseMatched(String muscle) => isArabic
      ? 'لم يُعثر على تمرين لعضلة \u2066$muscle\u2069.'
      : 'No $muscle exercise matched.';
  String muscleFilterLabel(String muscle) =>
      isArabic ? 'العضلة: \u2066$muscle\u2069' : 'Muscle: $muscle';
  String get clearMuscleFilter =>
      isArabic ? 'مسح مرشح العضلة' : 'Clear the muscle filter';
  String warmupSetCount(int count) => isArabic
      ? arabicCountPhrase(
          count,
          ArabicCountNoun.warmupSet,
          isolateCount: true,
        )
      : '$count ${count == 1 ? 'warm-up set' : 'warm-up sets'}';
  String get programNeedsRefresh => isArabic
      ? 'تغير برنامجك. حدّث الصفحة قبل تبديل التمرين.'
      : 'Your program changed. Refresh before substituting.';
  String get programAuthorityChanged => isArabic
      ? 'تغيرت صلاحية تعديل البرنامج مجددًا. حاول مرة أخرى.'
      : 'Program authority changed again. Try once more.';
  String get programChangedChooseAgain => isArabic
      ? 'تغير البرنامج. اختر التمرين والبديل مرة أخرى.'
      : 'The program changed. Choose the exercise and replacement again.';
  String get authorityChangedDirectSwap => isArabic
      ? 'تغيرت صلاحية تعديل البرنامج. جارٍ تبديل تمرين في البرنامج مباشرة.'
      : 'Program authority changed. Continuing with direct substitution.';
  String get authorityChangedRequestCoach => isArabic
      ? 'تغيرت صلاحية تعديل البرنامج. جارٍ إرسال طلب إلى مدربك.'
      : 'Program authority changed. Opening a request for your coach.';
  String substitutionRequestSent(String oldExercise, String newExercise) =>
      isArabic
          ? 'طُلب من مدربك تبديل $oldExercise بـ $newExercise.'
          : 'Your coach has been asked to replace $oldExercise with $newExercise.';
  String substitutionApplied(String oldExercise, String newExercise) => isArabic
      ? 'تم تبديل تمرين في البرنامج من $oldExercise إلى $newExercise.'
      : '$oldExercise replaced with $newExercise.';
  String noSetsForExercise(String name) => isArabic
      ? 'لا توجد مجموعات مسجلة لهذا التمرين بعد. سجّل حصة تدريبية لبدء متابعة التقدم.'
      : 'No sets recorded for $name yet. Log a workout to start a trend.';
  String get oneSessionTrendNeedsMore => isArabic
      ? 'سُجلت حصة واحدة فقط. يلزم تسجيل حصتين على الأقل لمتابعة التقدم.'
      : 'Only one session logged. A trend needs at least two sessions.';
  String get bodyWeight => isArabic ? 'وزن الجسم' : 'Body weight';
  String get targetWeight => isArabic ? 'الوزن المستهدف' : 'Target weight';
  String targetWeightLabel(String value) => isArabic
      ? '$targetWeight · ${_ltr('$value kg')}'
      : '$targetWeight · $value kg';
  String chartReferenceValue(String label, String value, String unit) =>
      isArabic ? '$label: ${_ltr('$value $unit')}' : '$label: $value $unit';
  String get logWeight => isArabic ? 'تسجيل الوزن' : 'Log weight';
  String get weightHistoryEmpty => isArabic
      ? 'سجّل وزنك لبدء متابعة التغيّر عبر الوقت.'
      : 'Log your weight to start tracking changes over time.';
  String get addWeightEntry => isArabic ? 'إضافة وزن اليوم' : 'Add today’s weight';
  String get weightEntryTitle => isArabic ? 'تسجيل الوزن' : 'Log today’s weight';
  String weightEntrySaved(String date) => isArabic
      ? 'تم تسجيل الوزن بتاريخ \u2066$date\u2069.'
      : 'Weight logged for $date.';
  String get weightKg => isArabic ? 'الوزن (\u2066kg\u2069)' : 'Weight (kg)';
  String weightRange(String minimum, String maximum) => isArabic
      ? 'يجب أن يكون الوزن بين ${_ltr('$minimum kg')} و${_ltr('$maximum kg')}.'
      : 'Weight must be between $minimum and $maximum kg.';
  String countedSetsLogged(int days) => isArabic
      ? 'لم تُسجل مجموعات محسوبة لكل عضلة خلال آخر ${arabicCountPhrase(days, ArabicCountNoun.day, afterPreposition: true)}.'
      : 'No weighted sets logged in the last $days days.';
  String get countedSetsExplanation => isArabic
      ? 'تُحسب مجموعة التدريب بقيمة 1 للعضلة الأساسية و0.5 لكل عضلة مساعدة.'
      : 'Primary muscle counts 1 per working set, each secondary 0.5.';
  String get logToSeeHistory => isArabic
      ? 'سجّل حصة تدريبية لعرض تقدم القوة ومجموعات التدريب وسجل كل تمرين هنا.'
      : 'Log a workout and your strength trend, volume, and per-exercise records will appear here.';
  String chartNoSessions(String metric, String exercise) => isArabic
      ? 'لا توجد حصص مسجلة لتمرين $exercise في مقياس $metric.'
      : '$metric for $exercise: no sessions.';
  String chartOneSession(String metric, String exercise, String date,
          String value, String unit) =>
      isArabic
          ? '$metric لتمرين $exercise: حصة واحدة بتاريخ $date، $value $unit.'
          : '$metric for $exercise: 1 session on $date, $value $unit.';
  String chartManySessions(String metric, String exercise, int count,
          String first, String last, String value, String unit) =>
      isArabic
          ? '$metric لتمرين $exercise: ${arabicCountPhrase(count, ArabicCountNoun.session)} من $first إلى $last، وآخر قيمة $value $unit.'
          : '$metric for $exercise, $count sessions from $first to $last, latest $value $unit.';
  String get session => isArabic ? 'الحصة' : 'Session';
  String repetitionValue(String value, String reps,
      {bool includeRepsUnit = false, String weightUnit = 'kg'}) {
    final String measuredWeight =
        weightUnit.isEmpty ? value : '$value $weightUnit';
    if (!isArabic) {
      return '$measuredWeight × $reps${includeRepsUnit ? ' reps' : ''}';
    }
    final int? count = int.tryParse(reps);
    final String repetitionLabel = count == null
        ? '${_ltr(reps)} تكرارات'
        : arabicCountPhrase(
            count,
            ArabicCountNoun.repetition,
            isolateCount: true,
          );
    return '${_ltr(measuredWeight)} × $repetitionLabel';
  }

  String get estimatedOneRepMaxShort => 'e1RM';
  String dayHeading(int order, String name) =>
      isArabic ? 'اليوم $order: $name' : 'Day $order: $name';
  String nextSessionLabel(int? weekday) {
    if (weekday == null) return isArabic ? 'الحصة التالية' : 'Next session';
    const List<String> englishWeekdays = <String>[
      'Mon',
      'Tue',
      'Wed',
      'Thu',
      'Fri',
      'Sat',
      'Sun',
    ];
    const List<String> arabicWeekdays = <String>[
      'الاثنين',
      'الثلاثاء',
      'الأربعاء',
      'الخميس',
      'الجمعة',
      'السبت',
      'الأحد',
    ];
    final String weekdayName =
        (isArabic ? arabicWeekdays : englishWeekdays)[weekday - 1];
    return '${isArabic ? 'الحصة التالية' : 'Next session'} · $weekdayName';
  }

  String shortDate(DateTime date) {
    const List<String> englishMonths = <String>[
      'Jan',
      'Feb',
      'Mar',
      'Apr',
      'May',
      'Jun',
      'Jul',
      'Aug',
      'Sep',
      'Oct',
      'Nov',
      'Dec',
    ];
    const List<String> arabicMonths = <String>[
      'يناير',
      'فبراير',
      'مارس',
      'أبريل',
      'مايو',
      'يونيو',
      'يوليو',
      'أغسطس',
      'سبتمبر',
      'أكتوبر',
      'نوفمبر',
      'ديسمبر',
    ];
    final String monthName =
        (isArabic ? arabicMonths : englishMonths)[date.month - 1];
    return isArabic ? '${date.day} $monthName' : '$monthName ${date.day}';
  }

  String suggestedSubstitutesFor(String names) => isArabic
      ? 'التمارين البديلة المقترحة: $names'
      : 'Suggested substitutes: $names';
  String get loadExerciseFailed =>
      isArabic ? 'تعذر تحميل التمرين.' : 'Could not load this exercise.';
  String get exerciseUnavailable =>
      isArabic ? 'هذا التمرين غير متاح.' : 'This exercise is not available.';
  String get exerciseFallbackName => exercise;
  String get exerciseMediaUnavailable =>
      isArabic ? 'وسائط التمرين غير متاحة' : 'Exercise media unavailable';
  String get enterCoachCodeLead =>
      isArabic ? 'أدخل رمز المدرب من MAYOS.' : 'Enter your MAYOS coach code.';
  String get loadCheckpointFailed => isArabic
      ? 'تعذر تحميل مراجعة محطة التقدم.'
      : 'Could not load this Checkpoint review.';
  String checkpointWorkout(int count) => isArabic
      ? 'حصتك التدريبية رقم $count'
      : 'Your ${checkpointOrdinal(count)} workout';
  String restTime(int seconds) => isArabic
      ? 'راحة ${arabicCountPhrase(seconds, ArabicCountNoun.second, afterPreposition: true, isolateCount: true)}'
      : 'rest ${seconds}s';
  String get category => isArabic ? 'الفئة' : 'Category';
  String get bodyPart => isArabic ? 'جزء الجسم' : 'Body part';
  String get equipment => isArabic ? 'المعدات' : 'Equipment';
  String get notes => isArabic ? 'ملاحظات' : 'Notes';
  String get noExerciseDetails => isArabic
      ? 'لا تتوفر تفاصيل لهذا التمرين.'
      : 'No details are available for this exercise.';
  String get noInstructionsForExercise => isArabic
      ? 'لا تتوفر تعليمات لهذا التمرين حاليًا.'
      : "Instructions aren't available for this exercise yet.";
  String get noExerciseHistory => isArabic
      ? 'لا يوجد سجل لهذا التمرين بعد. سجّل حصة تدريبية لعرضه هنا.'
      : 'No history for this exercise yet. Log a workout to see it here.';
  String get exercise => isArabic ? 'التمرين' : 'Exercise';
  String get reps => isArabic ? 'تكرارات' : 'reps';
  String get youAreNotSignedIn =>
      isArabic ? 'لم تسجل الدخول.' : 'You are not signed in.';
  String get beforeWeBegin => isArabic ? 'قبل أن نبدأ' : 'Before we begin';
  String get reviewSetup => isArabic ? 'راجع إعدادك' : 'Review your setup';
  String get reviewSetupLead => isArabic
      ? 'راجع إجاباتك. يمكنك تعديلها قبل أن ينشئ MAYOS برنامجك التدريبي الأول.'
      : 'Check your answers. You can edit anything before MAYOS builds your first program.';
  String get restAlertPermissionTitle =>
      isArabic ? 'تنبيهات مؤقت الراحة' : 'Rest timer alerts';
  String get restAlertPermissionMessage => isArabic
      ? 'يصلك تنبيه عند انتهاء الراحة، حتى عندما تكون الشاشة مطفأة.'
      : 'Get an alert when your rest ends, even with the screen off.';
  String get allow => isArabic ? 'السماح' : 'Allow';
  String get notNow => isArabic ? 'ليس الآن' : 'Not now';
  String get requiredAnswersMissing => isArabic
      ? 'ما زالت بعض الإجابات المطلوبة ناقصة.'
      : 'Some required answers are still missing.';
  String get onboardingPrivacyNoticeTitle => isArabic
      ? 'إجاباتك وخصوصيتك'
      : 'Your answers and privacy';
  String get onboardingPrivacyNotice => isArabic
      ? 'يستخدم MAYOS إجاباتك لإنشاء برنامجك التدريبي الأول بقواعد محددة. لا يستخدم إعداد التدريب وإنشاء البرنامج أي نموذج ذكاء اصطناعي مستضاف. تُحفظ إجاباتك في سجل التدريب الخاص بحسابك.'
      : 'MAYOS uses your answers to create your first Training program with fixed rules. Onboarding and program creation do not call a hosted AI model. Your answers are saved in your private Training ledger.';
  String get onboardingPrivacyNote => isArabic
      ? 'يمكنك تعديل أي إجابة قبل إنشاء برنامجك التدريبي الأول.'
      : 'You can change any answer before your first program is created.';
  String get setupLoadFailed =>
      isArabic ? 'تعذر تحميل إعدادك' : 'Could not load your setup';
  String get answersSaved =>
      isArabic ? 'إجاباتك اتحفظت.' : 'Your answers are saved.';
  String get genericError => isArabic ? 'حدث خطأ ما.' : 'Something went wrong.';
  String get programBeingGenerated => isArabic
      ? 'يجري إنشاء برنامج تدريبي بالفعل. انتظر قليلًا ثم أعد المحاولة.'
      : 'A program is already being generated. Give it a moment and retry.';
  String enterNumberBetween(String min, String max) => isArabic
      ? 'أدخل رقمًا بين $min و$max.'
      : 'Enter a number between $min and $max.';
  String get chooseOptionToContinue =>
      isArabic ? 'اختر خيارًا للمتابعة.' : 'Choose an option to continue.';
  String get writeAtLeastTwoCharacters =>
      isArabic ? 'اكتب حرفين على الأقل.' : 'Write at least 2 characters.';
  String get review => isArabic ? 'مراجعة' : 'Review';
  String get savedFromEarlierSetup =>
      isArabic ? 'حُفظت من إعدادك السابق' : 'Saved from your earlier setup';
  String get typeYourAnswer => isArabic ? 'اكتب إجابتك' : 'Type your answer';
  String get none => isArabic ? 'لا شيء' : 'None';
  String selectionSemantics(String title, String caption, bool selected) =>
      isArabic
          ? '$title. $caption ${selected ? 'محدد' : 'غير محدد'}'
          : '$title. $caption ${selected ? 'Selected' : 'Not selected'}';
  String get decrease => isArabic ? 'تقليل' : 'Decrease';
  String get increase => isArabic ? 'زيادة' : 'Increase';
  String get useStepper =>
      isArabic ? 'استخدم أزرار الزيادة والنقصان' : 'Use the stepper';
  String get typeAValue => isArabic ? 'أدخل قيمة' : 'Type a value';
  String get chooseWeeklyTrainingDays => isArabic
      ? 'اختر أيام التدريب الأسبوعية'
      : 'Choose your weekly training days';
  String get tapExampleToStart =>
      isArabic ? 'اضغط على مثال للبدء' : 'Tap an example to start';
  String get workingSetsPerMuscle =>
      isArabic ? 'مجموعات محسوبة لكل عضلة' : 'working sets per muscle';
  String get period => isArabic ? 'الفترة' : 'Period';
  String get rating => isArabic ? 'التقييم' : 'Rating';
  String get overview => isArabic ? 'نظرة عامة' : 'Overview';
  String get technique => isArabic ? 'الأسلوب' : 'Technique';
  String get history => isArabic ? 'السجل' : 'History';
  String get alternatives => isArabic ? 'البدائل' : 'Alternatives';
  String get swapThisExercise =>
      isArabic ? 'تبديل هذا التمرين' : 'Swap this exercise';
  String get useThisExercise =>
      isArabic ? 'استخدم هذا التمرين' : 'Use this exercise';
  String get noSuggestedAlternatives => isArabic
      ? 'لا توجد بدائل مقترحة لهذا التمرين. يمكنك البحث في المكتبة عند التبديل.'
      : 'No suggested alternatives for this exercise. You can search the library when you swap.';
  String get setsAndReps => isArabic ? 'المجموعات × التكرارات' : 'Sets × reps';
  String get intensity => isArabic ? 'الشدة' : 'Intensity';
  String get rest => isArabic ? 'الراحة' : 'Rest';
  String get settings => isArabic ? 'الإعدادات' : 'Settings';
  String get displayLanguage => isArabic ? 'لغة العرض' : 'Display language';
  String get english => isArabic ? 'الإنجليزية' : 'English';
  String get arabic => isArabic ? 'العربية' : 'Arabic';
  String get save => isArabic ? 'حفظ' : 'Save';
  String get languageSaved =>
      isArabic ? 'تم حفظ لغة العرض.' : 'Display language saved.';
  String get languageSaveFailed =>
      isArabic ? 'تعذر حفظ لغة العرض.' : 'Could not save Display language.';
  String get logIn => isArabic ? 'تسجيل الدخول' : 'Log in';
  String get signIn => isArabic ? 'تسجيل الدخول' : 'Sign in';
  String get signInLead => isArabic
      ? 'سجّل الدخول لمواصلة التدريب من حيث توقفت.'
      : 'Sign in to keep training and pick up where you left off.';
  String get inAppBrowserGoogleHint => isArabic
      ? 'لتسجيل الدخول بحساب Google، افتح هذه الصفحة في متصفحك.'
      : 'To sign in with Google, open this page in your browser.';
  String get createAccount => isArabic ? 'إنشاء حساب' : 'Create account';
  String get createAccountLink => isArabic ? 'إنشاء حساب' : 'Create an account';
  String get registerLead => isArabic
      ? 'أنشئ حساب MAYOS لبدء التدريب.'
      : 'Set up your MAYOS account to start training.';
  String get forgotPassword =>
      isArabic ? 'نسيت كلمة المرور' : 'Forgot password';
  String get forgotPasswordQuestion =>
      isArabic ? 'نسيت كلمة المرور؟' : 'Forgot password?';
  String get resetPassword =>
      isArabic ? 'إعادة تعيين كلمة المرور' : 'Reset password';
  String get resetPasswordLead => isArabic
      ? 'اختر كلمة مرور جديدة لحسابك.'
      : 'Choose a new password for your account.';
  String get resetPasswordFallback => isArabic
      ? 'تعذر إعادة تعيين كلمة المرور. اطلب رابطًا جديدًا.'
      : 'Could not reset the password. Request a new link.';
  String get recoveryEmail =>
      isArabic ? 'البريد الإلكتروني للاسترداد' : 'Recovery email';
  String get chooseUsername =>
      isArabic ? 'اختر اسم المستخدم' : 'Choose your username';
  String get chooseUsernameLead => isArabic
      ? 'اختر الاسم الذي ستتدرب به. يجب أن يكون متاحًا.'
      : 'Pick the name you want to train under. It must be free.';
  String get privacyPolicy => isArabic ? 'سياسة الخصوصية' : 'Privacy policy';
  String get passwordChanged => isArabic
      ? 'تم تغيير كلمة المرور. سجّل الدخول بكلمة المرور الجديدة.'
      : 'Password changed. Sign in with your new password.';
  String get username => isArabic ? 'اسم المستخدم' : 'Username';
  String get password => isArabic ? 'كلمة المرور' : 'Password';
  String get confirmPassword =>
      isArabic ? 'تأكيد كلمة المرور' : 'Confirm password';
  String get newPassword => isArabic ? 'كلمة المرور الجديدة' : 'New password';
  String get showPassword => isArabic ? 'إظهار كلمة المرور' : 'Show password';
  String get hidePassword => isArabic ? 'إخفاء كلمة المرور' : 'Hide password';
  String get passwordMismatch =>
      isArabic ? 'كلمتا المرور غير متطابقتين.' : 'Passwords do not match.';
  String get passwordLength => isArabic
      ? 'استخدم $kMinPasswordLength أحرف على الأقل.'
      : 'Use at least $kMinPasswordLength characters.';
  String get passwordLengthHint => isArabic
      ? '$kMinPasswordLength أحرف على الأقل'
      : 'At least $kMinPasswordLength characters';
  String get acceptPrivacyPolicy => isArabic
      ? 'أوافق على سياسة الخصوصية'
      : 'I agree to the Privacy Policy';
  String get acceptPrivacyPolicyRequired => isArabic
      ? 'وافق على سياسة الخصوصية عشان تعمل حساب.'
      : 'Agree to the Privacy Policy to create an account.';
  String get keepMeSignedIn =>
      isArabic ? 'إبقائي مسجلًا للدخول' : 'Keep me signed in';
  String get iHaveCoachInvite => isArabic
      ? 'لدي رمز دعوة لتفعيل دور المدرب'
      : 'I have a coach invite code';
  String get hideCoachInvite =>
      isArabic ? 'إخفاء رمز دعوة لتفعيل دور المدرب' : 'Hide coach invite code';
  String get coachInviteCode =>
      isArabic ? 'رمز دعوة لتفعيل دور المدرب' : 'Coach invite code';
  String get alreadyHaveAccount =>
      isArabic ? 'لدي حساب بالفعل' : 'I already have an account';
  String get sendResetLink =>
      isArabic ? 'إرسال رابط إعادة التعيين' : 'Send reset link';
  String get backToLogIn =>
      isArabic ? 'العودة إلى تسجيل الدخول' : 'Back to log in';
  String get backToSignIn =>
      isArabic ? 'العودة إلى تسجيل الدخول' : 'Back to sign in';
  String get email => isArabic ? 'البريد الإلكتروني' : 'Email';
  String get setNewPassword =>
      isArabic ? 'تعيين كلمة مرور جديدة' : 'Set new password';
  String get requestNewLink =>
      isArabic ? 'طلب رابط جديد' : 'Request a new link';
  String get resetCode => isArabic ? 'رمز إعادة التعيين' : 'Reset code';
  String get saveEmail => isArabic ? 'حفظ البريد الإلكتروني' : 'Save email';
  String get verifyRecoveryEmail =>
      isArabic ? 'تأكيد البريد الإلكتروني' : 'Verify email';
  String get verificationCode => isArabic ? 'رمز التأكيد' : 'Verification code';
  String get sendVerificationCode => isArabic ? 'إرسال الرمز' : 'Send code';
  String get resendVerificationCode =>
      isArabic ? 'إعادة إرسال الرمز' : 'Resend code';
  String get changeRecoveryEmail =>
      isArabic ? 'تغيير البريد الإلكتروني' : 'Change email';
  String get recoveryCodeSent => isArabic
      ? 'أرسلنا رمزًا إلى بريدك الإلكتروني للاسترداد.'
      : 'We sent a code to your recovery email.';
  String get recoveryCodeError => isArabic
      ? 'الرمز غير صالح أو منتهي الصلاحية. اطلب رمزًا جديدًا.'
      : 'That code is invalid or expired. Request a new code.';
  String get recoveryCodeSendError => isArabic
      ? 'تعذر إرسال الرمز. يُرجى المحاولة مرة أخرى.'
      : 'Could not send the code. Please try again.';
  String get logOut => isArabic ? 'تسجيل الخروج' : 'Log out';
  String get createSeparateAccount => isArabic
      ? 'إنشاء حساب منفصل على أي حال'
      : 'Create a separate account anyway';
  String get existingAccountTitle => isArabic
      ? 'لديك حساب MAYOS لهذا البريد الإلكتروني بالفعل.'
      : 'You already have a MAYOS account for this email.';
  String get existingAccountLead => isArabic
      ? 'سجّل الدخول بكلمة المرور، ثم اربط Google من الإعدادات.'
      : 'Log in with your password, then connect Google in Settings.';
  String get existingAccountNudge => isArabic
      ? 'لديك حساب MAYOS بالفعل؟ سجّل الدخول بكلمة المرور، ثم اربط Google من الإعدادات.'
      : 'Already have a MAYOS account? Log in with your password, then connect Google in Settings';
  String get recoveryEmailLead => isArabic
      ? 'أضف بريدًا إلكترونيًا للاسترداد لتتمكن من إعادة تعيين كلمة المرور إذا فقدتها. سنرسل رمزًا لتأكيد ملكيتك لهذا العنوان.'
      : 'Add a recovery email so you can reset your password if you lose it. We will send a code to verify that you own this address.';
  String get recoveryEmailCodeLead => isArabic
      ? 'أدخل الرمز الذي أرسلناه إلى بريدك الإلكتروني للاسترداد.'
      : 'Enter the code we sent to your recovery email.';
  String get googleSignupIncomplete => isArabic
      ? 'تعذر إكمال تسجيل الدخول عبر Google، لذلك لم يتم إنشاء حساب.'
      : 'The Google sign-in could not be finished, so no account was created.';
  String get googleSignupExpired => isArabic
      ? 'انتهت صلاحية تسجيل الدخول عبر Google. يُرجى المحاولة مرة أخرى.'
      : 'Your Google sign-up expired. Please try again.';
  String get usernameFormatError => isArabic
      ? 'استخدم من 3 إلى 30 حرفًا من a–z و0–9 و_ و- (بحروف صغيرة).'
      : 'Use 3–30 characters from a–z, 0–9, _ and - (lowercase).';
  String get usernameTaken =>
      isArabic ? 'اسم المستخدم مستخدم بالفعل.' : 'That username is taken.';
  String get checkingAvailability =>
      isArabic ? 'جارٍ التحقق من التوفر…' : 'Checking availability…';
  String get usernameAvailable =>
      isArabic ? 'اسم المستخدم متاح.' : 'This username is free.';
  String get availabilityCheckFailed =>
      isArabic ? 'تعذر التحقق من التوفر.' : 'Could not check availability.';
  String get forgotEmailHint => isArabic
      ? 'أدخل بريد الاسترداد وسنرسل رابط إعادة التعيين. افتحه على هذا الجهاز لاختيار كلمة مرور جديدة.'
      : 'Enter your recovery email and we will send a reset link. Open it on this device to choose a new password.';
  String get resetRequestConfirmation => isArabic
      ? 'إذا كان هذا البريد الإلكتروني مرتبطًا بحساب، فسيصلك رابط إعادة التعيين قريبًا.'
      : 'If this email is linked to a ledger, a reset link is on its way.';
  String get noEmailHint => isArabic
      ? 'لم يصلك بريد؟ تحقق من العنوان،'
      : "Didn't get an email? Check the address,";
  String get signUp => isArabic ? 'أنشئ حسابًا' : 'sign up';
  String get forgotSettingsHint => isArabic
      ? 'أو سجّل الدخول وأضف بريدًا للاسترداد في الإعدادات.'
      : 'or log in and add a recovery email in Settings.';
  String get signInOr => isArabic ? 'أو' : 'or';
  String get homeScreenHint => isArabic
      ? 'أضف MAYOS: مشاركة ← إضافة إلى الشاشة الرئيسية.'
      : 'Add MAYOS: Share → Add to Home Screen.';
  String get dismissHomeScreenHint =>
      isArabic ? 'إخفاء تلميح الشاشة الرئيسية' : 'Dismiss Home Screen hint';
  String get googleName =>
      isArabic ? 'المتابعة مع Google' : 'Continue with Google';

  // #234 Volume review copy.
  String get volumeReview => isArabic ? 'مراجعة مجموعات التدريب' : 'Volume review';
  String volumeReviewChange(num delta) {
    final String amount = delta == delta.roundToDouble()
        ? delta.toInt().toString()
        : delta.toString();
    return isArabic
        ? '${delta > 0 ? '+' : ''}$amount مجموعة أسبوعيًا'
        : '${delta > 0 ? '+' : ''}$amount sets per week';
  }
  String volumeReviewWaiting(String muscle, DateTime checkOn) => isArabic
      ? 'تغيّرت تمارين $muscle مؤخرًا، وستُراجع بدءًا من ${shortDate(checkOn)}.'
      : '$muscle exercises changed recently; they will be checked from ${shortDate(checkOn)}.';

  String volumeReviewReason(String verdict, String muscle) {
    if (isArabic) {
      switch (verdict) {
        case 'stalled':
          return 'لم يتقدم أداء $muscle رغم التعافي الجيد؛ تُقترح زيادة المجموعات.';
        case 'under_recovered':
          return 'هناك تراجع أو إجهاد في التعافي لدى $muscle؛ تُقترح مجموعات أقل.';
        case 'low_adherence':
          return 'الانتظام أولًا؛ أكمل ٧٥٪ على الأقل من الحصص المخططة قبل تغيير حجم التدريب.';
        case 'holding':
          return '$muscle محافظة على قوتها مع خسارة الدهون، وهذه نتيجة جيدة؛ حافظ على عدد المجموعات الحالي.';
        case 'at_ceiling':
          return '$muscle عند الحد الأعلى للمجموعات الأسبوعية؛ حافظ على العدد الحالي.';
        case 'at_floor':
          return '$muscle عند الحد الأدنى البالغ ٤ مجموعات أسبوعيًا؛ حافظ على العدد الحالي.';
        default:
          return 'يتقدم أداء $muscle؛ حافظ على عدد المجموعات الحالي.';
      }
    }
    switch (verdict) {
      case 'stalled':
        return '$muscle has stalled despite good recovery; more working sets are proposed.';
      case 'under_recovered':
        return '$muscle is regressing or showing recovery strain; fewer sets are proposed.';
      case 'low_adherence':
        return 'Consistency comes first; complete at least 75% of planned sessions before changing volume.';
      case 'holding':
        return '$muscle strength is holding while you lose fat, and that is a good result; keep the current set count.';
      case 'at_ceiling':
        return '$muscle is at its weekly set ceiling; keep the current set count.';
      case 'at_floor':
        return '$muscle is at the four-set weekly floor; keep the current set count.';
      default:
        return '$muscle is progressing; keep the current set count.';
    }
  }
  String? focusReason(Map<String, dynamic>? reason) {
    if (reason == null || reason['code'] != 'focus.already_at_target') return null;
    final Object? rawMessages = reason['messages'];
    if (rawMessages is! Map<String, dynamic>) return null;
    final Object? localizedMessage = rawMessages[languageCode];
    return localizedMessage is String ? localizedMessage : null;
  }

  String get acceptVolumeReview => isArabic ? 'قبول' : 'Accept';
  String get dismissVolumeReview => isArabic ? 'تجاهل' : 'Dismiss';
  String get volumeReviewSaved => isArabic ? 'تم تحديث البرنامج التدريبي.' : 'Your program was updated.';

  String _ltr(String value) => '\u2066$value\u2069';

}

String _formatCount(num value) => value == value.roundToDouble()
    ? value.round().toString()
    : value.toStringAsFixed(1);
