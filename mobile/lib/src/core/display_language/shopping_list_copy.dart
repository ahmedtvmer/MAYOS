import '../shopping_list_models.dart';
import 'arabic_count.dart';

/// English and Egyptian Arabic copy + formatting for the Shopping list and price sheet (#1157).
class ShoppingListCopy {
  const ShoppingListCopy(this.language);

  final String language;
  bool get isArabic => language == 'ar';

  // --- Titles & Actions ---
  String get title => isArabic ? 'قايمة المشتريات' : 'Shopping list';
  String get shareTitle => isArabic ? 'مشاركة القايمة' : 'Share list';
  String get shareSubtitle =>
      isArabic ? 'اللي لسه ما اشتريتوش بس.' : 'Only what you still need to buy.';
  String get shareButton => isArabic ? 'مشاركة' : 'Share';
  String get copied => isArabic ? 'اتنسخ.' : 'Copied.';
  String get everythingBought =>
      isArabic ? 'اشتريت كل حاجة.' : 'Everything is bought.';
  String get startNewList => isArabic ? 'ابدأ قايمة جديدة' : 'Start new list';
  String get startNewConfirmTitle =>
      isArabic ? 'تبدأ قايمة جديدة؟' : 'Start a new list?';
  String get startNewConfirmBody => isArabic
      ? 'تبدأ قايمة جديدة من النهارده؟ العلامات اللي علمتها هتتمسح.'
      : 'Start a new list from today? Your ticks will be cleared.';
  String get cancel => isArabic ? 'إلغاء' : 'Cancel';
  String get retry => isArabic ? 'حاول تاني' : 'Try again';
  String get egp => isArabic ? 'جنيه' : 'EGP';
  String get noPriceGroup => isArabic ? 'من غير سعر' : 'No price yet';
  String get noPriceShort => isArabic ? 'من غير سعر' : 'No price';
  String get weightAfterCooking =>
      isArabic ? 'الوزن بعد الطبخ' : 'Weight after cooking';
  String get checkYourPrice => isArabic ? 'راجع سعرك' : 'Check your price';
  String get loadFailed =>
      isArabic ? 'مقدرناش نفتح قايمة المشتريات.' : 'Could not load the shopping list.';
  String get priceLoadFailed =>
      isArabic ? 'مقدرناش نحمّل سعر الأكلة دي.' : "Could not load this food's price.";

  String priceButtonLabel(String name, String costText) =>
      isArabic ? 'سعر $name، $costText' : 'Price of $name, $costText';

  // --- Non-ready states ---
  String stateMessage(String state) {
    switch (state) {
      case 'blocked':
        return isArabic
            ? 'قايمة المشتريات واقفة دلوقتي علشان أهداف الأكل متوقفة.'
            : 'Your shopping list is paused while nutrition targets are blocked.';
      case 'no_plan':
        return isArabic
            ? 'اعمل خطة أكل الأول علشان تطلعلك قايمة المشتريات.'
            : 'Set up a nutrition plan first to see your shopping list.';
      case 'meals':
        return isArabic
            ? 'شغّل الوجبات في خطتك علشان تطلعلك قايمة المشتريات.'
            : 'Turn on meals in your plan to see your shopping list.';
      default:
        return loadFailed;
    }
  }

  // --- Progress & Card ---
  String boughtProgress(int ticked, int total) =>
      isArabic ? '$ticked من $total' : '$ticked of $total bought';

  String cardSubtitle(int days, double? totalEgp) {
    final String daysText =
        isArabic ? arabicCountPhrase(days, ArabicCountNoun.day) : '$days days';
    if (totalEgp == null) return daysText;
    return '$daysText · ${formatEgp(totalEgp)}';
  }

  // --- Notes under total ---
  String withoutUnpricedNote(int count) {
    if (isArabic) {
      return count == 1
          ? 'من غير أكلة واحدة ملهاش سعر.'
          : 'من غير ${arabicCountPhrase(count, ArabicCountNoun.foodItem)} ملهاش سعر.';
    }
    return count == 1
        ? 'Without 1 food that has no price.'
        : 'Without $count foods that have no price.';
  }

  String missingPastDaysNote(int count) {
    if (isArabic) {
      return count == 1
          ? 'من غير يوم فات مكانش فيه وجبات.'
          : 'من غير ${arabicCountPhrase(count, ArabicCountNoun.day)} فاتوا مكانش فيهم وجبات.';
    }
    return count == 1
        ? 'Without 1 past day that had no meals.'
        : 'Without $count past days that had no meals.';
  }

  /// Why the total differs from the plan's weekly cost (#1270).
  String earlierPlanNote(int count, double? egp) {
    final String cost = egp == null ? '' : ': ${formatEgp(egp)}';
    if (isArabic) {
      return count == 1
          ? 'فيها يوم فات من خطتك القديمة$cost.'
          : 'فيها ${arabicCountPhrase(count, ArabicCountNoun.day)} فاتوا من خطتك القديمة$cost.';
    }
    return count == 1
        ? 'Includes 1 past day from your earlier plan$cost.'
        : 'Includes $count past days from your earlier plan$cost.';
  }

  // --- Today's changes banner ---
  String todayChangesNote(ShoppingListTodayChanges changes) {
    final List<String> parts = <String>[];
    if (changes.dayTypeSwitched) {
      if (isArabic) {
        parts.add(changes.dayType == 'training_day' ? 'يوم تمرين' : 'يوم راحة');
      } else {
        parts.add(changes.dayType == 'training_day' ? 'training day' : 'rest day');
      }
    }
    for (final ShoppingListTodaySwap swap in changes.swaps) {
      final String newName = swap.displayNew(isArabic);
      final String oldName = swap.displayOriginal(isArabic);
      parts.add(
        isArabic ? '$newName بدل $oldName' : '$newName instead of $oldName',
      );
    }
    if (parts.isEmpty) return '';
    if (isArabic) {
      final String joined = parts.length == 1
          ? parts.first
          : '${parts.sublist(0, parts.length - 1).join('، ')}، و${parts.last}';
      return 'محسوب فيها تغييرات النهارده: $joined.';
    }
    final String joined = parts.length == 1
        ? parts.first
        : '${parts.sublist(0, parts.length - 1).join(', ')}, and ${parts.last}';
    return "Includes today's changes: $joined.";
  }

  // --- Row subtitles & links ---
  String inYourPlan(double planGrams, {required bool cooked}) {
    final String weight = formatGrams(planGrams);
    if (cooked) {
      return isArabic ? '$weight مطبوخ في خطتك' : '$weight cooked in your plan';
    }
    return isArabic ? '$weight في خطتك' : '$weight in your plan';
  }

  String setPriceForFood(String name) =>
      isArabic ? 'حط سعر $name' : 'Set a price for $name';

  // --- Share text ---
  String shareFooterTotal(double totalEgp) => isArabic
      ? 'التكلفة التقريبية للقايمة كلها: ${formatEgp(totalEgp)}'
      : 'Whole list, about ${formatEgp(totalEgp)}';

  String buildShareText(ShoppingListData data) {
    final StringBuffer buffer = StringBuffer();
    final String range = (data.startDate != null && data.endDate != null)
        ? formatDateRange(data.startDate!, data.endDate!)
        : '';
    buffer.writeln(range.isEmpty ? title : '$title ($range)');

    for (final ShoppingListCategoryGroup group in data.categories) {
      final List<ShoppingListItem> unticked = group.items
          .where((ShoppingListItem it) => !it.ticked)
          .toList(growable: false);
      if (unticked.isEmpty) continue;
      buffer.writeln();
      buffer.writeln(categoryName(group.category));
      for (final ShoppingListItem item in unticked) {
        buffer.writeln('- ${item.displayName(isArabic)}: ${formatItemAmount(item)}');
      }
    }

    final List<ShoppingListItem> untickedUnpriced = data.unpricedItems
        .where((ShoppingListItem it) => !it.ticked)
        .toList(growable: false);
    if (untickedUnpriced.isNotEmpty) {
      buffer.writeln();
      buffer.writeln(noPriceGroup);
      for (final ShoppingListItem item in untickedUnpriced) {
        buffer.writeln('- ${item.displayName(isArabic)}: ${formatItemAmount(item)}');
      }
    }

    if (data.totalEgp != null) {
      buffer.writeln();
      buffer.write(shareFooterTotal(data.totalEgp!));
    }
    return buffer.toString().trimRight();
  }

  // --- Categories ---
  String categoryName(String category) {
    if (isArabic) {
      return switch (category) {
        'meat' => 'لحوم وفراخ وسمك',
        'eggs' => 'بيض',
        'grains' => 'حبوب وعيش وبقول',
        'veg' => 'خضار',
        'fruit' => 'فاكهة',
        'dairy' => 'ألبان وجبن',
        'nuts' => 'مكسرات وبذور',
        'oils' => 'زيوت وزبدة وطحينة',
        'sweet' => 'عسل وحلاوة',
        _ => 'حاجات تانية',
      };
    }
    return switch (category) {
      'meat' => 'Meat, poultry and fish',
      'eggs' => 'Eggs',
      'grains' => 'Grains, bread and beans',
      'veg' => 'Vegetables',
      'fruit' => 'Fruit',
      'dairy' => 'Milk, yogurt and cheese',
      'nuts' => 'Nuts and seeds',
      'oils' => 'Oils, butter and tahini',
      'sweet' => 'Honey, molasses and halawa',
      _ => 'Other',
    };
  }

  // --- Price sheet ---
  String priceSheetTitle(String buyName) =>
      isArabic ? 'سعر $buyName' : '$buyName price';

  String priceQuestion({
    required bool hasFactor,
    required bool isEgg,
    required bool inBuyingData,
  }) {
    if (!hasFactor) {
      if (!inBuyingData) {
        return isArabic ? 'الكيلو بكام؟' : 'What does 1 kg cost?';
      }
      return isArabic
          ? 'سعر الكيلو المطبوخ كام؟'
          : 'What does 1 kg cost, cooked weight?';
    }
    if (isEgg) {
      return isArabic ? 'بتشتري البيضة بكام؟' : 'What do you pay for 1 egg?';
    }
    return isArabic ? 'بتشتري الكيلو بكام؟' : 'What do you pay for 1 kg?';
  }

  String priceFieldLabel(
    String buyName, {
    required bool hasFactor,
    required bool isEgg,
    required bool inBuyingData,
  }) {
    if (!hasFactor) {
      if (!inBuyingData) {
        return isArabic ? 'جنيه للكيلو' : 'EGP per kg';
      }
      return isArabic ? 'جنيه للكيلو المطبوخ' : 'EGP per kg, cooked';
    }
    if (isEgg) {
      return isArabic ? 'جنيه للبيضة' : 'EGP per egg';
    }
    return isArabic ? 'جنيه لكيلو $buyName' : 'EGP per kg of $buyName';
  }

  String livePlanPricePreview(double planPricePerKg, {required bool cooked}) {
    final String formatted = planPricePerKg.toStringAsFixed(2);
    if (cooked) {
      return isArabic
          ? 'في خطتك: $formatted جنيه للكيلو المطبوخ'
          : 'In your plan: $formatted EGP per kg cooked';
    }
    return isArabic
        ? 'في خطتك: $formatted جنيه للكيلو'
        : 'In your plan: $formatted EGP per kg';
  }

  String savedPriceNote(double priceEgp, String unit) {
    final String amount = formatPriceNumber(priceEgp);
    if (unit == 'unit') {
      return isArabic
          ? 'سعرك المحفوظ: $amount جنيه للواحدة'
          : 'Your saved price: $amount EGP each';
    }
    return isArabic
        ? 'سعرك المحفوظ: $amount جنيه للكيلو'
        : 'Your saved price: $amount EGP per kg';
  }

  String get savePrice => isArabic ? 'احفظ السعر' : 'Save price';
  String get invalidPriceError =>
      isArabic ? 'اكتب سعر أكبر من صفر.' : 'Enter a price above 0.';
  String get useMayosPrice =>
      isArabic ? 'ارجع لسعر قايمة MAYOS' : 'Use the MAYOS price';
  String get usePlayersPrice =>
      isArabic ? 'استخدم سعر اللاعيبة' : "Use the players' price";
  String get playersPayLabel => isArabic ? 'اللاعيبة بيدفعوا' : 'Players pay';
  String playersPriceBasis(int count) => isArabic
      ? 'السعر الأوسط من ${arabicCountPhrase(count, ArabicCountNoun.player)}، آخر 60 يوم'
      : 'Middle price from $count players, last 60 days';
  String get playersPriceChip =>
      isArabic ? 'المستخدم لو ما حطيتش سعر' : 'Used when you set none';
  String playersPriceValue(FoodPricePlayersPrice players) =>
      _priceWithUnit(players.priceEgp, isEgg: players.unit == 'unit');
  String get sharedPriceFooter => isArabic
      ? 'الأسعار بالجنيه المصري بس. سعرك بيتحسب مع باقي اللاعيبة من غير اسمك، لو جدولك على توقيت القاهرة.'
      : "Prices are in Egyptian pounds only. Yours joins the players' price without your name, if your schedule is on Cairo time.";
  String get otherPricesTitle => isArabic ? 'الأسعار التانية' : 'Other prices';
  String get mayosListLabel => isArabic ? 'قايمة MAYOS' : 'MAYOS list';
  String get egpOnlyFooter => isArabic
      ? 'الأسعار بالجنيه المصري بس.'
      : 'Prices are in Egyptian pounds only.';

  String basisCheckQuestion(
    double oldPrice,
    String buyName, {
    required bool cooked,
  }) {
    final String amount = formatPriceNumber(oldPrice);
    if (cooked) {
      return isArabic
          ? 'كنت حافظ $amount جنيه للكيلو قبل كده. ده كان لـ $buyName زي ما بتشتريه، ولا مطبوخ؟'
          : 'You saved $amount EGP per kg before. Was that for $buyName as you buy it, or cooked?';
    }
    return isArabic
        ? 'كنت حافظ $amount جنيه للكيلو قبل كده. ده كان لـ $buyName زي ما بتشتريه، ولا زي ما في خطتك؟'
        : 'You saved $amount EGP per kg before. Was that for $buyName as you buy it, or as in your plan?';
  }

  String get basisAsBought => isArabic ? 'زي ما بشتريه' : 'As I buy it';
  String basisPlanLabel({required bool cooked}) => cooked
      ? (isArabic ? 'مطبوخ' : 'Cooked')
      : (isArabic ? 'زي ما في خطتي' : 'As in my plan');

  String mayosPriceValue(FoodPriceDetail detail, FoodPriceMayosPrice mayos) {
    final double displayValue = mayos.boughtPriceEgp ?? mayos.planPriceEgp;
    final String number = formatPriceNumber(displayValue);
    if (detail.isEgg && mayos.boughtPriceEgp != null) {
      return _priceWithUnit(displayValue, isEgg: true);
    }
    if (mayos.boughtPriceEgp == null && mayos.unit == 'unit') {
      return isArabic ? '$number جنيه / وحدة' : '$number EGP / unit';
    }
    return _priceWithUnit(displayValue, isEgg: false);
  }

  String _priceWithUnit(double price, {required bool isEgg}) {
    final String number = formatPriceNumber(price);
    if (isEgg) return isArabic ? '$number جنيه / بيضة' : '$number EGP / egg';
    return isArabic ? '$number جنيه / كجم' : '$number EGP / kg';
  }

  String checkedDate(String isoDate) {
    final DateTime? parsed = parseIsoDate(isoDate);
    if (parsed == null) {
      return isArabic ? 'اتراجعت $isoDate' : 'Checked $isoDate';
    }
    final String month = _monthName(parsed.month);
    return isArabic
        ? 'اتراجعت ${parsed.day} $month ${parsed.year}'
        : 'Checked ${parsed.day} $month ${parsed.year}';
  }

  // --- Amount & Number formatting ---
  bool showsLoaves(ShoppingListItem item) =>
      item.category == 'grains' &&
      item.portionLabel?.trim().toLowerCase() == 'loaf' &&
      item.portionGrams != null &&
      item.portionGrams! > 0;

  String formatItemAmount(ShoppingListItem item) {
    if (item.unit == 'egg') {
      final int count = item.amount.ceil().clamp(1, 999999);
      return isArabic
          ? arabicCountPhrase(count, ArabicCountNoun.egg)
          : (count == 1 ? '1 egg' : '$count eggs');
    }
    if (showsLoaves(item)) {
      final int loaves = (item.amount / item.portionGrams!).ceil().clamp(1, 999999);
      return isArabic
          ? arabicCountPhrase(loaves, ArabicCountNoun.loaf)
          : (loaves == 1 ? '1 loaf' : '$loaves loaves');
    }
    return formatGrams(item.amount);
  }

  String formatGrams(double grams) {
    if (grams >= 1000) {
      final String kg = (grams / 1000.0).toStringAsFixed(1);
      return isArabic ? '$kg كجم' : '$kg kg';
    }
    final int rounded;
    if (grams >= 100) {
      rounded = (grams / 10.0).round() * 10;
    } else {
      final int r = (grams / 5.0).round() * 5;
      rounded = r < 5 ? 5 : r;
    }
    if (rounded >= 1000) {
      return isArabic ? '1.0 كجم' : '1.0 kg';
    }
    return isArabic ? '$rounded جم' : '$rounded g';
  }

  String formatEgp(double value) => '${formatIntWithCommas(value.round())} $egp';

  String formatPriceNumber(double value) {
    if ((value - value.roundToDouble()).abs() < 0.005) {
      return formatIntWithCommas(value.round());
    }
    return value.toStringAsFixed(2);
  }

  static String formatIntWithCommas(int value) {
    final bool negative = value < 0;
    final String digits = value.abs().toString();
    final StringBuffer out = StringBuffer();
    for (int i = 0; i < digits.length; i++) {
      if (i > 0 && (digits.length - i) % 3 == 0) out.write(',');
      out.write(digits[i]);
    }
    return negative ? '-$out' : '$out';
  }

  String formatDateRange(String startIso, String endIso) {
    final DateTime? start = parseIsoDate(startIso);
    final DateTime? end = parseIsoDate(endIso);
    if (start == null || end == null) return '$startIso – $endIso';
    final String startDay = '${_weekdayShort(start.weekday)} ${start.day}';
    final String endDay = '${_weekdayShort(end.weekday)} ${end.day}';
    if (start.month == end.month && start.year == end.year) {
      return '$startDay – $endDay ${_monthName(end.month)}';
    }
    return '$startDay ${_monthShort(start.month)} – $endDay ${_monthName(end.month)}';
  }

  static DateTime? parseIsoDate(String iso) {
    final List<String> parts = iso.split('-');
    if (parts.length != 3) return null;
    final int? y = int.tryParse(parts[0]);
    final int? m = int.tryParse(parts[1]);
    final int? d = int.tryParse(parts[2]);
    if (y == null || m == null || d == null) return null;
    return DateTime.utc(y, m, d);
  }

  String _weekdayShort(int weekday) {
    if (isArabic) {
      return const <String>[
        'الإثنين',
        'الثلاثاء',
        'الأربعاء',
        'الخميس',
        'الجمعة',
        'السبت',
        'الأحد',
      ][weekday - 1];
    }
    return const <String>['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][weekday - 1];
  }

  String _monthName(int month) {
    if (isArabic) {
      return const <String>[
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
      ][month - 1];
    }
    return const <String>[
      'January',
      'February',
      'March',
      'April',
      'May',
      'June',
      'July',
      'August',
      'September',
      'October',
      'November',
      'December',
    ][month - 1];
  }

  String _monthShort(int month) {
    if (isArabic) return _monthName(month);
    return const <String>[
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
    ][month - 1];
  }

  /// Formats a price for a text input field without any thousands separator.
  static String formatPriceForInput(double value) {
    if ((value - value.roundToDouble()).abs() < 0.005) {
      return value.round().toString();
    }
    final String fixed = value.toStringAsFixed(2);
    return fixed.endsWith('0') ? fixed.substring(0, fixed.length - 1) : fixed;
  }

  /// Parses user-typed EGP prices, accepting Arabic digits, thousands commas
  /// ("1,250", "1,250.50", "١٬٢٥٠"), and decimal commas ("12,5", "١٢٫٥").
  static double? parsePriceInput(String raw) {
    final String normalized = _normalizeNumericInput(raw);
    if (normalized.isEmpty) return null;
    final String cleaned;
    if (normalized.contains(',')) {
      if (RegExp(r'^\d{1,3}(,\d{3})+(\.\d+)?$').hasMatch(normalized)) {
        cleaned = normalized.replaceAll(',', '');
      } else if (!normalized.contains('.') &&
          ','.allMatches(normalized).length == 1) {
        cleaned = normalized.replaceFirst(',', '.');
      } else {
        return null;
      }
    } else {
      cleaned = normalized;
    }
    final double? value = double.tryParse(cleaned);
    if (value == null || !value.isFinite || value <= 0 || value > 100000) {
      return null;
    }
    return value;
  }

  static String _normalizeNumericInput(String raw) {
    final StringBuffer out = StringBuffer();
    for (final int code in raw.trim().runes) {
      if (code >= 0x0660 && code <= 0x0669) {
        out.writeCharCode(0x30 + (code - 0x0660));
      } else if (code >= 0x06F0 && code <= 0x06F9) {
        out.writeCharCode(0x30 + (code - 0x06F0));
      } else if (code == 0x066B) {
        // Arabic decimal separator (٫)
        out.write('.');
      } else if (code == 0x066C) {
        // Arabic thousands separator (٬)
        out.write(',');
      } else if (code == 0x0020) {
        continue;
      } else {
        out.writeCharCode(code);
      }
    }
    return out.toString();
  }
}
