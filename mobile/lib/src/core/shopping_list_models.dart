/// Models for the 7-day Shopping list and food price detail sheet (#1157).
class ShoppingListTodaySwap {
  const ShoppingListTodaySwap({
    required this.originalFoodId,
    this.originalName,
    this.originalArabicName,
    required this.newFoodId,
    this.newName,
    this.newArabicName,
  });

  factory ShoppingListTodaySwap.fromJson(Map<String, dynamic> json) =>
      ShoppingListTodaySwap(
        originalFoodId: json['original_food_id'] as String? ?? '',
        originalName: json['original_name'] as String?,
        originalArabicName: json['original_arabic_name'] as String?,
        newFoodId: json['new_food_id'] as String? ?? '',
        newName: json['new_name'] as String?,
        newArabicName: json['new_arabic_name'] as String?,
      );

  final String originalFoodId;
  final String? originalName;
  final String? originalArabicName;
  final String newFoodId;
  final String? newName;
  final String? newArabicName;

  String displayOriginal(bool isArabic) => isArabic
      ? (originalArabicName ?? originalName ?? originalFoodId)
      : (originalName ?? originalArabicName ?? originalFoodId);

  String displayNew(bool isArabic) => isArabic
      ? (newArabicName ?? newName ?? newFoodId)
      : (newName ?? newArabicName ?? newFoodId);
}

class ShoppingListTodayChanges {
  const ShoppingListTodayChanges({
    required this.dayTypeSwitched,
    required this.dayType,
    this.swaps = const <ShoppingListTodaySwap>[],
  });

  factory ShoppingListTodayChanges.fromJson(Map<String, dynamic> json) =>
      ShoppingListTodayChanges(
        dayTypeSwitched: json['day_type_switched'] as bool? ?? false,
        dayType: json['day_type'] as String? ?? 'rest_day',
        swaps: (json['swaps'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map(ShoppingListTodaySwap.fromJson)
            .toList(growable: false),
      );

  final bool dayTypeSwitched;
  final String dayType;
  final List<ShoppingListTodaySwap> swaps;

  bool get hasChanges => dayTypeSwitched || swaps.isNotEmpty;
}

class ShoppingListItem {
  const ShoppingListItem({
    required this.key,
    required this.nameEn,
    required this.nameAr,
    required this.category,
    required this.amount,
    required this.unit,
    required this.amountBasis,
    required this.planGrams,
    this.costEgp,
    this.priceLabel,
    this.priceSource,
    this.playersCount,
    required this.needsBasisCheck,
    required this.foodIds,
    this.priceFoodId,
    required this.ticked,
    this.portionLabel,
    this.portionGrams,
  });

  factory ShoppingListItem.fromJson(Map<String, dynamic> json) =>
      ShoppingListItem(
        key: json['key'] as String? ?? '',
        nameEn: json['name_en'] as String? ?? '',
        nameAr: json['name_ar'] as String? ?? '',
        category: json['category'] as String? ?? 'other',
        amount: (json['amount'] as num?)?.toDouble() ?? 0,
        unit: json['unit'] as String? ?? 'g',
        amountBasis: json['amount_basis'] as String? ?? 'plan',
        planGrams: (json['plan_grams'] as num?)?.toDouble() ?? 0,
        costEgp: (json['cost_egp'] as num?)?.toDouble(),
        priceLabel: json['price_label'] as String?,
        priceSource: json['price_source'] as String?,
        playersCount: (json['players_count'] as num?)?.toInt(),
        needsBasisCheck: json['needs_basis_check'] as bool? ?? false,
        foodIds: (json['food_ids'] as List<dynamic>? ?? const <dynamic>[])
            .map((dynamic id) => '$id')
            .toList(growable: false),
        priceFoodId: json['price_food_id'] as String?,
        ticked: json['ticked'] as bool? ?? false,
        portionLabel: json['portion_label'] as String?,
        portionGrams: (json['portion_grams'] as num?)?.toDouble(),
      );

  final String key;
  final String nameEn;
  final String nameAr;
  final String category;
  final double amount;
  final String unit;
  final String amountBasis;
  final double planGrams;
  final double? costEgp;
  final String? priceLabel;

  /// `own`, `players` or `mayos`; null from an older server (#1158).
  final String? priceSource;
  final int? playersCount;
  final bool needsBasisCheck;
  final List<String> foodIds;
  final String? priceFoodId;
  final bool ticked;
  final String? portionLabel;
  final double? portionGrams;

  String displayName(bool isArabic) =>
      isArabic ? (nameAr.isNotEmpty ? nameAr : nameEn) : nameEn;

  String? get primaryFoodId =>
      priceFoodId ?? (foodIds.isNotEmpty ? foodIds.first : null);

  ShoppingListItem copyWith({bool? ticked}) => ShoppingListItem(
        key: key,
        nameEn: nameEn,
        nameAr: nameAr,
        category: category,
        amount: amount,
        unit: unit,
        amountBasis: amountBasis,
        planGrams: planGrams,
        costEgp: costEgp,
        priceLabel: priceLabel,
        priceSource: priceSource,
        playersCount: playersCount,
        needsBasisCheck: needsBasisCheck,
        foodIds: foodIds,
        priceFoodId: priceFoodId,
        ticked: ticked ?? this.ticked,
        portionLabel: portionLabel,
        portionGrams: portionGrams,
      );
}

class ShoppingListCategoryGroup {
  const ShoppingListCategoryGroup({
    required this.category,
    required this.items,
  });

  factory ShoppingListCategoryGroup.fromJson(Map<String, dynamic> json) =>
      ShoppingListCategoryGroup(
        category: json['category'] as String? ?? 'other',
        items: (json['items'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map(ShoppingListItem.fromJson)
            .toList(growable: false),
      );

  final String category;
  final List<ShoppingListItem> items;
}

class ShoppingListData {
  const ShoppingListData({
    required this.state,
    this.startDate,
    this.endDate,
    this.days = 7,
    this.missingDays = 0,
    this.earlierPlanDays = 0,
    this.earlierPlanEgp,
    this.totalEgp,
    this.unpricedCount = 0,
    this.categories = const <ShoppingListCategoryGroup>[],
    this.unpricedItems = const <ShoppingListItem>[],
    this.items = const <ShoppingListItem>[],
    this.todayChanges,
  });

  factory ShoppingListData.fromJson(Map<String, dynamic> json) {
    final List<ShoppingListCategoryGroup> categories =
        (json['categories'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map(ShoppingListCategoryGroup.fromJson)
            .toList(growable: false);
    final List<ShoppingListItem> unpriced =
        (json['unpriced_items'] as List<dynamic>? ?? const <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .map(ShoppingListItem.fromJson)
            .toList(growable: false);
    final List<ShoppingListItem> flatItems = json['items'] is List<dynamic>
        ? (json['items'] as List<dynamic>)
            .whereType<Map<String, dynamic>>()
            .map(ShoppingListItem.fromJson)
            .toList(growable: false)
        : <ShoppingListItem>[
            for (final ShoppingListCategoryGroup group in categories)
              ...group.items,
            ...unpriced,
          ];
    return ShoppingListData(
      state: json['state'] as String? ?? 'no_plan',
      startDate: json['start_date'] as String?,
      endDate: json['end_date'] as String?,
      days: (json['days'] as num?)?.toInt() ?? 7,
      missingDays: (json['missing_days'] as num?)?.toInt() ?? 0,
      earlierPlanDays: (json['earlier_plan_days'] as num?)?.toInt() ?? 0,
      earlierPlanEgp: (json['earlier_plan_egp'] as num?)?.toDouble(),
      totalEgp: (json['total_egp'] as num?)?.toDouble(),
      unpricedCount: (json['unpriced_count'] as num?)?.toInt() ?? unpriced.length,
      categories: categories,
      unpricedItems: unpriced,
      items: flatItems,
      todayChanges: json['today_changes'] is Map<String, dynamic>
          ? ShoppingListTodayChanges.fromJson(
              json['today_changes'] as Map<String, dynamic>,
            )
          : null,
    );
  }

  final String state;
  final String? startDate;
  final String? endDate;
  final int days;
  final int missingDays;

  /// Past days whose meals came from an earlier plan (#1270); 0 from an older server.
  final int earlierPlanDays;
  final double? earlierPlanEgp;
  final double? totalEgp;
  final int unpricedCount;
  final List<ShoppingListCategoryGroup> categories;
  final List<ShoppingListItem> unpricedItems;
  final List<ShoppingListItem> items;
  final ShoppingListTodayChanges? todayChanges;

  int get totalItemCount => items.length;
  int get tickedCount => items.where((ShoppingListItem it) => it.ticked).length;
  bool get allTicked => items.isNotEmpty && tickedCount == items.length;

  /// Returns a copy with [overrides] applied to matching item keys.
  ShoppingListData withTickOverrides(Map<String, bool> overrides) {
    if (overrides.isEmpty) return this;
    ShoppingListItem mapItem(ShoppingListItem item) {
      final bool? next = overrides[item.key];
      return next == null ? item : item.copyWith(ticked: next);
    }

    return ShoppingListData(
      state: state,
      startDate: startDate,
      endDate: endDate,
      days: days,
      missingDays: missingDays,
      earlierPlanDays: earlierPlanDays,
      earlierPlanEgp: earlierPlanEgp,
      totalEgp: totalEgp,
      unpricedCount: unpricedCount,
      categories: categories
          .map(
            (ShoppingListCategoryGroup group) => ShoppingListCategoryGroup(
              category: group.category,
              items: group.items.map(mapItem).toList(growable: false),
            ),
          )
          .toList(growable: false),
      unpricedItems: unpricedItems.map(mapItem).toList(growable: false),
      items: items.map(mapItem).toList(growable: false),
      todayChanges: todayChanges,
    );
  }
}

class FoodPriceYourPrice {
  const FoodPriceYourPrice({
    required this.priceEgp,
    required this.unit,
    required this.basis,
    required this.needsBasisCheck,
  });

  factory FoodPriceYourPrice.fromJson(Map<String, dynamic> json) =>
      FoodPriceYourPrice(
        priceEgp: (json['price_egp'] as num?)?.toDouble() ?? 0,
        unit: json['unit'] as String? ?? 'kg',
        basis: json['basis'] as String? ?? 'plan',
        needsBasisCheck: json['needs_basis_check'] as bool? ?? false,
      );

  final double priceEgp;
  final String unit;
  final String basis;
  final bool needsBasisCheck;
}

class FoodPriceMayosPrice {
  const FoodPriceMayosPrice({
    required this.planPriceEgp,
    required this.unit,
    this.boughtPriceEgp,
    this.checkedOn,
    required this.stale,
  });

  factory FoodPriceMayosPrice.fromJson(Map<String, dynamic> json) =>
      FoodPriceMayosPrice(
        planPriceEgp: (json['plan_price_egp'] as num?)?.toDouble() ?? 0,
        unit: json['unit'] as String? ?? 'kg',
        boughtPriceEgp: (json['bought_price_egp'] as num?)?.toDouble(),
        checkedOn: json['checked_on'] as String?,
        stale: json['stale'] as bool? ?? false,
      );

  final double planPriceEgp;
  final String unit;
  final double? boughtPriceEgp;
  final String? checkedOn;
  final bool stale;
}

/// The middle price Players set for a food, never a single Player's price (#1158).
class FoodPricePlayersPrice {
  const FoodPricePlayersPrice({
    required this.priceEgp,
    required this.unit,
    required this.playersCount,
  });

  factory FoodPricePlayersPrice.fromJson(Map<String, dynamic> json) =>
      FoodPricePlayersPrice(
        priceEgp: (json['price_egp'] as num?)?.toDouble() ?? 0,
        unit: json['unit'] as String? ?? 'kg',
        playersCount: (json['players_count'] as num?)?.toInt() ?? 0,
      );

  /// The price as bought in the shop.
  final double priceEgp;
  final String unit;
  final int playersCount;
}

class FoodPriceDetail {
  const FoodPriceDetail({
    required this.foodId,
    required this.buyNameEn,
    required this.buyNameAr,
    this.category,
    this.buyUnit,
    this.boughtPerPlanGram,
    this.yourPrice,
    this.playersPrice,
    this.sharesPlayersPrices = false,
    this.mayosPrice,
  });

  factory FoodPriceDetail.fromJson(Map<String, dynamic> json) =>
      FoodPriceDetail(
        foodId: json['food_id'] as String? ?? '',
        buyNameEn: json['buy_name_en'] as String? ?? '',
        buyNameAr: json['buy_name_ar'] as String? ?? '',
        category: json['category'] as String?,
        buyUnit: json['buy_unit'] as String?,
        boughtPerPlanGram: (json['bought_per_plan_gram'] as num?)?.toDouble(),
        yourPrice: json['your_price'] is Map<String, dynamic>
            ? FoodPriceYourPrice.fromJson(
                json['your_price'] as Map<String, dynamic>,
              )
            : null,
        playersPrice: json['players_price'] is Map<String, dynamic>
            ? FoodPricePlayersPrice.fromJson(
                json['players_price'] as Map<String, dynamic>,
              )
            : null,
        sharesPlayersPrices: json.containsKey('players_price'),
        mayosPrice: json['mayos_price'] is Map<String, dynamic>
            ? FoodPriceMayosPrice.fromJson(
                json['mayos_price'] as Map<String, dynamic>,
              )
            : null,
      );

  final String foodId;
  final String buyNameEn;
  final String buyNameAr;
  final String? category;
  final String? buyUnit;
  final double? boughtPerPlanGram;
  final FoodPriceYourPrice? yourPrice;
  final FoodPricePlayersPrice? playersPrice;

  /// Whether this server counts the Player's price in the Players' price;
  /// false from a server older than #1158.
  final bool sharesPlayersPrices;
  final FoodPriceMayosPrice? mayosPrice;

  String displayBuyName(bool isArabic) =>
      isArabic ? (buyNameAr.isNotEmpty ? buyNameAr : buyNameEn) : buyNameEn;

  bool get hasFactor => boughtPerPlanGram != null && boughtPerPlanGram! > 0;
  bool get isEgg => buyUnit == 'egg';
  bool get isCookedCategory => category == 'meat' || category == 'grains';
  bool get inBuyingData => buyUnit != null || category != null;
}
