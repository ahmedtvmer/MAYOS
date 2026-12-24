/// Copy for the sign-up install guide (#1029); the same wording as the
/// landing page's guide (#1028).
class SignupInstallCopy {
  const SignupInstallCopy(this.languageCode);

  final String languageCode;
  bool get _ar => languageCode.toLowerCase().startsWith('ar');

  /// A step number in the page's digits.
  String step(int number) =>
      _ar ? String.fromCharCode(0x0660 + number) : '$number';

  String get title => _ar
      ? 'ثبّت ميوس أولًا، ثم أنشئ حسابك'
      : 'Install MAYOS first, then create your account';
  String get why => _ar
      ? 'على الآيفون لا ينتقل تسجيل الدخول من المتصفح إلى التطبيق المثبّت، لذلك ابدأ من التطبيق مباشرة.'
      : 'On iPhone, signing in from the browser does not carry into the installed app, so start in the app.';
  String get safariMenu => _ar
      ? 'اضغط ☰ داخل شريط العنوان في الأسفل'
      : 'Tap ☰ inside the address bar at the bottom';
  String get safariMenuHint => _ar
      ? 'في الإصدارات الأقدم يظهر زر المشاركة مباشرة في الشريط السفلي، فتخطَّ هذه الخطوة'
      : 'On older iOS, Share is right in the bottom bar: skip this step';
  String get safariShare => _ar ? 'اضغط «مشاركة»' : 'Tap Share';
  String get shareTop => _ar
      ? 'اضغط زر المشاركة بجانب العنوان في الأعلى'
      : 'Tap Share next to the address at the top';
  String get addToHomeScreen =>
      _ar ? 'اختر «إضافة إلى الشاشة الرئيسية»' : 'Choose Add to Home Screen';
  String get addHint => _ar
      ? 'إذا لم تظهر، مرّر القائمة لأسفل'
      : 'If you do not see it, scroll the menu down';
  String get openAndSignUp => _ar
      ? 'افتح ميوس من شاشتك الرئيسية وأنشئ حسابك'
      : 'Open MAYOS from your home screen and create your account';

  String get homeTitle => _ar
      ? 'ضيف مايوس على الشاشة الرئيسية'
      : 'Add MAYOS to your Home Screen';
  String get homeWhy => _ar
      ? 'على الآيفون، التذكيرات بتوصل بس من التطبيق المتضاف. هتسجّل دخولك فيه مرة واحدة.'
      : 'On iPhone, reminders only work from the installed app. Log in once there.';
  String get openAndLogIn => _ar
      ? 'افتح مايوس من الشاشة الرئيسية وسجّل دخولك'
      : 'Open MAYOS from your home screen and log in';

  String get inAppTitle =>
      _ar ? 'افتح ميوس في Safari لتثبيته' : 'Open MAYOS in Safari to install it';
  String get inAppWhy => _ar
      ? 'أنت الآن داخل متصفح تطبيق آخر، وهو لا يستطيع إضافة ميوس إلى شاشتك الرئيسية.'
      : "You are inside another app's browser, which cannot add MAYOS to your home screen.";
  String get inAppStep1 =>
      _ar ? 'اضغط ⋯ أعلى الشاشة' : 'Tap ⋯ at the top of the screen';
  String get inAppStep2 => _ar
      ? 'اختر «فتح في المتصفح الخارجي»'
      : 'Choose Open in external browser';
  String get inAppStep3 => _ar
      ? 'ثم اتبع خطوات التثبيت هناك'
      : 'Then follow the install steps there';
  String get copyLink => _ar ? 'انسخ الرابط' : 'Copy link';
  String get linkCopied => _ar ? 'تم نسخ الرابط' : 'Link copied';
  String get inAppFallback => _ar
      ? 'إذا لم تجد الخيار، انسخ الرابط والصقه في Safari أو Chrome.'
      : 'If you cannot find it, copy the link and paste it in Safari or Chrome.';
}
