import 'arabic_count.dart';

/// Copy for the welcome on the empty assistant chat (#1350).
class AssistantWelcomeCopy {
  const AssistantWelcomeCopy(this.language);

  final String language;
  bool get arabic => language == 'ar';

  String get whatCanYouDo => arabic ? 'تقدر تعمل إيه؟' : 'What can you do?';

  String hello(String? name) => name == null || name.trim().isEmpty
      ? (arabic ? 'أهلا بيك' : 'Hi there')
      : (arabic ? 'أهلا يا ${name.trim()}' : 'Hi ${name.trim()}');

  String intro({required bool hasProgram}) => hasProgram
      ? (arabic
          ? 'أنا عارف برنامجك وأهدافك. دوس على مثال، أو اسألني أي حاجة عن التمرين والأكل.'
          : 'I know your program and your targets. Tap an example, or ask me anything about training and food.')
      : (arabic
          ? 'لسه معندكش برنامج، بس أقدر أساعدك برضه. دوس على مثال، أو اسألني أي حاجة عن التمرين والأكل.'
          : "You don't have a program yet, but I can still help. Tap an example, or ask me anything about training and food.");

  /// Players did not know they can write the way they speak.
  String get languages => arabic
      ? 'كلمني بالمصري عادي، بحروف عربي أو إنجليزي.'
      : 'You can also write to me in Egyptian Arabic, in Arabic or English letters.';

  /// [messagesLeft] is null when the Player has no message limit.
  String limits(int? messagesLeft) {
    final String doctor = arabic
        ? 'أنا مش دكتور، فلو عندك وجع أو مشكلة صحية روح لدكتور.'
        : "I'm not a doctor, so see one about pain or a health problem.";
    if (messagesLeft == null) return doctor;
    if (!arabic) {
      final String messages = messagesLeft == 1 ? 'message' : 'messages';
      return 'You have $messagesLeft $messages left today. $doctor';
    }
    final String left = messagesLeft == 0
        ? 'مفيش رسايل فاضلة'
        : 'فاضلك ${arabicCountPhrase(messagesLeft, ArabicCountNoun.message)}';
    return '$left النهارده. $doctor';
  }

  String get addYourPhoto =>
      arabic ? 'ضيف صورتك وبعدين ابعت.' : 'Add your photo, then send.';

  String get textReplaced =>
      arabic ? 'المثال مكان الكلام اللي كنت كاتبه.' : 'The example replaced what you typed.';
  String get undo => arabic ? 'رجّعه' : 'Undo';
}
