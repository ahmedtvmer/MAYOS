// Body composition tests the Player confirmed (#901): InBody and similar.

/// One saved test, as `GET /profile/body-composition` returns it.
class BodyCompositionTest {
  const BodyCompositionTest({
    required this.id,
    required this.testDate,
    required this.weightKg,
    this.skeletalMuscleKg,
    this.bodyFatKg,
    this.bodyFatPct,
    this.fatFreeMassKg,
    this.bmrKcal,
    this.visceralFatLevel,
  });

  factory BodyCompositionTest.fromJson(Map<String, dynamic> json) =>
      BodyCompositionTest(
        id: json['id'] is String ? json['id'] as String : '',
        testDate: json['test_date'] is String ? json['test_date'] as String : '',
        weightKg: _number(json['weight_kg']) ?? 0,
        skeletalMuscleKg: _number(json['skeletal_muscle_kg']),
        bodyFatKg: _number(json['body_fat_kg']),
        bodyFatPct: _number(json['body_fat_pct']),
        fatFreeMassKg: _number(json['fat_free_mass_kg']),
        bmrKcal: _number(json['bmr_kcal'])?.round(),
        visceralFatLevel: _number(json['visceral_fat_level']),
      );

  final String id;

  /// `YYYY-MM-DD`.
  final String testDate;
  final double weightKg;
  final double? skeletalMuscleKg;
  final double? bodyFatKg;
  final double? bodyFatPct;
  final double? fatFreeMassKg;
  final int? bmrKcal;
  final double? visceralFatLevel;

  static double? _number(dynamic value) =>
      value is num && value.isFinite ? value.toDouble() : null;
}

/// Parses a `{"tests": [...]}` body, oldest first; malformed rows are skipped.
List<BodyCompositionTest> parseBodyCompositionTests(Map<String, dynamic> body) {
  final dynamic tests = body['tests'];
  if (tests is! List<dynamic>) {
    throw const FormatException('tests is not a list');
  }
  return <BodyCompositionTest>[
    for (final dynamic row in tests)
      if (row is Map<String, dynamic>) BodyCompositionTest.fromJson(row),
  ].where((BodyCompositionTest test) => test.id.isNotEmpty && test.testDate.isNotEmpty && test.weightKg > 0).toList();
}
