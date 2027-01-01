import '../chat_models.dart';

/// Copy for facts the chat saved, and the switch that controls them (#1341).
class ChatFactsCopy {
  const ChatFactsCopy(this.language);

  final String language;
  bool get arabic => language == 'ar';

  String get undo => arabic ? 'تراجع' : 'Undo';
  String get askTitle => arabic ? 'أفتكر المعلومة دي؟' : 'Should I remember this?';
  String get askWhy => arabic
      ? 'المعلومات الصحية بتتحفظ بس لو وافقت.'
      : 'Health details are saved only if you say yes.';
  String get yes => arabic ? 'أيوه، افتكرها' : 'Yes, remember';
  String get no => arabic ? 'لأ' : 'No';
  String get undoFailed =>
      arabic ? 'التراجع منفعش. لسه محفوظ:' : "Couldn't undo. Still saved:";

  String mealNote(ChatMealNote note) => arabic ? note.arabic : note.english;
  String mealLink(ChatMealNote note) => note.link == 'open'
      ? (arabic ? 'افتح الوجبات' : 'Open meals')
      : (arabic ? 'شوف الوجبات' : 'See meals');

  /// What the line says before the fact.
  String label(ChatFactUpdate update) => switch (update.state) {
        ChatFactState.saved => update.previousText == null
            ? (arabic ? 'اتحفظ:' : 'Saved:')
            : (arabic ? 'اتعدّل:' : 'Updated:'),
        ChatFactState.undone when update.previousText != null =>
          arabic ? 'رجع زي ما كان:' : 'Changed back:',
        _ => arabic ? 'متحفظش:' : 'Not saved:',
      };

  String get autoSave =>
      arabic ? 'حفظ المعلومات من المحادثة' : 'Save facts from chat';
  String autoSaveNote({required bool on}) => on
      ? (arabic
          ? 'تقدر تتراجع عن أي معلومة من المحادثة. المعلومات الصحية بتتحفظ بس لو وافقت.'
          : 'You can undo each one in the chat. Health details are saved only if you say yes.')
      : (arabic
          ? 'المساعد هيسألك قبل ما يحفظ أي حاجة.'
          : 'The assistant asks before it saves anything.');
}
