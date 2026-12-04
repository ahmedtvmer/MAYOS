import 'package:flutter/material.dart';

import '../../../core/display_language/nutrition_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import 'nutrition_tile.dart';

/// The plan's weekly food cost with per-food price labels; every number is
/// computed by the server, never by the model (#978).
class WeeklyCostCard extends StatelessWidget {
  const WeeklyCostCard(
      {required this.cost, required this.copy, this.onSetPrice, super.key});

  final WeeklyFoodCost cost;
  final NutritionCopy copy;
  final void Function(WeeklyCostLine line)? onSetPrice;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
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
          for (final WeeklyCostLine line in cost.lines) ...<Widget>[
            ListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text(line.name),
              subtitle: Text(_label(line)),
              trailing: Text('${line.cost.toStringAsFixed(0)} EGP'),
              onTap: onSetPrice == null ? null : () => onSetPrice!(line),
            ),
            if (line != cost.lines.last)
              const Divider(height: 1, indent: 4, endIndent: 4),
          ],
        ]));
  }

  String _label(WeeklyCostLine line) {
    final String source = line.label == 'your price'
        ? copy.yourPrice
        : copy.priceListNote(line.checkedOn);
    return line.stale ? '$source (${copy.stalePriceNote})' : source;
  }
}

/// Sets the lifter's own price for one food; it overrides the MAYOS list for
/// them only, and saving again corrects it (#978).
Future<void> showFoodPriceEditor(
    BuildContext context, NutritionCopy copy, WeeklyCostLine line,
    {required Future<void> Function(double price, String unit) onSave}) async {
  final TextEditingController controller = TextEditingController();
  String unit = 'kg';
  await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) => StatefulBuilder(
          builder: (BuildContext context, StateSetter setState) =>
              AlertDialog(
                title: Text('${copy.setYourPrice} — ${line.name}'),
                content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
                  TextField(
                    controller: controller,
                    autofocus: true,
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(labelText: copy.priceEgpLabel),
                  ),
                  Row(children: <Widget>[
                    for (final String value in <String>['kg', 'unit'])
                      Expanded(
                          child: RadioListTile<String>(
                        value: value,
                        groupValue: unit,
                        onChanged: (String? next) =>
                            setState(() => unit = next ?? unit),
                        title: Text(value == 'kg' ? copy.perKg : copy.perUnit),
                      )),
                  ]),
                ]),
                actions: <Widget>[
                  TextButton(
                      onPressed: () => Navigator.of(dialogContext).pop(),
                      child: Text(copy.cancel)),
                  FilledButton(
                      onPressed: () async {
                        final double? price = double.tryParse(controller.text);
                        if (price == null || price <= 0) return;
                        await onSave(price, unit);
                        if (dialogContext.mounted) Navigator.of(dialogContext).pop();
                      },
                      child: Text(copy.savePrice)),
                ],
              )));
}
