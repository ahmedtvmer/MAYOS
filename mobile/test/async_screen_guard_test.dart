import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'support/async_screen_guard.dart';

/// Known pre-existing findings in `mobile/lib` as of #1083 stage 1.
/// Key format: `"relative/path.dart Class.method kind"` -> count.
/// Stage 2 removes these as each screen is fixed; never add new entries here.
const Map<String, int> _asyncScreenGuardBaseline = <String, int>{
  'lib/src/app.dart _MayosAppState._initializeDisplayLanguage ref': 1,
  'lib/src/features/coach/coach_nutrition_segment.dart _CoachNutritionSegmentState._save ref': 1,
  'lib/src/features/coach/coach_nutrition_segment.dart _CoachNutritionSegmentState._save setState': 1,
  'lib/src/features/coach/coach_profile_screen.dart _CoachProfileScreenState._loadExtras ref': 1,
  'lib/src/features/coach/coach_program_draft_screen.dart _CoachProgramDraftScreenState._discardDraft ref': 1,
  'lib/src/features/coach/coach_program_draft_screen.dart _CoachProgramDraftScreenState._loadDraft ref': 1,
  'lib/src/features/coach/program_import_screen.dart _CoachProgramImportScreenState._createDraft ref': 1,
  'lib/src/features/coach/program_import_screen.dart _CoachProgramImportScreenState._createDraft setState': 1,
  'lib/src/features/coach/shared_program_chooser_screen.dart _SharedProgramChooserScreenState._prepare ref': 2,
  'lib/src/features/player/chat/chat_photo_proposal_card.dart _ChatPhotoProposalCardState._saveBodyComposition ref': 1,
  'lib/src/features/player/chat/chat_photo_proposal_card.dart _ChatPhotoProposalCardState._saveFood ref': 1,
  'lib/src/features/player/chat/chat_screen.dart _ChatScreenState._pickChatPhoto ref': 1,
  'lib/src/features/player/chat/chat_screen.dart _ChatScreenState._refreshProgramCache ref': 2,
  'lib/src/features/player/chat/chat_screen.dart _ChatScreenState._sendContent ref': 10,
  'lib/src/features/player/dashboard/dashboard_tab.dart _DashboardTabState._load ref': 5,
  'lib/src/features/player/profile/profile_screen.dart _ProfileScreenState._deleteInjury ref': 1,
  'lib/src/features/player/profile/profile_screen.dart _ProfileScreenState._markInjuryResolved ref': 1,
  'lib/src/features/player/profile/profile_screen.dart _ProfileScreenState._saveMovementRestrictions ref': 1,
  'lib/src/features/player/profile/profile_screen.dart _ProfileScreenState._saveMovementRestrictions setState': 1,
  'lib/src/features/player/profile/profile_screen.dart _ProfileScreenState._saveSchedule ref': 1,
  'lib/src/features/player/program/program_tab.dart _ProgramTabState._requestProgramSwap ref': 1,
  'lib/src/features/player/shell/player_shell.dart _PlayerShellState._showWhatsNewSheet ref': 3,
  'lib/src/features/player/workout/workout_logger_screen.dart _WorkoutLoggerScreenState._finishOperation ref': 1,
  'lib/src/features/player/workout/workout_logger_screen.dart _WorkoutLoggerScreenState._keepSwapInProgram setState': 2,
  'lib/src/features/player/workout/workout_logger_screen.dart _WorkoutLoggerScreenState._saveWebWorkout ref': 1,
  'lib/src/features/settings/push_settings_card.dart _AndroidReminderPromptState._turnOn ref': 1,
  'lib/src/features/settings/push_settings_card.dart _AndroidReminderSettingsCardState._save ref': 1,
  'lib/src/features/settings/push_settings_card.dart _AndroidReminderSettingsCardState._voice ref': 1,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._disable setState': 1,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._enable ref': 2,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._enable setState': 1,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._load ref': 1,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._load setState': 2,
  'lib/src/features/settings/push_settings_card.dart _PushSettingsCardState._save setState': 1,
};

void main() {
  group('async_screen_guard — must be found', () {
    test('crash pattern: await followed by ref.read with no mounted check', () {
      const String source = '''
class _NutritionTabState extends ConsumerState<NutritionTab> {
  Future<void> _load() async {
    final plan = await fetchPlan();
    final cost = ref.read(weeklyCostProvider);
    print('\$plan \$cost');
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(findings, hasLength(1));
      expect(findings.single.className, '_NutritionTabState');
      expect(findings.single.methodName, '_load');
      expect(findings.single.kind, AsyncScreenGuardKind.ref);
      expect(findings.single.line, 4);
    });

    test('await followed by setState with no mounted check in State<T>', () {
      const String source = '''
class _SimpleScreenState extends State<SimpleScreen> {
  Future<void> _refresh() async {
    await api.ping();
    setState(() {
      _ready = true;
    });
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(findings, hasLength(1));
      expect(findings.single.kind, AsyncScreenGuardKind.setState);
      expect(findings.single.line, 4);
    });

    test('second await after a mounted check requires a new mounted check', () {
      const String source = '''
class _WorkoutState extends ConsumerState<WorkoutScreen> {
  Future<void> _load() async {
    await stepOne();
    if (!mounted) return;
    await stepTwo();
    ref.read(summaryProvider);
    setState(() {});
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(
        findings.map((AsyncScreenGuardFinding f) => f.kind).toList(),
        <AsyncScreenGuardKind>[
          AsyncScreenGuardKind.ref,
          AsyncScreenGuardKind.setState,
        ],
      );
    });

    test('await in one branch of an if counts for code after the if', () {
      const String source = '''
class _BranchState extends ConsumerState<BranchScreen> {
  Future<void> _submit(bool confirm) async {
    if (confirm) {
      await showConfirmDialog();
    }
    setState(() => _busy = true);
    ref.read(apiProvider);
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(
        findings.map((AsyncScreenGuardFinding f) => f.kind).toList(),
        <AsyncScreenGuardKind>[
          AsyncScreenGuardKind.setState,
          AsyncScreenGuardKind.ref,
        ],
      );
    });

    test('await in a loop body counts for later iterations and after the loop', () {
      const String source = '''
class _LoopState extends State<LoopScreen> {
  Future<void> _syncAll(List<int> items) async {
    for (final int item in items) {
      setState(() => _current = item);
      await upload(item);
    }
    setState(() => _done = true);
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(findings, hasLength(2));
      expect(findings[0].line, 4);
      expect(findings[1].line, 7);
    });

    test('await in try counts for catch, finally, and code after try', () {
      const String source = '''
class _TryState extends ConsumerState<TryScreen> {
  Future<void> _save() async {
    try {
      await api.save();
    } catch (_) {
      setState(() => _failed = true);
    } finally {
      ref.read(busyProvider.notifier).state = false;
    }
    setState(() => _done = true);
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(
        findings.map((AsyncScreenGuardFinding f) => (f.line, f.kind)).toList(),
        <(int, AsyncScreenGuardKind)>[
          (6, AsyncScreenGuardKind.setState),
          (8, AsyncScreenGuardKind.ref),
          (10, AsyncScreenGuardKind.setState),
        ],
      );
    });

    test('async closure inside a sync method is checked independently', () {
      const String source = '''
class _ButtonState extends ConsumerState<ButtonScreen> {
  Widget build(BuildContext context) {
    return ElevatedButton(
      onPressed: () async {
        await submit();
        ref.invalidate(itemsProvider);
      },
      child: const Text('Go'),
    );
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(findings, hasLength(1));
      expect(findings.single.methodName, 'build');
      expect(findings.single.kind, AsyncScreenGuardKind.ref);
    });

    test('use outside if (mounted) block or in false branch of mounted ternary', () {
      const String source = '''
class _GuardScopeState extends ConsumerState<GuardScopeScreen> {
  Future<void> _run() async {
    await fetch();
    if (mounted) {
      setState(() => _ok = true);
    }
    setState(() => _after = true);
    final x = mounted ? null : ref.read(otherProvider);
  }
}
''';
      final List<AsyncScreenGuardFinding> findings =
          scanAsyncScreenSource(source, 'sample.dart');
      expect(
        findings.map((AsyncScreenGuardFinding f) => (f.line, f.kind)).toList(),
        <(int, AsyncScreenGuardKind)>[
          (7, AsyncScreenGuardKind.setState),
          (8, AsyncScreenGuardKind.ref),
        ],
      );
    });
  });

  group('async_screen_guard — must NOT be found', () {
    test('non-State / non-ConsumerState classes are ignored', () {
      const String source = '''
class PlainController {
  Future<void> load() async {
    await fetch();
    ref.read(apiProvider);
    setState(() {});
  }
}

class MyNotifier extends Notifier<int> {
  Future<void> refresh() async {
    await fetch();
    ref.read(apiProvider);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('arguments of the await expression run before the wait', () {
      const String source = '''
class _PreWaitState extends ConsumerState<PreWaitScreen> {
  Future<void> _load() async {
    final data = await ref.read(apiProvider).fetch(ref.read(idProvider));
    if (!mounted) return;
    setState(() => _data = data);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('if (!mounted) return guards subsequent ref and setState', () {
      const String source = '''
class _ReturnGuardState extends ConsumerState<ReturnGuardScreen> {
  Future<void> _load() async {
    await fetch();
    if (!mounted) return;
    final x = ref.read(someProvider);
    setState(() => _x = x);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('context.mounted counts the same as mounted', () {
      const String source = '''
class _ContextMountedState extends ConsumerState<ContextMountedScreen> {
  Future<void> _load() async {
    await fetch();
    if (!context.mounted) return;
    ref.read(someProvider);
    await fetchMore();
    if (context.mounted) {
      setState(() {});
    }
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('if (!mounted) break, continue, and throw guard subsequent code', () {
      const String source = '''
class _ControlExitState extends ConsumerState<ControlExitScreen> {
  Future<void> _loopBreak(List<int> items) async {
    for (final int item in items) {
      await work(item);
      if (!mounted) break;
      setState(() => _last = item);
    }
  }

  Future<void> _loopContinue(List<int> items) async {
    for (final int item in items) {
      await work(item);
      if (!mounted) continue;
      ref.read(counterProvider.notifier).state++;
    }
  }

  Future<void> _throwGuard() async {
    await work(1);
    if (!mounted) throw StateError('disposed');
    setState(() => _done = true);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('if (mounted) and if (mounted && ...) guard uses inside the block', () {
      const String source = '''
class _IfMountedState extends ConsumerState<IfMountedScreen> {
  Future<void> _load() async {
    final result = await fetch();
    if (mounted) {
      setState(() => _result = result);
    }
    if (mounted && result != null) {
      ref.read(cacheProvider).put(result);
    }
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('mounted && ... and mounted ? ... : ... guard inline uses', () {
      const String source = '''
class _InlineGuardState extends ConsumerState<InlineGuardScreen> {
  Future<void> _load() async {
    await fetch();
    final bool ok = mounted && ref.read(flagProvider);
    final String? label = mounted ? ref.read(labelProvider) : null;
    final String? other = context.mounted ? ref.read(otherProvider) : null;
    print('\$ok \$label \$other');
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('nested async closure is judged separately from outer await', () {
      const String source = '''
class _ClosureState extends ConsumerState<ClosureScreen> {
  Future<void> _outer() async {
    await firstWait();
    final Future<void> Function() action = () async {
      final api = ref.read(apiProvider);
      await api.send();
      if (!mounted) return;
      setState(() {});
    };
    print(action);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('branch that awaits and returns does not taint code after the if', () {
      const String source = '''
class _EarlyReturnBranchState extends State<EarlyReturnBranchScreen> {
  Future<void> _run(bool skip) async {
    if (skip) {
      await logSkip();
      return;
    }
    setState(() => _ran = true);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });

    test('if (!mounted || ...) return guarantees mounted on fallthrough', () {
      const String source = '''
class _OrGuardState extends ConsumerState<OrGuardScreen> {
  Future<void> _run() async {
    final res = await fetch();
    if (!mounted || res == null) return;
    ref.read(cacheProvider).put(res);
    setState(() => _res = res);
  }
}
''';
      expect(scanAsyncScreenSource(source, 'sample.dart'), isEmpty);
    });
  });

  test('mobile/lib matches the async screen guard baseline', () {
    final Directory libDir = Directory('lib');
    expect(
      libDir.existsSync(),
      isTrue,
      reason: 'Expected to run from mobile/ where lib/ exists.',
    );

    final List<File> dartFiles = libDir
        .listSync(recursive: true)
        .whereType<File>()
        .where((File f) => f.path.endsWith('.dart'))
        .toList()
      ..sort((File a, File b) => a.path.compareTo(b.path));

    final List<AsyncScreenGuardFinding> allFindings =
        <AsyncScreenGuardFinding>[];
    for (final File file in dartFiles) {
      final String relativePath = file.path.replaceAll('\\', '/');
      final String source = file.readAsStringSync();
      allFindings.addAll(scanAsyncScreenSource(source, relativePath));
    }

    final Map<String, int> actualCounts = <String, int>{};
    final Map<String, List<AsyncScreenGuardFinding>> byKey =
        <String, List<AsyncScreenGuardFinding>>{};
    for (final AsyncScreenGuardFinding finding in allFindings) {
      final String key = finding.baselineKey;
      actualCounts[key] = (actualCounts[key] ?? 0) + 1;
      byKey.putIfAbsent(key, () => <AsyncScreenGuardFinding>[]).add(finding);
    }

    final List<String> missingFromBaseline = <String>[];
    final List<String> staleInBaseline = <String>[];

    final List<String> allKeys = <String>{
      ...actualCounts.keys,
      ..._asyncScreenGuardBaseline.keys,
    }.toList()
      ..sort();

    for (final String key in allKeys) {
      final int actual = actualCounts[key] ?? 0;
      final int expected = _asyncScreenGuardBaseline[key] ?? 0;
      if (actual > expected) {
        final String lines = (byKey[key] ?? const <AsyncScreenGuardFinding>[])
            .map((AsyncScreenGuardFinding f) => 'L${f.line}')
            .join(', ');
        missingFromBaseline.add(
          '  $key: found $actual ($lines), baseline allows $expected',
        );
      } else if (actual < expected) {
        final String action = actual == 0
            ? 'delete this entry from _asyncScreenGuardBaseline'
            : 'reduce this entry in _asyncScreenGuardBaseline from $expected to $actual';
        staleInBaseline.add('  $key: found $actual, baseline has $expected — $action');
      }
    }

    final List<String> problems = <String>[];
    if (missingFromBaseline.isNotEmpty) {
      problems.add(
        'Findings missing from baseline (add a mounted check or read ref before the await):\n'
        '${missingFromBaseline.join('\n')}',
      );
    }
    if (staleInBaseline.isNotEmpty) {
      problems.add(
        'Baseline entries that no longer match — delete or lower them in _asyncScreenGuardBaseline:\n'
        '${staleInBaseline.join('\n')}',
      );
    }

    expect(problems, isEmpty, reason: problems.join('\n\n'));
  });
}
