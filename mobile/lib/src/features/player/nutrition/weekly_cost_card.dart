import 'package:flutter/material.dart';

import '../../../core/display_language/nutrition_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import 'nutrition_tile.dart';

/// The plan's weekly food cost with per-food price labels; every number is
/// computed by the server, never by the model (#978).
///
/// Only the first foods show until the Player asks for the rest.
class WeeklyCostCard extends StatefulWidget {
  const WeeklyCostCard(
      {required this.cost, required this.copy, this.onSetPrice, super.key});

  final WeeklyFoodCost cost;
  final NutritionCopy copy;
  final void Function(WeeklyCostLine line)? onSetPrice;

  static const int collapsedCount = 3;

  @override
  State<WeeklyCostCard> createState() => _WeeklyCostCardState();
}

class _WeeklyCostCardState extends State<WeeklyCostCard> {
  bool _all = false;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    final WeeklyFoodCost cost = widget.cost;
    final NutritionCopy copy = widget.copy;
    final void Function(WeeklyCostLine line)? onSetPrice = widget.onSetPrice;
    final List<WeeklyCostLine> lines = _all
        ? cost.lines
        : cost.lines
            .take(WeeklyCostCard.collapsedCount)
            .toList(growable: false);
    return NutritionCard(
        child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
          Text(copy.weeklyCostTitle, style: text.titleMedium),
          const SizedBox(height: MayosSpacing.xs),
          Text(copy.weeklyCostEgp(cost.weekly), style: text.displaySmall),
          Text(copy.weeklyCostDays(cost.trainingDays, cost.restDays),
              style: text.bodySmall),
          const SizedBox(height: MayosSpacing.md),
          for (final WeeklyCostLine line in lines) ...<Widget>[
            ListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text(line.name),
              subtitle: Text(_label(line)),
              trailing: Text('${line.cost.toStringAsFixed(0)} EGP'),
              onTap: onSetPrice == null ? null : () => onSetPrice(line),
            ),
            if (line != lines.last)
              const Divider(height: 1, indent: 4, endIndent: 4),
          ],
          if (cost.lines.length > WeeklyCostCard.collapsedCount)
            TextButton(
              key: const Key('weekly_cost_see_more'),
              onPressed: () => setState(() => _all = !_all),
              child: Text(_all ? copy.seeLessPrices : copy.seeMorePrices),
            ),
        ]));
  }

  String _label(WeeklyCostLine line) {
    final NutritionCopy copy = widget.copy;
    final String source = copy.priceOrigin(
      source: line.priceSource,
      label: line.label,
      playersCount: line.playersCount,
      checkedOn: line.checkedOn,
    );
    return line.stale ? '$source (${copy.stalePriceNote})' : source;
  }
}
