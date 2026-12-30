import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/coach_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_spacing.dart';
import 'package:mayos_mobile/src/core/ui/mayos_button.dart';
import 'package:mayos_mobile/src/core/ui/mayos_card.dart';
import 'package:mayos_mobile/src/core/ui/mayos_table_frame.dart';
import 'package:mayos_mobile/src/features/shared/mode_switch.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/coach/program_import_files.dart';
import 'package:mayos_mobile/src/features/coach/program_import_screen.dart';
import 'package:mayos_mobile/src/features/coach/coach_exercise_table.dart';
import 'package:mayos_mobile/src/features/player/exercise/exercise_detail_screen.dart';
import 'package:mayos_mobile/src/features/player/workout/logger_card_widgets.dart'
    show ExerciseCatalogThumbnail;
import 'package:mayos_mobile/src/providers.dart';

import 'support/coach_layout_harness.dart';
import 'support/fake_api_adapter.dart';
import 'support/fake_media_http.dart';
import 'support/fake_mayos_api.dart';
import 'support/picker_preview.dart';
import 'support/test_fonts.dart';

const List<String> _programActionKeys = <String>[
  'coach_program_approve_as_is',
  'coach_program_edit_active',
  'coach_program_save_as_template',
  'generate_draft_action',
  'write_program_action',
  'program_import_action',
  'program_template_download_action',
];

const List<String> _programActionLabels = <String>[
  'Approve as is',
  'Edit',
  'Save as template',
  'Generate draft',
  'Write program',
  'Import',
  'Download template',
];

const List<String> _programActionLabelsAr = <String>[
  'اعتماد البرنامج كما هو',
  'تعديل',
  'حفظ كقالب',
  'إنشاء مسودة',
  'اكتب برنامجًا تدريبيًا',
  'استيراد',
  'تنزيل القالب',
];

/// Pumps finite frames until [finder] matches, then a few more so transitions
/// settle without depending on `pumpAndSettle` (indeterminate spinners never settle).
Future<void> _pumpUntilFound(WidgetTester tester, Finder finder,
    {int attempts = 40}) async {
  for (int i = 0; i < attempts; i++) {
    if (finder.evaluate().isNotEmpty) {
      for (int j = 0; j < 4; j++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      return;
    }
    await tester.pump(const Duration(milliseconds: 100));
  }
  expect(finder, findsWidgets);
}

Future<void> _pumpApp(
  WidgetTester tester,
  FakeMayosApi fake, {
  double logicalWidth = 540,
  double logicalHeight = 1200,
  List<Override> providerOverrides = const <Override>[],
  ProgramSpreadsheetPicker? picker,
}) async {
  tester.view.physicalSize = Size(logicalWidth * 2, logicalHeight * 2);
  tester.view.devicePixelRatio = 2.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        apiClientProvider.overrideWith((ref) {
          final ApiClient client = ApiClient(
            tokens: ref.watch(tokenStoreProvider),
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          );
          client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
          return client;
        }),
        programSpreadsheetPickerProvider
            .overrideWithValue(picker ?? ({required ProgramImportPickerMode mode}) async => PlatformFile(
                  name: 'plan.csv',
                  size: 4,
                  bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
                )),
        programTemplateSaverProvider
            .overrideWithValue((Uint8List bytes, String name) async {
          fake.savedProgramTemplateNames.add(name);
          return name;
        }),
        ...providerOverrides,
      ],
      child: const MayosApp(),
    ),
  );
  await _pumpUntilFound(
    tester,
    find.text(fake.coach ? CoachCopy(fake.displayLanguage).roster : 'Home'),
  );
}

Future<void> _expectProgramActionsAtWidth(
  WidgetTester tester,
  double logicalWidth, {
  List<String> labels = _programActionLabels,
}) async {
  tester.view.physicalSize = Size(logicalWidth * 2, 2400);
  await tester.pump(const Duration(milliseconds: 100));

  final List<MapEntry<String, Rect>> actions = _programActionKeys
      .map(
        (String key) =>
            MapEntry<String, Rect>(key, tester.getRect(find.byKey(Key(key)))),
      )
      .toList();
  actions.sort((MapEntry<String, Rect> first, MapEntry<String, Rect> second) {
    final double verticalDelta = first.value.top - second.value.top;
    return verticalDelta.abs() > 1
        ? first.value.top.compareTo(second.value.top)
        : first.value.left.compareTo(second.value.left);
  });
  expect(
    actions.map((MapEntry<String, Rect> action) => action.key),
    orderedEquals(_programActionKeys),
  );

  for (int i = 0; i < _programActionKeys.length; i++) {
    final Finder action = find.byKey(Key(_programActionKeys[i]));
    final Rect actionRect = tester.getRect(action);
    final Finder label = find.descendant(
      of: action,
      matching: find.text(labels[i]),
    );
    expect(label, findsOneWidget);
    expect(
      tester.renderObject<RenderParagraph>(label).didExceedMaxLines,
      isFalse,
    );
    expect(actionRect.left, greaterThanOrEqualTo(0));
    expect(actionRect.right, lessThanOrEqualTo(logicalWidth));
    expect(actionRect.height, greaterThanOrEqualTo(48));
  }
  expect(tester.takeException(), isNull);
}

Future<void> _openProgramSegment(
  WidgetTester tester, {
  String label = 'Program',
}) async {
  final Finder writeProgram = find.byKey(const Key('write_program_action'));
  if (writeProgram.evaluate().isNotEmpty) return;
  await _pumpUntilFound(
    tester,
    find.text(
      label == 'البرنامج التدريبي' ? 'الحجم الأسبوعي' : 'Weekly volume',
    ),
  );
  await tester.tap(find.text(label).first);
  await tester.pump();
}

Future<void> _openProgramEditor(
  WidgetTester tester,
  FakeMayosApi fake, {
  double logicalWidth = 1440,
  double logicalHeight = 960,
}) async {
  final bool isArabic = fake.displayLanguage == 'ar';
  await _pumpApp(tester, fake,
      logicalWidth: logicalWidth, logicalHeight: logicalHeight);
  await _pumpUntilFound(
    tester,
    find.text(isArabic ? 'علاقات التدريب النشطة' : 'Active assignments'),
  );
  await tester.tap(find.text('bob'));
  await _pumpUntilFound(
    tester,
    find.text(
      isArabic ? 'الحجم الأسبوعي' : 'Weekly volume',
    ),
  );
  await _openProgramSegment(
    tester,
    label: isArabic ? 'البرنامج التدريبي' : 'Program',
  );
  await tester.tap(find.byKey(const Key('write_program_action')));
  await _pumpUntilFound(
    tester,
    find.byKey(const Key('coach_program_draft_screen')),
  );
  await tester.pumpAndSettle();
}

Future<void> _openProgramEditorFromHarness(
  WidgetTester tester,
  String language,
) async {
  await _pumpUntilFound(
    tester,
    find.text(language == 'ar' ? 'علاقات التدريب النشطة' : 'Active assignments'),
  );
  await tester.tap(find.text('bob'));
  await _pumpUntilFound(
    tester,
    find.text(language == 'ar' ? 'الحجم الأسبوعي' : 'Weekly volume'),
  );
  await _openProgramSegment(
    tester,
    label: language == 'ar' ? 'البرنامج التدريبي' : 'Program',
  );
  await tester.tap(find.byKey(const Key('write_program_action')));
  await _pumpUntilFound(
    tester,
    find.byKey(const Key('coach_program_draft_screen')),
  );
}

Future<void> _openProgramImport(
  WidgetTester tester,
  FakeMayosApi fake, {
  double logicalWidth = 540,
  double logicalHeight = 1200,
  ProgramSpreadsheetPicker? picker,
}) async {
  final bool arabic = fake.displayLanguage == 'ar';
  await _pumpApp(tester, fake,
      logicalWidth: logicalWidth,
      logicalHeight: logicalHeight,
      picker: picker);
  await _pumpUntilFound(
      tester, find.text(arabic ? 'علاقات التدريب النشطة' : 'Active assignments'));
  await tester.tap(find.text('bob'));
  await _pumpUntilFound(
      tester, find.text(arabic ? 'الحجم الأسبوعي' : 'Weekly volume'));
  await _openProgramSegment(
      tester, label: arabic ? 'البرنامج التدريبي' : 'Program');
  await tester.tap(find.byKey(const Key('program_import_action')));
  await _pumpUntilFound(
      tester, find.byKey(const Key('program_import_input_mode')));
  await tester.tap(find.text(arabic ? 'لصق البرنامج' : 'Paste program'));
  await _pumpUntilFound(
      tester, find.byKey(const Key('program_import_paste_input')));
}

Future<void> _selectCatalogExercise(
  WidgetTester tester,
  String name,
) async {
  await _pumpUntilFound(tester, find.byKey(const Key('coach_exercise_search')));
  await tester.enterText(find.byType(TextField).last, name);
  await tester.tap(find.byKey(const Key('coach_exercise_search')));
  await _pumpUntilFound(tester, find.text(name));
  await tester.tap(find.text(name).last);
  await tester.pumpAndSettle();
  // The coach picker previews in the same shared screen, coach mode (#803).
  final ExerciseDetailScreen preview =
      tester.widget<ExerciseDetailScreen>(find.byType(ExerciseDetailScreen));
  expect(preview.showHistory, isFalse);
  expect(preview.offer, ExerciseDetailOffer.use);
  await usePreviewedExercise(tester);
}

Future<Map<String, dynamic>> _swapAndInsertDraftExercises(
  WidgetTester tester, {
  required FakeMayosApi fake,
  required String language,
  required bool phone,
}) async {
  final Finder swapMenu =
      find.byKey(const Key('program_draft_exercise_menu_0_0'));
  await _ensureDraftVisible(tester, swapMenu);
  await tester.tap(swapMenu);
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('program_draft_exercise_swap_0_0')));
  await _pumpUntilFound(tester, find.byKey(const Key('coach_exercise_search')));
  if (phone) {
    expect(find.byKey(const Key('coach_exercise_picker_phone')), findsOneWidget);
  } else {
    expect(find.byType(AlertDialog), findsOneWidget);
  }
  await _selectCatalogExercise(tester, 'Machine Row');
  await tester.pumpAndSettle();

  final Finder insertMenu =
      find.byKey(const Key('program_draft_exercise_menu_0_1'));
  await _ensureDraftVisible(tester, insertMenu);
  await tester.tap(insertMenu);
  await tester.pumpAndSettle();
  await tester.tap(
    find.byKey(const Key('program_draft_exercise_insert_above_0_1')),
  );
  await _pumpUntilFound(tester, find.byKey(const Key('coach_exercise_search')));
  await _selectCatalogExercise(tester, 'Bicep Curl');
  await tester.pumpAndSettle();

  final Finder saveDraft = find.byKey(const Key('program_draft_save'));
  await _ensureDraftVisible(tester, saveDraft);
  await tester.tap(saveDraft);
  await _pumpUntilFound(tester, find.text(CoachCopy(language).draftSaved));
  return fake.adapter.requests.lastWhere(
    (FakeRequest request) =>
        request.method == 'PUT' && request.path.endsWith('/program-draft'),
  ).body;
}

Future<void> _expectDraftUnsaved(WidgetTester tester) async {
  await tester.tap(find.byTooltip('Back').hitTestable().last);
  await _pumpUntilFound(tester, find.text('Unsaved changes'));
  expect(find.byKey(const Key('program_draft_confirm_cancel')), findsOneWidget);
  await tester.tap(find.byKey(const Key('program_draft_confirm_cancel')));
  await tester.pumpAndSettle();
}

FakeMayosApi _coachFake() {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.coach = true;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  fake.coachDisplayName = 'Coach Alice';
  fake.assignments.add(<String, dynamic>{
    'assignment_id': 'assignment-1',
    'player_username': 'bob',
    'started_at': '2026-09-24T10:00:00Z',
    'status': 'active',
  });
  return fake;
}

Map<String, dynamic> _coachActiveProgram({
  required String provenance,
  bool hasDraft = false,
  bool editedByPlayer = false,
}) =>
    <String, dynamic>{
      'has_draft': hasDraft,
      if (editedByPlayer) 'edited_by_player': true,
      'program': <String, dynamic>{
        'program_name': 'Full Body',
        'split_type': 'Full Body',
        'weekly_frequency': 1,
        'instructions': '',
        'version': 7,
        'provenance': provenance,
        'active_since': '2026-10-04T10:00:00Z',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Full A',
            'day_order': 1,
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'sq',
                'exercise_name': 'Squat',
                'target_sets': 4,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rpe': 8.0,
                'rest_seconds': 150,
                'tempo': '3-1-1',
                'notes': 'Brace before each rep.',
              },
            ],
          },
        ],
      },
    };

Map<String, dynamic> _programExerciseRow(
  String exerciseId,
  String exerciseName, {
  Map<String, dynamic> metadata = const <String, dynamic>{},
}) =>
    <String, dynamic>{
      'exercise_id': exerciseId,
      'exercise_name': exerciseName,
      'target_sets': 2,
      'target_reps_min': 8,
      'target_reps_max': 10,
      'target_rpe': 9,
      ...metadata,
    };

Map<String, dynamic> _pendingSubstitutionRequest(
  String requestId, {
  String? exerciseName = 'Squat',
}) =>
    <String, dynamic>{
      'request_id': requestId,
      'assignment_id': 'assignment-1',
      'kind': 'exercise_substitution',
      'program_version': 7,
      'exercise_id': 'sq',
      'exercise_name': exerciseName,
      'reason': 'Please change this exercise.',
      'status': 'pending',
      'created_at': '2026-10-02T10:00:00Z',
    };

FakeMayosApi _playerFake() {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.coach = false;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  return fake;
}

/// Player mode carries the header Settings icon; Coach mode reaches Settings
/// from the mode sheet (#119).
/// Scrolls the Profile form to [finder] before tapping: the form grew with
/// the intake choices (#1037), so lower fields start below the test screen.
Future<void> _tapScrolled(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pump(const Duration(milliseconds: 100));
  await tester.tap(finder);
}

Future<void> _openSettings(WidgetTester tester) async {
  if (find.byIcon(Icons.settings_outlined).evaluate().isNotEmpty) {
    await tester.tap(find.byIcon(Icons.settings_outlined));
  } else {
    await tester.tap(find.byType(ModeAvatarButton));
    await _pumpUntilFound(tester, find.text('Settings'));
    await tester.tap(find.text('Settings'));
  }
  await _pumpUntilFound(tester, find.text('Appearance'));
}

Map<String, dynamic> _programDraftForEditorTest() => <String, dynamic>{
      'program_name': 'Block',
      'split_type': 'custom',
      'weekly_frequency': 1,
      'instructions': '',
      'days': <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Lower',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'sq',
              'exercise_name': 'Squat',
              'warmup_sets': 1,
              'target_sets': 4,
              'target_reps_min': 6,
              'target_reps_max': 8,
              'target_rir': 2.0,
              'rest_seconds': 120,
              'tempo': '2-0-2',
              'notes': 'Brace',
            },
          ],
          'cardio': 'Bike · 10 minutes',
        },
      ],
    };

Map<String, dynamic> _programDraftForPhoneLayout() {
  Map<String, dynamic> day(String name, int order, {int extraExercises = 0}) =>
      <String, dynamic>{
        'day_name': name,
        'day_order': order,
        'warmup_exercises': <Map<String, dynamic>>[
          <String, dynamic>{
            'exercise_name': 'Mobility $order',
            'sets': 2,
            'reps': 10,
            'rest_seconds': 30,
            'notes': 'Easy pace',
          },
        ],
        'exercises': <Map<String, dynamic>>[
          <String, dynamic>{
            'exercise_id': 'sq-$order',
            'exercise_name': 'Squat $order',
            'warmup_sets': 1,
            'target_sets': 4,
            'target_reps_min': 6,
            'target_reps_max': 8,
            'target_rir': 2.0,
            'rest_seconds': 120,
            'tempo': '2-0-2',
            'notes': 'Brace',
          },
          if (extraExercises > 0)
            <String, dynamic>{
              'exercise_id': 'row-$order',
              'exercise_name': 'Row $order',
              'warmup_sets': 0,
              'target_sets': 3,
              'target_reps_min': 8,
              'target_reps_max': 12,
              'target_rir': 2.0,
              'rest_seconds': 90,
              'tempo': null,
              'notes': null,
            },
        ],
        'cardio': 'Walk $order',
      };
  final List<Map<String, dynamic>> weeks = <Map<String, dynamic>>[
    <String, dynamic>{
      'week_name': 'Week 1',
      'week_order': 1,
      'days': <Map<String, dynamic>>[
        day('Lower', 1, extraExercises: 1),
        day('Upper', 2),
      ],
    },
    <String, dynamic>{
      'week_name': 'Week 2',
      'week_order': 2,
      'days': <Map<String, dynamic>>[
        day('Lower 2', 1, extraExercises: 1),
        day('Upper 2', 2),
      ],
    },
  ];
  return <String, dynamic>{
    'program_name': 'Block',
    'split_type': 'custom',
    'weekly_frequency': 2,
    'instructions': '',
    'weeks': weeks,
    'days': weeks.first['days'],
  };
}

Map<String, dynamic> _programDraftForTemplatePhoneLayout() =>
    <String, dynamic>{
      'program_name': 'Template source',
      'split_type': 'custom',
      'weekly_frequency': 1,
      'instructions': 'Keep a steady pace.',
      'weeks': <Map<String, dynamic>>[
        <String, dynamic>{
          'week_name': 'Week 1',
          'week_order': 1,
          'days': <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Training day 1',
              'day_order': 1,
              'warmup_exercises': <dynamic>[],
              'exercises': <Map<String, dynamic>>[
                <String, dynamic>{
                  'exercise_id': 'sq-1',
                  'exercise_name': 'Squat',
                  'warmup_sets': 0,
                  'target_sets': 4,
                  'target_reps_min': 6,
                  'target_reps_max': 8,
                  'target_rir': 2.0,
                  'rest_seconds': 120,
                  'tempo': null,
                  'notes': 'Pause at the bottom.',
                },
              ],
              'cardio': 'Walk for ten minutes.',
            },
          ],
        },
      ],
    };

Future<Map<String, dynamic>> _editProgramDraftAcrossPhoneActions(
  WidgetTester tester, {
  required FakeMayosApi fake,
  required String language,
  required bool phone,
}) async {
  final CoachCopy copy = CoachCopy(language);
  if (phone) {
    final Finder weekDropdown = find.byType(DropdownButtonFormField<int>);
    await _ensureDraftVisible(tester, weekDropdown);
    await tester.tap(weekDropdown);
    await tester.pumpAndSettle();
    await tester.tap(find.text(copy.weekTabLabel(2, 'Week 2')).last);
  } else {
    final Finder weekTwo = find.byKey(const Key('program_draft_week_tab_2'));
    await _ensureDraftVisible(tester, weekTwo);
    await tester.tap(weekTwo);
  }
  await tester.pumpAndSettle();

  final Finder addWeek = find.byKey(const Key('program_draft_add_week'));
  await _ensureDraftVisible(tester, addWeek);
  await tester.tap(addWeek);
  await tester.pumpAndSettle();
  final Finder duplicateWeek =
      find.byKey(const Key('program_draft_duplicate_week'));
  await _ensureDraftVisible(tester, duplicateWeek);
  await tester.tap(duplicateWeek);
  await tester.pumpAndSettle();
  await _scrollDraftToTop(tester);
  if (phone) {
    final Finder weekDropdown = find.byType(DropdownButtonFormField<int>);
    await _ensureDraftVisible(tester, weekDropdown);
    await tester.tap(weekDropdown);
    await tester.pumpAndSettle();
    await tester.tap(find.text(copy.weekTabLabel(1, 'Week 1')).last);
  } else {
    final Finder weekOne = find.byKey(const Key('program_draft_week_tab_1'));
    await _ensureDraftVisible(tester, weekOne);
    await tester.tap(weekOne);
  }
  await tester.pumpAndSettle();
  final Finder removeWeek = find.byKey(const Key('program_draft_week_remove'));
  await _ensureDraftVisible(tester, removeWeek);
  await tester.tap(removeWeek);
  await tester.pumpAndSettle();

  final Finder addDay = find.byKey(const Key('program_draft_add_day'));
  await _ensureDraftVisible(tester, addDay);
  await tester.tap(addDay);
  await tester.pumpAndSettle();
  await tester.enterText(
      find.byKey(const Key('program_draft_day_name_2')), 'Accessory');
  await _tapDayAction(tester, 2, 'move_up', phone: phone);
  await _tapDayAction(tester, 2, 'remove', phone: phone);

  final Finder addExercise =
      find.byKey(const Key('program_draft_add_exercise_0'));
  await _ensureDraftVisible(tester, addExercise);
  await tester.tap(addExercise);
  await _pumpUntilFound(
      tester, find.byKey(const Key('coach_exercise_search')));
  await tester.enterText(find.byType(TextField).last, 'Bench');
  await tester.tap(find.byKey(const Key('coach_exercise_search')));
  await _pumpUntilFound(tester, find.byIcon(Icons.fitness_center));
  await tester.tap(find.byIcon(Icons.fitness_center).last);
  await tester.pumpAndSettle();
  await usePreviewedExercise(tester);

  await _tapExerciseMove(tester, 2, 'up', phone: phone);
  await _tapExerciseMove(tester, 1, 'up', phone: phone);
  final Finder exerciseMenu =
      find.byKey(const Key('program_draft_exercise_menu_0_1'));
  await _ensureDraftVisible(tester, exerciseMenu);
  await tester.tap(exerciseMenu);
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('program_draft_remove_0_1')));
  await tester.pumpAndSettle();

  await tester.enterText(
      find.byKey(const Key('program_draft_warmup_name_0_0')), 'Prep mobility');
  await tester.enterText(
      find.byKey(const Key('program_draft_warmup_sets_0_0')), '3');
  await tester.enterText(
      find.byKey(const Key('program_draft_warmup_notes_0_0')), 'Slow reps');
  final Finder addCardio =
      find.byKey(const Key('program_draft_cardio_add_0'));
  if (addCardio.evaluate().isNotEmpty) {
    await tester.tap(addCardio);
    await tester.pumpAndSettle();
  }
  await tester.enterText(
      find.byKey(const Key('program_draft_cardio_minutes_0')), '20');
  final Finder cardioMachine =
      find.byKey(const Key('program_draft_cardio_machine_0'));
  await tester.ensureVisible(cardioMachine);
  await tester.tap(cardioMachine);
  await tester.pumpAndSettle();
  await tester.tap(find.text(language == 'ar' ? 'دراجة' : 'Bike').last);
  await tester.pumpAndSettle();

  final Finder exerciseWarmupSets =
      find.byKey(const Key('program_draft_exercise_warmup_sets_0_0'));
  if (phone) {
    final Finder exerciseCard =
        find.byKey(const Key('program_draft_exercise_card_0_0'));
    await _ensureDraftVisible(tester, exerciseCard);
    await tester.tap(exerciseCard);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_exercise_save')));
    await tester.enterText(exerciseWarmupSets, '2');
    expect(find.text(copy.exerciseEditorDone), findsOneWidget);
    final Finder done = find.byKey(const Key('program_draft_exercise_save'));
    expect(done.hitTestable(), findsOneWidget);
    await tester.tap(done);
    await tester.pumpAndSettle();
  } else {
    await _ensureDraftVisible(tester, exerciseWarmupSets);
    await tester.enterText(exerciseWarmupSets, '2');
  }

  final Finder save = find.byKey(const Key('program_draft_save'));
  await _ensureDraftVisible(tester, save);
  await tester.tap(save);
  await _pumpUntilFound(tester, find.text(copy.draftSaved));
  return fake.adapter.requests.lastWhere(
    (FakeRequest request) =>
        request.method == 'PUT' && request.path.endsWith('/program-draft'),
  ).body;
}

Future<void> _tapExerciseMove(
  WidgetTester tester,
  int index,
  String direction, {
  required bool phone,
}) async {
  if (!phone) {
    final int targetIndex = index + (direction == 'up' ? -1 : 1);
    final Finder handle =
        find.byKey(Key('program_draft_exercise_reorder_0_$index'));
    final Finder targetHandle =
        find.byKey(Key('program_draft_exercise_reorder_0_$targetIndex'));
    await _ensureDraftVisible(tester, handle);
    await _ensureDraftVisible(tester, targetHandle);
    await tester.drag(
      handle,
      tester.getCenter(targetHandle) - tester.getCenter(handle),
    );
    await tester.pumpAndSettle();
    return;
  }
  final Finder menu =
      find.byKey(Key('program_draft_exercise_menu_0_$index'));
  await _ensureDraftVisible(tester, menu);
  await tester.tap(menu);
  await tester.pumpAndSettle();
  await tester.tap(
    find.byKey(Key('program_draft_exercise_move_${direction}_0_$index')),
  );
  await tester.pumpAndSettle();
}

Future<void> _ensureDraftVisible(WidgetTester tester, Finder target) async {
  await _scrollDraftToTop(tester);
  final Finder page = find.descendant(
    of: find.byKey(const Key('coach_program_draft_screen')),
    matching: find.byType(Scrollable),
  ).first;
  await tester.scrollUntilVisible(target, 250, scrollable: page);
  await tester.pumpAndSettle();
  expect(target, findsOneWidget);
}

Future<void> _tapDraftAddExercise(WidgetTester tester, int dayIndex) async {
  final Finder addExercise =
      find.byKey(Key('program_draft_add_exercise_$dayIndex'));
  await _ensureDraftVisible(tester, addExercise);
  await tester.tap(addExercise);
}

Future<void> _scrollDraftToTop(WidgetTester tester) async {
  final Finder page = find.descendant(
    of: find.byKey(const Key('coach_program_draft_screen')),
    matching: find.byType(Scrollable),
  ).first;
  final ScrollableState state = tester.state<ScrollableState>(page);
  if (state.position.pixels > state.position.minScrollExtent) {
    await tester.drag(
      page,
      Offset(0, state.position.pixels - state.position.minScrollExtent + 1),
    );
    await tester.pumpAndSettle();
  }
}

Future<void> _tapDayAction(
  WidgetTester tester,
  int dayIndex,
  String action, {
  required bool phone,
}) async {
  if (phone) {
    final Finder menu = find.byKey(Key('program_draft_day_menu_$dayIndex'));
    await _ensureDraftVisible(tester, menu);
    await tester.tap(menu);
    await tester.pumpAndSettle();
    final String menuKey = switch (action) {
      'move_up' => 'program_draft_day_move_up_$dayIndex',
      'move_down' => 'program_draft_day_move_down_$dayIndex',
      'duplicate' => 'program_draft_day_duplicate_menu_$dayIndex',
      'remove' => 'program_draft_day_remove_menu_$dayIndex',
      _ => throw ArgumentError.value(action, 'action'),
    };
    await tester.tap(find.byKey(Key(menuKey)));
  } else {
    final String key = switch (action) {
      'move_up' => 'program_draft_day_up_$dayIndex',
      'move_down' => 'program_draft_day_down_$dayIndex',
      'duplicate' => 'program_draft_day_duplicate_$dayIndex',
      'remove' => 'program_draft_day_remove_$dayIndex',
      _ => throw ArgumentError.value(action, 'action'),
    };
    final Finder button = find.byKey(Key(key));
    await _ensureDraftVisible(tester, button);
    await tester.tap(button);
  }
  await tester.pumpAndSettle();
}

void main() {
  for (final (String language, String title, String why, bool use)
      in <(String, String, String, bool)>[
    ('en', "Make bob's walk easier?", 'The cardio felt too hard two times in a row.', true),
    ('ar', 'نخفف مشي bob؟', 'الكارديو كان صعب زيادة مرتين ورا بعض.', false),
  ]) {
    testWidgets('the Coach answers a suggested walk in $language (#1337)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _coachFake()
        ..displayLanguage = language
        ..coachActiveProgram = <String, dynamic>{
          ..._coachActiveProgram(provenance: 'coach'),
          'cardio_suggestion': <String, dynamic>{
            'program_version': 7,
            'from_step': 3,
            'to_step': 2,
            'reason': 'too_hard',
            'before': <String, dynamic>{'speed_kmh': 4.0, 'incline_pct': 8.0},
            'now': <String, dynamic>{'speed_kmh': 3.0, 'incline_pct': 8.0},
          },
        };
      await _pumpApp(tester, fake, logicalWidth: 360);
      await _pumpUntilFound(tester, find.text('bob'));
      await tester.tap(find.text('bob').first);
      await _openProgramSegment(tester,
          label: language == 'ar' ? 'البرنامج التدريبي' : 'Program');
      final Finder card = find.byKey(const Key('coach_cardio_suggestion'));
      await _pumpUntilFound(tester, card);
      expect(find.text(title), findsOneWidget);
      expect(find.text(why), findsOneWidget);
      expect(tester.takeException(), isNull);

      final Finder button = find.byKey(Key(use
          ? 'coach_cardio_suggestion_use'
          : 'coach_cardio_suggestion_later'));
      await tester.ensureVisible(button);
      await tester.pumpAndSettle();
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(fake.coachCardioDecisions, <Map<String, dynamic>>[
        <String, dynamic>{'use': use, 'program_version': 7, 'to_step': 2},
      ]);
      expect(card, findsNothing);
    });
  }

  testWidgets('catalog exercise opens details while Coach exercise stays put',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    final Map<String, dynamic> program = active['program'] as Map<String, dynamic>;
    final List<Map<String, dynamic>> exercises =
        ((program['days'] as List<Map<String, dynamic>>).first['exercises']
            as List<Map<String, dynamic>>);
    exercises
      ..first['exercise_id'] = 'bench_press'
      ..first['exercise_name'] = 'Bench Press'
      ..add(_programExerciseRow(
        'coach:owned-1',
        'Coach Exercise',
        metadata: <String, dynamic>{'is_coach_exercise': true},
      ));
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob').first);
    await _openProgramSegment(tester);

    await tester.tap(find.text('Bench Press').first);
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Overview'));
    expect(find.text('Overview'), findsOneWidget);
    expect(find.text('Technique'), findsOneWidget);
    expect(find.text('History'), findsNothing);

    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Coach Exercise'), findsOneWidget);
    await tester.tap(find.text('Coach Exercise'));
    await tester.pumpAndSettle();
    expect(find.text('Overview'), findsNothing);
    expect(find.text('Coach Exercise'), findsOneWidget);
  });

  test('Program import picker allows XLSX, CSV and TXT', () {
    expect(programImportExtensions, <String>['xlsx', 'csv', 'txt']);
    expect(
      programImportAllowedExtensions(ProgramImportPickerMode.spreadsheetsOnly),
      <String>['xlsx', 'csv'],
    );
    expect(
      programImportAllowedExtensions(ProgramImportPickerMode.allSupported),
      <String>['xlsx', 'csv', 'txt'],
    );
  });

  testWidgets('empty and over-cap pastes cannot be submitted', (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramImport(tester, fake);
    final Finder submit = find.byKey(const Key('program_import_submit_paste'));
    expect(tester.widget<MayosButton>(submit).onPressed, isNull);

    await tester.enterText(
        find.byKey(const Key('program_import_paste_input')), '  \n  ');
    await tester.pump();
    expect(tester.widget<MayosButton>(submit).onPressed, isNull);
    expect(fake.programImportRequests, 0);

    final Finder input = find.byKey(const Key('program_import_paste_input'));
    await tester.enterText(
      input,
      List<String>.filled(10000, 'a\r\n').join(),
    );
    await tester.pump();
    expect(find.text('20,000 / 20,000 characters'), findsOneWidget);
    expect(tester.widget<MayosButton>(submit).onPressed, isNotNull);

    await tester.enterText(input, List<String>.filled(10001, 'a\r\n').join());
    await tester.pump();
    expect(find.text('Shorten the text to 20,000 characters or fewer.'), findsOneWidget);
    expect(tester.widget<MayosButton>(submit).onPressed, isNull);
    expect(fake.programImportRequests, 0);
  });

  testWidgets('desktop Program import keeps the review action within the page',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramImport(tester, fake,
        logicalWidth: 1440, logicalHeight: 960);
    await tester.enterText(
        find.byKey(const Key('program_import_paste_input')),
        'Day 1\nBench Press 3x8');
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_import_submit_paste')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_create_draft')));
    final Rect createAction =
        tester.getRect(find.byKey(const Key('program_import_create_draft')));
    expect(createAction.bottom, lessThanOrEqualTo(960));
    expect(tester.takeException(), isNull);
  });

  testWidgets('pasted Program import reviews a week and creates a draft',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> first =
        Map<String, dynamic>.from(fake.programImportResult['rows'].single)
          ..['week'] = 'Week 1'
          ..['week_order'] = 1
          ..['warnings'] = <Map<String, dynamic>>[
            <String, dynamic>{
              'source_row': 2,
              'column': 'notes',
              'code': 'program_import.load_preserved_as_note.v1',
            },
          ];
    final Map<String, dynamic> second = Map<String, dynamic>.from(first)
      ..['source_row'] = 3
      ..['week'] = 'Week 2'
      ..['week_order'] = 2;
    fake.programImportResult = <String, dynamic>{
      ...fake.programImportResult,
      'import_mode': 'text',
      'detected_weeks': <String>['Week 1', 'Week 2'],
      'selected_week': 'Week 1',
      'rows': <Map<String, dynamic>>[first, second],
    };
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_input_mode')));
    await tester.tap(find.text('Paste program'));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_paste_input')));
    await tester.enterText(find.byKey(const Key('program_import_paste_input')),
        'Week 1\nPush: Bench Press 3x8\nWeek 2\nPull: Row 3x10');
    await tester.pump();
    expect(
        tester.widget<TextField>(find.byKey(const Key('program_import_paste_input'))).controller!.text,
        isNotEmpty);
    expect(tester.widget<MayosButton>(find.byKey(const Key('program_import_submit_paste'))).onPressed,
        isNotNull);
    await tester.tap(find.byKey(const Key('program_import_submit_paste')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_week_picker')));
    expect(fake.programImportRequests, 1);
    for (int attempt = 0;
        attempt < 5 && find.byKey(const Key('program_import_row_2')).evaluate().isEmpty;
        attempt++) {
      await tester.drag(find.byType(ListView).last, const Offset(0, -400));
      await tester.pump();
    }
    await tester.ensureVisible(find.byKey(const Key('program_import_row_2')));
    expect(find.textContaining('Line 2 · notes:'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_import_week_picker')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Week 2').last);
    await tester.pump();
    expect(find.byKey(const Key('program_import_row_2')), findsNothing);
    expect(find.byKey(const Key('program_import_row_3')), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_draft_screen')));

    expect(fake.programImportRequests, 1);
    expect(fake.programImportDraftRequests, hasLength(1));
    expect(fake.programImportDraftRequests.single['rows'].single['week_order'], 2);
  });

  testWidgets('cursor movement keeps pasted row and exercise confirmation',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> row =
        Map<String, dynamic>.from(fake.programImportResult['rows'].single)
          ..['exercise_id'] = null
          ..['resolution'] = 'unresolved'
          ..['warnings'] = <Map<String, dynamic>>[
            <String, dynamic>{
              'source_row': 2,
              'column': 'exercise',
              'code': 'program_import.exercise_unresolved.v1',
            },
          ]
          ..['suggestions'] = <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'name': 'Bench Press',
            },
          ];
    fake.programImportResult = <String, dynamic>{
      ...fake.programImportResult,
      'import_mode': 'text',
      'rows': <Map<String, dynamic>>[row],
    };
    await _openProgramImport(tester, fake, logicalWidth: 360, logicalHeight: 800);
    await tester.enterText(
      find.byKey(const Key('program_import_paste_input')),
      'Day 1\nBench Press 3x8',
    );
    await tester.pump();
    expect(
      tester.widget<TextField>(find.byKey(const Key('program_import_paste_input')))
          .controller!.text,
      'Day 1\nBench Press 3x8',
    );
    expect(
      tester.widget<MayosButton>(
        find.byKey(const Key('program_import_submit_paste')),
      ).onPressed,
      isNotNull,
    );
    await tester.tap(find.byKey(const Key('program_import_submit_paste')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_match_2')));
    expect(fake.programImportRequests, 1);
    expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
    await tester.ensureVisible(find.byKey(const Key('program_import_match_2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_import_match_2')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bench Press').last.hitTestable());
    await tester.pump();
    expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
    expect(find.text('Line 2 · Bench Press'), findsOneWidget);

    final TextField pasteField =
        tester.widget<TextField>(find.byKey(const Key('program_import_paste_input')));
    pasteField.controller!.selection = const TextSelection.collapsed(offset: 0);
    await tester.pump();

    expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
    expect(find.byKey(const Key('program_import_match_2')), findsNothing);
    expect(find.text('Line 2 · Bench Press'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_draft_screen')));
    expect(fake.programImportDraftRequests.single['rows'].single['exercise_id'],
        'bench_press');
  });

  testWidgets('switching from paste to file clears the selected week',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> week1 =
        Map<String, dynamic>.from(fake.programImportResult['rows'].single)
          ..['week'] = 'Week 1';
    final Map<String, dynamic> week2 = Map<String, dynamic>.from(week1)
      ..['source_row'] = 3
      ..['week'] = 'Week 2';
    fake.programImportResult = <String, dynamic>{
      ...fake.programImportResult,
      'import_mode': 'text',
      'detected_weeks': <String>['Week 1', 'Week 2'],
      'selected_week': 'Week 2',
      'rows': <Map<String, dynamic>>[week1, week2],
    };
    final List<ProgramImportPickerMode> pickerModes =
        <ProgramImportPickerMode>[];
    await _openProgramImport(
      tester,
      fake,
      picker: ({required ProgramImportPickerMode mode}) async {
            pickerModes.add(mode);
            fake.programImportResult = <String, dynamic>{
              ...fake.programImportResult,
              'import_mode': 'sheet',
              'selected_week': null,
            };
            return PlatformFile(
              name: 'plan.csv',
              size: 4,
              bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
            );
          },
    );
    await tester.enterText(
      find.byKey(const Key('program_import_paste_input')),
      'Week 1\nBench Press 3x8\nWeek 2\nBench Press 3x8',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_import_submit_paste')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_week_picker')));
    expect(find.byKey(const Key('program_import_row_2')), findsNothing);
    expect(find.byKey(const Key('program_import_row_3')), findsOneWidget);

    for (int attempt = 0; attempt < 8; attempt++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    await tester.ensureVisible(find.text('Upload file'));
    await tester.tap(find.text('Upload file'));
    await tester.pump();
    expect(find.byKey(const Key('program_import_pick_file')), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_row_2')));
    expect(pickerModes.single, ProgramImportPickerMode.allSupported);
    expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
    expect(find.byKey(const Key('program_import_row_3')), findsOneWidget);
  });

  testWidgets('paste submit stays hit-testable with a 320 dp keyboard inset',
      (tester) async {
    addTearDown(() => tester.view.viewInsets = const FakeViewPadding());
    await _openProgramImport(tester, _coachFake(),
        logicalWidth: 360, logicalHeight: 800);
    await tester.enterText(
      find.byKey(const Key('program_import_paste_input')),
      'Day 1\nBench Press 3x8',
    );
    tester.view.viewInsets = const FakeViewPadding(bottom: 640);
    await tester.pump();
    final Finder submit = find.byKey(const Key('program_import_submit_paste'));
    expect(submit.hitTestable(), findsOneWidget);
    expect(tester.getRect(submit).bottom, lessThanOrEqualTo(480));
    expect(tester.takeException(), isNull);
  });

  testWidgets('text import capability off hides Paste program', (tester) async {
    final FakeMayosApi fake = _coachFake()..programImportTextAvailable = false;
    final List<ProgramImportPickerMode> pickerModes =
        <ProgramImportPickerMode>[];
    await _pumpApp(
      tester,
      fake,
      picker: ({required ProgramImportPickerMode mode}) async {
            pickerModes.add(mode);
            return PlatformFile(
              name: 'plan.csv',
              size: 4,
              bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
            );
          },
    );
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_pick_file')));

    expect(find.text('Paste program'), findsNothing);
    expect(find.byKey(const Key('program_import_paste_input')), findsNothing);
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_row_2')));
    expect(pickerModes, <ProgramImportPickerMode>[
      ProgramImportPickerMode.spreadsheetsOnly,
    ]);
    expect(
      programImportAllowedExtensions(pickerModes.single),
      isNot(contains('txt')),
    );
  });

  testWidgets('text-enabled picker uses all supported file extensions',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final List<ProgramImportPickerMode> pickerModes =
        <ProgramImportPickerMode>[];
    await _openProgramImport(
      tester,
      fake,
      picker: ({required ProgramImportPickerMode mode}) async {
            pickerModes.add(mode);
            return PlatformFile(
              name: 'plan.csv',
              size: 4,
              bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
            );
          },
    );
    await tester.tap(find.text('Upload file'));
    for (int attempt = 0; attempt < 8; attempt++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_import_row_2')));
    expect(pickerModes, <ProgramImportPickerMode>[
      ProgramImportPickerMode.allSupported,
    ]);
    expect(programImportAllowedExtensions(pickerModes.single),
        <String>['xlsx', 'csv', 'txt']);
  });

  testWidgets('Coach import paste uses phone layout in English and Arabic',
      (tester) async {
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        fake.assignments.add(<String, dynamic>{
          'assignment_id': 'assignment-1',
          'player_username': 'bob',
          'started_at': '2026-09-24T10:00:00Z',
          'status': 'active',
        });
      },
      prepare: (WidgetTester tester, String language) async {
        for (int attempt = 0;
            attempt < 30 && find.text('bob').evaluate().isEmpty;
            attempt++) {
          await tester.pump(const Duration(milliseconds: 100));
        }
        await tester.tap(find.text('bob'));
        await _pumpUntilFound(
          tester,
          find.text(language == 'ar' ? 'الحجم الأسبوعي' : 'Weekly volume'),
        );
        await tester.tap(find.text(language == 'ar' ? 'البرنامج التدريبي' : 'Program').first);
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('program_import_action')));
      },
      ready: (String language) => find.byKey(const Key('program_import_input_mode')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_import_screen')),
        matching: find.byType(Scrollable),
      ).first,
      assertions: (WidgetTester tester, String language) async {
        await tester.tap(find.text(language == 'ar' ? 'لصق البرنامج' : 'Paste program'));
        await _pumpUntilFound(
          tester,
          find.byKey(const Key('program_import_paste_input')),
        );
        final String paste = language == 'ar'
            ? 'اليوم الأول\nضغط صدر ٣ مجموعات'
            : 'Day 1\nBench Press 3x8';
        await tester.enterText(find.byKey(const Key('program_import_paste_input')), paste);
        await tester.pump();
        final Finder submit = find.byKey(const Key('program_import_submit_paste'));
        expect(submit.hitTestable(), findsOneWidget);
        expect(tester.getRect(submit).bottom, lessThanOrEqualTo(800));
        expect(
          find.text(CoachCopy(language).programImportCharacterCount(
              paste.length, 20000)),
          findsOneWidget,
        );
        for (final Element element in find
            .descendant(
              of: find.byKey(const Key('coach_program_import_screen')),
              matching: find.byType(Scrollable),
            )
            .evaluate()) {
          final AxisDirection direction =
              (element.widget as Scrollable).axisDirection;
          expect(
            direction != AxisDirection.left &&
                direction != AxisDirection.right,
            isTrue,
          );
        }
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('program draft phone layout edits and saves the same fields in both languages',
      (tester) async {
    final Map<String, Map<String, dynamic>> phonePayloads =
        <String, Map<String, dynamic>>{};
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout();
      },
      prepare: _openProgramEditorFromHarness,
      ready: (String language) =>
          find.byKey(const Key('coach_program_draft_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_draft_screen')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        final FakeMayosApi fake = phoneFake;
        expect(
          find.byKey(const Key('coach_program_draft_screen')),
          findsOneWidget,
        );
        expect(find.byKey(const Key('program_draft_exercise_card_0_0')),
            findsOneWidget);
        expect(tester.takeException(), isNull);

        final Finder exerciseCard =
            find.byKey(const Key('program_draft_exercise_card_0_0'));
        await tester.ensureVisible(exerciseCard);
        await tester.pumpAndSettle();
        expect(exerciseCard.hitTestable(), findsOneWidget);
        await tester.tap(exerciseCard);
        await _pumpUntilFound(
            tester, find.byKey(const Key('program_draft_exercise_save')));
        expect(find.byKey(const Key('program_draft_add_backoff')), findsOneWidget);
        await tester.tap(find.byKey(const Key('program_draft_add_backoff')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_draft_group_0_0_0_remove')), findsOneWidget);
        await tester.tap(find.byKey(const Key('program_draft_group_0_0_0_remove')));
        await tester.pumpAndSettle();
        await tester.enterText(
            find.byKey(const Key('program_draft_sets_0_0')), '3');
        await tester.enterText(
            find.byKey(const Key('program_draft_reps_0_0')), '8-10');
        await tester.enterText(
            find.byKey(const Key('program_draft_rir_0_0')), '1');
        await tester.enterText(
            find.byKey(const Key('program_draft_rest_0_0')), '150');
        await tester.enterText(
            find.byKey(const Key('program_draft_tempo_0_0')), '3-1-1');
        await tester.enterText(
            find.byKey(const Key('program_draft_notes_0_0')), 'Pause');
        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await tester.pumpAndSettle();
        final Finder sheetSave =
            find.byKey(const Key('program_draft_exercise_save'));
        expect(sheetSave.hitTestable(), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.tap(sheetSave);
        await tester.pumpAndSettle();
        tester.view.viewInsets = FakeViewPadding.zero;
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.byKey(const Key('program_draft_save')));
        await tester.tap(find.byKey(const Key('program_draft_save')));
        await _pumpUntilFound(
            tester, find.text(CoachCopy(language).draftSaved));

        final FakeRequest saveRequest = fake.adapter.requests.lastWhere(
          (FakeRequest request) =>
              request.method == 'PUT' &&
              request.path.endsWith('/program-draft'),
        );
        final Map<String, dynamic> savedWeek =
            (saveRequest.body['weeks'] as List<dynamic>).first
                as Map<String, dynamic>;
        final Map<String, dynamic> wireDay =
            (savedWeek['days'] as List<dynamic>).first as Map<String, dynamic>;
        final Map<String, dynamic> wireExercise =
            (wireDay['exercises'] as List<dynamic>).first as Map<String, dynamic>;
        expect(wireExercise['target_sets'], 3);
        expect(wireExercise['target_reps_min'], 8);
        expect(wireExercise['target_reps_max'], 10);
        expect(wireExercise['target_rir'], 1.0);
        expect((wireExercise['set_groups'] as List<dynamic>).length, 1);
        expect(wireExercise['rest_seconds'], 150);
        expect(wireExercise['tempo'], '3-1-1');
        expect(wireExercise['notes'], 'Pause');
        expect(tester.takeException(), isNull);
        phonePayloads[language] = saveRequest.body;
      },
    );

    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      final FakeMayosApi desktopFake = _coachFake()
        ..displayLanguage = language
        ..programDraft = _programDraftForPhoneLayout();
      await _openProgramEditor(
        tester,
        desktopFake,
        logicalWidth: 1440,
        logicalHeight: 2400,
      );
      await tester.enterText(
          find.byKey(const Key('program_draft_sets_0_0')), '3');
      await tester.enterText(
          find.byKey(const Key('program_draft_reps_0_0')), '8-10');
      await tester.enterText(
          find.byKey(const Key('program_draft_rir_0_0')), '1');
      await tester.enterText(
          find.byKey(const Key('program_draft_rest_0_0')), '150');
      await tester.enterText(
          find.byKey(const Key('program_draft_tempo_0_0')), '3-1-1');
      await tester.enterText(
          find.byKey(const Key('program_draft_notes_0_0')), 'Pause');
      await tester.tap(find.byKey(const Key('program_draft_save')));
      await _pumpUntilFound(
          tester, find.text(CoachCopy(language).draftSaved));
      final FakeRequest desktopSaveRequest =
          desktopFake.adapter.requests.lastWhere(
        (FakeRequest request) =>
            request.method == 'PUT' &&
            request.path.endsWith('/program-draft'),
      );
      expect(
        jsonEncode(phonePayloads[language]),
        jsonEncode(desktopSaveRequest.body),
      );
    }
  });

  testWidgets('phone draft operations match desktop payloads in both languages',
      (tester) async {
    final Map<String, Map<String, dynamic>> phonePayloads =
        <String, Map<String, dynamic>>{};
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout();
      },
      prepare: _openProgramEditorFromHarness,
      ready: (String language) =>
          find.byKey(const Key('coach_program_draft_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_draft_screen')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        phonePayloads[language] = await _editProgramDraftAcrossPhoneActions(
          tester,
          fake: phoneFake,
          language: language,
          phone: true,
        );
        final List<dynamic> editedWeeks =
            phonePayloads[language]!['weeks'] as List<dynamic>;
        expect(editedWeeks, hasLength(3));
        expect((editedWeeks[0] as Map)['week_name'], 'Week 2');
        expect(
          (editedWeeks[1] as Map)['week_name'],
          CoachCopy(language).weekNameNumber(3),
        );
        expect(
          (editedWeeks[2] as Map)['week_name'],
          CoachCopy(language).weekNameNumber(3),
        );
        final Map<String, dynamic> editedDay = Map<String, dynamic>.from(
            ((editedWeeks[0] as Map)['days'] as List).first as Map);
        expect(editedDay['day_name'], 'Lower 2');
        expect(editedDay['cardio'], <String, dynamic>{
          'machine': 'bike', 'minutes': 20, 'minutes_max': null,
          'speed_kmh': null, 'incline_pct': null, 'level': null,
          'watts': null, 'distance_m': null,
        });
        final List<dynamic> editedDays =
            (editedWeeks[0] as Map)['days'] as List<dynamic>;
        expect(editedDays, hasLength(2));
        expect((editedDays[1] as Map)['day_name'], 'Accessory');
        final Map<String, dynamic> editedWarmup = Map<String, dynamic>.from(
            (editedDay['warmup_exercises'] as List).first as Map);
        expect(editedWarmup['exercise_name'], 'Prep mobility');
        expect(editedWarmup['sets'], 3);
        expect(editedWarmup['notes'], 'Slow reps');
        final List<dynamic> editedExercises =
            editedDay['exercises'] as List<dynamic>;
        expect((editedExercises.first as Map)['exercise_name'], 'Bench Press');
        expect((editedExercises.last as Map)['exercise_name'], 'Row 1');
        expect((editedExercises.first as Map)['warmup_sets'], 2);
        expect(tester.takeException(), isNull);
      },
    );

    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      final FakeMayosApi desktopFake = _coachFake()
        ..displayLanguage = language
        ..programDraft = _programDraftForPhoneLayout();
      await _openProgramEditor(tester, desktopFake, logicalWidth: 1440);
      final Map<String, dynamic> desktopPayload =
          await _editProgramDraftAcrossPhoneActions(
        tester,
        fake: desktopFake,
        language: language,
        phone: false,
      );
      expect(jsonEncode(phonePayloads[language]), jsonEncode(desktopPayload));
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('phone saves a Program draft as a template in both languages',
      (tester) async {
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForTemplatePhoneLayout();
      },
      prepare: (WidgetTester tester, String language) async {
        await _openProgramEditorFromHarness(tester, language);
        await tester.tap(
          find.byKey(const Key('program_draft_save_as_template')),
        );
      },
      ready: (String language) =>
          find.byKey(const Key('program_template_save_sheet')),
      pageScrollable: (String language) => find.descendant(
        of: find.byType(BottomSheet).last,
        matching: find.byWidgetPredicate(
          (Widget widget) =>
              widget is Scrollable && widget.axisDirection == AxisDirection.down,
        ),
      ).first,
      allowedInnerStrips: (String language) => find.descendant(
        of: find.byKey(const Key('program_template_save_sheet')),
        matching: find.byType(TextField),
      ),
      assertions: (WidgetTester tester, String language) async {
        await tester.enterText(
          find.byKey(const Key('program_template_save_name')),
          'Phone template',
        );
        await tester.tap(
          find.byKey(const Key('program_template_save_confirm')),
        );
        for (int attempt = 0;
            attempt < 40 && phoneFake.programTemplateSaveRequests == 0;
            attempt++) {
          await tester.pump(const Duration(milliseconds: 100));
        }
        expect(phoneFake.programTemplateSaveRequests, 1);
        expect(phoneFake.lastProgramTemplateSaveBody?['name'], 'Phone template');
        final List<dynamic> notes =
            phoneFake.lastProgramTemplateSaveBody?['notes'] as List<dynamic>;
        expect(notes, hasLength(3));
        expect((notes[0] as Map)['field'], 'program_instructions');
        expect((notes[0] as Map)['value'], 'Keep a steady pace.');
        expect((notes[1] as Map)['field'], 'day_cardio');
        expect((notes[1] as Map)['value'], 'Walk for ten minutes.');
        expect((notes[2] as Map)['field'], 'exercise_notes');
        expect((notes[2] as Map)['value'], 'Pause at the bottom.');
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('phone exercise picker selects a Coach exercise in both languages',
      (tester) async {
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout()
          ..coachExerciseRows.add(<String, dynamic>{
            'id': 'coach:your-exercise',
            'name': fake.displayLanguage == 'ar' ? 'ضغط الصدر' : 'Your Own Press',
            'body_part': 'Chest',
            'equipment': 'Barbell',
            'equipment_category': 'Free Weights',
            'load_type': null,
            'note': null,
            'video_url': null,
            'image_path': null,
            'gif_path': null,
            'primary_muscle': null,
            'primary_action': null,
            'secondary_actions': <String>[],
            'is_coach_exercise': true,
          });
      },
      prepare: (WidgetTester tester, String language) async {
        await _openProgramEditorFromHarness(tester, language);
        final Finder menu =
            find.byKey(const Key('program_draft_exercise_menu_0_0'));
        await _ensureDraftVisible(tester, menu);
        await tester.tap(menu);
        await tester.pumpAndSettle();
        await tester.tap(
          find.byKey(const Key('program_draft_exercise_swap_0_0')),
        );
        await _pumpUntilFound(
            tester, find.byKey(const Key('coach_exercise_picker_phone')));
        final String exerciseName =
            language == 'ar' ? 'ضغط الصدر' : 'Your Own Press';
        await tester.enterText(find.byType(TextField).last, exerciseName);
        await tester.tap(find.byKey(const Key('coach_exercise_search')));
        await _pumpUntilFound(tester, find.text(exerciseName));
        await _pumpUntilFound(
          tester,
          find.text(language == 'ar' ? 'تمرينك' : 'Your exercise'),
        );
      },
      ready: (String language) =>
          find.byKey(const Key('coach_exercise_picker_phone')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_exercise_picker_phone')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        final String exerciseName =
            language == 'ar' ? 'ضغط الصدر' : 'Your Own Press';
        expect(find.text(exerciseName), findsWidgets);
        expect(find.text(language == 'ar' ? 'تمرينك' : 'Your exercise'),
            findsOneWidget);
        await tester.tap(find.text(exerciseName).last);
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('coach_exercise_picker_phone')),
            findsNothing);
        await tester.tap(find.byKey(const Key('program_draft_save')));
        await _pumpUntilFound(
          tester,
          find.text(language == 'ar' ? 'تم حفظ المسودة.' : 'Draft saved.'),
        );
        final List<dynamic> savedDays =
            phoneFake.programDraft!['days'] as List<dynamic>;
        final List<dynamic> savedExercises =
            (savedDays.first as Map<String, dynamic>)['exercises'] as List<dynamic>;
        expect((savedExercises.first as Map<String, dynamic>)['exercise_id'],
            'coach:your-exercise');
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('phone Swap and Insert keep the draft payload equal to desktop',
      (tester) async {
    final Map<String, Map<String, dynamic>> phonePayloads =
        <String, Map<String, dynamic>>{};
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout();
      },
      prepare: _openProgramEditorFromHarness,
      ready: (String language) =>
          find.byKey(const Key('coach_program_draft_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_draft_screen')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        phonePayloads[language] = await _swapAndInsertDraftExercises(
          tester,
          fake: phoneFake,
          language: language,
          phone: true,
        );
        final List<dynamic> weeks =
            phonePayloads[language]!['weeks'] as List<dynamic>;
        final Map<String, dynamic> week =
            Map<String, dynamic>.from(weeks.first as Map);
        final List<dynamic> days = week['days'] as List<dynamic>;
        final Map<String, dynamic> day =
            Map<String, dynamic>.from(days.first as Map);
        final List<dynamic> exercises = day['exercises'] as List<dynamic>;
        expect(
          exercises.map((dynamic entry) => (entry as Map)['exercise_id']),
          <String>['machine_row', 'bicep_curl', 'row-1'],
        );
        final Map<String, dynamic> swapped =
            Map<String, dynamic>.from(exercises.first as Map);
        expect(swapped['target_sets'], 4);
        expect(swapped['target_reps_min'], 6);
        expect(swapped['target_reps_max'], 8);
        expect(swapped['target_rir'], 2.0);
        expect(swapped['warmup_sets'], 1);
        expect(swapped['rest_seconds'], 120);
        expect(swapped['tempo'], '2-0-2');
        expect(swapped['notes'], 'Brace');
        expect(tester.takeException(), isNull);
      },
    );

    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      final FakeMayosApi desktopFake = createCoachFake(language: language)
        ..assignments.add(<String, dynamic>{
          'assignment_id': 'assignment-1',
          'player_username': 'bob',
          'started_at': '2026-09-24T10:00:00Z',
          'status': 'active',
        })
        ..programDraft = _programDraftForPhoneLayout();
      await pumpCoachApp(
        tester,
        desktopFake,
        logicalSize: const Size(1440, 960),
        language: language,
      );
      await _openProgramEditorFromHarness(tester, language);
      final Map<String, dynamic> desktopPayload =
          await _swapAndInsertDraftExercises(
        tester,
        fake: desktopFake,
        language: language,
        phone: false,
      );
      expect(jsonEncode(desktopPayload), jsonEncode(phonePayloads[language]));
    }
  });

  testWidgets('program draft keeps the expanded editor at desktop width',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = _programDraftForEditorTest();
    await _openProgramEditor(tester, fake, logicalWidth: 1280);
    expect(find.byKey(const Key('program_draft_exercise_card_0_0')),
        findsNothing);
    expect(find.byKey(const Key('program_draft_sets_0_0')), findsOneWidget);
    expect(find.byKey(const Key('program_draft_notes_0_0')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('desktop exercise menu matches the master actions',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = _programDraftForEditorTest();
    await _openProgramEditor(tester, fake, logicalWidth: 1440);
    final Finder menu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, menu);
    await tester.tap(menu);
    await _pumpUntilFound(tester, find.text('Delete'));

    expect(
      find.byWidgetPredicate((Widget widget) => widget is PopupMenuItem),
      findsNWidgets(5),
    );
    expect(find.text('Swap exercise'), findsOneWidget);
    expect(find.text('Insert exercise above'), findsOneWidget);
    expect(find.text('Insert exercise below'), findsOneWidget);
    expect(find.text('Duplicate'), findsOneWidget);
    expect(find.text('Delete'), findsOneWidget);
    expect(find.text('Move up'), findsNothing);
    expect(find.text('Move down'), findsNothing);
  });

  testWidgets('phone publish confirms and publishes in English and Arabic',
      (tester) async {
    late FakeMayosApi phoneFake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        phoneFake = fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout();
      },
      prepare: _openProgramEditorFromHarness,
      ready: (String language) =>
          find.byKey(const Key('coach_program_draft_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_draft_screen')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        final FakeMayosApi fake = phoneFake;
        final Finder publish = find.byKey(const Key('program_draft_publish'));
        await tester.ensureVisible(publish);
        await tester.tap(publish);
        final Finder confirm =
            find.byKey(const Key('program_publish_confirm'));
        await _pumpUntilFound(tester, confirm);
        expect(tester.takeException(), isNull);
        await tester.tap(confirm);
        for (int attempt = 0;
            attempt < 40 && fake.programVersion != 1;
            attempt++) {
          await tester.pump(const Duration(milliseconds: 100));
        }
        expect(fake.programVersion, 1);
        expect(fake.programDraft, isNull);
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('phone exercise server errors appear on the card and in its sheet',
      (tester) async {
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        fake
          ..assignments.add(<String, dynamic>{
            'assignment_id': 'assignment-1',
            'player_username': 'bob',
            'started_at': '2026-09-24T10:00:00Z',
            'status': 'active',
          })
          ..programDraft = _programDraftForPhoneLayout()
          ..programDraftPublishError = <String, dynamic>{
            'errors': <Map<String, dynamic>>[
              <String, dynamic>{
                'code': 'invalid_reps',
                'message': 'Invalid reps',
                'location': <String, dynamic>{
                  'day_index': 0,
                  'exercise_index': 0,
                  'field': 'target_reps_min',
                },
              },
            ],
          };
      },
      prepare: _openProgramEditorFromHarness,
      ready: (String language) =>
          find.byKey(const Key('coach_program_draft_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_program_draft_screen')),
        matching: find.byType(Scrollable),
      ).first,
      allowedInnerStrips: (String language) => find.byType(TextField),
      assertions: (WidgetTester tester, String language) async {
        final CoachCopy copy = CoachCopy(language);
        final Finder publish = find.byKey(const Key('program_draft_publish'));
        await _ensureDraftVisible(tester, publish);
        await tester.tap(publish);
        final Finder confirm =
            find.byKey(const Key('program_publish_confirm'));
        await _pumpUntilFound(tester, confirm);
        await tester.tap(confirm);
        final String message = copy.programDraftValidationMessage('invalid_reps');
        await _pumpUntilFound(tester, find.text(message));
        expect(find.byIcon(Icons.error_outline), findsOneWidget);
        expect(find.text(message), findsOneWidget);

        await _scrollDraftToTop(tester);
        final Finder exerciseCard =
            find.byKey(const Key('program_draft_exercise_card_0_0'));
        await _ensureDraftVisible(tester, exerciseCard);
        await tester.tap(exerciseCard);
        await _pumpUntilFound(
            tester, find.byKey(const Key('program_draft_exercise_save')));
        expect(find.text(message), findsNWidgets(3));
        expect(
          find.byKey(const Key('program_draft_reps_0_0')),
          findsOneWidget,
        );
        await tester.enterText(
            find.byKey(const Key('program_draft_reps_0_0')), '7-9');
        await tester.pumpAndSettle();
        expect(find.text(message), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('coach editor duplicates a week with its full prescription',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Block',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': 'Program notes',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Lower',
            'day_order': 1,
            'week_order': 1,
            'warmup_exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_name': 'Bodyweight squat',
                'sets': 2,
                'reps': 10,
                'rest_seconds': 30,
                'notes': 'Warm up slowly',
              },
            ],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'sq',
                'exercise_name': 'Squat',
                'warmup_sets': 2,
                'target_sets': 4,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2.0,
                'rest_seconds': 150,
                'tempo': '3-1-1',
                'notes': 'Brace before each rep',
              },
            ],
            'cardio': 'Steady cardio · 20 minutes',
          },
        ],
        'weeks': <Map<String, dynamic>>[
          <String, dynamic>{
            'week_name': 'Week 1',
            'week_order': 1,
            'days': <Map<String, dynamic>>[
              <String, dynamic>{
                'day_name': 'Lower',
                'day_order': 1,
                'week_order': 1,
                'warmup_exercises': <Map<String, dynamic>>[
                  <String, dynamic>{
                    'exercise_name': 'Bodyweight squat',
                    'sets': 2,
                    'reps': 10,
                    'rest_seconds': 30,
                    'notes': 'Warm up slowly',
                  },
                ],
                'exercises': <Map<String, dynamic>>[
                  <String, dynamic>{
                    'exercise_id': 'sq',
                    'exercise_name': 'Squat',
                    'warmup_sets': 2,
                    'target_sets': 4,
                    'target_reps_min': 6,
                    'target_reps_max': 8,
                    'target_rir': 2.0,
                    'rest_seconds': 150,
                    'tempo': '3-1-1',
                    'notes': 'Brace before each rep',
                  },
                ],
                'cardio': 'Steady cardio · 20 minutes',
              },
            ],
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    final Finder duplicate =
        find.byKey(const Key('program_draft_duplicate_week'));
    await _ensureDraftVisible(tester, duplicate);
    await tester.tap(duplicate);
    await tester.pump();

    final Finder save = find.byKey(const Key('program_draft_save'));
    await _ensureDraftVisible(tester, save);
    expect(save.hitTestable(), findsOneWidget);
    await tester.tap(save);
    await _pumpUntilFound(tester, find.text(CoachCopy('en').draftSaved));

    final List<dynamic> weeks = fake.programDraft!['weeks'] as List<dynamic>;
    final Map<String, dynamic> copiedWeek =
        Map<String, dynamic>.from(weeks[1] as Map);
    expect(copiedWeek['week_name'], 'Week 1');
    expect(copiedWeek['week_order'], 2);
    final Map<String, dynamic> copiedDay =
        Map<String, dynamic>.from((copiedWeek['days'] as List).single as Map);
    expect(copiedDay['day_name'], 'Lower');
    expect(copiedDay['day_order'], 1);
    expect(copiedDay['week_order'], 2);
    expect(copiedDay['cardio'], 'Steady cardio · 20 minutes');
    final Map<String, dynamic> warmup = Map<String, dynamic>.from(
        (copiedDay['warmup_exercises'] as List).single as Map);
    expect(warmup['exercise_name'], 'Bodyweight squat');
    expect(warmup['sets'], 2);
    expect(warmup['reps'], 10);
    expect(warmup['rest_seconds'], 30);
    expect(warmup['notes'], 'Warm up slowly');
    final Map<String, dynamic> exercise = Map<String, dynamic>.from(
        (copiedDay['exercises'] as List).single as Map);
    expect(exercise['exercise_id'], 'sq');
    expect(exercise['target_sets'], 4);
    expect(exercise['target_reps_min'], 6);
    expect(exercise['target_reps_max'], 8);
    expect(exercise['target_rir'], 2.0);
    expect(exercise['warmup_sets'], 2);
    expect(exercise['rest_seconds'], 150);
    expect(exercise['tempo'], '3-1-1');
    expect(exercise['notes'], 'Brace before each rep');
  });

  testWidgets('coach editor adds, renames, reorders, and removes weeks',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramEditor(tester, fake);

    expect(find.byKey(const Key('program_draft_week_tab_1')), findsNothing);
    expect(find.byKey(const Key('program_draft_week_name')), findsNothing);
    final Finder addWeek = find.byKey(const Key('program_draft_add_week'));
    await tester.ensureVisible(addWeek);
    await _ensureDraftVisible(tester, addWeek);
    expect(addWeek.hitTestable(), findsOneWidget);
    await tester.tap(addWeek);
    await tester.pump();

    expect(find.byKey(const Key('program_draft_week_tab_1')), findsOneWidget);
    expect(find.byKey(const Key('program_draft_week_tab_2')), findsOneWidget);
    final Finder weekName = find.byKey(const Key('program_draft_week_name'));
    await tester.ensureVisible(weekName);
    await _ensureDraftVisible(tester, weekName);
    await tester.enterText(weekName, 'Build');
    await tester.pump();
    final Finder moveWeekUp = find.byKey(const Key('program_draft_week_up'));
    await _ensureDraftVisible(tester, moveWeekUp);
    expect(moveWeekUp.hitTestable(), findsOneWidget);
    await tester.tap(moveWeekUp);
    await tester.pump();
    expect(tester.widget<TextField>(weekName).controller?.text, 'Build');
    final Text firstWeekTab = tester.widget<Text>(
      find.descendant(
        of: find.byKey(const Key('program_draft_week_tab_1')),
        matching: find.byType(Text),
      ),
    );
    expect(firstWeekTab.data, '1 · Build');

    final Finder removeWeek = find.byKey(const Key('program_draft_week_remove'));
    await _ensureDraftVisible(tester, removeWeek);
    expect(removeWeek.hitTestable(), findsOneWidget);
    await tester.tap(removeWeek);
    await tester.pump();
    expect(find.byKey(const Key('program_draft_week_tab_1')), findsNothing);
    expect(find.byKey(const Key('program_draft_week_name')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('coach picker sends Equipment category and Load type filters',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramEditor(tester, fake);
    await tester.tap(find.byKey(const Key('program_draft_add_day')));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_add_exercise_0')),
    );
    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));

    await tester.tap(
      find.byKey(const Key('exercise_equipment_category_filter')),
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const Key('equipment_category_option_Machine')),
    );
    await tester.tap(
      find.byKey(const Key('exercise_equipment_category_done')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('exercise_load_type_filter')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('load_type_option_selectorized')));
    await tester.tap(find.byKey(const Key('exercise_load_type_done')));
    await _pumpUntilFound(tester, find.text('Machine Row'));

    final request = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(request.query['equipment_category'], <String>['Machine']);
    expect(request.query['load_type'], <String>['selectorized']);
  });

  testWidgets('coach picker sends the replaced exercise id only for Swap',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Custom program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'target_sets': 3,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_swap_0_0')),
    );
    await tester.tap(find.byKey(const Key('program_draft_exercise_swap_0_0')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.enterText(find.byType(TextField).last, 'Machine Row');
    await tester.tap(find.byKey(const Key('coach_exercise_search')));
    await _pumpUntilFound(
      tester,
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Machine Row'),
      ),
    );
    final swapRequest = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(swapRequest.query['replacing_exercise_id'], 'bench_press');
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Cancel'),
      ),
    );
    await tester.pumpAndSettle();

    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.enterText(find.byType(TextField).last, 'Bench Press');
    await tester.tap(find.byKey(const Key('coach_exercise_search')));
    await _pumpUntilFound(
      tester,
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Bench Press'),
      ),
    );
    final addRequest = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(addRequest.query.containsKey('replacing_exercise_id'), isFalse);
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Cancel'),
      ),
    );
    await tester.pumpAndSettle();

    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.enterText(find.byType(TextField).last, 'Machine Row');
    await tester.tap(find.byKey(const Key('coach_exercise_search')));
    await _pumpUntilFound(
      tester,
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Machine Row'),
      ),
    );
    final insertRequest = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(insertRequest.query.containsKey('replacing_exercise_id'), isFalse);
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Cancel'),
      ),
    );
    await tester.pumpAndSettle();
  });

  testWidgets('coach player page shows automatic program and pending draft',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(
        provenance: 'automatic',
        hasDraft: true,
      );
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Generated automatically'));

    expect(find.text('Draft pending'), findsOneWidget);
    expect(find.byKey(const Key('coach_program_edit_active')), findsOneWidget);
    expect(find.text('v7'), findsOneWidget);
    expect(find.text('Active'), findsOneWidget);
    expect(find.text('Active since 2026-10-04'), findsOneWidget);
    expect(find.text('Squat'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('coach_program_stat_working_sets')),
        matching: find.text('4'),
      ),
      findsOneWidget,
    );
    expect(find.text('6 – 8'), findsOneWidget);
    expect(find.text('≥ 2'), findsOneWidget);
    expect(find.text('rest 150s'), findsOneWidget);
    expect(find.text('Equipment'), findsOneWidget);
    expect(find.text('Sets'), findsOneWidget);
    expect(find.text('Reps'), findsOneWidget);
    expect(find.text('RIR'), findsOneWidget);
    expect(find.text('Rest'), findsOneWidget);
    expect(find.text('Tempo: 3-1-1 · Notes: Brace before each rep.'),
        findsOneWidget);

    await tester.tap(find.text('History').first);
    await _pumpUntilFound(tester, find.text('Coaching since'));
    expect(find.byKey(const Key('coach_program_edit_active')), findsNothing);
    expect(find.text('v7'), findsNothing);
    expect(find.text('Generated automatically'), findsNothing);
    expect(find.text('Active since 2026-10-04'), findsNothing);
  });

  testWidgets('coach active program view shows compact grouped prescription', (tester) async {
    final Map<String, dynamic> active = _coachActiveProgram(provenance: 'automatic');
    final Map<String, dynamic> program = active['program'] as Map<String, dynamic>;
    final Map<String, dynamic> day = (program['days'] as List<Map<String, dynamic>>).first;
    final Map<String, dynamic> exercise =
        (day['exercises'] as List<Map<String, dynamic>>).first;
    exercise
      ..['target_sets'] = 1
      ..['target_reps_min'] = 3
      ..['target_reps_max'] = 3
      ..['target_rpe'] = 9
      ..['set_groups'] = <Map<String, dynamic>>[
        <String, dynamic>{'sets': 1, 'reps_min': 3, 'reps_max': 3, 'target_rir': 1},
        <String, dynamic>{
          'sets': 3,
          'reps_min': 5,
          'reps_max': 5,
          'target_rir': 2,
          'load': <String, dynamic>{'kind': 'pct_of_first_group', 'value': 90},
        },
      ];
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);

    expect(find.textContaining('1 × 3 @ RIR 1 · 3 × 5 @ RIR 2 · −10%'), findsOneWidget);
    expect(find.byKey(const Key('coach_program_stat_working_sets')), findsOneWidget);
  });

  group('Program table', () {
    // Loading a font sends a "fonts changed" notice that schedules one more
    // frame. Loading it here, outside the test body, lets the test's first
    // pump run that frame instead of leaving it pending at the end (#821).
    setUpAll(loadInterTestFont);

    testWidgets(
        'fills its desktop width and widens Action and Sets',
        (tester) async {
      final Map<String, dynamic> activeProgram =
          _coachActiveProgram(provenance: 'automatic');
      final Map<String, dynamic> program =
          activeProgram['program'] as Map<String, dynamic>;
      final List<Map<String, dynamic>> days =
          program['days'] as List<Map<String, dynamic>>;
      final List<Map<String, dynamic>> exercises =
          days.first['exercises'] as List<Map<String, dynamic>>;
      exercises.first['primary_action'] = 'Shoulder Horizontal Adduction';
      final FakeMayosApi fake = _coachFake()..coachActiveProgram = activeProgram;
      await _pumpApp(tester, fake, logicalWidth: 1440);
      await _pumpUntilFound(tester, find.text('Active assignments'));
      await tester.tap(find.text('bob').first);
      await _openProgramSegment(tester);

      for (final double width in <double>[1440, 1920]) {
        tester.view.physicalSize = Size(width * 2, 2400);
        tester.view.devicePixelRatio = 2;
        await tester.pump(const Duration(milliseconds: 100));
        final Finder frame = find.byType(CoachExerciseTableFrame).first;
        final Finder parentColumn = find
            .ancestor(
              of: frame,
              matching: find.byType(Column),
            )
            .first;
        final Rect frameRect = tester.getRect(frame);
        final Rect parentRect = tester.getRect(parentColumn);
        expect(frameRect.right, closeTo(parentRect.right, 1));
        final Finder actionValue = find.descendant(
          of: frame,
          matching: find.text('Shoulder Horizontal Adduction'),
        );
        expect(actionValue, findsOneWidget);
        final RenderParagraph actionParagraph =
            tester.renderObject<RenderParagraph>(actionValue);
        final Text actionLabel = tester.widget<Text>(actionValue);
        final double actionLineHeight =
            actionLabel.style!.fontSize! * actionLabel.style!.height!;
        expect(
          actionParagraph.textSize.height,
          closeTo(actionLineHeight, 0.5),
        );

        final Finder header = find
            .descendant(
              of: frame,
              matching: find.byType(MayosTableHeader),
            )
            .first;
        double headerWidth(String label) => tester
            .getSize(
              find.descendant(of: header, matching: find.text(label)),
            )
            .width;
        final double expectedExerciseWidth = frameRect.width -
            40 -
            230 -
            125 -
            115 -
            95 -
            80 -
            80 -
            (MayosSpacing.xs * 2 + 2);
        // The base widths fit the 1440 detail pane, so the table fills it and
        // Exercise still gets the remaining width.
        expect(expectedExerciseWidth, greaterThan(105));
        expect(headerWidth('Exercise'), closeTo(expectedExerciseWidth, 3));
        expect(headerWidth('Action'), 230);
        expect(headerWidth('Equipment'), 125);
        expect(headerWidth('Sets'), 115);
        expect(headerWidth('Reps'), 95);
        expect(headerWidth('RIR'), 80);
        expect(headerWidth('Rest'), 80);
        expect(tester.takeException(), isNull);
      }
    });
  });

  testWidgets('program table enriches muscle, action, and equipment labels',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    final Map<String, dynamic> program =
        active['program'] as Map<String, dynamic>;
    final List<Map<String, dynamic>> days =
        program['days'] as List<Map<String, dynamic>>;
    days.first['exercises'] = <Map<String, dynamic>>[
      _programExerciseRow(
        'machine-pin',
        'Pin Machine',
        metadata: <String, dynamic>{
          'equipment': 'leverage machine',
          'equipment_category': 'Machine',
          'load_type': 'selectorized',
          'primary_muscle': 'Chest',
          'primary_action': 'Knee Extension',
        },
      ),
      _programExerciseRow(
        'machine-plate',
        'Plate Machine',
        metadata: <String, dynamic>{
          'equipment': 'smith machine',
          'equipment_category': 'Machine',
          'load_type': 'plate_loaded',
        },
      ),
      _programExerciseRow(
        'machine-unknown',
        'Unknown Machine',
        metadata: <String, dynamic>{
          'equipment': 'sled machine',
          'equipment_category': 'Machine',
          'load_type': 'unknown',
        },
      ),
      _programExerciseRow(
        'dumbbell',
        'Dumbbell Lift',
        metadata: <String, dynamic>{
          'equipment': 'dumbbell',
          'equipment_category': 'Free weight',
        },
      ),
      _programExerciseRow(
        'barbell',
        'Barbell Lift',
        metadata: <String, dynamic>{
          'equipment': 'barbell',
          'equipment_category': 'Free weight',
        },
      ),
      _programExerciseRow(
        'cable',
        'Cable Lift',
        metadata: <String, dynamic>{
          'equipment': 'cable',
          'equipment_category': 'Cable',
        },
      ),
      _programExerciseRow(
        'bodyweight',
        'Bodyweight Lift',
        metadata: <String, dynamic>{
          'equipment': 'body weight',
          'equipment_category': 'Bodyweight',
        },
      ),
      _programExerciseRow(
        'band',
        'Band Lift',
        metadata: <String, dynamic>{
          'equipment': 'band',
          'equipment_category': 'Band',
        },
      ),
    ];
    days.add(<String, dynamic>{
      'day_name': 'Lower B',
      'day_order': 2,
      'exercises': <Map<String, dynamic>>[
        _programExerciseRow(
          'other',
          'Other Lift',
          metadata: <String, dynamic>{
            'equipment': 'unknown tool',
            'equipment_category': 'Other',
          },
        ),
        _programExerciseRow(
          'coach:1',
          'Coach Lift',
          metadata: <String, dynamic>{
            'is_coach_exercise': true,
            'coach_equipment': 'Kettlebell',
            'body_part': 'Glutes',
          },
        ),
        _programExerciseRow(
          'older',
          'Older Response',
          metadata: <String, dynamic>{'equipment': 'ez barbell'},
        ),
        _programExerciseRow('unknown', 'Unknown Exercise'),
      ],
    });
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Pin Machine'));

    expect(find.text('Chest'), findsOneWidget);
    expect(find.textContaining('Knee Extension'), findsOneWidget);
    expect(find.text('Pin-loaded'), findsOneWidget);
    expect(find.text('Plate-loaded'), findsOneWidget);
    expect(find.text('Machine'), findsOneWidget);
    expect(find.text('Dumbbell'), findsOneWidget);
    expect(find.text('Barbell'), findsOneWidget);
    expect(find.text('Cable'), findsOneWidget);
    expect(find.text('Bodyweight'), findsOneWidget);
    expect(find.text('Band'), findsOneWidget);
    expect(find.text('Exercise'), findsOneWidget);
    expect(find.text('Action'), findsOneWidget);
    expect(find.text('Equipment'), findsOneWidget);
    expect(
      tester.getRect(find.text('Action')).left,
      greaterThan(tester.getRect(find.text('Exercise')).left),
    );
    expect(
      tester.getRect(find.text('Equipment')).left,
      greaterThan(tester.getRect(find.text('Action')).left),
    );

    await tester.tap(find.text('Lower B').first);
    await tester.pumpAndSettle();
    expect(find.text('Other'), findsOneWidget);
    expect(find.text('Kettlebell'), findsOneWidget);
    expect(find.text('Glutes'), findsOneWidget);
    expect(find.text('ez barbell'), findsOneWidget);
    for (final String exerciseName in <String>[
      'Coach Lift',
      'Unknown Exercise',
    ]) {
      final Finder row = find.ancestor(
        of: find.text(exerciseName),
        matching: find.byType(MayosTableRow),
      );
      final Finder actionCell = find.descendant(
        of: row,
        matching: find.byType(CoachExerciseActionCell),
      );
      expect(row, findsOneWidget);
      expect(actionCell, findsOneWidget);
      expect(
        find.descendant(of: actionCell, matching: find.text('—')),
        findsOneWidget,
      );
    }
  });

  testWidgets('program hides the muscle line when metadata is absent',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Squat'));

    expect(find.text('Chest'), findsNothing);
    expect(find.text('Quads'), findsNothing);
  });

  testWidgets('coach player page labels current coach program and player edit',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(
        provenance: 'coach',
        editedByPlayer: true,
      );
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Published by you'));

    expect(find.text('Edited by the player'), findsOneWidget);
    expect(find.text('Draft pending'), findsNothing);
  });

  testWidgets('program header counts rows and day tabs switch exercises',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'coach', hasDraft: true);
    final Map<String, dynamic> program =
        active['program'] as Map<String, dynamic>;
    final List<Map<String, dynamic>> days =
        program['days'] as List<Map<String, dynamic>>;
    (days.first['exercises'] as List<Map<String, dynamic>>).first
      ..['warmup_sets'] = 1
      ..['image_path'] = null;
    days.add(<String, dynamic>{
      'day_name': 'Lower B',
      'day_order': 2,
      'exercises': <Map<String, dynamic>>[
        <String, dynamic>{
          'exercise_id': 'deadlift',
          'exercise_name': 'Deadlift',
          'target_sets': 3,
          'target_reps_min': 5,
          'target_reps_max': 7,
          'target_rpe': 9,
          'equipment': 'Barbell',
        },
      ],
    });
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Full A'));

    expect(
      find.descendant(
        of: find.byKey(const Key('coach_program_stat_training_days')),
        matching: find.text('2'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('coach_program_stat_total_exercises')),
        matching: find.text('2'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('coach_program_stat_working_sets')),
        matching: find.text('7'),
      ),
      findsOneWidget,
    );
    expect(find.text('Training days'), findsOneWidget);
    expect(find.text('Total exercises'), findsOneWidget);
    expect(find.text('Working sets'), findsOneWidget);
    expect(
        find.byKey(const Key('coach_program_pending_draft')), findsOneWidget);
    expect(find.text('4 (+1 warm-up)'), findsOneWidget);
    expect(find.bySemanticsLabel('No picture'), findsOneWidget);
    expect(find.text('Equipment'), findsOneWidget);
    expect(find.text('#'), findsOneWidget);
    expect(find.text('Exercise'), findsOneWidget);
    expect(find.text('Sets'), findsOneWidget);
    expect(find.text('Reps'), findsOneWidget);
    expect(find.text('RIR'), findsOneWidget);
    expect(find.text('Rest'), findsOneWidget);
    expect(find.text('1 exercise • 4 working sets'), findsOneWidget);
    expect(
      find.byKey(const Key('coach_program_show_remaining')),
      findsNothing,
    );
    expect(find.text('Deadlift'), findsNothing);

    await tester.tap(find.text('Lower B').first);
    await tester.pumpAndSettle();
    expect(find.text('Deadlift'), findsOneWidget);
    expect(find.text('Barbell'), findsOneWidget);
    expect(find.text('rest 120s'), findsOneWidget);
    expect(find.text('Full A'), findsOneWidget);
  });

  testWidgets('long program day expands the remaining exercise rows',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    final List<Map<String, dynamic>> exercises =
        (active['program'] as Map<String, dynamic>)['days']![0]['exercises']
            as List<Map<String, dynamic>>;
    for (int index = 1; index < 10; index++) {
      exercises.add(<String, dynamic>{
        'exercise_id': 'exercise-$index',
        'exercise_name': 'Exercise $index',
        'target_sets': 1,
        'target_reps_min': 8,
        'target_reps_max': 8,
        'target_rpe': 9,
      });
    }
    ((active['program'] as Map<String, dynamic>)['days']
            as List<Map<String, dynamic>>)
        .add(<String, dynamic>{
      'day_name': 'Short Day',
      'day_order': 2,
      'exercises': <Map<String, dynamic>>[],
    });
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Show remaining 2 exercises'));

    expect(find.text('Exercise 8'), findsNothing);
    await tester.tap(find.text('Show remaining 2 exercises'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('coach_program_show_remaining')), findsNothing);
    expect(find.text('Squat'), findsOneWidget);
    for (int index = 1; index < 10; index++) {
      expect(find.text('Exercise $index'), findsOneWidget);
    }
    expect(find.text('Exercise 8'), findsOneWidget);
    expect(find.text('Exercise 9'), findsOneWidget);
    await tester.tap(find.text('Short Day').first);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('coach_program_show_remaining')), findsNothing);
    await tester.tap(find.text('Full A').first);
    await tester.pumpAndSettle();
    expect(
      find.byKey(const Key('coach_program_show_remaining')),
      findsOneWidget,
    );
    expect(find.text('Exercise 8'), findsNothing);
  });

  testWidgets('program compact rows fit a 360dp phone', (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    final Map<String, dynamic> exercise =
        ((active['program'] as Map<String, dynamic>)['days'] as List<dynamic>)
            .first['exercises'][0] as Map<String, dynamic>;
    exercise['primary_muscle'] = 'Quads';
    final List<Map<String, dynamic>> exercises =
        ((active['program'] as Map<String, dynamic>)['days'] as List<dynamic>)
            .first['exercises'] as List<Map<String, dynamic>>;
    exercises.add(
      _programExerciseRow(
        'no-muscle',
        'No muscle',
        metadata: <String, dynamic>{
          'body_part': 'Ignored catalog body part',
          'primary_action': 'Knee Flexion',
        },
      ),
    );
    exercise['primary_action'] = 'Knee Extension';
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 360);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Squat'));

    expect(find.text('4 × 6 – 8 · RIR ≥ 2 · rest 150s · —'), findsOneWidget);
    expect(find.text('Quads'), findsOneWidget);
    expect(
      find.text(
        'Action: Knee Extension · Tempo: 3-1-1 · '
        'Notes: Brace before each rep.',
      ),
      findsOneWidget,
    );
    final Finder noMuscleCard = find.ancestor(
      of: find.text('No muscle'),
      matching: find.byType(MayosCard),
    ).first;
    expect(noMuscleCard, findsOneWidget);
    expect(
      find.descendant(of: noMuscleCard, matching: find.text('No muscle')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: noMuscleCard,
        matching: find.text('Ignored catalog body part'),
      ),
      findsNothing,
    );
    expect(find.text('Equipment'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('program desktop row hides the catalog body part',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    ((active['program'] as Map<String, dynamic>)['days'] as List<dynamic>)
        .first['exercises']
        .add(
      _programExerciseRow(
        'no-muscle',
        'No muscle',
        metadata: <String, dynamic>{
          'body_part': 'Ignored catalog body part',
          'primary_action': 'Knee Flexion',
        },
      ),
    );
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('No muscle'));

    final Finder noMuscleRow = find.ancestor(
      of: find.text('No muscle'),
      matching: find.byType(MayosTableRow),
    );
    expect(noMuscleRow, findsOneWidget);
    expect(
      find.descendant(of: noMuscleRow, matching: find.text('No muscle')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: noMuscleRow,
        matching: find.text('Ignored catalog body part'),
      ),
      findsNothing,
    );
  });

  testWidgets('failed program picture keeps the catalog thumbnail layout',
      (tester) async {
    final FakeMediaCatalog media = FakeMediaCatalog()..install();
    try {
      final Map<String, dynamic> active =
          _coachActiveProgram(provenance: 'automatic');
      final List<Map<String, dynamic>> exercises =
          (active['program'] as Map<String, dynamic>)['days']![0]['exercises']
              as List<Map<String, dynamic>>;
      exercises.first['image_path'] = 'images/program_failed.jpg';
      exercises.add(<String, dynamic>{
        'exercise_id': 'missing-image',
        'exercise_name': 'Press',
        'target_sets': 4,
        'target_reps_min': 6,
        'target_reps_max': 8,
        'target_rpe': 8.0,
        'tempo': '3-1-1',
        'notes': 'Brace before each rep.',
      });
      final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
      await _pumpApp(
        tester,
        fake,
        logicalWidth: 1440,
        providerOverrides: <Override>[
          offlineWorkoutDraftsEnabledProvider.overrideWithValue(false),
        ],
      );
      await _pumpUntilFound(tester, find.text('Active assignments'));
      await tester.ensureVisible(find.text('bob'));
      await tester.tap(find.text('bob'));
      await _openProgramSegment(tester);
      await _pumpUntilFound(tester, find.text('Squat'));
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 150)),
      );
      await tester.pump(const Duration(milliseconds: 100));

      final Finder thumbnails = find.byType(ExerciseCatalogThumbnail);
      final Finder rows = find.byType(MayosTableRow);
      expect(media.requestCount('images/program_failed.jpg'), 1);
      expect(
        find.byWidgetPredicate(
          (Widget widget) =>
              widget is Icon && widget.semanticLabel == 'Picture unavailable',
        ),
        findsOneWidget,
      );
      expect(tester.getSize(thumbnails.first), const Size(48, 48));
      expect(tester.getSize(thumbnails.last), const Size(48, 48));
      expect(
          tester.getSize(rows.first).height, tester.getSize(rows.last).height);
      expect(tester.takeException(), isNull);
    } finally {
      FakeMediaCatalog.uninstall();
    }
  });

  testWidgets('program header and day tabs mirror in Arabic', (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    (active['program'] as Map<String, dynamic>)['days'].add(<String, dynamic>{
      'day_name': 'Lower B',
      'day_order': 2,
      'exercises': <Map<String, dynamic>>[],
    });
    final FakeMayosApi fake = _coachFake()
      ..displayLanguage = 'ar'
      ..coachActiveProgram = active;
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await _pumpUntilFound(tester, find.text('أيام التدريب'));

    expect(find.text('نشط'), findsOneWidget);
    expect(find.text('إجمالي التمارين'), findsOneWidget);
    expect(find.text('مجموعات التدريب'), findsOneWidget);
    expect(
      Directionality.of(tester.element(find.text('Squat'))),
      TextDirection.rtl,
    );
    expect(
      tester.getRect(find.byKey(const Key('coach_program_day_tab_0'))).center.dx,
      greaterThan(
        tester.getRect(find.byKey(const Key('coach_program_day_tab_1')))
            .center
            .dx,
      ),
    );
    expect(
      tester.getRect(find.byIcon(Icons.fitness_center).first).center.dx,
      greaterThan(tester.getRect(find.text('Squat')).center.dx),
    );

    await tester.pumpWidget(const SizedBox.shrink());
    final Map<String, dynamic> desktopActive =
        _coachActiveProgram(provenance: 'automatic');
    ((desktopActive['program'] as Map<String, dynamic>)['days']
        as List<dynamic>).add(<String, dynamic>{
      'day_name': 'Lower B',
      'day_order': 2,
      'exercises': <Map<String, dynamic>>[],
    });
    final FakeMayosApi desktopFake = _coachFake()
      ..displayLanguage = 'ar'
      ..coachActiveProgram = desktopActive;
    await _pumpApp(tester, desktopFake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await _pumpUntilFound(tester, find.text('أيام التدريب'));
    expect(
      tester.getRect(find.text('Full A').first).center.dx,
      greaterThan(tester.getRect(find.text('Lower B').first).center.dx),
    );
  });

  testWidgets('program summary and table render with dark theme',
      (tester) async {
    tester.platformDispatcher.platformBrightnessTestValue = Brightness.dark;
    addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    final Map<String, dynamic> exercise =
        ((active['program'] as Map<String, dynamic>)['days'] as List<dynamic>)
            .first['exercises'][0] as Map<String, dynamic>;
    exercise
      ..['primary_muscle'] = 'Quads'
      ..['primary_action'] = 'Knee Extension'
      ..['equipment_category'] = 'Machine'
      ..['load_type'] = 'selectorized';
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Training days'));

    expect(
      Theme.of(tester.element(find.text('Training days'))).brightness,
      Brightness.dark,
    );
    expect(find.text('Squat'), findsOneWidget);
    expect(find.text('Quads'), findsOneWidget);
    expect(find.textContaining('Knee Extension'), findsOneWidget);
    expect(find.textContaining('Pin-loaded'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('coach player page shows an empty program state', (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('No active program.'));

    expect(find.text('No active program.'), findsOneWidget);
    expect(find.byKey(const Key('coach_program_edit_active')), findsNothing);
    expect(find.byKey(const Key('coach_program_approve_as_is')), findsNothing);
    expect(find.byKey(const Key('write_program_action')), findsOneWidget);
    expect(find.byKey(const Key('generate_draft_action')), findsOneWidget);
    expect(find.byKey(const Key('program_import_action')), findsOneWidget);
    expect(find.byKey(const Key('program_template_download_action')),
        findsOneWidget);
    expect(
      tester
          .widget<MayosButton>(
            find.byKey(const Key('generate_draft_action')),
          )
          .variant,
      MayosButtonVariant.primary,
    );
  });

  testWidgets('Program actions wrap naturally at desktop widths',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake, logicalWidth: 1440);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Program actions'));
    expect(find.text("Manage this Player's Training program"), findsOneWidget);
    expect(find.text('Import'), findsOneWidget);
    expect(find.text('Download template'), findsOneWidget);

    await _expectProgramActionsAtWidth(tester, 1440);
    await _expectProgramActionsAtWidth(tester, 1024);
  });

  testWidgets('Program action labels stay readable on a 360dp phone',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake, logicalWidth: 360);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Program actions'));

    // Every action label renders in full (no ellipsis) at 360dp.
    await _expectProgramActionsAtWidth(tester, 360);

    // The three active actions stack so a long label never shares one narrow row.
    final Rect approve = tester.getRect(
      find.byKey(const Key('coach_program_approve_as_is')),
    );
    final Rect save = tester.getRect(
      find.byKey(const Key('coach_program_save_as_template')),
    );
    expect(save.top, greaterThan(approve.top));
    expect(tester.takeException(), isNull);
  });

  testWidgets('Program action labels stay readable in Arabic on a 360dp phone',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..displayLanguage = 'ar'
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake, logicalWidth: 360);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await _pumpUntilFound(tester, find.text('إجراءات البرنامج'));

    await _expectProgramActionsAtWidth(
      tester,
      360,
      labels: _programActionLabelsAr,
    );
  });

  testWidgets('Approve is disabled without an active program version',
      (tester) async {
    final Map<String, dynamic> active =
        _coachActiveProgram(provenance: 'automatic');
    (active['program'] as Map<String, dynamic>)['version'] = null;
    final FakeMayosApi fake = _coachFake()..coachActiveProgram = active;
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    expect(
        find.byKey(const Key('coach_program_approve_confirm')), findsNothing);
    expect(fake.programApproveRequests, 0);

    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));
    expect(fake.programDraftCopyRequests, 1);
  });

  testWidgets('Edit and Approve are locked while the active program is copied',
      (tester) async {
    final Completer<void> copyResponse = Completer<void>();
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path.endsWith('/program-draft/copy-active')) {
        await copyResponse.future;
      }
    };
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('coach_program_edit_active')));

    final Finder editSpinner = find.descendant(
      of: find.byKey(const Key('coach_program_edit_active')),
      matching: find.byType(CircularProgressIndicator),
    );
    await _pumpUntilFound(tester, editSpinner);
    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    expect(
      fake.adapter.requests.where(
        (FakeRequest request) =>
            request.path.endsWith('/program-draft/copy-active'),
      ),
      hasLength(1),
    );
    expect(
      fake.adapter.requests.where(
        (FakeRequest request) => request.path.endsWith('/program/approve'),
      ),
      isEmpty,
    );

    copyResponse.complete();
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));
  });

  testWidgets('Approve and Edit are locked while approval is in progress',
      (tester) async {
    final Completer<void> approveResponse = Completer<void>();
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path.endsWith('/program/approve')) {
        await approveResponse.future;
      }
    };
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));
    await tester.tap(find.byKey(const Key('coach_program_approve_confirm')));

    final Finder approveSpinner = find.descendant(
      of: find.byKey(const Key('coach_program_approve_as_is')),
      matching: find.byType(CircularProgressIndicator),
    );
    await _pumpUntilFound(tester, approveSpinner);
    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    expect(
      fake.adapter.requests.where(
        (FakeRequest request) =>
            request.path.endsWith('/program-draft/copy-active'),
      ),
      isEmpty,
    );
    expect(
      fake.adapter.requests.where(
        (FakeRequest request) => request.path.endsWith('/program/approve'),
      ),
      hasLength(1),
    );

    approveResponse.complete();
    await _pumpUntilFound(tester, find.text('Published program version 8'));
  });

  testWidgets('Program actions are localized and mirror in Arabic',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..displayLanguage = 'ar'
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await _pumpUntilFound(tester, find.text('إجراءات البرنامج'));

    expect(find.text('إدارة البرنامج التدريبي لهذا اللاعب'), findsOneWidget);
    expect(find.text('استيراد'), findsOneWidget);
    expect(
      Directionality.of(tester.element(find.text('إجراءات البرنامج'))),
      TextDirection.rtl,
    );
    final Rect approveRect = tester.getRect(
      find.byKey(const Key('coach_program_approve_as_is')),
    );
    final Rect editRect = tester.getRect(
      find.byKey(const Key('coach_program_edit_active')),
    );
    expect(approveRect.bottom, lessThan(editRect.top));
    expect(tester.takeException(), isNull);
  });

  testWidgets('Program actions render with the dark theme', (tester) async {
    tester.platformDispatcher.platformBrightnessTestValue = Brightness.dark;
    addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.ensureVisible(find.text('bob'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(tester, find.text('Program actions'));

    expect(
      Theme.of(tester.element(find.text('Program actions'))).brightness,
      Brightness.dark,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('spreadsheet import reviews rows and opens the Program editor',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> firstRow = Map<String, dynamic>.from(
      (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
    )
      ..['week'] = 'Week 1'
      ..['week_order'] = 1
      ..['load'] = <String, dynamic>{
        'kind': 'pct_e1rm',
        'value': 75.0,
      };
    final Map<String, dynamic> secondRow = Map<String, dynamic>.from(firstRow)
      ..['source_row'] = 3
      ..['week'] = 'Week 2'
      ..['week_order'] = 2
      ..['day_name'] = 'Pull';
    fake.programImportResult.addAll(<String, dynamic>{
      'import_mode': 'template',
      'detected_weeks': <String>['Week 1', 'Week 2'],
      'selected_week': 'Week 1',
      'weeks_not_imported': <String>['Week 2'],
      'rows': <Map<String, dynamic>>[firstRow, secondRow],
    });
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(tester, find.text('Rows: 2 · valid: 2'));

    expect(find.textContaining('Push · 3 sets · 6-8 reps · RIR 2.0'),
        findsOneWidget);
    expect(find.textContaining('75% e1RM'), findsWidgets);
    expect(find.textContaining('75.0% e1RM'), findsNothing);
    expect(find.byKey(const Key('program_import_week_picker')), findsNothing);
    expect(find.text('Weeks to import: Week 1, Week 2.'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));

    expect(fake.programImportRequests, 1);
    expect(fake.programImportDraftRequests, hasLength(1));
    expect(fake.programDraft!['program_name'], 'plan');
    final List<dynamic> sentRows =
        fake.programImportDraftRequests.single['rows'] as List<dynamic>;
    expect(sentRows, hasLength(2));
    expect(sentRows.map((dynamic row) => row['week_order']), <int>[1, 2]);
  });

  testWidgets('spreadsheet import asks for a workbook tab before review',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programImportRequiresTabChoice = true;
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_tab_picker')));

    await tester.tap(find.byKey(const Key('program_import_tab_picker')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Notes').last);
    await tester.pumpAndSettle();
    final Finder readSheet = find.byKey(const Key('program_import_read_sheet'));
    await tester.ensureVisible(readSheet);
    await tester.tap(readSheet);
    await _pumpUntilFound(tester, find.text('Rows: 1 · valid: 1'));
    expect(fake.programImportRequests, 2);
  });

  for (final bool arabic in <bool>[false, true]) {
    testWidgets(
        'spreadsheet weeks switch locally after layout confirmation in ${arabic ? 'Arabic' : 'English'}',
        (tester) async {
      final FakeMayosApi fake = _coachFake();
      fake.displayLanguage = arabic ? 'ar' : 'en';
      final Map<String, dynamic> weekOne = Map<String, dynamic>.from(
        (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
      )..['week'] = 'Week 1';
      final Map<String, dynamic> weekTwo = Map<String, dynamic>.from(weekOne)
        ..['source_row'] = 3
        ..['week'] = 'Week 2'
        ..['exercise_name'] = 'Squat'
        ..['exercise_id'] = 'squat'
        ..['day_name'] = 'Pull';
      fake.programImportResult['rows'] = <Map<String, dynamic>>[
        weekOne,
        weekTwo,
      ];
      fake.programImportResult.addAll(<String, dynamic>{
        'freeform_available': false,
        'detected_weeks': <String>['Week 1', 'Week 2'],
        'selected_week': 'Week 1',
        'weeks_not_imported': <String>['Week 2'],
        'confirm_layout': true,
        'layout_days': <Map<String, dynamic>>[
          <String, dynamic>{'day': 1, 'name': 'Push'},
          <String, dynamic>{'day': 2, 'name': 'Pull'},
        ],
      });
      await _pumpApp(tester, fake);
      await _pumpUntilFound(tester,
          find.text(arabic ? 'علاقات التدريب النشطة' : 'Active assignments'));
      await tester.tap(find.text('bob'));
      await _openProgramSegment(tester,
          label: arabic ? 'البرنامج التدريبي' : 'Program');
      await tester.tap(find.byKey(const Key('program_import_action')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_import_pick_file')));
      await tester.tap(find.byKey(const Key('program_import_pick_file')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_import_layout_confirmation')));

      expect(find.byKey(const Key('program_import_row_2')), findsNothing);
      expect(find.textContaining(arabic ? 'الأيام المكتشفة' : 'Days found'),
          findsOneWidget);
      expect(find.textContaining(arabic ? 'توزيع الصفوف' : 'Week 1: rows 2'),
          findsOneWidget);
      expect(find.text(arabic ? 'تأكيد ومتابعة' : 'Confirm and continue'),
          findsOneWidget);
      expect(
          find.text(arabic
              ? 'الاستيراد بالتنسيق الحر غير متاح الآن. استخدم قالب MAYOS.'
              : 'Free-form import is unavailable right now. Use the MAYOS template.'),
          findsNothing);
      await tester.tap(find.byKey(const Key('program_import_layout_confirm')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_import_week_picker')));
      expect(find.text('Week 1'), findsWidgets);
      expect(find.textContaining('Week 2'), findsWidgets);
      expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
      expect(find.byKey(const Key('program_import_row_3')), findsNothing);

      final Finder weekPicker =
          find.byKey(const Key('program_import_week_picker'));
      await tester.ensureVisible(weekPicker);
      await tester.tap(weekPicker);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Week 2').last);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('program_import_row_2')), findsNothing);
      expect(find.byKey(const Key('program_import_row_3')), findsOneWidget);
      expect(find.textContaining('Week 1'), findsWidgets);

      final Finder createDraft =
          find.byKey(const Key('program_import_create_draft'));
      await tester.ensureVisible(createDraft);
      await tester.tap(createDraft);
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_draft_add_day')));
      final List<dynamic> createdRows =
          fake.programImportDraftRequests.single['rows'] as List<dynamic>;
      expect(createdRows, hasLength(1));
      expect((createdRows.single as Map<String, dynamic>)['exercise_name'],
          'Squat');
    });
  }

  testWidgets('free-form import reaches review and creates a chosen week on a phone',
      (WidgetTester tester) async {
    late FakeMayosApi fake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi configured) {
        fake = configured;
        configured.assignments.add(<String, dynamic>{
          'assignment_id': 'assignment-1',
          'player_username': configured.displayLanguage == 'ar' ? 'بوب' : 'bob',
          'started_at': '2026-09-24T10:00:00Z',
          'status': 'active',
        });
        configured.programImportRequiresTabChoice = false;
        configured.programImportDraftExists = true;
      },
      ready: (String language) =>
          find.byKey(const Key('coach_roster_list_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_roster_list_screen')),
        matching: find.byType(Scrollable),
      ).first,
      providerOverrides: <Override>[
        programSpreadsheetPickerProvider.overrideWithValue(
          ({required ProgramImportPickerMode mode}) async => PlatformFile(
            name: 'plan.csv',
            size: 4,
            bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
          ),
        ),
      ],
      assertions: (WidgetTester tester, String language) async {
        final CoachCopy copy = CoachCopy(language);
        final bool arabic = language == 'ar';
        final String playerName = arabic ? 'بوب' : 'bob';
        final String weekOne = arabic ? 'الأسبوع الأول' : 'Week 1';
        final String weekTwo = arabic ? 'الأسبوع الثاني' : 'Week 2';
      final Map<String, dynamic> first = Map<String, dynamic>.from(
        (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
      )
        ..['week'] = weekOne
        ..['week_order'] = 1;
      final Map<String, dynamic> second = Map<String, dynamic>.from(first)
        ..['source_row'] = 3
        ..['week'] = weekTwo
        ..['week_order'] = 2
        ..['exercise_name'] = arabic ? 'تمرين خاص' : 'Coach special'
        ..['exercise_id'] = 'squat'
        ..['suggestions'] = <dynamic>[]
        ..['day_name'] = arabic ? 'سحب' : 'Pull';
      first['exercise_id'] = 'bench_press';
      fake.programImportResult.addAll(<String, dynamic>{
        'import_mode': 'freeform',
        'detected_weeks': <String>[weekOne, weekTwo],
        'selected_week': weekOne,
        'confirm_layout': false,
        'layout_days': <Map<String, dynamic>>[
          <String, dynamic>{'day': 1, 'name': arabic ? 'دفع' : 'Push'},
          <String, dynamic>{'day': 2, 'name': arabic ? 'سحب' : 'Pull'},
        ],
        'rows': <Map<String, dynamic>>[first, second],
      });
        await tester.tap(find.text(playerName).first);
        await tester.pumpAndSettle();
        await tester.tap(find.text(copy.program).first);
        await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('program_import_action')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_import_pick_file')), findsOneWidget);
      await tester.tap(find.byKey(const Key('program_import_pick_file')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_import_week_picker')), findsOneWidget);
        expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);

        final Finder weekPicker =
            find.byKey(const Key('program_import_week_picker'));
        await tester.ensureVisible(weekPicker);
        await tester.tap(weekPicker);
        await tester.pumpAndSettle();
        await tester.tap(find.text(weekTwo).last);
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_import_row_3')), findsOneWidget);
        final Finder createDraft =
            find.byKey(const Key('program_import_create_draft'));
        await tester.ensureVisible(createDraft);
        await tester.tap(createDraft);
        await tester.pumpAndSettle();
        expect(find.text(copy.importReplaceTitle), findsOneWidget);
        await tester.tap(find.text(copy.importReplaceAction));
        await tester.pumpAndSettle();
        expect(fake.programImportDraftRequests.single['rows'], hasLength(1));
        expect(fake.programImportReplaceRequests.single, isTrue);
        expect(tester.takeException(), isNull);
        for (final Element element in find.descendant(
          of: find.byType(CoachProgramImportScreen),
          matching: find.byType(Scrollable),
        ).evaluate()) {
          final Scrollable scrollable = element.widget as Scrollable;
          expect(scrollable.axisDirection, isNot(AxisDirection.left));
          expect(scrollable.axisDirection, isNot(AxisDirection.right));
        }
      },
    );
  });

  testWidgets('phone layout confirmation and rejection work in both languages',
      (WidgetTester tester) async {
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi fake) {
        fake.assignments.add(<String, dynamic>{
          'assignment_id': 'assignment-1',
          'player_username': fake.displayLanguage == 'ar' ? 'بوب' : 'bob',
          'started_at': '2026-09-24T10:00:00Z',
          'status': 'active',
        });
        fake.programImportResult['confirm_layout'] = true;
        fake.programImportResult['layout_days'] = <Map<String, dynamic>>[
          <String, dynamic>{'day': 1, 'name': fake.displayLanguage == 'ar' ? 'دفع' : 'Push'},
        ];
      },
      ready: (String language) =>
          find.byKey(const Key('coach_roster_list_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_roster_list_screen')),
        matching: find.byType(Scrollable),
      ).first,
      providerOverrides: <Override>[
        programSpreadsheetPickerProvider.overrideWithValue(
          ({required ProgramImportPickerMode mode}) async => PlatformFile(
            name: 'plan.csv',
            size: 4,
            bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
          ),
        ),
      ],
      assertions: (WidgetTester tester, String language) async {
        final CoachCopy copy = CoachCopy(language);
        final bool arabic = language == 'ar';
        await tester.tap(find.text(arabic ? 'بوب' : 'bob').first);
        await tester.pumpAndSettle();
        await tester.tap(find.text(copy.program).first);
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('program_import_action')));
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const Key('program_import_pick_file')));
        await tester.pumpAndSettle();
        final Finder reject =
            find.byKey(const Key('program_import_layout_not_right'));
        final Finder confirm =
            find.byKey(const Key('program_import_layout_confirm'));
        expect(reject, findsOneWidget);
        expect(confirm, findsOneWidget);
        await tester.tap(reject);
        await tester.pumpAndSettle();
        expect(find.text(copy.layoutNotRightGuidance), findsOneWidget);

        await tester.tap(find.byKey(const Key('program_import_pick_file')));
        await tester.pumpAndSettle();
        expect(confirm, findsOneWidget);
        await tester.tap(confirm);
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_import_create_draft')), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('phone import chooses a tab and resolves exercises in both languages',
      (WidgetTester tester) async {
    late FakeMayosApi fake;
    await expectCoachPhoneLayout(
      tester,
      configureFake: (FakeMayosApi configured) {
        fake = configured;
        configured.assignments.add(<String, dynamic>{
          'assignment_id': 'assignment-1',
          'player_username': configured.displayLanguage == 'ar' ? 'بوب' : 'bob',
          'started_at': '2026-09-24T10:00:00Z',
          'status': 'active',
        });
        configured.programImportRequiresTabChoice = true;
        configured.programImportDetectedTabs = configured.displayLanguage == 'ar'
            ? <String>['برنامج', 'ملاحظات']
            : <String>['Program', 'Notes'];
        final Map<String, dynamic> matched = Map<String, dynamic>.from(
          configured.programImportResult['rows'].single as Map<String, dynamic>,
        )
          ..['exercise_name'] = configured.displayLanguage == 'ar'
              ? 'ضغط مائل'
              : 'Incline press'
          ..['exercise_id'] = null
          ..['resolution'] = 'ambiguous'
          ..['suggestions'] = <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'name': configured.displayLanguage == 'ar'
                  ? 'ضغط صدر'
                  : 'Bench match',
            },
          ];
        final Map<String, dynamic> created = Map<String, dynamic>.from(matched)
          ..['source_row'] = 3
          ..['exercise_name'] = configured.displayLanguage == 'ar'
              ? 'تمرين جديد'
              : 'New exercise'
          ..['exercise_id'] = null
          ..['resolution'] = 'unresolved'
          ..['suggestions'] = <dynamic>[];
        configured.programImportResult['rows'] =
            <Map<String, dynamic>>[matched, created];
      },
      ready: (String language) =>
          find.byKey(const Key('coach_roster_list_screen')),
      pageScrollable: (String language) => find.descendant(
        of: find.byKey(const Key('coach_roster_list_screen')),
        matching: find.byType(Scrollable),
      ).first,
      providerOverrides: <Override>[
        programSpreadsheetPickerProvider.overrideWithValue(
          ({required ProgramImportPickerMode mode}) async => PlatformFile(
            name: 'plan.csv',
            size: 4,
            bytes: Uint8List.fromList(<int>[100, 97, 121, 10]),
          ),
        ),
      ],
      assertions: (WidgetTester tester, String language) async {
        final CoachCopy copy = CoachCopy(language);
        final bool arabic = language == 'ar';
        await tester.tap(find.text(arabic ? 'بوب' : 'bob').first);
        await tester.pumpAndSettle();
        await tester.tap(find.text(copy.program).first);
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('program_import_action')));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const Key('program_import_pick_file')));
        await tester.pumpAndSettle();
        final Finder tabPicker =
            find.byKey(const Key('program_import_tab_picker'));
        expect(tabPicker, findsOneWidget);
        await tester.tap(tabPicker);
        await tester.pumpAndSettle();
        await tester.tap(
            find.text(fake.programImportDetectedTabs.last).last);
        await tester.pumpAndSettle();
        final Finder readSheet =
            find.byKey(const Key('program_import_read_sheet'));
        await tester.ensureVisible(readSheet);
        await tester.tap(readSheet);
        await tester.pumpAndSettle();

        final Finder match = find.byKey(const Key('program_import_match_2'));
        await tester.ensureVisible(match);
        await tester.tap(match);
        await tester.pumpAndSettle();
        await tester.tap(find.text(arabic ? 'ضغط صدر' : 'Bench match').last);
        await tester.pumpAndSettle();
        final Finder createExercise =
            find.byKey(const Key('program_import_create_exercise_3'));
        await tester.ensureVisible(createExercise);
        await tester.tap(createExercise);
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('program_import_create_exercise_3')),
            findsNothing);
        final Finder createDraft =
            find.byKey(const Key('program_import_create_draft'));
        await tester.ensureVisible(createDraft);
        await tester.tap(createDraft);
        await tester.pumpAndSettle();
        expect(fake.programImportDraftRequests.single['rows'], hasLength(2));
        expect(
          (fake.programImportDraftRequests.single['rows'] as List<dynamic>)[1]
              ['exercise_id'],
          startsWith('coach:'),
        );
        expect(fake.programImportRequests, 2);
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('spreadsheet import review remains available at desktop width',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(
      tester,
      fake,
      logicalWidth: 1280,
      logicalHeight: 900,
    );
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_create_draft')));

    expect(find.text('Rows: 1 · valid: 1'), findsOneWidget);
    expect(find.byKey(const Key('program_import_row_2')), findsOneWidget);
    expect(find.byKey(const Key('program_import_create_draft')), findsOneWidget);
    expect(tester.getRect(find.byKey(const Key('program_import_create_draft'))).right,
        lessThanOrEqualTo(1280));
    expect(tester.takeException(), isNull);
  });

  for (final bool arabic in <bool>[false, true]) {
    testWidgets(
        'uncertain layout can be rejected in ${arabic ? 'Arabic' : 'English'}',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..displayLanguage = arabic ? 'ar' : 'en';
      fake.programImportResult['confirm_layout'] = true;
      fake.programImportResult['layout_days'] = <Map<String, dynamic>>[
        <String, dynamic>{'day': 1, 'name': 'Push'},
      ];
      await _pumpApp(tester, fake);
      await _pumpUntilFound(tester,
          find.text(arabic ? 'علاقات التدريب النشطة' : 'Active assignments'));
      await tester.tap(find.text('bob'));
      await _openProgramSegment(tester,
          label: arabic ? 'البرنامج التدريبي' : 'Program');
      await tester.tap(find.byKey(const Key('program_import_action')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_import_pick_file')));
      await tester.tap(find.byKey(const Key('program_import_pick_file')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('program_import_layout_not_right')));
      await tester
          .tap(find.byKey(const Key('program_import_layout_not_right')));
      await tester.pumpAndSettle();

      expect(
          find.text(arabic
              ? 'ألغِ هذا الاستيراد وعدّل الورقة أو اختر ورقة عمل أخرى.'
              : 'Import cancelled. Adjust the sheet or choose another tab before trying again.'),
          findsOneWidget);
      expect(
          find.byKey(const Key('program_import_create_draft')), findsNothing);
    });
  }

  testWidgets('spreadsheet row errors use Arabic display copy', (tester) async {
    final FakeMayosApi fake = _coachFake()..displayLanguage = 'ar';
    final Map<String, dynamic> original =
        (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single;
    fake.programImportResult['rows'] = <Map<String, dynamic>>[
      <String, dynamic>{
        ...original,
        'valid': false,
        'exercise_id': null,
        'errors': <Map<String, dynamic>>[
          <String, dynamic>{
            'source_row': 2,
            'column': 'reps',
            'code': 'program_import.invalid_reps.v1'
          },
        ],
      },
    ];
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    final Finder importAction = find.byKey(const Key('program_import_action'));
    await tester.ensureVisible(importAction);
    await tester.tap(importAction);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    final Finder pickFile = find.byKey(const Key('program_import_pick_file'));
    await tester.ensureVisible(pickFile);
    expect(pickFile.hitTestable(), findsOneWidget);
    await tester.tap(pickFile);
    final Finder importRow = find.byKey(const Key('program_import_row_2'));
    await tester.scrollUntilVisible(
      importRow,
      200,
      scrollable: find.byType(Scrollable).last,
    );
    expect(importRow, findsOneWidget);
    await _pumpUntilFound(
      tester,
      find.textContaining('أدخل تكرارات من 4 إلى 30.'),
    );

    expect(find.textContaining('التكرارات'), findsOneWidget);
    expect(find.text('لا توجد صفوف صالحة للاستيراد بعد.'), findsOneWidget);
  });

  testWidgets('import result can create an unresolved Coach exercise',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> row = Map<String, dynamic>.from(
      (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
    )
      ..['exercise_name'] = 'Floor press'
      ..['exercise_id'] = null
      ..['resolution'] = 'unresolved'
      ..['suggestions'] = <dynamic>[]
      ..['warnings'] = <Map<String, dynamic>>[
        <String, dynamic>{
          'source_row': 2,
          'column': 'exercise',
          'code': 'program_import.exercise_unresolved.v1',
        },
      ];
    fake.programImportResult['rows'] = <Map<String, dynamic>>[row];
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_create_exercise_2')));
    await tester.tap(find.byKey(const Key('program_import_create_exercise_2')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_create_draft')));
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));

    final Map<String, dynamic> sentRow =
        (fake.programImportDraftRequests.single['rows'] as List<dynamic>).single
            as Map<String, dynamic>;
    expect(sentRow['exercise_id'], startsWith('coach:'));
    expect(sentRow.containsKey('raw_cells'), isFalse);
  });

  testWidgets('import result lets the coach choose an ambiguous suggestion',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> row = Map<String, dynamic>.from(
      (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
    )
      ..['exercise_name'] = 'Smith incline'
      ..['exercise_id'] = null
      ..['resolution'] = 'ambiguous'
      ..['suggestions'] = <Map<String, dynamic>>[
        <String, dynamic>{'exercise_id': 'sq', 'name': 'Squat match'},
        <String, dynamic>{'exercise_id': 'bp', 'name': 'Bench match'},
      ]
      ..['warnings'] = <Map<String, dynamic>>[
        <String, dynamic>{
          'source_row': 2,
          'column': 'exercise',
          'code': 'program_import.exercise_ambiguous.v1',
        },
      ];
    fake.programImportResult['rows'] = <Map<String, dynamic>>[row];
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    final Finder match = find.byKey(const Key('program_import_match_2'));
    await _pumpUntilFound(tester, match);
    await tester.tap(match);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Squat match').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));

    final Map<String, dynamic> sentRow =
        (fake.programImportDraftRequests.single['rows'] as List<dynamic>).single
            as Map<String, dynamic>;
    expect(sentRow['exercise_id'], 'sq');
  });

  testWidgets('import replacement requires confirmation and creates the draft',
      (tester) async {
    final FakeMayosApi fake = _coachFake()..programImportDraftExists = true;
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_create_draft')));
    await tester.tap(find.byKey(const Key('program_import_create_draft')));
    await _pumpUntilFound(
        tester, find.text('Replace the current Program draft?'));
    expect(fake.programImportDraftRequests, isEmpty);
    await tester.tap(find.text('Replace draft'));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_day')));

    expect(fake.programImportReplaceRequests, <bool>[true]);
  });

  testWidgets('import warnings use specific row and column copy',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    final Map<String, dynamic> row = Map<String, dynamic>.from(
      (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
    )
      ..['notes'] = 'load: 60'
      ..['warnings'] = <Map<String, dynamic>>[
        <String, dynamic>{
          'source_row': 2,
          'column': 'load_kg',
          'code': 'program_import.load_preserved_as_note.v1',
        },
      ];
    fake.programImportResult['rows'] = <Map<String, dynamic>>[row];
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    final Finder rowCard = find.byKey(const Key('program_import_row_2'));
    await _pumpUntilFound(tester, rowCard);
    await tester.ensureVisible(rowCard);

    expect(find.textContaining('Row 2 · load:'), findsOneWidget);
    expect(
        find.textContaining(
            'Load is not supported yet; it was kept in the exercise notes.'),
        findsOneWidget);
  });

  testWidgets('Program template download uses the shared downloader',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    final Finder download =
        find.byKey(const Key('program_template_download_action'));
    await tester.ensureVisible(download);
    await tester.tap(download);
    await _pumpUntilFound(
        tester, find.text('The Program template is ready to download.'));

    expect(fake.programTemplateDownloadRequests, 1);
    expect(fake.savedProgramTemplateNames,
        <String>['mayos-program-template.xlsx']);
  });

  testWidgets('Arabic import result localizes the warning and column label',
      (tester) async {
    final FakeMayosApi fake = _coachFake()..displayLanguage = 'ar';
    final Map<String, dynamic> row = Map<String, dynamic>.from(
      (fake.programImportResult['rows'] as List<Map<String, dynamic>>).single,
    )..['warnings'] = <Map<String, dynamic>>[
        <String, dynamic>{
          'source_row': 2,
          'column': 'rpe',
          'code': 'program_import.rpe_converted.v1',
        },
      ];
    fake.programImportResult['rows'] = <Map<String, dynamic>>[row];
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await tester.tap(find.byKey(const Key('program_import_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_import_pick_file')));
    await tester.tap(find.byKey(const Key('program_import_pick_file')));
    final Finder rowCard = find.byKey(const Key('program_import_row_2'));
    await _pumpUntilFound(tester, rowCard);
    await tester.ensureVisible(rowCard);

    expect(find.textContaining('RPE:'), findsOneWidget);
    expect(find.textContaining('تم تحويل RPE إلى RIR؛ راجع الملاحظة.'),
        findsOneWidget);
  });

  testWidgets('Edit copies the active program into a draft before opening it',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_edit_active')));

    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_exercise_0')));

    expect(fake.programDraftCopyRequests, 1);
    expect(fake.programDraft!['program_name'], 'Full Body');
    expect((fake.programDraft!['days'] as List<dynamic>).first['day_name'],
        'Full A');
    final Map<String, dynamic> exercise =
        ((fake.programDraft!['days'] as List<dynamic>).first['exercises']
                as List<dynamic>)
            .first as Map<String, dynamic>;
    expect(exercise['target_rir'], 2);
    expect(exercise['notes'], 'Brace before each rep.');
  });

  testWidgets('Edit lets the coach continue an existing Program draft',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(
        provenance: 'automatic',
        hasDraft: true,
      )
      ..programDraft = <String, dynamic>{
        'program_name': 'Saved draft',
        'split_type': 'Full Body',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Saved day',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'sq',
                'exercise_name': 'Squat',
                'warmup_sets': 0,
                'target_sets': 3,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2,
                'rest_seconds': 180,
                'notes': null,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_edit_active')));

    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_continue_draft')));
    await tester.tap(find.byKey(const Key('coach_program_continue_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_day_name_0')));

    expect(fake.programDraftCopyRequests, 0);
    expect(
      tester
          .widget<TextField>(find.byKey(const Key('program_draft_day_name_0')))
          .controller
          ?.text,
      'Saved day',
    );
  });

  testWidgets('Edit can replace an existing Program draft from the active one',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(
        provenance: 'automatic',
        hasDraft: true,
      )
      ..programDraft = <String, dynamic>{'program_name': 'Saved draft'};
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_edit_active')));

    await tester.tap(find.byKey(const Key('coach_program_edit_active')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_replace_draft')));
    await tester.tap(find.byKey(const Key('coach_program_replace_draft')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_exercise_0')));

    expect(fake.programDraftCopyRequests, 1);
    expect(fake.programDraft!['program_name'], 'Full Body');
  });

  testWidgets('Approve as is confirms before publishing a new coach version',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(
        provenance: 'automatic',
        hasDraft: true,
      )
      ..programDraft = <String, dynamic>{'program_name': 'Saved draft'}
      ..programRequests.addAll(<Map<String, dynamic>>[
        _pendingSubstitutionRequest('request-1'),
        _pendingSubstitutionRequest('request-2'),
      ]);
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));
    expect(find.textContaining('pending Program draft'), findsNothing);
    for (final String requestId in <String>['request-1', 'request-2']) {
      final Finder requestRow = find.byKey(Key('publish_resolve_$requestId'));
      expect(
        find.descendant(
          of: requestRow,
          matching: find.textContaining('Substitution request'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: requestRow,
          matching: find.textContaining('2026-10-02'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: requestRow,
          matching: find.text('Squat · Date: \u20662026-10-02\u2069'),
        ),
        findsOneWidget,
      );
    }
    expect(
      tester
          .widget<CheckboxListTile>(
            find.byKey(const Key('publish_resolve_request-1')),
          )
          .value,
      isTrue,
    );
    await tester.tap(find.byKey(const Key('publish_resolve_request-2')));
    expect(fake.programVersion, isNull);
    await tester.tap(find.byKey(const Key('coach_program_approve_confirm')));
    await _pumpUntilFound(
      tester,
      find.text('Published program version 8 · Resolved 1 request'),
    );

    expect(fake.programApproveRequests, 1);
    expect(fake.lastProgramApproveExpectedVersion, 7);
    expect(fake.lastProgramApproveResolveRequestIds, <String>['request-1']);
    expect(fake.programDraftCopyRequests, 0);
    expect(fake.programVersion, 8);
    expect(fake.programPublishedByCoachAccountId, 'account-alice');
    expect(fake.coachActiveProgram['program']?['provenance'], 'coach');
    expect(fake.programDraft?['program_name'], 'Saved draft');
  });

  testWidgets(
      'failed Approve as is leaves selected requests open without a count',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic')
      ..programApproveMismatchVersion = 8
      ..programRequests.add(_pendingSubstitutionRequest('request-1'));
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));
    await tester.tap(find.byKey(const Key('coach_program_approve_confirm')));
    await _pumpUntilFound(
      tester,
      find.text('The player\'s program changed. Review it and approve again.'),
    );

    expect(fake.programRequests.single['status'], 'pending');
    expect(fake.lastProgramApproveResolveRequestIds, <String>['request-1']);
    expect(find.textContaining('Resolved 1 request'), findsNothing);
    expect(find.textContaining('Published program version'), findsNothing);
  });

  testWidgets('Approve as is request confirmation renders Arabic copy',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..displayLanguage = 'ar'
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic')
      ..programRequests.addAll(<Map<String, dynamic>>[
        _pendingSubstitutionRequest('request-1'),
        _pendingSubstitutionRequest('request-missing', exerciseName: null),
      ]);
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('قائمة اللاعبين'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));

    final Finder requestRow =
        find.byKey(const Key('publish_resolve_request-1'));
    expect(
      find.descendant(
        of: requestRow,
        matching: find.textContaining('طلب تبديل تمرين من المدرب'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: requestRow,
        matching: find.text('Squat · التاريخ: \u20662026-10-02\u2069'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: requestRow,
        matching: find.textContaining('2026-10-02'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('publish_resolve_request-missing')),
        matching: find.text('التمرين · التاريخ: \u20662026-10-02\u2069'),
      ),
      findsOneWidget,
    );
    expect(
      tester
          .widget<CheckboxListTile>(
            find.byKey(const Key('publish_resolve_request-1')),
          )
          .value,
      isTrue,
    );
  });

  testWidgets(
      'publish confirmation uses a localized fallback for a missing name',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic')
      ..programRequests.add(
        _pendingSubstitutionRequest('request-missing', exerciseName: null),
      );
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));

    final Finder requestRow =
        find.byKey(const Key('publish_resolve_request-missing'));
    expect(
      find.descendant(
        of: requestRow,
        matching: find.text('Exercise · Date: \u20662026-10-02\u2069'),
      ),
      findsOneWidget,
    );
    expect(find.text('sq'), findsNothing);
  });

  testWidgets('stale Approve as is reloads the program before retrying',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic')
      ..programApproveMismatchVersion = 8
      ..programApproveMismatchName = 'Updated Full Body';
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _openProgramSegment(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_as_is')));

    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));
    await tester.tap(find.byKey(const Key('coach_program_approve_confirm')));
    await _pumpUntilFound(tester, find.text('Updated Full Body'));
    await _pumpUntilFound(
      tester,
      find.text(CoachCopy('en').programVersionChip(8)),
    );
    await _pumpUntilFound(
      tester,
      find.text("The player's program changed. Review it and approve again."),
    );

    expect(fake.programApproveExpectedVersions, <int?>[7]);
    await tester.tap(find.byKey(const Key('coach_program_approve_as_is')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_program_approve_confirm')));
    await tester.tap(find.byKey(const Key('coach_program_approve_confirm')));
    await _pumpUntilFound(tester, find.text('Published program version 9'));

    expect(fake.programApproveExpectedVersions, <int?>[7, 8]);
    expect(fake.programDraftCopyRequests, 0);
  });

  testWidgets('coach creates and reuses a Coach exercise from the picker',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('write_program_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_exercise_0')));

    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.enterText(find.byType(TextField).last, 'Pin Squat');
    await tester.tap(find.byKey(const Key('coach_exercise_search')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_create_exercise_open')));
    await tester.tap(find.byKey(const Key('coach_create_exercise_open')));
    await _pumpUntilFound(tester, find.byKey(const Key('coach_exercise_name')));
    await tester.enterText(
        find.byKey(const Key('coach_exercise_note')), 'Pause on the pins.');
    await tester.enterText(
      find.byKey(const Key('coach_exercise_video')),
      'https://example.com/pin-squat',
    );
    await tester.tap(find.byKey(const Key('coach_exercise_create')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_sets_0_0')));
    expect(fake.coachExerciseRows.single['image_path'], isNull);
    expect(fake.coachExerciseRows.single['video_url'],
        'https://example.com/pin-squat');

    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    expect(
      find.byKey(const Key('exercise_primary_muscle_filter')),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('exercise_primary_muscle_filter')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(
      const Key('primary_muscle_option_Biceps'),
    ));
    await tester.tap(find.byKey(
      const Key('exercise_primary_muscle_done'),
    ));
    await _pumpUntilFound(tester, find.text('Bicep Curl'));
    expect(find.text('Cable Fly'), findsNothing);
    expect(find.text('Bench Press'), findsNothing);
    expect(
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Pin Squat'),
      ),
      findsNothing,
    );
    final coachFilterRequest = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(coachFilterRequest.query['primary_muscle'], <String>['Biceps']);

    final Finder actionFilter =
        find.byKey(const Key('exercise_primary_action_filter'));
    await tester.ensureVisible(actionFilter);
    await tester.tap(actionFilter);
    await tester.pumpAndSettle();
    final Finder elbowFlexion = find.byKey(
      const Key('primary_action_option_Elbow Flexion'),
    );
    await tester.ensureVisible(elbowFlexion);
    await tester.tap(elbowFlexion);
    await tester.tap(find.byKey(const Key('exercise_primary_action_done')));
    await _pumpUntilFound(tester, find.text('Bicep Curl'));
    expect(
      find.descendant(
        of: find.byType(AlertDialog).last,
        matching: find.text('Pin Squat'),
      ),
      findsNothing,
    );
    final actionRequest = fake.adapter.requests.lastWhere(
      (request) => request.path == '/coach/exercises',
    );
    expect(actionRequest.query['primary_action'], <String>['Elbow Flexion']);
    await tester.tap(find.text('Cancel').last);
    await tester.pumpAndSettle();

    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.enterText(find.byType(TextField).last, 'Pin Squat');
    await tester.tap(find.byKey(const Key('coach_exercise_search')));
    await _pumpUntilFound(tester, find.text('Your exercise'));
    await tester.tap(find.text('Pin Squat').last);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_sets_0_1')));
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final List<dynamic> days = fake.programDraft!['days'] as List<dynamic>;
    final List<dynamic> exercises =
        (days.single as Map<String, dynamic>)['exercises'] as List<dynamic>;
    expect(exercises, hasLength(2));
    expect((exercises.first as Map<String, dynamic>)['exercise_id'],
        startsWith('coach:'));
    expect((exercises.first as Map<String, dynamic>)['note'],
        'Pause on the pins.');
    expect((exercises.first as Map<String, dynamic>)['video_url'],
        'https://example.com/pin-squat');
  });

  testWidgets('coach builds one training day and publishes a Program draft',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programRequests.addAll(<Map<String, dynamic>>[
        _pendingSubstitutionRequest('draft-request-1'),
        _pendingSubstitutionRequest('draft-request-2'),
      ]);
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('write_program_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_exercise_0')));
    await tester.enterText(
        find.byKey(const Key('program_draft_day_name_0')), 'Full A');

    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(tester, find.text('Search'));
    await tester.enterText(find.byType(TextField).last, 'Bench Press');
    await tester.tap(find.text('Search').last);
    await _pumpUntilFound(tester, find.text('Bench Press'));
    await tester.tap(find.text('Bench Press').last);
    await usePreviewedExercise(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_sets_0_0')));
    await tester.tap(
        find.byKey(const Key('program_draft_load_kind_0_0')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('% e1RM').last);
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const Key('program_draft_load_value_0_0')), '75');
    await tester.enterText(
        find.byKey(const Key('program_draft_sets_0_0')), '3');
    await tester.enterText(
        find.byKey(const Key('program_draft_reps_0_0')), '6-8');
    await tester.enterText(find.byKey(const Key('program_draft_rir_0_0')), '1');
    await tester.enterText(
      find.byKey(const Key('program_draft_exercise_warmup_sets_0_0')),
      '2',
    );
    await tester.enterText(
        find.byKey(const Key('program_draft_rest_0_0')), '150');
    await tester.enterText(
        find.byKey(const Key('program_draft_tempo_0_0')), '3-1-1');
    await tester.enterText(
      find.byKey(const Key('program_draft_notes_0_0')),
      'Pause on the chest',
    );
    await tester.tap(find.byKey(const Key('program_draft_publish')));
    await _pumpUntilFound(
        tester,
        find.text(
            'Publish this Training program now? It will become the active program.'));
    expect(find.textContaining('Substitution request'), findsNWidgets(2));
    expect(
      tester
          .widget<CheckboxListTile>(
            find.byKey(const Key('publish_resolve_draft-request-1')),
          )
          .value,
      isTrue,
    );
    await tester.tap(find.byKey(const Key('publish_resolve_draft-request-2')));
    await tester.tap(find.text('Publish').last);
    await _pumpUntilFound(
      tester,
      find.text('Published program version 1 · Resolved 1 request'),
    );

    expect(fake.programVersion, 1);
    expect(fake.lastProgramDraftResolveRequestIds, <String>['draft-request-1']);
    expect(fake.programPublishedByCoachAccountId, 'account-alice');
    expect(fake.programDraft, isNull);
    expect(fake.programDaysOverride!.single['day_name'], 'Full A');
    final Map<String, dynamic> exercise =
        (fake.programDaysOverride!.single['exercises'] as List<dynamic>).single
            as Map<String, dynamic>;
    expect(exercise['target_sets'], 3);
    expect(exercise['target_reps_min'], 6);
    expect(exercise['target_reps_max'], 8);
    expect(exercise['target_rpe'], 9);
    expect(exercise['load'], <String, dynamic>{
      'kind': 'pct_e1rm',
      'value': 75,
    });
    expect(exercise['warmup_sets'], 2);
    expect(exercise['rest_seconds'], 150);
    expect(exercise['tempo'], '3-1-1');
    expect(exercise['notes'], 'Pause on the chest');
  });

  testWidgets(
      'coach sees localized server validation beside the exercise field',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraftPublishError = <String, dynamic>{
        'errors': <Map<String, dynamic>>[
          <String, dynamic>{
            'code': 'invalid_reps',
            'message': 'Reps must be from 4 to 30.',
            'location': <String, dynamic>{
              'day_index': 0,
              'exercise_index': 0,
              'field': 'target_reps_min',
            },
          },
        ],
      };
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('write_program_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_add_exercise_0')));
    await _tapDraftAddExercise(tester, 0);
    await _pumpUntilFound(tester, find.text('Search'));
    await tester.enterText(find.byType(TextField).last, 'Bench Press');
    await tester.tap(find.text('Search').last);
    await _pumpUntilFound(tester, find.text('Bench Press'));
    await tester.tap(find.text('Bench Press').last);
    await usePreviewedExercise(tester);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_reps_0_0')));
    await tester.tap(find.byKey(const Key('program_draft_publish')));
    await _pumpUntilFound(
      tester,
      find.text(
          'Publish this Training program now? It will become the active program.'),
    );
    await tester.tap(find.text('Publish').last);

    await _pumpUntilFound(
      tester,
      find.text('Enter 4–30 reps or a range such as 6-8.'),
    );
    expect(
        find.text('Enter 4–30 reps or a range such as 6-8.'), findsOneWidget);
    expect(find.byKey(const Key('program_draft_reps_0_0')), findsOneWidget);
  });

  testWidgets('coach sees Save validation beside the warm-up movement',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraftReplaceError = <Map<String, dynamic>>[
        <String, dynamic>{
          'type': 'less_than_equal',
          'loc': <Object>[
            'body',
            'days',
            0,
            'warmup_exercises',
            0,
            'sets',
          ],
          'msg': 'Input should be less than or equal to 3',
        },
        <String, dynamic>{
          'type': 'greater_than_equal',
          'loc': <Object>['body', 'days', 0, 'day_order'],
          'msg': 'Input should be greater than or equal to 1',
        },
      ];
    await _openProgramEditor(tester, fake);
    await tester.tap(find.byKey(const Key('program_draft_warmup_add_0')));
    await tester.tap(find.byKey(const Key('program_draft_save')));

    await _pumpUntilFound(
      tester,
      find.text('Warm-up movements need 1 to 3 sets.'),
    );
    expect(find.text('Warm-up movements need 1 to 3 sets.'), findsOneWidget);
    expect(
        find.text('A program must have 1 to 5 training days.'), findsOneWidget);
  });

  testWidgets('coach validates ramped warm-up sets before saving',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = _programDraftForEditorTest();
    final String savedDraft = jsonEncode(fake.programDraft);
    await _openProgramEditor(tester, fake);
    final Finder warmupSets =
        find.byKey(const Key('program_draft_exercise_warmup_sets_0_0'));
    await _pumpUntilFound(tester, warmupSets);
    await _ensureDraftVisible(tester, warmupSets);
    await tester.enterText(warmupSets, '5');
    expect(
      tester.widget<TextField>(warmupSets).controller?.text,
      '5',
    );
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pumpAndSettle();
    final Finder save = find.byKey(const Key('program_draft_save'));
    await _ensureDraftVisible(tester, save);
    expect(save.hitTestable(), findsOneWidget);
    expect(tester.widget<MayosButton>(save).onPressed, isNotNull);
    await tester.tapAt(tester.getCenter(save));
    await tester.pumpAndSettle();
    expect(
      fake.adapter.requests.where((FakeRequest request) =>
          request.method == 'PUT' &&
          request.path.endsWith('/program-draft')),
      isEmpty,
    );

    final Finder validation = find.text('Warm-up sets must be from 0 to 4.');
    await _ensureDraftVisible(tester, validation);
    expect(jsonEncode(fake.programDraft), savedDraft);
  });

  testWidgets('unsaved program edits ask before leaving', (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramEditor(tester, fake);
    await tester.enterText(
      find.byKey(const Key('program_draft_day_name_0')),
      'Changed day',
    );
    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(tester, find.text('Unsaved changes'));
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextButton),
      ),
      findsNWidgets(2),
    );
    await tester.tap(find.byKey(const Key('program_draft_confirm_cancel')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('program_draft_save')), findsOneWidget);

    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_confirm_action')),
    );
    await tester.tap(find.byKey(const Key('program_draft_confirm_action')));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('write_program_action')),
    );
  });

  testWidgets('coach reorders and duplicates training days', (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramEditor(tester, fake);

    final Finder addDay = find.byKey(const Key('program_draft_add_day'));
    await _ensureDraftVisible(tester, addDay);
    expect(addDay.hitTestable(), findsOneWidget);
    await tester.tap(addDay);
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_day_name_1')));
    final Finder newDayName =
        find.byKey(const Key('program_draft_day_name_1'));
    await _ensureDraftVisible(tester, newDayName);
    await tester.enterText(newDayName, 'Lower A');
    final Finder duplicateDay =
        find.byKey(const Key('program_draft_day_duplicate_1'));
    await _ensureDraftVisible(tester, duplicateDay);
    expect(duplicateDay.hitTestable(), findsOneWidget);
    await tester.tap(duplicateDay);
    final Finder moveDayUp = find.byKey(const Key('program_draft_day_up_2'));
    await _ensureDraftVisible(tester, moveDayUp);
    expect(moveDayUp.hitTestable(), findsOneWidget);
    await tester.tap(moveDayUp);
    await tester.pumpAndSettle();
    final Finder save = find.byKey(const Key('program_draft_save'));
    await _ensureDraftVisible(tester, save);
    expect(save.hitTestable(), findsOneWidget);
    await tester.tap(save);
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final List<dynamic> days = fake.programDraft!['days'] as List<dynamic>;
    expect(days.map((dynamic day) => (day as Map)['day_name']), <String>[
      'Day 1',
      'Lower A copy',
      'Lower A',
    ]);
    expect(
        days.map((dynamic day) => (day as Map)['day_order']), <int>[1, 2, 3]);
    expect(fake.programDraft!['weekly_frequency'], 3);
  });

  testWidgets('editing a legacy Cardio note saves structured minutes',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = _programDraftForEditorTest();
    await _openProgramEditor(tester, fake);
    final Finder minutes =
        find.byKey(const Key('program_draft_cardio_minutes_0'));
    await tester.ensureVisible(minutes);
    await tester.enterText(minutes, '40');
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final Map<String, dynamic> day =
        (fake.programDraft!['days'] as List<dynamic>).single as Map<String, dynamic>;
    expect(day['cardio'], isA<Map<String, dynamic>>());
    expect((day['cardio'] as Map<String, dynamic>)['minutes'], 40);
  });

  testWidgets('editing legacy Cardio persists settings before template save',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = _programDraftForEditorTest();
    await _openProgramEditor(tester, fake);
    final Finder minutes =
        find.byKey(const Key('program_draft_cardio_minutes_0'));
    await tester.ensureVisible(minutes);
    await tester.enterText(minutes, '40');
    await tester.tap(find.byKey(const Key('program_draft_save_as_template')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_template_save_sheet')));
    await tester.enterText(
      find.byKey(const Key('program_template_save_name')),
      'Cardio template',
    );
    await tester.tap(find.byKey(const Key('program_template_save_confirm')));
    await _pumpUntilFound(tester, find.text('Template saved.'));

    final FakeRequest savedDraft = fake.adapter.requests.lastWhere(
      (FakeRequest request) =>
          request.method == 'PUT' && request.path.endsWith('/program-draft'),
    );
    final Map<String, dynamic> day =
        (savedDraft.body['days'] as List<dynamic>).single as Map<String, dynamic>;
    expect(day['cardio'], isA<Map<String, dynamic>>());
    expect((day['cardio'] as Map<String, dynamic>)['minutes'], 40);
  });

  testWidgets('switching Cardio machines clears incompatible settings',
      (tester) async {
    final Map<String, dynamic> draft = _programDraftForEditorTest();
    (draft['days'] as List<dynamic>).single['cardio'] = <String, dynamic>{
      'machine': 'treadmill', 'minutes': 25, 'speed_kmh': 5.0,
      'incline_pct': 10.0,
    };
    final FakeMayosApi fake = _coachFake()..programDraft = draft;
    await _openProgramEditor(tester, fake);
    final Finder machine =
        find.byKey(const Key('program_draft_cardio_machine_0'));
    await _ensureDraftVisible(tester, machine);
    await tester.tap(machine);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bike').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final Map<String, dynamic> day =
        (fake.programDraft!['days'] as List<dynamic>).single as Map<String, dynamic>;
    final Map<String, dynamic> cardio = day['cardio'] as Map<String, dynamic>;
    expect(cardio['machine'], 'bike');
    expect(cardio['speed_kmh'], isNull);
    expect(cardio['incline_pct'], isNull);
  });

  testWidgets('coach saves warm-up movements and the day cardio note',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _openProgramEditor(tester, fake);

    final Finder addWarmup =
        find.byKey(const Key('program_draft_warmup_add_0'));
    await _ensureDraftVisible(tester, addWarmup);
    await tester.tap(addWarmup);
    final Finder movementName =
        find.byKey(const Key('program_draft_warmup_name_0_0'));
    await _pumpUntilFound(tester, movementName);
    await tester.ensureVisible(movementName);
    await tester.enterText(movementName, 'Band Pull Apart');
    final Finder movementNotes =
        find.byKey(const Key('program_draft_warmup_notes_0_0'));
    await _pumpUntilFound(tester, movementNotes);
    await tester.ensureVisible(movementNotes);
    await tester.enterText(movementNotes, 'Easy pace');
    await tester.ensureVisible(
      find.byKey(const Key('program_draft_warmup_add_0')),
    );
    await _ensureDraftVisible(tester, addWarmup);
    await tester.tap(addWarmup);
    final Finder secondMovementName =
        find.byKey(const Key('program_draft_warmup_name_0_1'));
    await _pumpUntilFound(tester, secondMovementName);
    await tester.ensureVisible(secondMovementName);
    await tester.enterText(secondMovementName, 'Cat-Cow');
    final Finder moveWarmupUp =
        find.byKey(const Key('program_draft_warmup_up_0_1'));
    await tester.ensureVisible(moveWarmupUp);
    await _ensureDraftVisible(tester, moveWarmupUp);
    expect(moveWarmupUp.hitTestable(), findsOneWidget);
    await tester.tap(moveWarmupUp);
    final Finder cardioMachine =
        find.byKey(const Key('program_draft_cardio_machine_0'));
    await _pumpUntilFound(tester, cardioMachine);
    await tester.ensureVisible(cardioMachine);
    await tester.tap(cardioMachine);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bike').last);
    await tester.pumpAndSettle();
    final Finder cardioMinutes =
        find.byKey(const Key('program_draft_cardio_minutes_0'));
    await tester.ensureVisible(cardioMinutes);
    await tester.enterText(cardioMinutes, '10');
    final Finder cardioLevel =
        find.byKey(const Key('program_draft_cardio_level_0'));
    await tester.ensureVisible(cardioLevel);
    await tester.enterText(cardioLevel, '4');
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pumpAndSettle();
    final Finder save = find.byKey(const Key('program_draft_save'));
    await _ensureDraftVisible(tester, save);
    expect(save.hitTestable(), findsOneWidget);
    await tester.tap(save);
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final Map<String, dynamic> day =
        (fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>;
    final List<dynamic> movements = day['warmup_exercises'] as List<dynamic>;
    expect(
      movements.map((dynamic movement) => (movement as Map)['exercise_name']),
      <String>['Cat-Cow', 'Band Pull Apart'],
    );
    final Map<String, dynamic> bandMovement =
        movements[1] as Map<String, dynamic>;
    expect(bandMovement['sets'], 2);
    expect(bandMovement['reps'], 10);
    expect(bandMovement['rest_seconds'], 45);
    expect(bandMovement['notes'], 'Easy pace');
    expect(day['cardio'], <String, dynamic>{
      'machine': 'bike', 'minutes': 10, 'minutes_max': null,
      'speed_kmh': null, 'incline_pct': null, 'level': 4,
      'watts': null, 'distance_m': null,
    });

    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('write_program_action')),
    );
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('write_program_action')));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_name_0_0')),
    );
    expect(
      tester
          .widget<TextField>(
              find.byKey(const Key('program_draft_warmup_name_0_0')))
          .controller!
          .text,
      'Cat-Cow',
    );
    expect(
      tester
          .widget<DropdownButtonFormField<String>>(cardioMachine)
          .initialValue,
      'bike',
    );
  });

  testWidgets('coach reorders and duplicates exercises within a training day',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    fake.programDraft = <String, dynamic>{
      'program_name': 'Custom program',
      'split_type': 'custom',
      'weekly_frequency': 1,
      'instructions': '',
      'days': <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper A',
          'day_order': 1,
          'warmup_exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_name': 'Cat-Cow',
              'sets': 2,
              'reps': 8,
              'rest_seconds': 30,
              'notes': 'Easy pace',
            },
          ],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'target_sets': 3,
              'target_reps_min': 6,
              'target_reps_max': 8,
              'target_rir': 2,
            },
            <String, dynamic>{
              'exercise_id': 'barbell_row',
              'exercise_name': 'Barbell Row',
              'target_sets': 3,
              'target_reps_min': 8,
              'target_reps_max': 10,
              'target_rir': 2,
            },
          ],
          'cardio': 'Cycle for 10 minutes',
        },
      ],
    };
    await _openProgramEditor(tester, fake);

    expect(find.byTooltip('Exercise actions'), findsNWidgets(2));
    expect(find.byTooltip('Reorder exercise'), findsNWidgets(2));
    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_duplicate_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_duplicate_0_0')),
    );
    final Finder thirdExerciseHandle =
        find.byKey(const Key('program_draft_exercise_reorder_0_2'));
    final Finder firstExerciseHandle =
        find.byKey(const Key('program_draft_exercise_reorder_0_0'));
    await _pumpUntilFound(tester, thirdExerciseHandle);
    tester.view.physicalSize = const Size(1080, 7200);
    await tester.pump();
    final Offset dragDelta = tester.getCenter(firstExerciseHandle) -
        tester.getCenter(thirdExerciseHandle);
    await tester.drag(
      thirdExerciseHandle,
      dragDelta,
    );
    await tester.pumpAndSettle();
    expect(
      tester.getTopLeft(find.text('Barbell Row')).dy,
      lessThan(tester.getTopLeft(find.text('Bench Press').first).dy),
    );
    await _expectDraftUnsaved(tester);
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final List<dynamic> exercises =
        ((fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>)['exercises'] as List<dynamic>;
    expect(
      exercises.map((dynamic exercise) => (exercise as Map)['exercise_id']),
      <String>['barbell_row', 'bench_press', 'bench_press'],
    );
    final Map<String, dynamic> savedDay =
        (fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>;
    expect(
      (savedDay['warmup_exercises'] as List<dynamic>)
          .map((dynamic movement) => (movement as Map)['exercise_name']),
      <String>['Cat-Cow'],
    );
    expect(savedDay['cardio'], 'Cycle for 10 minutes');
  });

  testWidgets('coach swaps an exercise in place and keeps edited prescription',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Custom program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'body_part': 'Chest',
                'equipment': 'barbell',
                'note': 'Old identity note',
                'video_url': 'https://example.com/old',
                'is_coach_exercise': true,
                'image_path': 'old/image.jpg',
                'target_sets': 3,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2,
                'warmup_sets': 2,
                'rest_seconds': 120,
                'tempo': '2-0-2',
                'notes': 'Old prescription note',
                'suggested_substitutes': <String>['cable_fly'],
              },
              <String, dynamic>{
                'exercise_id': 'cable_fly',
                'exercise_name': 'Cable Fly',
                'target_sets': 2,
                'target_reps_min': 10,
                'target_reps_max': 12,
                'target_rir': 2,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    await tester.enterText(
      find.byKey(const Key('program_draft_sets_0_0')),
      '5',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_reps_0_0')),
      '4-6',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_rir_0_0')),
      '1.5',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_exercise_warmup_sets_0_0')),
      '3',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_rest_0_0')),
      '90',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_tempo_0_0')),
      '3-1-1',
    );
    await tester.enterText(
      find.byKey(const Key('program_draft_notes_0_0')),
      'Keep the pause.',
    );
    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_swap_0_0')),
    );
    await tester.tap(find.byKey(const Key('program_draft_exercise_swap_0_0')));
    await _selectCatalogExercise(tester, 'Machine Row');
    await _pumpUntilFound(tester, find.text('Machine Row'));
    expect(find.byKey(const Key('program_draft_sets_0_0')), findsOneWidget);
    await _expectDraftUnsaved(tester);

    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));
    final List<dynamic> exercises =
        ((fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>)['exercises'] as List<dynamic>;
    final Map<String, dynamic> swapped =
        exercises.first as Map<String, dynamic>;
    expect(exercises, hasLength(2));
    expect(swapped['exercise_id'], 'machine_row');
    expect(swapped['exercise_name'], 'Machine Row');
    expect(swapped['body_part'], 'Back');
    expect(swapped['equipment'], 'leverage machine');
    expect(swapped['image_path'], 'images/machine_row.jpg');
    expect(swapped['video_url'], isNull);
    expect(swapped['is_coach_exercise'], isFalse);
    expect(swapped['note'], isNull);
    expect(swapped['target_sets'], 5);
    expect(swapped['target_reps_min'], 4);
    expect(swapped['target_reps_max'], 6);
    expect(swapped['target_rir'], 1.5);
    expect(swapped['warmup_sets'], 3);
    expect(swapped['rest_seconds'], 90);
    expect(swapped['tempo'], '3-1-1');
    expect(swapped['notes'], 'Keep the pause.');
    expect(swapped['suggested_substitutes'], isEmpty);
    expect((exercises[1] as Map<String, dynamic>)['exercise_id'], 'cable_fly');
  });

  testWidgets('canceling Swap exercise leaves the Program draft unchanged',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Custom program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'target_sets': 3,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_swap_0_0')),
    );
    await tester.tap(find.byKey(const Key('program_draft_exercise_swap_0_0')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('coach_exercise_search')));
    await tester.tap(find.text('Cancel').last);
    await tester.pumpAndSettle();

    expect(find.text('Bench Press'), findsOneWidget);
    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('write_program_action')),
    );
    expect(find.text('Unsaved changes'), findsNothing);
    final Map<String, dynamic> originalExercise =
        (((fake.programDraft!['days'] as List<dynamic>).single
                as Map<String, dynamic>)['exercises'] as List<dynamic>)
            .single as Map<String, dynamic>;
    expect(originalExercise['exercise_id'], 'bench_press');
    expect(originalExercise['exercise_name'], 'Bench Press');
  });

  testWidgets('coach inserts exercises above and below and can cancel',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Custom program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'target_sets': 4,
                'target_reps_min': 8,
                'target_reps_max': 10,
                'target_rir': 2,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('coach_exercise_search')),
    );
    await tester.tap(find.text('Cancel').last);
    await tester.pumpAndSettle();
    expect(
      find.byKey(const Key('program_draft_exercise_menu_0_1')),
      findsNothing,
    );

    await tester.tap(
      find.byKey(const Key('program_draft_exercise_menu_0_0')),
    );
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_insert_above_0_0')),
    );
    await _selectCatalogExercise(tester, 'Bicep Curl');
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_sets_0_0')));
    final Finder originalMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_1'));
    await _ensureDraftVisible(tester, originalMenu);
    await tester.tap(
      originalMenu,
    );
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_insert_below_0_1')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_insert_below_0_1')),
    );
    await _selectCatalogExercise(tester, 'Cable Fly');
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_sets_0_2')));
    await _expectDraftUnsaved(tester);
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final List<dynamic> exercises =
        ((fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>)['exercises'] as List<dynamic>;
    expect(
      exercises.map((dynamic exercise) => (exercise as Map)['exercise_id']),
      <String>['bicep_curl', 'bench_press', 'cable_fly'],
    );
    expect(
      exercises.map((dynamic exercise) => (exercise as Map)['exercise_name']),
      <String>['Bicep Curl', 'Bench Press', 'Cable Fly'],
    );
    expect((exercises.first as Map)['target_sets'], 2);
    expect((exercises.first as Map)['target_reps_min'], 8);
    expect((exercises.first as Map)['target_reps_max'], 12);
    expect((exercises.first as Map)['target_rir'], 2);
    expect((exercises.first as Map)['warmup_sets'], 0);
    expect((exercises.first as Map)['rest_seconds'], 180);
    expect((exercises.first as Map)['suggested_substitutes'], isEmpty);
  });

  testWidgets('coach exercise menu duplicates and deletes exercises',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Custom program',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'target_sets': 3,
                'target_reps_min': 6,
                'target_reps_max': 8,
                'target_rir': 2,
              },
            ],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);

    final Finder exerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_0'));
    await _ensureDraftVisible(tester, exerciseMenu);
    await tester.tap(exerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_exercise_swap_0_0')),
    );
    expect(find.text('Swap exercise'), findsOneWidget);
    expect(find.text('Insert exercise above'), findsOneWidget);
    expect(find.text('Insert exercise below'), findsOneWidget);
    expect(find.text('Duplicate'), findsOneWidget);
    expect(find.text('Delete'), findsOneWidget);
    await tester.tap(
      find.byKey(const Key('program_draft_exercise_duplicate_0_0')),
    );
    await _pumpUntilFound(
        tester, find.byKey(const Key('program_draft_exercise_menu_0_1')));
    final Finder secondExerciseMenu =
        find.byKey(const Key('program_draft_exercise_menu_0_1'));
    await _ensureDraftVisible(tester, secondExerciseMenu);
    await tester.tap(secondExerciseMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_remove_0_1')),
    );
    await tester.tap(find.byKey(const Key('program_draft_remove_0_1')));
    await tester.pumpAndSettle();
    final Finder save = find.byKey(const Key('program_draft_save'));
    await tester.ensureVisible(save);
    await tester.tap(save);
    await _pumpUntilFound(tester, find.text('Draft saved.'));

    final List<dynamic> exercises =
        ((fake.programDraft!['days'] as List<dynamic>).single
            as Map<String, dynamic>)['exercises'] as List<dynamic>;
    expect(exercises, hasLength(1));
    expect((exercises.single as Map)['exercise_id'], 'bench_press');
  });

  testWidgets('warm-up menu inserts and removes empty movements in Arabic',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..displayLanguage = 'ar'
      ..programDraft = <String, dynamic>{
        'program_name': 'برنامج تدريبي',
        'split_type': 'custom',
        'weekly_frequency': 1,
        'instructions': '',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper A',
            'day_order': 1,
            'warmup_exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_name': 'Cat-Cow',
                'sets': 2,
                'reps': 8,
                'rest_seconds': 30,
                'notes': null,
              },
            ],
            'exercises': <dynamic>[],
            'cardio': null,
          },
        ],
      };
    await _openProgramEditor(tester, fake);
    tester.view.physicalSize = const Size(720, 1600);
    await tester.pump(const Duration(milliseconds: 100));

    final Finder firstMovementMenu =
        find.byKey(const Key('program_draft_warmup_menu_0_0'));
    expect(find.byTooltip('إجراءات حركة الإحماء'), findsOneWidget);
    await tester.tap(firstMovementMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_insert_below_0_0')),
    );
    expect(find.text('إضافة حركة إحماء قبل'), findsOneWidget);
    expect(find.text('إضافة حركة إحماء بعد'), findsOneWidget);
    await tester.tap(
      find.byKey(const Key('program_draft_warmup_insert_below_0_0')),
    );
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_name_0_1')),
    );
    await tester.pumpAndSettle();
    await tester.tap(firstMovementMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_insert_above_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_warmup_insert_above_0_0')),
    );
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_name_0_2')),
    );
    expect(tester.takeException(), isNull);
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<TextField>(
            find.byKey(const Key('program_draft_warmup_name_0_0')),
          )
          .controller!
          .text,
      '',
    );
    expect(
      tester
          .widget<TextField>(
            find.byKey(const Key('program_draft_warmup_name_0_1')),
          )
          .controller!
          .text,
      'Cat-Cow',
    );
    await tester.tap(firstMovementMenu);
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('program_draft_warmup_remove_0_0')),
    );
    await tester.tap(
      find.byKey(const Key('program_draft_warmup_remove_0_0')),
    );
    await tester.pumpAndSettle();
    final Finder save = find.byKey(const Key('program_draft_save'));
    await tester.ensureVisible(save);
    await tester.tap(save);
    await _pumpUntilFound(tester, find.text('تم حفظ المسودة.'));

    final List<dynamic> warmups = ((fake.programDraft!['days'] as List<dynamic>)
        .single as Map<String, dynamic>)['warmup_exercises'] as List<dynamic>;
    expect(
      warmups.map((dynamic movement) => (movement as Map)['exercise_name']),
      <String>['Cat-Cow', ''],
    );
    expect((warmups.last as Map)['sets'], 2);
    expect((warmups.last as Map)['reps'], 10);
    expect((warmups.last as Map)['rest_seconds'], 45);
  });

  for (final String languageCode in <String>['en', 'ar']) {
    testWidgets(
      '$languageCode coach editor labels working sets and localizes fields',
      (tester) async {
        final bool isArabic = languageCode == 'ar';
        final FakeMayosApi fake = _coachFake()..displayLanguage = languageCode;
        fake.programDraft = <String, dynamic>{
          'program_name': 'Custom program',
          'split_type': 'custom',
          'weekly_frequency': 1,
          'instructions': '',
          'days': <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Upper A',
              'day_order': 1,
              'warmup_exercises': <dynamic>[],
              'exercises': <Map<String, dynamic>>[
                <String, dynamic>{
                  'exercise_id': 'bench_press',
                  'exercise_name': 'Bench Press',
                  'target_sets': 2,
                  'target_reps_min': 8,
                  'target_reps_max': 10,
                  'target_rir': 2,
                },
              ],
              'cardio': null,
            },
          ],
        };
        await _openProgramEditor(tester, fake);

        expect(
          find.text(isArabic ? 'مجموعات التدريب' : 'Working sets'),
          findsNWidgets(2),
        );
        expect(
          find.text(isArabic ? 'التكرارات أو النطاق' : 'Reps or range'),
          findsOneWidget,
        );
        expect(
          find.text(isArabic ? 'RIR المستهدف' : 'Target RIR'),
          findsOneWidget,
        );
        expect(
          find.text(
            isArabic ? 'جهاز الكارديو' : 'Cardio machine',
          ),
          findsOneWidget,
        );
        expect(
          find.byTooltip(isArabic ? 'إعادة ترتيب التمرين' : 'Reorder exercise'),
          findsOneWidget,
        );
        expect(
          Directionality.of(
            tester.element(find.byKey(const Key('program_draft_day_name_0'))),
          ),
          isArabic ? TextDirection.rtl : TextDirection.ltr,
        );
      },
    );
  }

  testWidgets('coach editor lays out at phone and desktop widths',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    fake.programDraft = <String, dynamic>{
      'program_name': 'Custom program',
      'split_type': 'custom',
      'weekly_frequency': 1,
      'instructions': '',
      'days': <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper A',
          'day_order': 1,
          'warmup_exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_name': 'Band Pull Apart',
              'sets': 2,
              'reps': 10,
              'rest_seconds': 45,
              'notes': 'Easy pace',
            },
          ],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'target_sets': 3,
              'target_reps_min': 6,
              'target_reps_max': 8,
              'target_rir': 2,
              'warmup_sets': 2,
              'rest_seconds': 150,
              'tempo': '3-1-1',
              'notes': 'Pause on the chest',
            },
          ],
          'cardio': 'Cycle for 10 minutes',
        },
      ],
    };
    await _openProgramEditor(tester, fake);

    tester.view.physicalSize = const Size(720, 1600);
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.takeException(), isNull);

    tester.view.physicalSize = const Size(2560, 1800);
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.takeException(), isNull);
  });

  testWidgets('coach sees validation beside the offending training day',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraftPublishError = <String, dynamic>{
        'errors': <Map<String, dynamic>>[
          <String, dynamic>{
            'code': 'invalid_day_order',
            'location': <String, dynamic>{
              'day_index': 1,
              'exercise_index': null,
              'field': 'day_order',
            },
          },
        ],
      };
    await _openProgramEditor(tester, fake);
    await tester.tap(find.byKey(const Key('program_draft_add_day')));
    await tester.tap(find.byKey(const Key('program_draft_publish')));
    await _pumpUntilFound(
      tester,
      find.text(
          'Publish this Training program now? It will become the active program.'),
    );
    await tester.tap(find.text('Publish').last);

    await _pumpUntilFound(
      tester,
      find.text('A program must have 1 to 5 training days.'),
    );
    expect(
      find.text('A program must have 1 to 5 training days.'),
      findsOneWidget,
    );
  });

  testWidgets('coach generates a draft, edits it, then publishes it',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(tester, fake);

    // The coach shell opens on the Roster tab (#119).
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));

    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('generate_draft_action')));
    await _pumpUntilFound(tester, find.text('Rep range preference'));

    expect(find.text('Days per week'), findsOneWidget);
    expect(find.text('Split'), findsOneWidget);
    await tester.tap(find.byKey(const Key('generate_draft_confirm_button')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_draft_save')));

    expect(fake.programVersion, isNull);
    expect(fake.programDraftGenerationRequests, 1);
    await tester.enterText(
      find.byKey(const Key('program_draft_day_name_0')),
      'Edited Full A',
    );
    await tester.tap(find.byKey(const Key('program_draft_save')));
    await _pumpUntilFound(tester, find.text('Draft saved.'));
    expect((fake.programDraft!['days'] as List<dynamic>).first['day_name'],
        'Edited Full A');
    await tester.tap(find.byKey(const Key('program_draft_publish')));
    await _pumpUntilFound(
      tester,
      find.text(
          'Publish this Training program now? It will become the active program.'),
    );
    await tester.tap(find.text('Publish').last);
    await _pumpUntilFound(tester, find.text('Published program version 1'));

    expect(find.text('Published program version 1'), findsOneWidget);
    expect(fake.programVersion, 1);
    expect(fake.programPublishedByCoachAccountId, 'account-alice');
    expect(fake.programDraft, isNull);
    expect(fake.programDaysOverride!.first['day_name'], 'Edited Full A');
  });

  testWidgets('Split picker updates with days and sends the selected id',
      (tester) async {
    final FakeMayosApi fake = _coachFake();
    await _pumpApp(tester, fake);

    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('generate_draft_action')));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('generate_draft_confirm_button')),
    );

    await tester.tap(find.byKey(const Key('generate_draft_frequency_field')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('2').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('generate_draft_split_field')));
    await tester.pumpAndSettle();
    expect(find.text('PPL'), findsNothing);
    await tester.tap(find.text('Auto').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('generate_draft_frequency_field')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('3').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('generate_draft_split_field')));
    await tester.pumpAndSettle();
    expect(find.text('PPL'), findsOneWidget);
    await tester.tap(find.text('PPL'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('generate_draft_rep_field')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('High').last);
    await tester.pumpAndSettle();
    final Finder cardioType =
        find.byKey(const Key('generate_draft_cardio_type_field'));
    await tester.ensureVisible(cardioType);
    await tester.tap(cardioType);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Intervals').last);
    await tester.pumpAndSettle();
    final Finder cardioDays =
        find.byKey(const Key('generate_draft_cardio_days_field'));
    await tester.ensureVisible(cardioDays);
    await tester.tap(cardioDays);
    await tester.pumpAndSettle();
    await tester.tap(find.text('2').last);
    await tester.pumpAndSettle();
    final Finder cardioMinutes =
        find.byKey(const Key('generate_draft_cardio_minutes_field'));
    await tester.ensureVisible(cardioMinutes);
    await tester.enterText(cardioMinutes, '25');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('generate_draft_confirm_button')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_draft_save')));

    final List<FakeRequest> generationRequests = fake.adapter.requests
        .where((FakeRequest request) =>
            request.path.endsWith('/program-draft/generate'))
        .toList(growable: false);
    expect(generationRequests, hasLength(1));
    expect(generationRequests.single.body, containsPair('split_id', 'ppl'));
    expect(generationRequests.single.body,
        containsPair('rep_preference_override', 'high'));
    expect(
        generationRequests.single.body, containsPair('frequency_override', 3));
    expect(generationRequests.single.body, containsPair('cardio_days', 2));
    expect(generationRequests.single.body, containsPair('cardio_minutes', 25));
    expect(generationRequests.single.body,
        containsPair('cardio_type', 'intervals'));
    expect(generationRequests.single.body,
        containsPair('cardio_custom_note', null));
  });

  testWidgets('generating over a draft asks before replacing it',
      (tester) async {
    final FakeMayosApi fake = _coachFake()
      ..programDraft = <String, dynamic>{
        'program_name': 'Existing plan',
        'split_type': 'Full Body',
        'weekly_frequency': 3,
        'instructions': '',
        'generation_options': <String, dynamic>{
          'days': 3,
          'split_id': 'ppl',
          'rep_preference': 'high',
          'cardio_days': 2,
          'cardio_minutes': 25,
          'cardio_type': 'custom',
          'cardio_custom_note': 'Bike as tolerated',
        },
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Saved day',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <dynamic>[],
            'cardio': null,
          },
        ],
      };
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('generate_draft_action')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('generate_draft_confirm_button')));
    expect(find.text('PPL'), findsOneWidget);
    expect(find.text('High'), findsOneWidget);
    expect(
      tester
          .widget<DropdownButtonFormField<int>>(
            find.byKey(const Key('generate_draft_cardio_days_field')),
          )
          .initialValue,
      2,
    );
    expect(
      tester
          .widget<TextField>(
            find.byKey(const Key('generate_draft_cardio_minutes_field')),
          )
          .controller!
          .text,
      '25',
    );
    expect(
      tester
          .widget<DropdownButtonFormField<String>>(
            find.byKey(const Key('generate_draft_cardio_type_field')),
          )
          .initialValue,
      'custom',
    );
    expect(find.text('Bike as tolerated'), findsOneWidget);
    expect(
      tester
          .widget<DropdownButtonFormField<int>>(
            find.byKey(const Key('generate_draft_frequency_field')),
          )
          .initialValue,
      3,
    );
    await tester.tap(find.byKey(const Key('generate_draft_confirm_button')));
    await _pumpUntilFound(
        tester, find.text('Replace the current Program draft?'));
    expect(
      find.text(
          'Generating a new draft will replace the current Program draft, including its days. Continue?'),
      findsOneWidget,
    );
    expect(fake.programDraft!['program_name'], 'Existing plan');
    await tester.tap(find.byKey(const Key('generate_draft_replace_confirm')));
    await _pumpUntilFound(tester, find.byKey(const Key('program_draft_save')));

    final List<FakeRequest> generationRequests = fake.adapter.requests
        .where((FakeRequest request) =>
            request.path.endsWith('/program-draft/generate'))
        .toList(growable: false);
    expect(generationRequests, hasLength(2));
    expect(
        generationRequests.first.query, isNot(containsPair('replace', true)));
    expect(generationRequests.last.query, containsPair('replace', true));
    expect(generationRequests.last.body, containsPair('split_id', 'ppl'));
    expect(generationRequests.last.body,
        containsPair('rep_preference_override', 'high'));
    expect(generationRequests.last.body, containsPair('frequency_override', 3));
    expect(fake.programVersion, isNull);
  });

  testWidgets(
      'declining replacement keeps the existing draft and sends no second request',
      (tester) async {
    final Map<String, dynamic> existingDraft = <String, dynamic>{
      'program_name': 'Existing plan',
      'split_type': 'Full Body',
      'weekly_frequency': 1,
      'instructions': '',
      'days': <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Saved day',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <dynamic>[],
          'cardio': null,
        },
      ],
    };
    final FakeMayosApi fake = _coachFake()..programDraft = existingDraft;
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('Active assignments'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('Weekly volume'));
    await _openProgramSegment(tester);
    await tester.tap(find.byKey(const Key('generate_draft_action')));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('generate_draft_confirm_button')),
    );
    await tester.tap(find.byKey(const Key('generate_draft_confirm_button')));
    await _pumpUntilFound(
        tester, find.text('Replace the current Program draft?'));

    expect(fake.programDraft!['program_name'], 'Existing plan');
    await tester.tap(find.text('Cancel').last);
    await tester.pumpAndSettle();

    final List<FakeRequest> generationRequests = fake.adapter.requests
        .where((FakeRequest request) =>
            request.path.endsWith('/program-draft/generate'))
        .toList(growable: false);
    expect(generationRequests, hasLength(1));
    expect(fake.programDraft!['program_name'], 'Existing plan');
    expect(fake.programDraft!['days'], existingDraft['days']);
    expect(find.byKey(const Key('program_draft_save')), findsNothing);
  });

  testWidgets('Generate draft labels are localized in Arabic', (tester) async {
    final FakeMayosApi fake = _coachFake()..displayLanguage = 'ar';
    await _pumpApp(tester, fake);
    await _pumpUntilFound(tester, find.text('علاقات التدريب النشطة'));
    await tester.tap(find.text('bob'));
    await _pumpUntilFound(tester, find.text('الحجم الأسبوعي'));
    await _openProgramSegment(tester, label: 'البرنامج التدريبي');
    await tester.tap(find.byKey(const Key('generate_draft_action')));
    await _pumpUntilFound(tester, find.text('تفضيل نطاق التكرارات'));

    expect(find.text('أيام التدريب أسبوعيًا'), findsOneWidget);
    expect(find.text('أيام تمارين اللياقة'), findsOneWidget);
    expect(find.text('نوع تمارين اللياقة'), findsOneWidget);
    expect(find.text('التقسيمة'), findsOneWidget);
    expect(find.text('إنشاء'), findsOneWidget);
    expect(find.text('تلقائي'), findsOneWidget);
    await tester.tap(find.byKey(const Key('generate_draft_split_field')));
    await tester.pumpAndSettle();
    expect(find.text('كامل الجسم'), findsOneWidget);
    expect(find.text('علوي / سفلي'), findsOneWidget);
    expect(find.text('أمامي / خلفي'), findsOneWidget);
  });

  testWidgets('profile shows and saves the intake rep preference values',
      (tester) async {
    final FakeMayosApi fake = _playerFake();
    fake.repPreference = 'low';
    await _pumpApp(tester, fake);

    await _openSettings(tester);
    await tester.tap(find.text('Training profile'));
    await _pumpUntilFound(tester, find.text('Rep preference'));

    expect(tester.takeException(), isNull);
    expect(find.text('Low'), findsOneWidget);

    await _tapScrolled(tester, find.text('Low'));
    await _pumpUntilFound(tester, find.text('High'));
    await tester.tap(find.text('High').last);
    await tester.pump(const Duration(milliseconds: 300));
    await _tapScrolled(tester, find.text('Save profile'));
    await _pumpUntilFound(tester, find.text('This rebuilds your program'));
    await tester.tap(find.byKey(const Key('profile_rebuild_confirm_button')));
    await _pumpUntilFound(tester, find.text('High'));

    expect(fake.repPreference, 'high');
  });

  testWidgets('profile confirms changed Equipment access and rebuilds',
      (tester) async {
    final FakeMayosApi fake = _playerFake();
    fake.equipmentAccess = 'Home gym';
    await _pumpApp(tester, fake);

    await _openSettings(tester);
    await tester.tap(find.text('Training profile'));
    await _pumpUntilFound(tester, find.text('Equipment access'));

    expect(find.text('Home gym'), findsOneWidget);
    await _tapScrolled(tester, find.text('Save profile'));
    await _pumpUntilFound(tester, find.text('Profile saved.'));
    expect(fake.profileUpdateBodies.last, isNot(contains('equipment_access')));

    await _tapScrolled(tester, find.byKey(const Key('equipment_access_dropdown')));
    await _pumpUntilFound(tester, find.text('Bodyweight only'));
    await tester.tap(find.text('Bodyweight only').last);
    await tester.pump(const Duration(milliseconds: 300));
    await _tapScrolled(tester, find.text('Save profile'));
    await _pumpUntilFound(tester, find.text('This rebuilds your program'));
    await tester.tap(find.byKey(const Key('profile_rebuild_confirm_button')));
    await _pumpUntilFound(tester, find.text('Program rebuilt.'));

    expect(fake.equipmentAccess, 'Bodyweight only');
    expect(
        fake.profileUpdateBodies.last['equipment_access'], 'Bodyweight only');
    expect(fake.profileRebuildCalls, 1);
    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(tester, find.text('Appearance'));
    await tester.tap(find.byTooltip('Back').hitTestable().last);
    await _pumpUntilFound(tester, find.text('Home'));
    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Rebuilt program 1'));
    expect(find.text('Rebuilt program 1'), findsOneWidget);
  });

  testWidgets('player program hides the version and keeps coach provenance',
      (tester) async {
    final FakeMayosApi fake = _playerFake();
    fake.programVersion = 6;
    fake.programPublishedByCoachAccountId = 'account-coach-1';
    await _pumpApp(tester, fake);

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Former coach'));

    expect(find.text('Version 6'), findsNothing);
    expect(find.text('Former coach'), findsOneWidget);
  });

  testWidgets('coach-controlled programs direct changes to the request flow',
      (tester) async {
    final FakeMayosApi fake = _playerFake();
    fake.programVersion = 6;
    fake.programPublishedByCoachAccountId = 'account-coach-1';
    fake.coachControlsProgram = true;
    fake.activeAssignmentId = 'assignment-1';
    fake.activeCoachDisplayName = 'Coach Alice';
    await _pumpApp(tester, fake);

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(
        tester, find.text('Your coach manages this program.'));

    expect(find.text('Request a change'), findsOneWidget);
    expect(find.text('Published by your coach'), findsOneWidget);
    expect(find.text('Regenerate program'), findsNothing);

    await tester.tap(find.text('Request a change'));
    await tester.pumpAndSettle();
    expect(find.text('Request a program change'), findsOneWidget);
  });

  testWidgets('player sees a program_published notice and can mark it read',
      (tester) async {
    final FakeMayosApi fake = _playerFake();
    fake.playerNotices.add(<String, dynamic>{
      'notice_id': 'notice-1',
      'assignment_id': 'assignment-1',
      'kind': 'program_published',
      'message': 'Your coach published program version 1.',
      'created_at': '2026-09-24T11:00:00Z',
      'read_at': null,
      'program_change_summary': <String, dynamic>{
        'version': 1,
        'unchanged': false,
        'changes': <Map<String, dynamic>>[
          <String, dynamic>{
            'type': 'exercise_replaced',
            'day': 'Lower 1',
            'before': 'Back Squat',
            'after': 'Safety Bar Squat',
          },
        ],
      },
    });
    await _pumpApp(tester, fake, logicalWidth: 1440, logicalHeight: 960);

    await _openSettings(tester);

    await tester.tap(find.byIcon(Icons.badge_outlined));
    await _pumpUntilFound(
        tester, find.text('Your coach published program version 1.'));

    expect(
        find.text('Your coach published program version 1.'), findsOneWidget);
    expect(
      find.textContaining('Back Squat → Safety Bar Squat on Lower 1'),
      findsOneWidget,
    );
    expect(find.text('View program'), findsOneWidget);
    expect(
      tester
          .widget<Text>(find.byKey(const Key('notice_caption_notice-1')))
          .textSpan!
          .toPlainText(),
      'Training program update · \u20662026-09-24\u2069',
    );

    final Finder markAllRead = find.text('Mark all read');
    await tester.ensureVisible(markAllRead);
    await tester.tap(markAllRead);
    await tester.pumpAndSettle();
    expect(fake.playerNotices.first['read_at'], isNotNull);
    expect(find.text('Mark all read'), findsNothing);

    await tester.tap(find.text('View program'));
    await _pumpUntilFound(tester, find.text('Upper/Lower 4x'));
  });

  test('malformed player-notice payloads fail closed with ApiException',
      () async {
    final FakeMayosApi fake = _playerFake();
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    await tokens.save('token-alice');
    final ApiClient client = ApiClient(
      tokens: tokens,
      baseUrl: 'http://test.local',
      adapter: fake.adapter,
    );

    fake.playerNotices.add(<String, dynamic>{'notice_id': 7});
    await expectLater(
      client.playerNotices(),
      throwsA(isA<ApiException>()),
    );
  });

  group('save as template (#307)', () {
    Future<void> openSaveSheetFromPlayerPage(
      WidgetTester tester,
      FakeMayosApi fake,
    ) async {
      await _pumpApp(tester, fake);
      await _pumpUntilFound(
        tester,
        find.text(fake.displayLanguage == 'ar'
            ? 'علاقات التدريب النشطة'
            : 'Active assignments'),
      );
      await tester.tap(find.text('bob'));
      await _openProgramSegment(
        tester,
        label: fake.displayLanguage == 'ar' ? 'البرنامج التدريبي' : 'Program',
      );
      await _pumpUntilFound(
        tester,
        find.text(fake.displayLanguage == 'ar'
            ? 'إجراءات البرنامج'
            : 'Program actions'),
      );
      await tester.tap(find.byKey(const Key('coach_program_save_as_template')));
      await _pumpUntilFound(
        tester,
        find.byKey(const Key('program_template_save_name')),
      );
    }

    testWidgets(
      'copies the active program, surfacing every note for review',
      (tester) async {
        final FakeMayosApi fake = _coachFake()
          ..coachActiveProgram =
              _coachActiveProgram(provenance: 'previous-coach');
        final Map<String, dynamic> program =
            fake.coachActiveProgram['program'] as Map<String, dynamic>;
        program['instructions'] = 'Progress steadily through the block.';
        (program['days'] as List<dynamic>).single['cardio'] =
            'Bike for ten minutes after lifting.';

        await openSaveSheetFromPlayerPage(tester, fake);

        // Free-text prescriptions and exercise notes are visible for review.
        expect(find.text('Program instructions'), findsOneWidget);
        expect(
            find.text('Week 1 · Full A · Cardio prescription'), findsOneWidget);
        expect(find.text('Week 1 · Full A · Squat'), findsOneWidget);
        expect(
          tester
              .widget<TextField>(
                find.byKey(const Key('program_template_save_note_0')),
              )
              .controller!
              .text,
          'Progress steadily through the block.',
        );
        expect(
          tester
              .widget<TextField>(
                find.byKey(const Key('program_template_save_note_1')),
              )
              .controller!
              .text,
          'Bike for ten minutes after lifting.',
        );
        await tester.enterText(
          find.byKey(const Key('program_template_save_note_0')),
          'Coach-edited progression cue.',
        );
        await tester.enterText(
          find.byKey(const Key('program_template_save_note_1')),
          '',
        );

        await tester.enterText(
          find.byKey(const Key('program_template_save_name')),
          'Full Body Base',
        );
        await tester
            .tap(find.byKey(const Key('program_template_save_confirm')));
        await _pumpUntilFound(tester, find.text('Template saved.'));

        expect(fake.lastProgramTemplateSaveSource, 'active');
        expect(fake.programTemplates, hasLength(1));
        expect(fake.programTemplates.single['name'], 'Full Body Base');
        final List<dynamic> notes =
            fake.lastProgramTemplateSaveBody!['notes'] as List<dynamic>;
        expect(notes, hasLength(2));
        expect(
          (notes[0] as Map<String, dynamic>)['value'],
          'Coach-edited progression cue.',
        );
        expect(
          (notes[0] as Map<String, dynamic>)['field'],
          'program_instructions',
        );
        expect(
          (notes[1] as Map<String, dynamic>)['value'],
          'Brace before each rep.',
        );
        expect(
          (notes[1] as Map<String, dynamic>)['field'],
          'exercise_notes',
        );
        expect(
          notes.any((dynamic note) =>
              (note as Map<String, dynamic>)['field'] == 'day_cardio'),
          isFalse,
        );
      },
    );

    testWidgets('clearing a note drops it instead of copying it silently',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..coachActiveProgram =
            _coachActiveProgram(provenance: 'previous-coach');

      await openSaveSheetFromPlayerPage(tester, fake);

      await tester.enterText(
        find.byKey(const Key('program_template_save_note_0')),
        '',
      );
      await tester.enterText(
        find.byKey(const Key('program_template_save_name')),
        'Clean template',
      );
      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      await _pumpUntilFound(tester, find.text('Template saved.'));

      expect(fake.lastProgramTemplateSaveBody!['notes'], isEmpty);
    });

    testWidgets('requires a template name before saving', (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');

      await openSaveSheetFromPlayerPage(tester, fake);

      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      await tester.pump();
      expect(find.text('Enter a template name.'), findsOneWidget);
      expect(fake.programTemplateSaveRequests, 0);
    });

    testWidgets('a denied save surfaces the failure and creates no template',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic')
        ..programTemplateSaveDenied = true;

      await openSaveSheetFromPlayerPage(tester, fake);

      await tester.enterText(
        find.byKey(const Key('program_template_save_name')),
        'Denied',
      );
      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      for (int i = 0; i < 12; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(fake.programTemplateSaveRequests, 1);
      expect(fake.programTemplates, isEmpty);
      expect(find.text('Template saved.'), findsNothing);
    });

    testWidgets('saving the open draft persists pending edits first',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..programDraft = <String, dynamic>{
          'program_name': 'Draft Block',
          'split_type': 'custom',
          'weeks': <Map<String, dynamic>>[
            <String, dynamic>{
              'week_name': 'Week 1',
              'week_order': 1,
              'days': <Map<String, dynamic>>[
                <String, dynamic>{
                  'day_name': 'Lower',
                  'day_order': 1,
                  'exercises': <Map<String, dynamic>>[
                    <String, dynamic>{
                      'exercise_id': 'sq',
                      'exercise_name': 'Squat',
                      'target_sets': 4,
                      'target_reps_min': 6,
                      'target_reps_max': 8,
                      'target_rir': 2.0,
                      'rest_seconds': 150,
                      'tempo': '3-1-1',
                      'notes': 'Brace before each rep',
                    },
                  ],
                },
              ],
            },
          ],
        };
      await _openProgramEditor(tester, fake);

      final Finder button =
          find.byKey(const Key('program_draft_save_as_template'));
      expect(button, findsOneWidget);

      await tester.enterText(
        find.byKey(const Key('program_draft_notes_0_0')),
        'Edited note',
      );
      await tester.tap(button);
      await _pumpUntilFound(
        tester,
        find.byKey(const Key('program_template_save_note_0')),
      );
      final TextField note = tester.widget<TextField>(
        find.byKey(const Key('program_template_save_note_0')),
      );
      expect(note.controller!.text, 'Edited note');

      await tester.enterText(
        find.byKey(const Key('program_template_save_name')),
        'From draft',
      );
      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      await _pumpUntilFound(tester, find.text('Template saved.'));

      expect(fake.programDraftReplaceRequests, 1);
      expect(fake.lastProgramTemplateSaveSource, 'draft');
      expect(fake.programTemplates.single['name'], 'From draft');
    });

    testWidgets('refuses to copy when the active program changed after review',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');

      await openSaveSheetFromPlayerPage(tester, fake);
      await tester.enterText(
        find.byKey(const Key('program_template_save_name')),
        'Stale',
      );
      // Another device republishes the active program between review and save.
      (fake.coachActiveProgram['program'] as Map<String, dynamic>)['version'] =
          8;
      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      for (int i = 0; i < 12; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(fake.programTemplateSaveRequests, 1);
      expect(fake.programTemplates, isEmpty);
      expect(find.text('Template saved.'), findsNothing);
    });

    testWidgets(
        'refuses to copy when the draft changed after the reviewed save',
        (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..programDraft = <String, dynamic>{
          'program_name': 'Draft Block',
          'split_type': 'custom',
          'weeks': <Map<String, dynamic>>[
            <String, dynamic>{
              'week_name': 'Week 1',
              'week_order': 1,
              'days': <Map<String, dynamic>>[
                <String, dynamic>{
                  'day_name': 'Lower',
                  'day_order': 1,
                  'exercises': <Map<String, dynamic>>[
                    <String, dynamic>{
                      'exercise_id': 'sq',
                      'exercise_name': 'Squat',
                      'target_sets': 4,
                      'target_reps_min': 6,
                      'target_reps_max': 8,
                      'target_rir': 2.0,
                      'rest_seconds': 150,
                      'tempo': '3-1-1',
                      'notes': 'Brace before each rep',
                    },
                  ],
                },
              ],
            },
          ],
        };
      fake.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path.endsWith('/program-draft/save-as-template')) {
          // A concurrent replace lands after this editor's own pending-edit save.
          fake.programDraftRevisionSeq++;
        }
      };
      await _openProgramEditor(tester, fake);

      await tester.enterText(
        find.byKey(const Key('program_draft_notes_0_0')),
        'Edited note',
      );
      await tester.tap(find.byKey(const Key('program_draft_save_as_template')));
      await _pumpUntilFound(
        tester,
        find.byKey(const Key('program_template_save_name')),
      );
      await tester.enterText(
        find.byKey(const Key('program_template_save_name')),
        'Stale draft',
      );
      await tester.tap(find.byKey(const Key('program_template_save_confirm')));
      for (int i = 0; i < 12; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }

      expect(fake.programDraftReplaceRequests, 1);
      expect(fake.programTemplates, isEmpty);
      expect(find.text('Template saved.'), findsNothing);
    });

    testWidgets('the action is localized in Arabic', (tester) async {
      final FakeMayosApi fake = _coachFake()
        ..displayLanguage = 'ar'
        ..coachActiveProgram = _coachActiveProgram(provenance: 'automatic');

      await openSaveSheetFromPlayerPage(tester, fake);

      expect(find.text('حفظ كقالب'), findsWidgets);
      expect(find.text('مراجعة النصوص والوصفات'), findsOneWidget);
    });
  });
}
