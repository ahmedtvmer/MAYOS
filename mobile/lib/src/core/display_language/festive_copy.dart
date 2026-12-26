import '../festive_look.dart';
import 'catalog.dart';

/// Christmas and New Year words (#1273).
extension FestiveCopy on MayosCopy {
  String festiveSplashGreeting(FestiveSeason season) => switch (season) {
        FestiveSeason.christmas =>
          isArabic ? 'كريسماس سعيد' : 'Merry Christmas',
        FestiveSeason.newYear => isArabic ? 'سنة سعيدة' : 'Happy New Year',
      };

  String festiveCardTitle(FestiveSeason season) => switch (season) {
        FestiveSeason.christmas =>
          isArabic ? 'كريسماس سعيد من مايوس' : 'Merry Christmas from MAYOS',
        FestiveSeason.newYear =>
          isArabic ? 'سنة سعيدة من مايوس' : 'Happy New Year from MAYOS',
      };

  String festiveCardLine(FestiveSeason season) => switch (season) {
        FestiveSeason.christmas => isArabic
            ? 'كُل الحلو، وبكرة نشيل 😎'
            : 'Enjoy the sweets, we lift tomorrow 😎',
        FestiveSeason.newYear => isArabic
            ? 'أول تمرين في 2027 مستنيك 💪'
            : 'Your first workout of 2027 is waiting 💪',
      };

  String get festiveCardClose => isArabic ? 'اقفل' : 'Close';
}
