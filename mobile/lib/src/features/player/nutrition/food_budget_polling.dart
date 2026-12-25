import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/food_budget_models.dart';
import '../../../providers.dart';

/// Time between two reads while the server works out the lowest costs (#1240).
@visibleForTesting
const Duration foodBudgetPollWait = Duration(seconds: 3);

/// Reads before the app stops asking and shows the card without the numbers.
@visibleForTesting
const int foodBudgetPollLimit = 40;

/// Shows a [FoodBudget] at once and reads it again until its numbers are there.
mixin FoodBudgetPolling<T extends ConsumerStatefulWidget> on ConsumerState<T> {
  Timer? _budgetTimer;

  /// Changes when a newer budget takes over, so a late answer is dropped.
  int _budgetRound = 0;

  /// Called with every budget to show.
  void showBudget(FoodBudget budget);

  void followBudget(FoodBudget budget) {
    stopFollowingBudget();
    _follow(budget, _budgetRound, 0);
  }

  void stopFollowingBudget() {
    _budgetTimer?.cancel();
    _budgetRound++;
  }

  void _follow(FoodBudget budget, int round, int reads) {
    if (!budget.calculating || reads >= foodBudgetPollLimit) {
      showBudget(budget.settled());
      return;
    }
    showBudget(budget);
    _budgetTimer = Timer(foodBudgetPollWait, () async {
      FoodBudget? next;
      try {
        next = await ref.read(apiClientProvider).foodBudget();
      } on ApiException {
        // The card stays, without the numbers.
      }
      if (!mounted || round != _budgetRound) return;
      _follow(next ?? budget.settled(), round, reads + 1);
    });
  }

  @override
  void dispose() {
    _budgetTimer?.cancel();
    super.dispose();
  }
}
