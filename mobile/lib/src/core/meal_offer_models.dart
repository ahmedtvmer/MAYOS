/// Whether the Player's saved meals can be rebuilt under newer meal rules (#1159).
class MealOffer {
  const MealOffer({required this.offered, this.planVersionId});

  factory MealOffer.fromJson(Map<String, dynamic> json) => MealOffer(
        offered: json['offered'] == true && json['plan_version_id'] != null,
        planVersionId: (json['plan_version_id'] as num?)?.toInt(),
      );

  final bool offered;
  final int? planVersionId;
}
