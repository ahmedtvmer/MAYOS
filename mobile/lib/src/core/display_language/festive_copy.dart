import 'catalog.dart';

/// New Year words (#1273).
extension FestiveCopy on MayosCopy {
  String get festiveSplashGreeting => isArabic ? 'سنة سعيدة' : 'Happy New Year';

  String get festiveCardTitle =>
      isArabic ? 'سنة سعيدة من مايوس' : 'Happy New Year from MAYOS';

  String festiveCardLine({required bool trainedIn2027}) => trainedIn2027
      ? (isArabic ? 'كمّل كده في 2027 💪' : 'Keep it going in 2027 💪')
      : (isArabic
          ? 'أول تمرين في 2027 مستنيك 💪'
          : 'Your first workout of 2027 is waiting 💪');

  String get festiveCardClose => isArabic ? 'اقفل' : 'Close';
}
