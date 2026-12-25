/// English and Egyptian Arabic copy for the better meals offer (#1159).
class MealOfferCopy {
  const MealOfferCopy(this.language);

  final String language;
  bool get isArabic => language == 'ar';

  String get title =>
      isArabic ? 'فيه وجبات أحسن ليك' : 'Better meals are ready for you';
  String get question => isArabic
      ? 'حدّثنا طريقة اختيار الوجبات. تحب نعمل لك وجبات جديدة بنفس سعراتك وهدف البروتين؟'
      : 'We improved how meals are chosen. Want new meals with the same calories and protein target?';
  String get swapsChange => isArabic
      ? 'وجباتك الحالية والتبديلات اللي عملتها هتتغيّر.'
      : 'Your current meals and the swaps you made will change.';
  String get accept => isArabic ? 'اعمل وجبات جديدة' : 'Make new meals';
  String get keep => isArabic ? 'خلّي وجباتي زي ما هي' : 'Keep my meals';
  String get building =>
      isArabic ? 'بنجهّز وجباتك الجديدة' : 'Making your new meals';
  String get buildingNote => isArabic
      ? 'وجباتك الحالية هتفضل موجودة لحد ما نخلّص.'
      : 'Your current meals stay until we finish.';
  String get kept => isArabic
      ? 'مفيش وجبات جديدة مناسبة لأهدافك وقيودك الغذائية دلوقتي، فوجباتك هتفضل زي ما هي.'
      : "New meals don't fit your targets and Food restrictions yet, so your meals stay as they are.";
  String get ok => isArabic ? 'تمام' : 'OK';
}
