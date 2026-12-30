/// What the Player reads while MAYOS works, in English and Egyptian Arabic (#1254).
///
/// The app never knows how far the server got, so a line says what the whole
/// job includes. No line names a step number, a time, or work that isn't done.
/// Wording approved by the owner on 2026-12-29.
class LoadingLinesCopy {
  const LoadingLinesCopy(this.language);

  final String language;

  List<String> _lines(List<String> english, List<String> arabic) =>
      language == 'ar' ? arabic : english;

  /// Turning Low budget on or off, which rebuilds the meals.
  List<String> get lowBudget => _lines(const <String>[
        'Building your meals…',
        'Choosing foods that fit your calories and protein…',
        'Comparing food prices…',
        'Checking training days and rest days…',
      ], const <String>[
        'بنجهّز وجباتك…',
        'بنختار أكل يناسب سعراتك والبروتين…',
        'بنقارن أسعار الأكل…',
        'بنراجع أيام التمرين وأيام الراحة…',
      ]);

  /// Making the better meals the Player said yes to.
  List<String> get mealOffer => _lines(const <String>[
        'Making your new meals…',
        'Choosing foods that fit your calories and protein…',
        'Checking your food restrictions…',
        'Checking training days and rest days…',
      ], const <String>[
        'بنعمل وجباتك الجديدة…',
        'بنختار أكل يناسب سعراتك والبروتين…',
        'بنراجع الأكل الممنوع عليك…',
        'بنراجع أيام التمرين وأيام الراحة…',
      ]);

  /// Building the first Training program.
  List<String> get program => _lines(const <String>[
        'Building your program…',
        'Planning your training days…',
        'Choosing your exercises…',
        'Setting your sets and reps…',
      ], const <String>[
        'بنجهّز برنامجك…',
        'بنرتّب أيام تمرينك…',
        'بنختار تمارينك…',
        'بنحدد المجموعات والعدّات…',
      ]);

  /// Saving the Meal setup.
  List<String> get mealSetup => _lines(const <String>[
        'Saving your choices…',
        'Building your meals…',
        'Checking your restrictions…',
      ], const <String>[
        'بنحفظ اختياراتك…',
        'بنجهّز وجباتك…',
        'بنراجع الأكل الممنوع…',
      ]);

  /// Sending a test notification and waiting for the device to show it (#1205).
  List<String> get testNotification => _lines(const <String>[
        'Sending to this device…',
        'Waiting for it to show…',
      ], const <String>[
        'بنبعته للجهاز ده…',
        'مستنيينه يظهر…',
      ]);

  /// Finding foods for a swap.
  List<String> get swapSearch => _lines(const <String>[
        'Finding foods to swap in…',
        'Comparing calories and protein…',
        'Still looking…',
      ], const <String>[
        'بندوّر على بدايل…',
        'بنقارن السعرات والبروتين…',
        'لسه بندوّر…',
      ]);

  /// Waiting for the assistant, until it reports what it is looking up.
  List<String> get chat => _lines(const <String>[
        'MAYOS is replying…',
        'Working on your answer…',
        'Still working on it…',
      ], const <String>[
        'MAYOS بيرد…',
        'بنجهّز إجابتك…',
        'لسه شغالين عليها…',
      ]);

  /// Saving the weekly food budget.
  List<String> get weeklyBudget => _lines(const <String>[
        'Saving your budget…',
        'Checking your meals against it…',
        'Comparing food prices…',
      ], const <String>[
        'بنحفظ ميزانيتك…',
        'بنراجع وجباتك عليها…',
        'بنقارن أسعار الأكل…',
      ]);

  /// Saving the training days.
  List<String> get trainingDays => _lines(const <String>[
        'Saving your days…',
        'Still saving…',
      ], const <String>[
        'بنحفظ أيامك…',
        'لسه بنحفظ…',
      ]);

  /// Loading the planned meals.
  List<String> get plannedMeals => _lines(const <String>[
        'Loading your meals…',
        'Still loading…',
      ], const <String>[
        'بنفتح وجباتك…',
        'لسه بنفتحها…',
      ]);

  /// Saving one change to the planned meals.
  List<String> get mealChange => _lines(const <String>[
        'Saving your change…',
        'Still saving…',
      ], const <String>[
        'بنحفظ التغيير…',
        'لسه بنحفظ…',
      ]);

  /// Saving a food swap.
  List<String> get swapSave => _lines(const <String>[
        'Saving your swap…',
        'Still saving…',
      ], const <String>[
        'بنحفظ التبديل…',
        'لسه بنحفظ…',
      ]);
}
