/// A supplement the Player records taking, with one entry per daily dose (#975).
class Supplement {
  const Supplement({
    required this.id,
    required this.name,
    required this.amount,
    required this.unit,
    required this.times,
    required this.cue,
    required this.days,
    required this.remind,
    required this.food,
    required this.doses,
  });

  factory Supplement.fromJson(Map<String, dynamic> json) => Supplement(
        id: json['id'] as String,
        name: json['name'] as String,
        amount: (json['amount'] as num).toDouble(),
        unit: json['unit'] as String,
        times: <String>[
          for (final Object? time in json['times'] as List<dynamic>? ?? <dynamic>[])
            time as String,
        ],
        cue: json['cue'] as String?,
        days: json['days'] as String? ?? 'every_day',
        remind: json['remind'] as bool? ?? true,
        food: json['food'] == null
            ? null
            : Map<String, dynamic>.from(json['food'] as Map),
        doses: <String?>[
          for (final Object? dose in json['doses'] as List<dynamic>? ?? <dynamic>[])
            dose as String?,
        ],
      );

  final String id;
  final String name;
  final double amount;
  final String unit;

  /// Daily times as HH:MM; empty when only a cue is set.
  final List<String> times;

  /// after_training or with_meal, or null.
  final String? cue;

  /// every_day or training_days.
  final String days;
  final bool remind;

  /// Nutrients of one dose when it counts in the Food log.
  final Map<String, dynamic>? food;

  /// For each daily dose, when it was ticked (date and HH:MM), or null.
  final List<String?> doses;

  int get taken => doses.where((String? dose) => dose != null).length;

  Map<String, dynamic> toBody() => <String, dynamic>{
        'name': name,
        'amount': amount,
        'unit': unit,
        'times': times,
        'cue': cue,
        'days': days,
        'remind': remind,
        'food': food,
      };
}

class SupplementDay {
  const SupplementDay({required this.entryDate, required this.supplements});

  factory SupplementDay.fromJson(Map<String, dynamic> json) => SupplementDay(
        entryDate: json['entry_date'] as String,
        supplements: <Supplement>[
          for (final Object? item in json['supplements'] as List<dynamic>? ?? <dynamic>[])
            Supplement.fromJson(Map<String, dynamic>.from(item! as Map)),
        ],
      );

  final String entryDate;
  final List<Supplement> supplements;
}
