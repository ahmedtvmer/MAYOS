import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/nutrition_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/coach/coach_nutrition_segment.dart';
import 'package:mayos_mobile/src/features/coach/coach_charts_segment.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';
import 'support/fake_api_adapter.dart';
import 'support/scroll_to_control.dart';

void main() {
  for (final String language in <String>['en', 'ar']) {
    testWidgets('yesterday computed adherence can be answered in $language',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'ready',
          'goal': 'maintain',
          'targets': <String, dynamic>{
            'calories': 2000,
            'protein_g': 100,
            'carbs_g': 250,
            'fat_g': 67
          },
          'adherence_days': <Map<String, dynamic>>[
            <String, dynamic>{
              'date': '2026-11-03',
              'value': 'off',
              'source': 'computed'
            },
            <String, dynamic>{
              'date': '2026-11-04',
              'value': 'off',
              'source': 'computed'
            },
            <String, dynamic>{
              'date': '2026-11-05',
              'value': null,
              'source': null
            },
          ],
        };
      await tester.pumpWidget(
          _app(fake, language, ThemeData.light(), home: const NutritionTab()));
      await tester.pumpAndSettle();
      final String off = language == 'ar' ? 'بعيد عن الهدف' : 'Off';
      final Finder yesterday = find.byTooltip('2026-11-04: $off');
      final Finder yesterdayAction = find.byKey(const Key('answer_yesterday'));
      await scrollToControl(tester, yesterdayAction);
      expect(yesterday, findsOneWidget);
      expect(yesterdayAction.hitTestable(), findsOneWidget);
      await tester.tap(yesterdayAction);
      await tester.pumpAndSettle();
      expect(find.byType(SimpleDialog), findsOneWidget);
      final String onTarget = language == 'ar' ? 'على الهدف' : 'On target';
      await tester.tap(find.descendant(
          of: find.byType(SimpleDialog), matching: find.text(onTarget)));
      await tester.pumpAndSettle();
      final FakeRequest written = fake.adapter.requests.lastWhere(
          (FakeRequest request) => request.path == '/nutrition/adherence');
      expect(written.body,
          <String, dynamic>{'entry_date': '2026-11-04', 'value': 'on_target'});
      expect(fake.nutritionState['today_adherence'], isNull);
      expect(find.byTooltip('2026-11-04: $onTarget'), findsOneWidget);
    });
  }

  testWidgets('setup saves activity and shows plate targets',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{
        'state': 'not_started',
        'targets': null,
        'adherence_days': List<Map<String, dynamic>>.generate(
            7,
            (int index) => <String, dynamic>{
                  'date': DateTime(2026, 11, 5 - index)
                      .toIso8601String()
                      .substring(0, 10),
                  'value': index == 0 ? 'roughly' : null
                }),
        'latest_weight': 70.0,
        'target_weight': 65.0,
        'coach_sees_adherence': true
      };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Choose your sex for Nutrition targets.'), findsNothing);
    expect(find.text('What is your Daily activity?'), findsOneWidget);
    expect(find.text('I confirm'), findsNothing);
    expect(find.byType(CheckboxListTile), findsNWidgets(3));
    await scrollToControl(tester, find.text('On my feet'));
    await tester.tap(find.text('On my feet'));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Show my targets'));
    await tester.tap(find.text('Show my targets'));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('2000'));
    expect(find.text('2000'), findsOneWidget);
    expect(find.text('Protein'), findsNWidgets(2));
    await tester.drag(find.byType(ListView), const Offset(0, -1200));
    await tester.pumpAndSettle();
    expect(
        find.text('Your coach sees your Nutrition adherence.'), findsNothing);
    expect(find.textContaining('Set to '), findsNothing);
    expect(find.textContaining('70.0'), findsOneWidget);
    expect(find.textContaining('65.0'), findsOneWidget);
    expect(find.textContaining('Training profile'), findsNothing);
    // The onboarding answer, not a default (#1322).
    expect(fake.lastNutritionSetupBody?['sex'], 'female');
    expect(fake.lastNutritionSetupBody?['daily_activity'], 'on_feet');
    expect(fake.lastNutritionSetupBody?['sex_confirmed'], isTrue);
  });

  testWidgets('a man\'s onboarding answer is used without asking (#1322)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..gender = 'male';
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Male'), findsNothing);
    await scrollToControl(tester, find.text('Show my targets'));
    await tester.tap(find.text('Show my targets'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionSetupBody?['sex'], 'male');
  });

  testWidgets('a profile without the answer is asked, never guessed (#1322)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..nutritionSexMissing = true;
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Choose your sex for Nutrition targets.'), findsOneWidget);
    await scrollToControl(tester, find.text('Show my targets'));
    await tester.tap(find.text('Show my targets'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionSetupBody, isNull);

    await tester.drag(find.byType(ListView), const Offset(0, 3000));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Female'));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Show my targets'));
    await tester.tap(find.text('Show my targets'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionSetupBody?['sex'], 'female');
  });

  testWidgets('positive screening shows referral and no targets',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    await tester.pumpWidget(_app(fake, 'en', ThemeData.dark()));
    await tester.pumpAndSettle();
    expect(find.text('I confirm'), findsNothing);
    await scrollToControl(
        tester, find.text('Are you pregnant or breastfeeding?'));
    await tester.tap(find.text('Are you pregnant or breastfeeding?'));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Show my targets'));
    await tester.tap(find.text('Show my targets'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionSetupBody?['screening'],
        containsPair('pregnant_or_breastfeeding', true));
    expect(find.textContaining('registered dietitian'), findsOneWidget);
    expect(find.text('2000'), findsNothing);
    expect(fake.lastNutritionSetupBody?['sex_confirmed'], isTrue);
  });

  testWidgets('under-18 state displays no targets', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'under_18', 'targets': null};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.textContaining('under 18'), findsOneWidget);
    expect(find.text('Show my targets'), findsNothing);
  });

  testWidgets('Arabic setup is right to left', (WidgetTester tester) async {
    await tester.pumpWidget(_app(_fake(), 'ar', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('إعداد الأهداف الغذائية'), findsOneWidget);
    final Directionality direction = tester.widget(find.byType(Directionality).last);
    expect(direction.textDirection, TextDirection.rtl);
  });

  testWidgets('saved plate renders in dark theme and Arabic',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'lose',
        'goal_reason': <String, dynamic>{
          'code': 'current_goal',
          'goal_text': 'fat loss'
        },
        'targets': <String, dynamic>{
          'calories': 1800,
          'protein_g': 140,
          'carbs_g': 170,
          'fat_g': 60
        },
      };
    await tester.pumpWidget(_app(fake, 'ar', ThemeData.dark()));
    await tester.pumpAndSettle();
    expect(find.text(const NutritionCopy('ar').coachGoal), findsOneWidget);
    await scrollToControl(tester, find.text('الماكروز'));
    expect(find.text(const NutritionCopy('ar').protein), findsNWidgets(2));
    expect(find.text('الماكروز'), findsOneWidget);
    expect(find.textContaining('تم اختيار هدف التغذية'), findsNothing);
    expect(find.textContaining('اخترت هدف التغذية'), findsNothing);
    await scrollToControl(tester, find.text('1800'), delta: -200);
    expect(find.text('1800'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('nutrition load error offers retry without referral', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..nutritionLoadFails = true;
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Retry'), findsOneWidget);
    expect(find.textContaining('dietitian'), findsNothing);
    fake.nutritionLoadFails = false;
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(find.text('Set up Nutrition targets'), findsOneWidget);
  });

  testWidgets('incomplete state shows server message without setup form', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'incomplete', 'targets': null,
        'message': 'Complete your Training profile before setting Nutrition targets.'};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Complete your Training profile before setting Nutrition targets.'), findsOneWidget);
    expect(find.text('Confirm your sex for Nutrition targets.'), findsNothing);
  });

  testWidgets('ready targets let the Player change Daily activity',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'maintain',
        'goal_reason': <String, dynamic>{'code': 'default'},
        'daily_activity': 'mostly_sitting',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 140,
          'carbs_g': 220,
          'fat_g': 70
        }
      };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Daily activity'));
    await tester.tap(find.text('Daily activity'));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(DropdownButtonFormField<String>).last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Physical job'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Update Nutrition targets'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionActivity, 'physical_job');
    expect(find.text('Physical job'), findsOneWidget);
  });

  testWidgets(
      'Coach-held targets show a badge and make Daily activity read-only',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'maintain',
        'goal_reason': <String, dynamic>{'code': 'default'},
        'daily_activity': 'mostly_sitting',
        'authority': 'coach',
        'coach_sees_adherence': true,
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 140,
          'carbs_g': 220,
          'fat_g': 70
        }
      };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Set by your coach'), findsOneWidget);
    await scrollToControl(tester, find.text('Daily activity'));
    await tester.tap(find.text('Daily activity'));
    await tester.pumpAndSettle();
    expect(find.text('Update Nutrition targets'), findsNothing);
    expect(find.text('Physical job'), findsNothing);
  });

  testWidgets('Player can see and decide a pending pace proposal', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..nutritionState = <String, dynamic>{
      'state': 'ready', 'goal': 'lose', 'goal_reason': <String, dynamic>{'code': 'default'},
      'targets': <String, dynamic>{'calories': 1800, 'protein_g': 140, 'carbs_g': 170, 'fat_g': 60},
      'pace_proposal': <String, dynamic>{'id': 3, 'status': 'pending', 'stale': false,
        'payload': <String, dynamic>{'actual_rate_pct': -0.1, 'planned_rate_pct': -0.5,
          'calorie_change': -250, 'targets': <String, dynamic>{'calories': 1550}}},
    };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Pace check proposal'), findsOneWidget);
    expect(find.text('Apply'), findsOneWidget);
    expect(find.text('Keep targets'), findsOneWidget);
    expect(find.textContaining('−0.1%'), findsOneWidget);
    expect(find.textContaining('−0.5%'), findsOneWidget);
    expect(find.textContaining('−250 kcal'), findsOneWidget);
    await tester.tap(find.text('Keep targets'));
    await tester.tap(find.text('Keep targets'));
    await tester.pumpAndSettle();
    expect(fake.nutritionPaceDecisions, <String>['kept']);
    expect(fake.nutritionState['targets']?['calories'], 1800);
    expect(find.text('Kept by Player'), findsOneWidget);
  });

  testWidgets('stale pace proposal still offers Keep without Apply', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..nutritionState = <String, dynamic>{
      'state': 'ready', 'goal': 'lose', 'authority': 'player',
      'targets': <String, dynamic>{'calories': 1800, 'protein_g': 140, 'carbs_g': 170, 'fat_g': 60},
      'pace_proposal': <String, dynamic>{'id': 3, 'status': 'pending', 'stale': true,
        'payload': <String, dynamic>{'targets': <String, dynamic>{'calories': 1550}}},
    };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Apply'), findsNothing);
    expect(find.text('Keep targets'), findsOneWidget);
    await tester.tap(find.text('Keep targets'));
    await tester.pumpAndSettle();
    expect(fake.nutritionPaceDecisions, <String>['kept']);
  });

  testWidgets('Coach authority shows Apply and Keep while read-only Coach sees decision only', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..coachPlayerNutrition = <String, dynamic>{
        'authority': 'coach', 'goal': 'lose',
        'targets': <String, dynamic>{'calories': 1800, 'protein_g': 140, 'carbs_g': 170, 'fat_g': 60},
        'target_options': <String, dynamic>{'daily': <String, dynamic>{'calories': 1800, 'protein_g': 140, 'carbs_g': 170, 'fat_g': 60}},
        'pace_proposal': <String, dynamic>{'id': 3, 'status': 'pending', 'stale': false,
          'payload': <String, dynamic>{'actual_rate_pct': -0.1, 'planned_rate_pct': -0.5,
            'calorie_change': -250, 'targets': <String, dynamic>{'calories': 1550}}},
      };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(), home: const CoachChartsSegment(key: ValueKey<String>('authority-chart'), assignmentId: 'assignment')));
    await tester.pumpAndSettle();
    expect(find.text('Apply'), findsOneWidget);
    expect(find.text('Keep targets'), findsOneWidget);
    await tester.tap(find.text('Apply'));
    await tester.pumpAndSettle();
    expect(fake.nutritionPaceDecisions, <String>['accepted']);
    expect(fake.coachPlayerNutrition['targets']?['calories'], 1550);
    expect(find.text('Accepted by Coach'), findsOneWidget);
    fake.coachPlayerNutrition = <String, dynamic>{...fake.coachPlayerNutrition,
      'authority': 'coach', 'pace_proposal': <String, dynamic>{'id': 4, 'status': 'pending', 'stale': false,
        'payload': <String, dynamic>{'actual_rate_pct': 0.1, 'planned_rate_pct': 0.5,
          'calorie_change': 250, 'targets': <String, dynamic>{'calories': 2050}}}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(), home: const CoachChartsSegment(key: ValueKey<String>('coach-keep-chart'), assignmentId: 'assignment')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Keep targets'));
    await tester.pumpAndSettle();
    expect(fake.nutritionPaceDecisions, <String>['accepted', 'kept']);
    expect(find.text('Kept by Coach'), findsOneWidget);
    fake.coachPlayerNutrition = <String, dynamic>{...fake.coachPlayerNutrition,
      'authority': 'player', 'pace_proposal': <String, dynamic>{'id': 3, 'status': 'kept', 'stale': false,
        'payload': <String, dynamic>{'actual_rate_pct': -0.1, 'planned_rate_pct': -0.5,
          'targets': <String, dynamic>{'calories': 1800}}}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(), home: const CoachChartsSegment(key: ValueKey<String>('readonly-chart'), assignmentId: 'assignment')));
    await tester.pumpAndSettle();
    expect(find.text('Kept by Player'), findsOneWidget);
    expect(find.text('Apply'), findsNothing);
  });

  testWidgets('Arabic pace proposal uses signed compact rates and calories', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..nutritionState = <String, dynamic>{
      'state': 'ready', 'goal': 'gain', 'goal_reason': <String, dynamic>{'code': 'default'},
      'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70},
      'pace_proposal': <String, dynamic>{'id': 7, 'status': 'pending', 'stale': false,
        'payload': <String, dynamic>{'actual_rate_pct': 0.34, 'planned_rate_pct': 0.5,
          'calorie_change': 250, 'targets': <String, dynamic>{'calories': 2250}}},
    };
    await tester.pumpWidget(_app(fake, 'ar', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.textContaining('+0.3٪'), findsOneWidget);
    expect(find.textContaining('+250 سعرة'), findsOneWidget);
  });

  testWidgets('Coach Nutrition content fits inside the Player page scroll view', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..coachPlayerNutrition = <String, dynamic>{
      'authority': 'player', 'goal': 'maintain',
      'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70},
    };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(), home: ListView(children: <Widget>[
      const Text('Player page'),
      const CoachNutritionSegment(assignmentId: 'assignment'),
    ])));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Player page'), findsOneWidget);
  });

  testWidgets('Coach Nutrition shows defaults, saves overrides, and reports limits',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..coachPlayerNutrition = <String, dynamic>{
      'authority': 'coach', 'goal': 'maintain', 'daily_activity': 'mostly_sitting',
      'targets': <String, dynamic>{'calories': 2000, 'protein_g': 100, 'carbs_g': 250,
        'fat_g': 67, 'fiber_g': 32, 'water_ml': 2500},
      'target_options': <String, dynamic>{'daily': <String, dynamic>{'calories': 2000,
        'protein_g': 100, 'carbs_g': 250, 'fat_g': 67, 'fiber_g': 32, 'water_ml': 2500}},
      'calorie_floor': 1500,
    };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(),
        home: ListView(children: const <Widget>[
          CoachNutritionSegment(assignmentId: 'assignment'),
        ])));
    await tester.pumpAndSettle();
    expect(find.text('32'), findsOneWidget);
    expect(find.text('2500'), findsOneWidget);
    await tester.enterText(_coachField(tester, 'Fiber'), '40');
    await tester.enterText(_coachField(tester, 'Water'), '4000');
    await scrollToControl(tester, find.text('Save targets'));
    await tester.tap(find.text('Save targets'));
    await tester.pumpAndSettle();
    expect(fake.coachNutritionSaveRequests.last['targets'], containsPair('fiber_g', 40));
    expect(fake.coachNutritionSaveRequests.last['targets'], containsPair('water_ml', 4000));
    await scrollToControl(tester, _coachField(tester, 'Fiber'), delta: -200);
    await tester.enterText(_coachField(tester, 'Fiber'), '81');
    fake.coachNutritionSaveError = 'fiber_g must be between 10 and 80.';
    await scrollToControl(tester, find.text('Save targets'));
    await tester.tap(find.text('Save targets'));
    await tester.pumpAndSettle();
    expect(find.text('Fiber must be between 10 and 80 g.'), findsOneWidget);
  });

  testWidgets('Arabic Coach Nutrition fields use Arabic units', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..coachPlayerNutrition = <String, dynamic>{
      'authority': 'coach', 'goal': 'maintain',
      'targets': <String, dynamic>{'calories': 2000, 'protein_g': 100, 'carbs_g': 250,
        'fat_g': 67, 'fiber_g': 32, 'water_ml': 3000},
    };
    await tester.pumpWidget(_app(fake, 'ar', ThemeData.light(),
        home: ListView(children: const <Widget>[
          CoachNutritionSegment(assignmentId: 'assignment'),
        ])));
    await tester.pumpAndSettle();
    expect(tester.widget<TextField>(_coachField(tester, 'الألياف')).decoration!.suffixText, 'جم');
    expect(tester.widget<TextField>(_coachField(tester, 'الماء')).decoration!.suffixText, 'مل');
  });

  testWidgets('Player water log adds and undoes a glass in Arabic RTL',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..waterGlasses = 0
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'maintain',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 140,
          'carbs_g': 220,
          'fat_g': 70,
          'fiber_g': 28,
          'water_ml': 2500
        },
        'today_water_glasses': 0,
      };
    await tester.pumpWidget(
        _app(fake, 'ar', ThemeData.light(), home: const NutritionTab()));
    await tester.pumpAndSettle();
    await _showWaterLog(tester);
    expect(find.text(const NutritionCopy('ar').waterProgress(0, 2500)),
        findsOneWidget);
    expect(find.byKey(const Key('add_water_glass')), findsOneWidget);
    expect(tester.widget<IconButton>(find.byKey(const Key('remove_water_glass'))).onPressed, isNull);
    expect(
        tester
            .widgetList<Directionality>(find.byType(Directionality))
            .map((Directionality value) => value.textDirection),
        contains(TextDirection.rtl));
    await tester.ensureVisible(find.byKey(const Key('add_water_glass')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('add_water_glass')));
    await tester.pumpAndSettle();
    expect(find.text(const NutritionCopy('ar').waterProgress(1, 2500)),
        findsOneWidget);
    await tester.tap(find.byKey(const Key('remove_water_glass')));
    await tester.pumpAndSettle();
    expect(find.text(const NutritionCopy('ar').waterProgress(0, 2500)),
        findsOneWidget);
  });

  testWidgets('Player water taps show at once and their requests never overlap (#906)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..waterGlasses = 1
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 120,
          'carbs_g': 220,
          'fat_g': 70,
          'fiber_g': 28,
          'water_ml': 2500
        },
        'today_water_glasses': 1,
      };
    final Completer<void> releaseFirst = Completer<void>();
    bool holdFirstWaterRequest = true;
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path == '/nutrition/water' && holdFirstWaterRequest) {
        holdFirstWaterRequest = false;
        await releaseFirst.future;
      }
    };
    int waterRequests() => fake.adapter.requests
        .where((FakeRequest request) => request.path == '/nutrition/water')
        .length;
    await tester.pumpWidget(
        _app(fake, 'en', ThemeData.light(), home: const NutritionTab()));
    await tester.pumpAndSettle();
    await _showWaterLog(tester);
    await tester.pumpAndSettle();

    // The first tap shows before the service answers, and + stays live.
    await tester.tap(find.byKey(const Key('add_water_glass')));
    await tester.pump();
    expect(find.text(const NutritionCopy('en').waterProgress(2, 2500)),
        findsOneWidget);
    expect(
        tester
            .widget<IconButton>(find.byKey(const Key('add_water_glass')))
            .onPressed,
        isNotNull);

    // A second tap shows too, but its request waits for the first.
    await tester.tap(find.byKey(const Key('add_water_glass')));
    await tester.pump();
    expect(find.text(const NutritionCopy('en').waterProgress(3, 2500)),
        findsOneWidget);
    // Let the first request reach the service; the second stays queued.
    await tester.pump(const Duration(milliseconds: 100));
    expect(waterRequests(), 1);

    releaseFirst.complete();
    await tester.pumpAndSettle();
    expect(waterRequests(), 2);
    expect(fake.waterGlasses, 3);
    expect(find.text(const NutritionCopy('en').waterProgress(3, 2500)),
        findsOneWidget);
  });

  testWidgets(
      'Player water increment is disabled at thirty without hiding targets',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..waterGlasses = 30
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 120,
          'carbs_g': 220,
          'fat_g': 70,
          'fiber_g': 28,
          'water_ml': 2500
        },
        'today_water_glasses': 30,
      };
    await tester.pumpWidget(
        _app(fake, 'en', ThemeData.light(), home: const NutritionTab()));
    await tester.pumpAndSettle();
    await _showWaterLog(tester);
    final IconButton addButton =
        tester.widget(find.byKey(const Key('add_water_glass')));
    expect(addButton.onPressed, isNull);
    expect(find.byKey(const Key('water_progress')), findsOneWidget);
    expect(find.text(const NutritionCopy('en').waterProgress(30, 2500)),
        findsOneWidget);
  });

  testWidgets('Water API conflict keeps Nutrition targets visible',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..waterGlasses = 29
      ..waterChangeFails = true
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 120,
          'carbs_g': 220,
          'fat_g': 70,
          'fiber_g': 28,
          'water_ml': 2500
        },
        'today_water_glasses': 29,
      };
    await tester.pumpWidget(
        _app(fake, 'en', ThemeData.light(), home: const NutritionTab()));
    await tester.pumpAndSettle();
    await _showWaterLog(tester);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('add_water_glass')));
    await tester.pumpAndSettle();
    expect(find.text(const NutritionCopy('en').waterProgress(29, 2500)),
        findsOneWidget);
    expect(find.byKey(const Key('water_progress')), findsOneWidget);
    expect(
        find.text('Could not update the Water log: Water glass count limit.'),
        findsOneWidget);
  });

  testWidgets('Coach Nutrition shows today water and the fourteen day strip', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..coachPlayerNutrition = <String, dynamic>{
      'authority': 'player', 'targets': <String, dynamic>{'fiber_g': 28, 'water_ml': 2500},
      'today_water_glasses': 3,
      'water_days': List<Map<String, dynamic>>.generate(14, (int index) => <String, dynamic>{
        'date': '2026-10-${index + 1}', 'glasses': index % 5}),
      'fiber_eaten_days': null,
    };
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light(),
        home: ListView(children: const <Widget>[
          CoachNutritionSegment(assignmentId: 'assignment'),
        ])));
    await tester.pumpAndSettle();
    expect(find.text('Glasses today: 3'), findsOneWidget);
    expect(find.text('Water · last 14 days'), findsOneWidget);
    final List<Tooltip> history = tester.widgetList<Tooltip>(find.byType(Tooltip))
        .where((Tooltip tip) => tip.message?.startsWith('2026-10-') == true).toList();
    expect(history, hasLength(14));
    expect(find.text('Fiber eaten'), findsNothing);
  });

  for (final ThemeData theme in <ThemeData>[
    ThemeData.light(),
    ThemeData.dark()
  ]) {
    testWidgets('adherence control and seven-day strip render in both themes',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'ready',
          'goal': 'maintain',
          'goal_reason': <String, dynamic>{'code': 'default'},
          'daily_activity': 'mostly_sitting',
          'targets': <String, dynamic>{
            'calories': 2000,
            'protein_g': 140,
            'carbs_g': 220,
            'fat_g': 70
          },
          'adherence_days': List<Map<String, dynamic>>.generate(
              7,
              (int index) => <String, dynamic>{
                    'date': DateTime(2026, 11, 5 - index)
                        .toIso8601String()
                        .substring(0, 10),
                    'value': <String?>[
                      'on_target',
                      'roughly',
                      'off',
                      null
                    ][index % 4],
                  }),
          'latest_weight': 70.5,
          'target_weight': 65,
          'coach_sees_adherence': true
        };
      await tester
          .pumpWidget(_app(fake, 'en', theme, home: const NutritionTab()));
      await tester.pumpAndSettle();
      await tester.drag(find.byType(ListView), const Offset(0, -1200));
      await tester.pumpAndSettle();
      final List<Tooltip> adherenceTooltips = tester
          .widgetList<Tooltip>(find.byType(Tooltip))
          .where((Tooltip tooltip) =>
              tooltip.message?.startsWith('2026-') ?? false)
          .toList();
      expect(adherenceTooltips, hasLength(7));
      expect(adherenceTooltips.map((Tooltip tooltip) => tooltip.message),
          contains('2026-11-05: On target'));
      expect(adherenceTooltips.map((Tooltip tooltip) => tooltip.message),
          contains('2026-11-02: Unlogged'));
      expect(find.byIcon(Icons.circle), findsAtLeastNWidgets(1));
      expect(find.byIcon(Icons.change_history), findsAtLeastNWidgets(1));
      expect(find.byIcon(Icons.square), findsAtLeastNWidgets(1));
      expect(find.byIcon(Icons.circle_outlined), findsAtLeastNWidgets(1));
      expect(
          tester.widgetList<Icon>(find.byIcon(Icons.circle)).every(
              (Icon mark) =>
                  mark.color ==
                  (theme.brightness == Brightness.dark
                          ? MayosThemeExtension.dark
                          : MayosThemeExtension.light)
                      .accent),
          isTrue);
      expect(
          tester.widgetList<Icon>(find.byIcon(Icons.change_history)).every(
              (Icon mark) =>
                  mark.color ==
                  (theme.brightness == Brightness.dark
                          ? MayosThemeExtension.dark
                          : MayosThemeExtension.light)
                      .success),
          isTrue);
      expect(
          tester.widgetList<Icon>(find.byIcon(Icons.square)).every(
              (Icon mark) =>
                  mark.color ==
                  (theme.brightness == Brightness.dark
                          ? MayosThemeExtension.dark
                          : MayosThemeExtension.light)
                      .warning),
          isTrue);
      expect(
          tester.widgetList<Icon>(find.byIcon(Icons.circle_outlined)).every(
              (Icon mark) =>
                  mark.color ==
                  (theme.brightness == Brightness.dark
                          ? MayosThemeExtension.dark
                          : MayosThemeExtension.light)
                      .borderStrong),
          isTrue);
      expect(find.text('How did today go?'), findsOneWidget);
      expect(find.text('On target'), findsOneWidget);
      expect(find.text('Roughly'), findsOneWidget);
      expect(find.text('Off'), findsOneWidget);
      await tester.ensureVisible(find.text('Off'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Off'));
      await tester.pumpAndSettle();
      expect(fake.nutritionAdherenceValues, <String>['off']);
      expect(fake.nutritionState['today_adherence'], 'off');
      await tester.ensureVisible(find.byKey(const Key('adherence_on_target')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('adherence_on_target')));
      await tester.pumpAndSettle();
      expect(fake.nutritionAdherenceValues, <String>['off', 'on_target']);
      expect(fake.nutritionState['today_adherence'], 'on_target');
      expect(
          find.text('Your coach sees your Nutrition adherence.'), findsNothing);
      expect(find.textContaining('Set to '), findsNothing);
      expect(find.textContaining('You chose '), findsNothing);
      await tester.tap(find.byKey(const Key('nutrition_targets')));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(find.textContaining('70.5'), 200,
          scrollable: find
              .descendant(
                  of: find.byType(ListView), matching: find.byType(Scrollable))
              .first);
      await tester.pumpAndSettle();
      expect(find.textContaining('70.5'), findsOneWidget);
      expect(find.textContaining('65'), findsOneWidget);
    });
  }

  testWidgets('macro cards fit at 360 dp in English and Arabic',
      (WidgetTester tester) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(360, 800);
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'ready',
          'goal': 'maintain',
          'targets': <String, dynamic>{
            'calories': 2000,
            'protein_g': 140,
            'carbs_g': 220,
            'fat_g': 70,
            'fiber_g': 32,
            'water_ml': 3000
          },
        };
      await tester.pumpWidget(_app(fake, language, ThemeData.light()));
      await tester.pumpAndSettle();
      await scrollToControl(
          tester, find.text(language == 'en' ? 'Macros' : 'الماكروز'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text(language == 'en' ? 'Protein' : 'البروتين'),
          findsNWidgets(2));
      expect(find.text(language == 'en' ? 'Fat' : 'الدهون'), findsNWidgets(2));
      await scrollToControl(
          tester, find.text(NutritionCopy(language).coachFiber));
      expect(find.text(NutritionCopy(language).coachWater), findsOneWidget);
      expect(find.text(language == 'en' ? '32 g' : '32 جم'), findsOneWidget);
      expect(find.text(NutritionCopy(language).waterPrescription(3000)),
          findsOneWidget);
    }
  });

  testWidgets('Arabic adherence uses glossary copy and RTL',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'maintain',
        'goal_reason': <String, dynamic>{'code': 'default'},
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 140,
          'carbs_g': 220,
          'fat_g': 70
        },
        'adherence_days': List<Map<String, dynamic>>.generate(
            7,
            (int index) => <String, dynamic>{
                  'date': DateTime(2026, 11, 5 - index)
                      .toIso8601String()
                      .substring(0, 10),
                  'value': <String?>[
                    'on_target',
                    'roughly',
                    'off',
                    null
                  ][index % 4]
                })
      };
    await tester.pumpWidget(
        _app(fake, 'ar', ThemeData.light(), home: const NutritionTab()));
    await tester.pumpAndSettle();
    await tester.drag(find.byType(ListView), const Offset(0, -1200));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('كيف كان يومك؟'));
    expect(find.text('كيف كان يومك؟'), findsOneWidget);
    expect(find.text('على الهدف'), findsOneWidget);
    expect(find.text('مدربك يرى الالتزام الغذائي.'), findsNothing);
    final Iterable<String?> tooltipMessages = tester
        .widgetList<Tooltip>(find.byType(Tooltip))
        .map((Tooltip tooltip) => tooltip.message);
    expect(tooltipMessages, contains('2026-11-05: على الهدف'));
    expect(tooltipMessages, contains('2026-11-04: تقريبًا'));
    expect(tooltipMessages, contains('2026-11-03: بعيد عن الهدف'));
    expect(tooltipMessages, contains('2026-11-02: غير مسجل'));
    expect(
        tooltipMessages.any((String? message) =>
            message != null &&
            <String>['on_target', 'roughly', 'off', 'unlogged']
                .any(message.contains)),
        isFalse);
    expect(
        tester
            .widget<Directionality>(find.byType(Directionality).last)
            .textDirection,
        TextDirection.rtl);
  });

  testWidgets('pace dial previews seven stops and shows floor and gain warnings', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain', 'intensity': null,
        'goal_reason': <String, dynamic>{'code': 'default'}, 'daily_activity': 'mostly_sitting',
        'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Adjust'));
    await tester.pumpAndSettle();
    expect(find.text('Lose · Aggressive'), findsOneWidget);
    expect(find.text('Gain · Aggressive'), findsOneWidget);
    await tester.tap(find.text('Lose · Aggressive'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Calorie floor applies'), findsOneWidget);
    expect(find.textContaining('1800'), findsOneWidget);
    expect(find.text('Protein: 145 g · Carbohydrates: 160 g · Fat: 65 g'), findsOneWidget);
    expect(find.textContaining('Weekly change: −0.4 kg a week'), findsOneWidget);
    await tester.drag(find.byType(ListView), const Offset(0, -300));
    await tester.pumpAndSettle();
    expect(find.textContaining('February 1, 2027'), findsOneWidget);
    await tester.tap(find.text('Gain · Light'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Target weight is below'), findsOneWidget);
    expect(find.textContaining('2200'), findsOneWidget);
    expect(find.text('Protein: 130 g · Carbohydrates: 250 g · Fat: 60 g'), findsOneWidget);
    expect(find.textContaining('Weekly change: +0.2 kg a week'), findsOneWidget);
  });

  testWidgets('Player Nutrition shows the Cardio adjustment in English and Arabic', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain',
        'daily_activity': 'mostly_sitting', 'cardio_burned_kcal': 301,
        'cardio_adjustment_kcal': 150,
        'targets': <String, dynamic>{'calories': 2150, 'protein_g': 140,
          'carbs_g': 258, 'fat_g': 70, 'fiber_g': 30, 'water_ml': 2500}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Cardio burned ~301 kcal'));
    expect(find.text('Cardio burned ~301 kcal'), findsOneWidget);
    expect(find.text('Cardio target adjustment +150 kcal'), findsOneWidget);
    expect(find.text('2150'), findsOneWidget);

    await tester.pumpWidget(_app(fake, 'ar', ThemeData.light()));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('السعرات المحروقة بالكارديو ~301 سعرة'));
    expect(find.text('السعرات المحروقة بالكارديو ~301 سعرة'), findsOneWidget);
    expect(find.text('تعديل الهدف بسبب الكارديو +150 سعرة'), findsOneWidget);
    expect(tester.widget<Directionality>(find.byType(Directionality).last).textDirection,
      TextDirection.rtl);
  });

  testWidgets('prescribed-only Cardio keeps the Player target unchanged', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain',
        'daily_activity': 'mostly_sitting', 'cardio_burned_kcal': 203,
        'cardio_adjustment_kcal': 0,
        'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140,
          'carbs_g': 220, 'fat_g': 70, 'fiber_g': 30, 'water_ml': 2500}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    await scrollToControl(tester, find.text('Cardio burned ~203 kcal'));
    expect(find.text('Cardio burned ~203 kcal'), findsOneWidget);
    expect(find.text('Cardio target adjustment +0 kcal'), findsNothing);
    expect(find.text('2000'), findsOneWidget);
  });

  testWidgets('goal offer accepts through dial and persists dismissal', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain', 'intensity': 'moderate',
        'pending_goal': 'lose', 'goal_reason': <String, dynamic>{'code': 'default'},
        'daily_activity': 'mostly_sitting', 'targets': <String, dynamic>{'calories': 2000,
          'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(_app(fake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Your goal changed. Update your Nutrition goal?'), findsOneWidget);
    await tester.tap(find.text('Update').first);
    await tester.pumpAndSettle();
    expect(tester.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'Lose · Moderate')).selected, isTrue);
    expect(tester.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'Lose · Aggressive')).selected, isFalse);
    await tester.ensureVisible(find.text('Save Nutrition goal'));
    await tester.tap(find.text('Save Nutrition goal'));
    await tester.pumpAndSettle();
    expect(find.text('A short health check'), findsOneWidget);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(fake.lastNutritionGoal?['goal'], 'lose');
    expect(fake.lastNutritionGoal?['intensity'], 'moderate');
    expect(find.text('Your goal changed. Update your Nutrition goal?'), findsNothing);

    final FakeMayosApi dismissFake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain', 'intensity': 'moderate',
        'pending_goal': 'gain', 'goal_reason': <String, dynamic>{'code': 'default'},
        'daily_activity': 'mostly_sitting', 'targets': <String, dynamic>{'calories': 2000,
          'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(dismissFake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Your goal changed. Update your Nutrition goal?'), findsOneWidget);
    await tester.tap(find.text('Later'));
    await tester.pumpAndSettle();
    expect(dismissFake.nutritionOfferDismissals, 1);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(dismissFake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Your goal changed. Update your Nutrition goal?'), findsNothing);
  });

  testWidgets('Coach-held targets have no Adjust action', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'gain', 'author': 'Coach',
        'authority': 'coach', 'pending_goal': 'lose',
        'goal_reason': <String, dynamic>{'code': 'default'}, 'daily_activity': 'mostly_sitting',
        'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(_app(fake, 'ar', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('حدّدها مدربك'), findsOneWidget);
    expect(find.text('تعديل'), findsNothing);
    expect(find.textContaining('تغير هدفك'), findsNothing);
    final FakeMayosApi englishFake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'gain', 'author': 'Coach', 'authority': 'coach',
        'goal_reason': <String, dynamic>{'code': 'default'}, 'daily_activity': 'mostly_sitting',
        'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_app(englishFake, 'en', ThemeData.light()));
    await tester.pumpAndSettle();
    expect(find.text('Set by your coach'), findsOneWidget);
  });

  testWidgets('Arabic pace dial uses right-to-left layout', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..nutritionState = <String, dynamic>{'state': 'ready', 'goal': 'maintain',
        'goal_reason': <String, dynamic>{'code': 'default'}, 'daily_activity': 'mostly_sitting',
        'targets': <String, dynamic>{'calories': 2000, 'protein_g': 140, 'carbs_g': 220, 'fat_g': 70}};
    await tester.pumpWidget(_app(fake, 'ar', ThemeData.light()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('تعديل'));
    await tester.pumpAndSettle();
    expect(find.text('خسارة الوزن · قوي'), findsOneWidget);
    await tester.tap(find.text('خسارة الوزن · قوي'));
    await tester.pumpAndSettle();
    expect(find.textContaining('يحدّ الحد الأدنى للسعرات من معدل التغير الأسبوعي الفعلي.'), findsOneWidget);
    expect(find.textContaining('التغير الأسبوعي: −0.4 كجم أسبوعيًا'), findsOneWidget);
    expect(find.textContaining('تاريخ الوصول إلى الوزن المستهدف: 1 فبراير 2027'), findsOneWidget);
    final Directionality direction = tester.widget(find.byType(Directionality).last);
    expect(direction.textDirection, TextDirection.rtl);
  });
}

Finder _coachField(WidgetTester tester, String label) =>
    find.byWidgetPredicate((Widget widget) =>
        widget is TextField && widget.decoration?.labelText == label);

Future<void> _showWaterLog(WidgetTester tester) async {
  await tester.dragUntilVisible(find.byKey(const Key('add_water_glass')),
      find.byType(ListView), const Offset(0, -200));
  await tester.pumpAndSettle();
}

FakeMayosApi _fake() => FakeMayosApi()
  ..issuedToken = 'nutrition-token'
  ..currentUsername = 'nutrition-player'
  ..tokenValid = true
  ..gender = 'female'
  ..profileExists = true;

Widget _app(FakeMayosApi fake, String language, ThemeData theme,
        {Widget? home}) =>
    ProviderScope(
      overrides: <Override>[
        apiClientProvider.overrideWith((ref) {
          final InMemoryTokenStore tokens = InMemoryTokenStore();
          tokens.save('nutrition-token');
          return ApiClient(
              tokens: tokens,
              baseUrl: 'http://test.local',
              adapter: fake.adapter);
        }),
        systemDisplayLanguageProvider.overrideWithValue(language),
      ],
      child: MaterialApp(
          theme: theme.brightness == Brightness.dark
              ? MayosTheme.darkForLanguage(language)
              : MayosTheme.lightForLanguage(language),
          home: Scaffold(body: home ?? const NutritionTab(targetsOnly: true))),
    );
