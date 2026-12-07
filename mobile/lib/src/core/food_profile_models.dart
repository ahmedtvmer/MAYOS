import 'food_log_models.dart';

/// A food's resolved price: the Player's own price first, then the MAYOS list
/// with its source and check date (#978, #999).
class FoodPrice {
  const FoodPrice({
    required this.priceEgp,
    required this.unit,
    required this.label,
    this.checkedOn,
    this.source,
    this.stale = false,
  });

  factory FoodPrice.fromJson(Map<String, dynamic> json) => FoodPrice(
        priceEgp: (json['price_egp'] as num).toDouble(),
        unit: json['unit'] as String? ?? 'kg',
        label: json['label'] as String? ?? '',
        checkedOn: json['checked_on'] as String?,
        source: json['source'] as String?,
        stale: json['stale'] == true,
      );

  static FoodPrice? maybe(Object? json) =>
      json is Map<String, dynamic> ? FoodPrice.fromJson(json) : null;

  final double priceEgp;
  final String unit;
  final String label;
  final String? checkedOn;
  final String? source;
  final bool stale;

  bool get isOwn => label == 'your price';
}

class FoodPortion {
  const FoodPortion({required this.label, required this.grams});
  final String label;
  final double grams;
}

/// One food's profile (#999): read-only, from `GET /nutrition/foods/{id}/profile`.
class FoodProfile {
  const FoodProfile({
    required this.food,
    this.parts = const <String>[],
    this.allergens = const <String>[],
    this.portions = const <FoodPortion>[],
    this.price,
  });

  factory FoodProfile.fromJson(Map<String, dynamic> json) => FoodProfile(
        food: FoodLibraryItem.fromJson(json['food'] as Map<String, dynamic>),
        parts: (json['parts'] as List<dynamic>? ?? <dynamic>[]).cast<String>(),
        allergens:
            (json['allergens'] as List<dynamic>? ?? <dynamic>[]).cast<String>(),
        portions: <FoodPortion>[
          for (final dynamic portion
              in json['portions'] as List<dynamic>? ?? <dynamic>[])
            if (portion is Map<String, dynamic> && portion['grams'] is num)
              FoodPortion(
                label: portion['label'] as String? ?? '',
                grams: (portion['grams'] as num).toDouble(),
              ),
        ],
        price: FoodPrice.maybe(json['price']),
      );

  final FoodLibraryItem food;
  final List<String> parts;
  final List<String> allergens;
  final List<FoodPortion> portions;
  final FoodPrice? price;
}
