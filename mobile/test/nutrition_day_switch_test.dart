import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/day_type_copy.dart';
import 'package:mayos_mobile/src/core/display_language/planned_meals_copy.dart';
import 'package:mayos_mobile/src/core/local_reminders.dart';
import 'package:mayos_mobile/src/core/planned_meals_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_segment_button.dart';
import 'package:mayos_mobile/src/features/player/nutrition/day_comparison_sheet.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/features/player/nutrition/training_days_sheet.dart';
import 'package:mayos_mobile/src/features/player/profile/profile_screen.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_controller.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_targets.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

void main() {
  testWidgets(
    'switch, changed note, undo, logging with new version, tab targets reload, and reminders resync',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: true,
        trainingDaysPromptSeen: true,
      );
      fake.nutritionTargetsByDayType = <String, Map<String, dynamic>>{
        'rest_day': <String, dynamic>{
          'calories': 2080,
          'protein_g': 155,
          'carbs_g': 258,
          'fat_g': 47,
          'water_ml': 2750,
          'water_glasses': 11,
        },
        'training_day': <String, dynamic>{
          'calories': 2080,
          'protein_g': 155,
          'carbs_g': 258,
          'fat_g': 47,
          'water_ml': 3250,
          'water_glasses': 13,
        },
      };
      int reminderSyncs = 0;
      final _RecordingScheduler scheduler = _RecordingScheduler();

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          const NutritionTab(),
          extraOverrides: <Override>[
            localReminderSchedulerProvider.overrideWithValue(scheduler),
            localReminderSyncProvider.overrideWithValue(
              LocalReminderSync(
                scheduler: scheduler,
                fetchPlan: () async {
                  reminderSyncs++;
                  return <String, dynamic>{
                    'reminders': <dynamic>[],
                    'daily_reminders': <dynamic>[],
                  };
                },
                canSync: () => true,
              ),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();

      final DayTypeCopy copy = const DayTypeCopy('en');
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.text(copy.todayLabel), findsOneWidget);
      expect(find.text(copy.trainingLine), findsOneWidget);
      expect(find.text(copy.whatIsTheDifference), findsOneWidget);
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);

      final int nutritionLoadsBefore = fake.nutritionRequests;
      final int mealsLoadsBefore = fake.plannedMealsRequests;

      // Tapping the already-chosen segment does nothing.
      await tester.tap(find.byKey(const Key('day_type_segment_training')));
      await tester.pumpAndSettle();
      expect(fake.setDayTypeRequests, 0);

      // Switch to Rest day.
      await tester.tap(find.byKey(const Key('day_type_segment_rest')));
      await tester.pumpAndSettle();

      expect(fake.setDayTypeRequests, 1);
      expect(fake.lastSetDayTypeRequest, <String, dynamic>{
        'date': fake.foodLogToday,
        'day_type': 'rest_day',
      });
      expect(find.text(copy.restLine), findsOneWidget);
      expect(find.byKey(const Key('day_type_changed_note')), findsOneWidget);
      expect(
        find.text(copy.changedNote(isTrainingDay: false, isCoachPlan: false)),
        findsOneWidget,
      );
      expect(fake.nutritionRequests, greaterThan(nutritionLoadsBefore));
      expect(reminderSyncs, 1);
      // No redundant GET /nutrition/meals reload after PUT returned the new plan.
      expect(fake.plannedMealsRequests, mealsLoadsBefore);

      // Logging a meal after the switch sends the new plan_version_id (3).
      await tester.ensureVisible(find.byKey(const Key('log_planned_breakfast')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('log_planned_breakfast')));
      await tester.pumpAndSettle();
      expect(fake.lastPlannedMealLog, <String, dynamic>{
        'slot': 'breakfast',
        'entry_date': fake.foodLogToday,
        'plan_version_id': 3,
      });

      // Undo restores training day, clears changed note, resyncs reminders.
      await tester.ensureVisible(find.byKey(const Key('day_type_undo')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('day_type_undo')));
      await tester.pumpAndSettle();
      expect(fake.clearDayTypeRequests, 1);
      expect(fake.lastClearDayTypeDate, fake.foodLogToday);
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);
      expect(find.text(copy.trainingLine), findsOneWidget);
      expect(reminderSyncs, 2);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('409 reloads and shows the message; double tap sends one request', (
    WidgetTester tester,
  ) async {
    final FakeMayosApi fake = _fakePlayer(
      dayType: 'training_day',
      scheduledDayType: 'training_day',
      hasTrainingSchedule: true,
      trainingDaysPromptSeen: true,
    );
    fake.dayTypeStatusCode = 409;
    fake.dayTypeErrorDetail = 'The day changed at midnight. Refresh and try again.';

    Completer<void>? gate = Completer<void>();
    final _GatedAdapter gatedAdapter = _GatedAdapter(
      fake.adapter,
      shouldGate: (RequestOptions options) =>
          options.path == '/nutrition/day-type' && options.method == 'PUT',
      gate: () => gate,
    );

    await tester.pumpWidget(
      _app(
        fake,
        'en',
        Brightness.dark,
        SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        adapterOverride: gatedAdapter,
      ),
    );
    await tester.pumpAndSettle();

    final int mealsBefore = fake.plannedMealsRequests;

    // Double tap Rest day while the first request is in flight.
    await tester.tap(find.byKey(const Key('day_type_segment_rest')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('day_type_segment_rest')));
    await tester.pump();

    gate.complete();
    gate = null;
    await tester.pumpAndSettle();

    expect(fake.setDayTypeRequests, 1);
    expect(fake.plannedMealsRequests, mealsBefore + 1);
    expect(
      find.text('The day changed at midnight. Refresh and try again.'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  group('fast day switch (#1369)', () {
    const Key training = Key('day_type_segment_training');
    const Key rest = Key('day_type_segment_rest');

    FakeMayosApi trainingDayPlayer() => _fakePlayer(
      dayType: 'training_day',
      scheduledDayType: 'training_day',
      hasTrainingSchedule: true,
      trainingDaysPromptSeen: true,
    );

    bool isSelected(WidgetTester tester, Key key) =>
        tester.widget<MayosSegmentButton>(find.byKey(key)).selected;

    bool mealsLocked(WidgetTester tester) => tester
        .widget<IgnorePointer>(
          find.byKey(const Key('planned_meals_of_the_day')),
        )
        .ignoring;

    Future<_Gate> pumpMeals(
      WidgetTester tester,
      FakeMayosApi fake,
      bool Function(RequestOptions options) holds, {
      Widget? home,
    }) async {
      final _Gate gate = _Gate();
      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          home ?? SingleChildScrollView(child: TodayMeals(onLogged: () {})),
          adapterOverride: _GatedAdapter(
            fake.adapter,
            shouldGate: (RequestOptions options) {
              gate.paths.add(options.path);
              return holds(options);
            },
            gate: () => gate.held,
          ),
        ),
      );
      await tester.pumpAndSettle();
      return gate;
    }

    bool isDayTypeSave(RequestOptions options) =>
        options.path == '/nutrition/day-type';

    testWidgets('the tapped day shows at once and locks the old meals', (
      WidgetTester tester,
    ) async {
      final FakeMayosApi fake = trainingDayPlayer();
      final _Gate gate = await pumpMeals(tester, fake, isDayTypeSave);
      final Offset before = tester.getTopLeft(find.byKey(rest));
      expect(mealsLocked(tester), isFalse);

      gate.hold();
      await tester.tap(find.byKey(rest));
      await tester.pump();

      expect(isSelected(tester, rest), isTrue);
      expect(isSelected(tester, training), isFalse);
      expect(fake.setDayTypeRequests, 0);
      expect(tester.getTopLeft(find.byKey(rest)), before);
      expect(mealsLocked(tester), isTrue);
      await tester.tap(
        find.byKey(const Key('log_planned_breakfast')),
        warnIfMissed: false,
      );
      await tester.pump();
      expect(fake.lastPlannedMealLog, isNull);

      gate.release();
      await tester.pumpAndSettle();
      expect(isSelected(tester, rest), isTrue);
      expect(mealsLocked(tester), isFalse);
      expect(tester.takeException(), isNull);
    });

    testWidgets('Rest then Training quickly ends on Training', (
      WidgetTester tester,
    ) async {
      final FakeMayosApi fake = trainingDayPlayer();
      final _Gate gate = await pumpMeals(tester, fake, isDayTypeSave);

      gate.hold();
      await tester.tap(find.byKey(rest));
      await tester.pump();
      await tester.tap(find.byKey(training));
      await tester.pump();
      expect(isSelected(tester, training), isTrue);

      gate.release();
      await tester.pumpAndSettle();
      expect(isSelected(tester, training), isTrue);
      expect(fake.setDayTypeRequests, 2);
      expect(fake.lastSetDayTypeRequest!['day_type'], 'training_day');
      expect(fake.plannedMealsState['day_type'], 'training_day');
      expect(tester.takeException(), isNull);
    });

    testWidgets('a tap while the meals load is saved when they arrive', (
      WidgetTester tester,
    ) async {
      final FakeMayosApi fake = trainingDayPlayer();
      int revision = 0;
      late StateSetter reload;
      final _Gate gate = await pumpMeals(
        tester,
        fake,
        (RequestOptions options) => options.path == '/nutrition/meals',
        home: StatefulBuilder(
          builder: (BuildContext context, StateSetter setState) {
            reload = setState;
            return SingleChildScrollView(
              child: TodayMeals(onLogged: () {}, revision: revision),
            );
          },
        ),
      );

      gate.hold();
      reload(() => revision++);
      await tester.pump();
      await tester.tap(find.byKey(rest));
      await tester.pump();
      expect(isSelected(tester, rest), isTrue);
      expect(fake.setDayTypeRequests, 0);

      gate.release();
      await tester.pumpAndSettle();
      expect(fake.setDayTypeRequests, 1);
      expect(isSelected(tester, rest), isTrue);
      expect(fake.plannedMealsState['day_type'], 'rest_day');
      expect(tester.takeException(), isNull);
    });

    testWidgets('a failed save goes back to the saved day and says why', (
      WidgetTester tester,
    ) async {
      final FakeMayosApi fake = trainingDayPlayer()
        ..dayTypeStatusCode = 422
        ..dayTypeErrorDetail = 'This day could not be changed.';
      await pumpMeals(tester, fake, isDayTypeSave);

      await tester.tap(find.byKey(rest));
      await tester.pumpAndSettle();

      expect(isSelected(tester, training), isTrue);
      expect(find.text('This day could not be changed.'), findsOneWidget);
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);
      expect(mealsLocked(tester), isFalse);
      expect(tester.takeException(), isNull);
    });

    testWidgets("a switch reloads today's targets, not the week's cards", (
      WidgetTester tester,
    ) async {
      final FakeMayosApi fake = trainingDayPlayer();
      fake.nutritionTargetsByDayType = <String, Map<String, dynamic>>{
        'rest_day': <String, dynamic>{
          'calories': 1900,
          'protein_g': 155,
          'carbs_g': 210,
          'fat_g': 47,
          'water_ml': 2750,
          'water_glasses': 11,
        },
      };
      final _Gate gate = await pumpMeals(
        tester,
        fake,
        isDayTypeSave,
        home: const NutritionTab(),
      );
      gate.paths.clear();

      await tester.ensureVisible(find.byKey(rest));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(rest));
      await tester.pumpAndSettle();

      expect(
        gate.paths.where((String path) => path != '/push/local-reminders'),
        unorderedEquals(<String>[
          '/nutrition/day-type',
          '/nutrition',
          '/nutrition/food-log',
        ]),
      );
      expect(tester.takeException(), isNull);
    });
  });

  testWidgets(
    'Coach plan shows switch and Coach note, no explanation, no comparison link, no auto sheet',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        author: 'Coach',
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: false,
      );

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();

      final DayTypeCopy copy = const DayTypeCopy('en');
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.text(copy.trainingLine), findsNothing);
      expect(find.text(copy.restLine), findsNothing);
      expect(find.byKey(const Key('day_type_comparison_link')), findsNothing);
      expect(find.text(copy.sheetTitle), findsNothing);
      expect(fake.trainingDaysPromptSeenRequests, 0);
      // No-days note still appears for Coach plans.
      expect(find.byKey(const Key('day_type_no_days_note')), findsOneWidget);

      // Switching shows the Coach-specific changed note and hides no-days note.
      await tester.tap(find.byKey(const Key('day_type_segment_rest')));
      await tester.pumpAndSettle();
      expect(
        find.text(copy.changedNote(isTrainingDay: false, isCoachPlan: true)),
        findsOneWidget,
      );
      expect(find.byKey(const Key('day_type_no_days_note')), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('past day and old server response show no switch', (
    WidgetTester tester,
  ) async {
    final FakeMayosApi fake = _fakePlayer(
      dayType: 'training_day',
      scheduledDayType: 'training_day',
      hasTrainingSchedule: true,
      trainingDaysPromptSeen: true,
    );

    // 1. Past day (pastPlan != null) keeps plain day-type text.
    final PlannedMeals pastPlan = PlannedMeals.fromJson(<String, dynamic>{
      'date': '2026-11-04',
      'status': 'ready',
      'author': 'Player',
      'day_type': 'rest_day',
      'scheduled_day_type': 'rest_day',
      'plan_version_id': 1,
      'meals': fake.generatedMeals,
    });
    await tester.pumpWidget(
      _app(
        fake,
        'en',
        Brightness.light,
        SingleChildScrollView(
          child: TodayMeals(onLogged: () {}, pastPlan: pastPlan),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('nutrition_day_type_switch')), findsNothing);
    expect(find.text(PlannedMealsCopy('en').restDay), findsOneWidget);

    // 2. Old server response (none of the new fields) hides the switch.
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    final FakeMayosApi oldFake = _fakePlayer(
      dayType: 'training_day',
      scheduledDayType: null,
      hasTrainingSchedule: null,
      trainingDaysPromptSeen: null,
    );
    await tester.pumpWidget(
      _app(
        oldFake,
        'en',
        Brightness.light,
        SingleChildScrollView(child: TodayMeals(onLogged: () {})),
      ),
    );
    await tester.pumpAndSettle();
    expect(oldFake.plannedMealsRequests, 1);
    expect(find.byKey(const Key('nutrition_day_type_switch')), findsNothing);
    expect(find.text(PlannedMealsCopy('en').trainingDay), findsOneWidget);
    expect(find.text(const DayTypeCopy('en').sheetTitle), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Comparison sheet shows 3 and 5 meals, names boosted meals, retries on error, and handles no training days',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: true,
        trainingDaysPromptSeen: true,
      );
      fake.dayComparisonFails = true;

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          DayComparisonSheet(onSetTrainingDays: () {}),
        ),
      );
      await tester.pumpAndSettle();

      // Error state with Retry.
      expect(find.byKey(const Key('day_comparison_retry')), findsOneWidget);

      // Retry succeeds with 3 meals.
      fake.dayComparisonFails = false;
      await tester.tap(find.byKey(const Key('day_comparison_retry')));
      await tester.pumpAndSettle();

      expect(find.text('2,080'), findsNWidgets(2));
      expect(find.text('155 g'), findsNWidgets(2));
      expect(find.text('258 g'), findsNWidgets(2));
      expect(find.text('47 g'), findsNWidgets(2));
      expect(find.text('Breakfast carbs'), findsOneWidget);
      expect(find.text('Lunch carbs'), findsOneWidget);
      expect(find.text('Dinner carbs'), findsOneWidget);
      expect(find.text('97 g'), findsNWidgets(2));
      expect(find.text('64 g'), findsOneWidget);
      expect(find.text('86 g'), findsNWidgets(3));
      expect(find.text('13 glasses'), findsOneWidget);
      expect(find.text('11 glasses'), findsOneWidget);
      expect(
        find.text(
          'You train in the morning, so breakfast and lunch get more carbs and less fat.',
        ),
        findsOneWidget,
      );
      expect(
        find.text('Set automatically from your training days: Sat, Mon, Tue, Thu.'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('day_comparison_change_days')), findsOneWidget);

      // 5 meals + no training days.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      final FakeMayosApi fiveMealsFake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: true,
      );
      fiveMealsFake.dayComparisonState = <String, dynamic>{
        'training_days': <int>[],
        'training_time': 'afternoon',
        'days': <String, dynamic>{
          'training_day': <String, dynamic>{
            'calories': 2500,
            'protein_g': 170,
            'carbs_g': 300,
            'fat_g': 65,
            'water_ml': 3500,
            'water_glasses': 14,
            'slots': <Map<String, dynamic>>[
              <String, dynamic>{'slot': 'breakfast', 'carbs_g': 50},
              <String, dynamic>{'slot': 'morning_snack', 'carbs_g': 40},
              <String, dynamic>{'slot': 'lunch', 'carbs_g': 85},
              <String, dynamic>{'slot': 'afternoon_snack', 'carbs_g': 75},
              <String, dynamic>{'slot': 'dinner', 'carbs_g': 50},
            ],
          },
          'rest_day': <String, dynamic>{
            'calories': 2500,
            'protein_g': 170,
            'carbs_g': 300,
            'fat_g': 65,
            'water_ml': 3000,
            'water_glasses': 12,
            'slots': <Map<String, dynamic>>[
              <String, dynamic>{'slot': 'breakfast', 'carbs_g': 60},
              <String, dynamic>{'slot': 'morning_snack', 'carbs_g': 60},
              <String, dynamic>{'slot': 'lunch', 'carbs_g': 60},
              <String, dynamic>{'slot': 'afternoon_snack', 'carbs_g': 60},
              <String, dynamic>{'slot': 'dinner', 'carbs_g': 60},
            ],
          },
        },
      };
      bool openedSetDays = false;
      await tester.pumpWidget(
        _app(
          fiveMealsFake,
          'en',
          Brightness.dark,
          DayComparisonSheet(onSetTrainingDays: () => openedSetDays = true),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Breakfast carbs'), findsOneWidget);
      expect(find.text('Morning snack carbs'), findsOneWidget);
      expect(find.text('Lunch carbs'), findsOneWidget);
      expect(find.text('Afternoon snack carbs'), findsOneWidget);
      expect(find.text('Dinner carbs'), findsOneWidget);
      expect(
        find.text(
          'You train in the afternoon, so lunch and afternoon snack get more carbs and less fat.',
        ),
        findsOneWidget,
      );
      expect(find.text(const DayTypeCopy('en').noDaysNote), findsOneWidget);
      expect(find.byKey(const Key('day_comparison_change_days')), findsNothing);
      await tester.ensureVisible(find.byKey(const Key('day_comparison_set_days')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('day_comparison_set_days')));
      await tester.pumpAndSettle();
      expect(openedSetDays, isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'training-days sheet opens once only on visible Nutrition tab, not on Home, and survives failed mark-seen',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: false,
      );
      fake.trainingDaysPromptSeenFails = true;

      final ValueNotifier<int> tabIndex = ValueNotifier<int>(0);
      addTearDown(tabIndex.dispose);

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          ValueListenableBuilder<int>(
            valueListenable: tabIndex,
            builder: (_, int index, __) => IndexedStack(
              index: index,
              children: <Widget>[
                TickerMode(enabled: index == 0, child: const Text('Home tab')),
                TickerMode(
                  enabled: index == 1,
                  child: SingleChildScrollView(
                    child: TodayMeals(onLogged: () {}),
                  ),
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      final DayTypeCopy copy = const DayTypeCopy('en');
      // Home is visible: sheet must not open.
      expect(find.text(copy.sheetTitle), findsNothing);
      expect(fake.trainingDaysPromptSeenRequests, 0);

      // Switch to Nutrition tab: sheet opens once and calls mark-seen.
      tabIndex.value = 1;
      await tester.pumpAndSettle();
      expect(find.text(copy.sheetTitle), findsOneWidget);
      expect(fake.trainingDaysPromptSeenRequests, 1);

      // Tap Later: closes sheet and leaves the no-days note.
      await tester.tap(find.byKey(const Key('training_days_later')));
      await tester.pumpAndSettle();
      expect(find.text(copy.sheetTitle), findsNothing);
      expect(find.byKey(const Key('day_type_no_days_note')), findsOneWidget);

      // Switching away and back does not open it again in this app session.
      tabIndex.value = 0;
      await tester.pumpAndSettle();
      tabIndex.value = 1;
      await tester.pumpAndSettle();
      expect(find.text(copy.sheetTitle), findsNothing);
      expect(fake.trainingDaysPromptSeenRequests, 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'training-days sheet does not auto-open when seen, scheduled, failed load, or Tour running',
    (WidgetTester tester) async {
      final DayTypeCopy copy = const DayTypeCopy('en');

      // 1. Flag already seen.
      final FakeMayosApi seenFake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: true,
      );
      await tester.pumpWidget(
        _app(
          seenFake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();
      expect(seenFake.plannedMealsRequests, 1);
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.text(copy.sheetTitle), findsNothing);

      // 2. Already has a schedule.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      final FakeMayosApi scheduledFake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: true,
        trainingDaysPromptSeen: false,
      );
      await tester.pumpWidget(
        _app(
          scheduledFake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();
      expect(scheduledFake.plannedMealsRequests, 1);
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.text(copy.sheetTitle), findsNothing);

      // 3. Meals fail to load.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      final FakeMayosApi failedFake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: false,
      )..plannedMealsFails = true;
      await tester.pumpWidget(
        _app(
          failedFake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();
      expect(failedFake.plannedMealsRequests, 1);
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsNothing);
      expect(find.text(copy.sheetTitle), findsNothing);

      // 4. Tour is running.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      final FakeMayosApi tourFake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: false,
      );
      await tester.pumpWidget(
        _app(
          tourFake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
          extraOverrides: <Override>[
            tourControllerProvider.overrideWith(
              (Ref ref) => _ActiveTourController(
                ref,
                const TourSession(
                  stopIds: <String>['nutrition'],
                  index: 0,
                  visible: true,
                  singleStop: true,
                  version: 1,
                  accountId: 'acc-1',
                ),
              ),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();
      expect(tourFake.plannedMealsRequests, 1);
      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.text(copy.sheetTitle), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'training-days sheet failed save keeps choice; successful save sends days and timezone and removes note',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: true,
      );
      fake.scheduleSaveFails = true;

      int reminderSyncs = 0;
      final _RecordingScheduler scheduler = _RecordingScheduler();

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
          extraOverrides: <Override>[
            deviceTimezoneProvider.overrideWithValue(
              Future<String>.value('Africa/Cairo'),
            ),
            localReminderSchedulerProvider.overrideWithValue(scheduler),
            localReminderSyncProvider.overrideWithValue(
              LocalReminderSync(
                scheduler: scheduler,
                fetchPlan: () async {
                  reminderSyncs++;
                  return <String, dynamic>{
                    'reminders': <dynamic>[],
                    'daily_reminders': <dynamic>[],
                  };
                },
                canSync: () => true,
              ),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();

      // Open sheet via the no-days note button.
      await tester.tap(find.byKey(const Key('day_type_set_days_button')));
      await tester.pumpAndSettle();

      // Save is disabled with 0 days chosen.
      FilledButton saveButton = tester.widget<FilledButton>(
        find.byKey(const Key('training_days_save')),
      );
      expect(saveButton.onPressed, isNull);

      // Select Sat (6) -> Save 1 day.
      await tester.tap(find.byKey(const Key('training_day_chip_6')));
      await tester.pumpAndSettle();
      expect(find.text('Save 1 day'), findsOneWidget);

      // Select Mon (1), Tue (2), Thu (4) -> Save 4 days.
      await tester.tap(find.byKey(const Key('training_day_chip_1')));
      await tester.tap(find.byKey(const Key('training_day_chip_2')));
      await tester.tap(find.byKey(const Key('training_day_chip_4')));
      await tester.pumpAndSettle();
      expect(find.text('Save 4 days'), findsOneWidget);

      // Failed save keeps sheet open, shows error, and keeps the 4 chosen days.
      await tester.tap(find.byKey(const Key('training_days_save')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('training_days_error')), findsOneWidget);
      expect(find.text('Save 4 days'), findsOneWidget);

      // Retry save succeeds -> sends sorted ISO days + device timezone, closes sheet, removes note.
      fake.scheduleSaveFails = false;
      await tester.tap(find.byKey(const Key('training_days_save')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('training_days_save')), findsNothing);
      expect(fake.scheduleVersions.first['weekdays'], <int>[1, 2, 4, 6]);
      expect(fake.scheduleVersions.first['timezone'], 'Africa/Cairo');
      expect(find.byKey(const Key('day_type_no_days_note')), findsNothing);
      expect(reminderSyncs, 1);
      expect(tester.takeException(), isNull);
    },
  );

  for (final Brightness brightness in Brightness.values) {
    testWidgets(
      'Arabic RTL at 360px width has no overflow in $brightness',
      (WidgetTester tester) async {
        tester.view.physicalSize = const Size(360, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final FakeMayosApi fake = _fakePlayer(
          dayType: 'rest_day',
          scheduledDayType: 'training_day',
          dayTypeChanged: true,
          hasTrainingSchedule: false,
          trainingDaysPromptSeen: true,
        );
        fake.dayComparisonState = <String, dynamic>{
          'training_days': <int>[6, 1, 2, 4],
          'training_time': 'morning',
          'days': <String, dynamic>{
            'training_day': <String, dynamic>{
              'calories': 2080,
              'protein_g': 155,
              'carbs_g': 258,
              'fat_g': 47,
              'water_ml': 3250,
              'water_glasses': 13,
              'slots': <Map<String, dynamic>>[
                <String, dynamic>{'slot': 'breakfast', 'carbs_g': 97},
                <String, dynamic>{'slot': 'lunch', 'carbs_g': 97},
                <String, dynamic>{'slot': 'dinner', 'carbs_g': 64},
              ],
            },
            'rest_day': <String, dynamic>{
              'calories': 2080,
              'protein_g': 155,
              'carbs_g': 258,
              'fat_g': 47,
              'water_ml': 2250,
              'water_glasses': 9,
              'slots': <Map<String, dynamic>>[
                <String, dynamic>{'slot': 'breakfast', 'carbs_g': 86},
                <String, dynamic>{'slot': 'lunch', 'carbs_g': 86},
                <String, dynamic>{'slot': 'dinner', 'carbs_g': 86},
              ],
            },
          },
        };

        await tester.pumpWidget(
          _app(
            fake,
            'ar',
            brightness,
            SingleChildScrollView(child: TodayMeals(onLogged: () {})),
          ),
        );
        await tester.pumpAndSettle();

        final DayTypeCopy copy = const DayTypeCopy('ar');
        expect(
          Directionality.of(
            tester.element(find.byKey(const Key('nutrition_day_type_switch'))),
          ),
          TextDirection.rtl,
        );
        expect(find.text(copy.todayLabel), findsOneWidget);
        expect(find.text(copy.undo), findsOneWidget);
        expect(tester.takeException(), isNull);

        // Open Comparison sheet in Arabic RTL at 360px.
        await tester.tap(find.byKey(const Key('day_type_comparison_link')));
        await tester.pumpAndSettle();
        expect(find.text(copy.comparisonTitle), findsOneWidget);
        // 13 -> كوباية, 9 -> كوبايات.
        expect(find.text('13 كوباية'), findsOneWidget);
        expect(find.text('9 كوبايات'), findsOneWidget);
        expect(tester.takeException(), isNull);

        // Close comparison sheet and open TrainingDaysSheet in Arabic RTL at 360px.
        await tester.tap(find.byKey(const Key('day_comparison_close')));
        await tester.pumpAndSettle();

        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
        await tester.pumpWidget(
          _app(
            fake,
            'ar',
            brightness,
            const TrainingDaysSheet(),
          ),
        );
        await tester.pumpAndSettle();
        expect(find.text(copy.sheetTitle), findsOneWidget);
        await tester.tap(find.byKey(const Key('training_day_chip_6')));
        await tester.pumpAndSettle();
        expect(find.text('احفظ يوم واحد'), findsOneWidget);
        await tester.tap(find.byKey(const Key('training_day_chip_1')));
        await tester.pumpAndSettle();
        expect(find.text('احفظ يومين'), findsOneWidget);
        await tester.tap(find.byKey(const Key('training_day_chip_2')));
        await tester.tap(find.byKey(const Key('training_day_chip_4')));
        await tester.pumpAndSettle();
        expect(find.text('احفظ 4 أيام'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'semantics tap activates segment, text link, Undo, and weekday chip',
    (WidgetTester tester) async {
      final SemanticsHandle semantics = tester.ensureSemantics();

      final FakeMayosApi fake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: true,
      );

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();

      void performSemanticTap(Finder finder) {
        final SemanticsNode node = tester.getSemantics(finder);
        tester.binding.pipelineOwner.semanticsOwner!.performAction(
          node.id,
          SemanticsAction.tap,
        );
      }

      final DayTypeCopy copy = const DayTypeCopy('en');

      // 1. Activate the Rest day segment via semantics tap.
      performSemanticTap(find.byKey(const Key('day_type_segment_rest')));
      await tester.pumpAndSettle();
      expect(fake.setDayTypeRequests, 1);
      expect(find.byKey(const Key('day_type_undo')), findsOneWidget);

      // 2. Activate the comparison text link via semantics tap.
      performSemanticTap(find.byKey(const Key('day_type_comparison_link')));
      await tester.pumpAndSettle();
      expect(find.text(copy.comparisonTitle), findsOneWidget);
      await tester.tap(find.byKey(const Key('day_comparison_close')));
      await tester.pumpAndSettle();

      // 3. Activate Undo via semantics tap.
      performSemanticTap(find.byKey(const Key('day_type_undo')));
      await tester.pumpAndSettle();
      expect(fake.clearDayTypeRequests, 1);
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);
      expect(find.byKey(const Key('day_type_set_days_button')), findsOneWidget);

      // 4. Activate "Set my training days" link and a weekday chip via semantics tap.
      performSemanticTap(find.byKey(const Key('day_type_set_days_button')));
      await tester.pumpAndSettle();
      expect(find.text(copy.sheetTitle), findsOneWidget);

      performSemanticTap(find.byKey(const Key('training_day_chip_6')));
      await tester.pumpAndSettle();
      expect(find.text('Save 1 day'), findsOneWidget);
      semantics.dispose();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'switch to unavailable keeps switch and Undo visible; Undo restores meals',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: true,
        trainingDaysPromptSeen: true,
      );
      fake.plannedMealsByDayType = <String, Map<String, dynamic>>{
        'rest_day': <String, dynamic>{
          'status': 'unavailable',
          'reason': 'staples',
          'enabled': true,
          'meals': <dynamic>[],
        },
        'training_day': <String, dynamic>{
          'status': 'ready',
          'enabled': true,
          'meals': fake.generatedMeals,
        },
      };

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          SingleChildScrollView(child: TodayMeals(onLogged: () {})),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('log_planned_breakfast')), findsOneWidget);
      expect(find.byKey(const Key('planned_meals_hints')), findsOneWidget);

      // Switch to Rest day -> server responds unavailable + day_type_changed.
      await tester.tap(find.byKey(const Key('day_type_segment_rest')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('nutrition_day_type_switch')), findsOneWidget);
      expect(find.byKey(const Key('day_type_undo')), findsOneWidget);
      expect(find.text(PlannedMealsCopy('en').unavailable), findsOneWidget);
      expect(find.byKey(const Key('log_planned_breakfast')), findsNothing);
      expect(find.byKey(const Key('planned_meals_hints')), findsNothing);
      // Exactly one nutrition_day_switch TourTarget is mounted.
      expect(
        find.byWidgetPredicate(
          (Widget w) => w is TourTarget && w.id == 'nutrition_day_switch',
        ),
        findsOneWidget,
      );

      // Undo brings the ready meals back.
      await tester.tap(find.byKey(const Key('day_type_undo')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('log_planned_breakfast')), findsOneWidget);
      expect(find.byKey(const Key('planned_meals_hints')), findsOneWidget);
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'saving a training schedule in Profile reloads meals on the alive Nutrition tab',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'training_day',
        scheduledDayType: 'training_day',
        hasTrainingSchedule: true,
        trainingDaysPromptSeen: true,
      )
        ..currentUsername = 'alice'
        ..profileExists = true
        ..recoveryEmail = 'alice@example.com';

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          const NutritionTab(),
          extraOverrides: <Override>[
            deviceTimezoneProvider.overrideWithValue(
              Future<String>.value('UTC'),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();

      // Switch day type once so TodayMeals sets _ownNutritionRevision;
      // the subsequent Profile save must still reload TodayMeals.
      await tester.tap(find.byKey(const Key('day_type_segment_rest')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('day_type_changed_note')), findsOneWidget);

      // Push ProfileScreen while NutritionTab stays alive underneath.
      final NavigatorState navigator = Navigator.of(
        tester.element(find.byType(NutritionTab)),
      );
      unawaited(
        navigator.push<void>(
          MaterialPageRoute<void>(
            builder: (_) => const Scaffold(body: ProfileScreen()),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Prepare updated server state after schedule change.
      fake.plannedMealsState = <String, dynamic>{
        ...fake.plannedMealsState,
        'day_type': 'training_day',
        'scheduled_day_type': 'training_day',
        'day_type_changed': false,
      };
      final int mealsLoadsBefore = fake.plannedMealsRequests;

      final Finder saveSchedule = find.byKey(const Key('save_schedule_button'));
      expect(saveSchedule, findsOneWidget);
      await tester.ensureVisible(saveSchedule);
      await tester.pumpAndSettle();
      await tester.tap(saveSchedule);
      await tester.pumpAndSettle();

      expect(fake.plannedMealsRequests, greaterThan(mealsLoadsBefore));

      navigator.pop();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('day_type_changed_note')), findsNothing);
      expect(find.text(const DayTypeCopy('en').trainingLine), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'closing training-days sheet while saving still reloads meals without throwing',
    (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer(
        dayType: 'rest_day',
        scheduledDayType: 'rest_day',
        hasTrainingSchedule: false,
        trainingDaysPromptSeen: true,
      );

      Completer<void>? gate = Completer<void>();
      final _GatedAdapter gatedAdapter = _GatedAdapter(
        fake.adapter,
        shouldGate: (RequestOptions options) =>
            options.path == '/profile/schedule' && options.method == 'PUT',
        gate: () => gate,
      );

      await tester.pumpWidget(
        _app(
          fake,
          'en',
          Brightness.dark,
          const NutritionTab(),
          adapterOverride: gatedAdapter,
          extraOverrides: <Override>[
            deviceTimezoneProvider.overrideWithValue(
              Future<String>.value('Africa/Cairo'),
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('day_type_no_days_note')), findsOneWidget);
      await tester.ensureVisible(
        find.byKey(const Key('day_type_set_days_button')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('day_type_set_days_button')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('training_day_chip_6')));
      await tester.pumpAndSettle();

      final int mealsLoadsBefore = fake.plannedMealsRequests;

      // Tap Save while PUT /profile/schedule is held back.
      await tester.tap(find.byKey(const Key('training_days_save')));
      await tester.pump();

      // Dismiss the sheet before the save request completes.
      Navigator.of(tester.element(find.byType(TrainingDaysSheet))).pop();
      await tester.pumpAndSettle();
      expect(find.byType(TrainingDaysSheet), findsNothing);

      // Release the save request: no exception and meals reload without the note.
      gate.complete();
      gate = null;
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(fake.scheduleVersions.first['weekdays'], <int>[6]);
      expect(fake.plannedMealsRequests, greaterThan(mealsLoadsBefore));
      expect(find.byKey(const Key('day_type_no_days_note')), findsNothing);
    },
  );
}

FakeMayosApi _fakePlayer({
  String author = 'Player',
  String dayType = 'training_day',
  String? scheduledDayType = 'training_day',
  bool dayTypeChanged = false,
  bool? hasTrainingSchedule = true,
  bool? trainingDaysPromptSeen = true,
}) {
  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'day-switch-token'
    ..tokenValid = true
    ..nutritionState = <String, dynamic>{
      'state': 'ready',
      'author': author,
      'authority': author == 'Coach' ? 'coach' : 'player',
      'target_day_type': dayType,
      'today_water_glasses': 0,
      'targets': <String, dynamic>{
        'calories': 2080,
        'protein_g': 155,
        'carbs_g': 258,
        'fat_g': 47,
        'water_ml': 3250,
        'water_glasses': 13,
      },
    }
    ..generatedMeals = <Map<String, dynamic>>[
      <String, dynamic>{
        'slot': 'breakfast',
        'totals': <String, dynamic>{
          'calories': 520,
          'protein_g': 35,
          'carbs_g': 65,
          'fat_g': 12,
        },
        'foods': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'egg',
            'name': 'Boiled egg',
            'arabic_name': 'بيض مسلوق',
            'grams': 150,
            'portion_label': 'egg',
            'portion_grams': 50,
            'role': 'protein',
            'part': 'protein',
            'macros': <String, dynamic>{
              'calories': 232,
              'protein_g': 19,
              'carbs_g': 2,
              'fat_g': 16,
            },
            'nutrients_per_100g': <String, dynamic>{
              'energy_kcal': 155,
              'protein_g': 13,
              'carbohydrate_g': 1,
              'fat_g': 11,
            },
          },
        ],
      },
    ];
  fake.plannedMealsState = <String, dynamic>{
    'status': 'ready',
    'enabled': true,
    'author': author,
    'can_swap': author == 'Player',
    'can_enable': author == 'Player',
    'plan_version_id': 2,
    'day_type': dayType,
    if (scheduledDayType != null) 'scheduled_day_type': scheduledDayType,
    if (scheduledDayType != null) 'day_type_changed': dayTypeChanged,
    if (hasTrainingSchedule != null)
      'has_training_schedule': hasTrainingSchedule,
    if (trainingDaysPromptSeen != null)
      'training_days_prompt_seen': trainingDaysPromptSeen,
    'targets': <String, dynamic>{
      'calories': 2080,
      'protein_g': 155,
      'carbs_g': 258,
      'fat_g': 47,
    },
    'day_totals': <String, dynamic>{
      'calories': 520,
      'protein_g': 35,
      'carbs_g': 65,
      'fat_g': 12,
    },
    'meals': fake.generatedMeals,
  };
  return fake;
}

Widget _app(
  FakeMayosApi fake,
  String language,
  Brightness brightness,
  Widget home, {
  HttpClientAdapter? adapterOverride,
  List<Override> extraOverrides = const <Override>[],
}) => ProviderScope(
  overrides: <Override>[
    apiClientProvider.overrideWith((Ref ref) {
      final InMemoryTokenStore tokens = InMemoryTokenStore();
      tokens.save('day-switch-token');
      return ApiClient(
        tokens: tokens,
        baseUrl: 'http://test.local',
        adapter: adapterOverride ?? fake.adapter,
      );
    }),
    systemDisplayLanguageProvider.overrideWithValue(language),
    ...extraOverrides,
  ],
  child: MaterialApp(
    theme: brightness == Brightness.dark
        ? MayosTheme.darkForLanguage(language)
        : MayosTheme.lightForLanguage(language),
    home: Scaffold(body: home),
  ),
);

class _ActiveTourController extends TourController {
  _ActiveTourController(super.ref, TourSession initial) {
    state = initial;
  }
}

class _RecordingScheduler implements LocalReminderScheduler {
  @override
  bool get isSupported => true;

  @override
  Future<bool> requestPermission() async => true;

  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {}

  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {}

  @override
  set onAction(void Function(DailyReminderAction action)? handler) {}
}

/// Holds back the chosen requests between [hold] and [release].
class _Gate {
  Completer<void>? held;
  final List<String> paths = <String>[];

  void hold() => held = Completer<void>();

  void release() {
    held!.complete();
    held = null;
  }
}

class _GatedAdapter implements HttpClientAdapter {
  _GatedAdapter(
    this._inner, {
    required this.shouldGate,
    required this.gate,
  });

  final HttpClientAdapter _inner;
  final bool Function(RequestOptions options) shouldGate;
  final Completer<void>? Function() gate;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    final Completer<void>? activeGate = shouldGate(options) ? gate() : null;
    if (activeGate != null) {
      await activeGate.future;
    }
    return _inner.fetch(options, requestStream, cancelFuture);
  }

  @override
  void close({bool force = false}) => _inner.close(force: force);
}
