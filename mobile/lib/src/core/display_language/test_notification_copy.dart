/// English and Egyptian Arabic copy for the test notification (#1205).
///
/// Wording approved by the owner on 2026-12-30.
class TestNotificationCopy {
  const TestNotificationCopy(this.language);

  final String language;
  bool get isArabic => language.startsWith('ar');

  String get send =>
      isArabic ? 'ابعتلي إشعار تجربة' : 'Send me a test notification';
  String get sendAnother =>
      isArabic ? 'ابعت تجربة تانية' : 'Send another test';
  String get hint => isArabic
      ? 'هيوصلك على طول، حتى في ساعات النوم. ومش بيتحسب من التذكيرات.'
      : 'It comes right away, even in Sleep hours. It doesn’t count as a nudge.';
  String get openPhoneSettings =>
      isArabic ? 'افتح إعدادات الموبايل' : 'Open phone settings';
  String get turnOn => isArabic ? 'تشغيل' : 'Turn on';

  String get shownTitle => isArabic
      ? 'الإشعار ظهر على الجهاز ده'
      : 'It was shown on this device';
  String get shownBody => isArabic
      ? 'الإشعارات شغالة تمام.'
      : 'Notifications are working.';

  String get notShownTitle => isArabic
      ? 'اتبعت، بس لسه ماظهرش'
      : 'Sent, but not shown yet';
  String get notShownBody => isArabic
      ? 'جرّب دول، وبعدين ابعت تجربة تانية:'
      : 'Try these, then send another test:';
  List<String> get phoneSteps => isArabic
      ? const <String>[
          'من إعدادات الموبايل، اسمح بإشعارات MAYOS.',
          'اقفل وضع «عدم الإزعاج».',
          'اتأكد إن النت شغال.',
        ]
      : const <String>[
          'In phone settings, allow notifications for MAYOS.',
          'Turn off Do Not Disturb.',
          'Check your internet connection.',
        ];
  List<String> get iphoneSteps => isArabic
      ? const <String>[
          'افتح الإعدادات، وبعدين الإشعارات، وبعدين MAYOS، واسمح بالإشعارات.',
          'اقفل وضع «التركيز» أو «عدم الإزعاج».',
          'اتأكد إن النت شغال.',
        ]
      : const <String>[
          'Open Settings, then Notifications, then MAYOS, and allow notifications.',
          'Turn off Focus or Do Not Disturb.',
          'Check your internet connection.',
        ];

  String get cantTellTitle =>
      isArabic ? 'اتبعت. ظهرلك؟' : 'Sent. Did you see it?';
  String get cantTellBody => isArabic
      ? 'النسخة دي مابتعرفش تتأكد. لو ماظهرش حاجة، اسمح بإشعارات MAYOS من إعدادات الموبايل.'
      : 'MAYOS can’t check on this version. If nothing appeared, allow notifications for MAYOS in your phone settings.';

  String get notSentTitle =>
      isArabic ? 'التجربة ماتبعتتش' : 'The test wasn’t sent';
  String get notSentBody => isArabic
      ? 'اتأكد إن النت شغال وجرّب تاني.'
      : 'Check your internet connection and try again.';

  String get deviceGoneTitle => isArabic
      ? 'شغّل الإشعارات تاني'
      : 'Turn notifications on again';
  String get deviceGoneBody => isArabic
      ? 'الجهاز ده بطّل يستقبل إشعارات. شغّلها تاني وهترجع.'
      : 'This device stopped receiving notifications. Turning them on again fixes it.';

  String get tooManyTitle => isArabic
      ? 'كفاية تجارب دلوقتي'
      : 'That’s enough tests for now';
  String get tooManyBody => isArabic
      ? 'تقدر تبعت واحدة تانية بعدين.'
      : 'You can send another one later.';
}
