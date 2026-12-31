import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/display_language/controller.dart';
import '../../core/display_language/loading_lines_copy.dart';
import '../../core/display_language/test_notification_copy.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/ui/mayos_loading_lines.dart';
import '../../providers.dart';
import '../player/dashboard/home_question_store.dart'
    show openAppNotificationSettingsProvider;

/// Which "not shown" steps fit; only the Android app can open phone settings.
enum TestNotificationPlatform { android, iphone, web }

enum _TestState {
  ready,
  waiting,
  shown,
  notShown,
  cantTell,
  notSent,
  deviceGone,
  tooMany,
}

/// "Send me a test notification" and its result (#1205).
///
/// Shown only while notifications are on for this device.
class TestNotificationSection extends ConsumerStatefulWidget {
  const TestNotificationSection({
    required this.platform,
    required this.busy,
    required this.deviceId,
    required this.onTurnOn,
    this.onDeviceGone,
    this.turnOff,
    super.key,
  });

  static const Key sendKey = Key('test_notification_send');
  static const Key phoneSettingsKey = Key('test_notification_phone_settings');
  static const Key turnOnKey = Key('test_notification_turn_on');

  final TestNotificationPlatform platform;

  /// Another notification setting is being saved.
  final bool busy;
  final Future<String> Function() deviceId;

  /// Registers this device again, straight from the tap; true when it worked.
  final Future<bool> Function() onTurnOn;
  final VoidCallback? onDeviceGone;

  /// "Turn off on this device", hidden once this device needs turning on.
  final Widget? turnOff;

  @override
  ConsumerState<TestNotificationSection> createState() =>
      _TestNotificationSectionState();
}

class _TestNotificationSectionState
    extends ConsumerState<TestNotificationSection> {
  static const Duration _pollEvery = Duration(seconds: 2);

  /// A test lives one minute, so a later "shown" report can't be far behind.
  static const Duration _pollFor = Duration(seconds: 90);

  _TestState _state = _TestState.ready;
  Timer? _poll;
  Timer? _waitOver;
  Timer? _pollOver;
  bool _checking = false;

  /// Answers about an earlier test are ignored.
  int _test = 0;

  @override
  void dispose() {
    _stopPolling();
    super.dispose();
  }

  void _stopPolling() {
    _poll?.cancel();
    _waitOver?.cancel();
    _pollOver?.cancel();
  }

  void _show(_TestState state) {
    if (state == _TestState.deviceGone) widget.onDeviceGone?.call();
    setState(() => _state = state);
  }

  Future<void> _send() async {
    _stopPolling();
    final int test = ++_test;
    _checking = false;
    setState(() => _state = _TestState.waiting);
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final Map<String, dynamic> result =
          await api.sendTestNotification(await widget.deviceId());
      if (!mounted || test != _test) return;
      if (_finish(result)) return;
      _pollResult(test, api, result);
    } on ApiException catch (error) {
      if (!mounted || test != _test) return;
      _show(switch (error.statusCode) {
        429 => _TestState.tooMany,
        409 => _TestState.deviceGone,
        _ => _TestState.notSent,
      });
    } on Object {
      if (mounted && test == _test) _show(_TestState.notSent);
    }
  }

  /// Shows a final answer; false while the device may still report.
  bool _finish(Map<String, dynamic> result) {
    final _TestState? state = switch (result['state']) {
      'shown' => _TestState.shown,
      'device_gone' => _TestState.deviceGone,
      'failed' => _TestState.notSent,
      'sent' when result['can_report'] != true => _TestState.cantTell,
      _ => null,
    };
    if (state == null) return false;
    _stopPolling();
    _show(state);
    return true;
  }

  void _pollResult(int test, ApiClient api, Map<String, dynamic> first) {
    final String eventId = first['event_id'] as String;
    bool sent = first['state'] == 'sent';
    _waitOver = Timer(Duration(seconds: first['wait_seconds'] as int), () {
      _show(sent ? _TestState.notShown : _TestState.notSent);
    });
    _pollOver = Timer(_pollFor, () => _poll?.cancel());
    _poll = Timer.periodic(_pollEvery, (_) async {
      if (_checking) return;
      _checking = true;
      try {
        final Map<String, dynamic> result =
            await api.testNotificationResult(eventId);
        if (!mounted || test != _test) return;
        sent = sent || result['state'] == 'sent';
        _finish(result);
      } on Object {
        // The next look tries again; the wait still ends on time.
      } finally {
        if (test == _test) _checking = false;
      }
    });
  }

  Future<void> _turnOn() async {
    // Called before any await: a browser only allows this from a tap.
    final bool on = await widget.onTurnOn();
    if (mounted && on) setState(() => _state = _TestState.ready);
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final TestNotificationCopy copy = TestNotificationCopy(language);
    final MayosThemeExtension c = MayosTheme.of(context);
    final bool asking =
        _state == _TestState.ready || _state == _TestState.waiting;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        if (asking) ...<Widget>[
          _sendButton(copy.send),
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.hint,
            style: Theme.of(context)
                .textTheme
                .bodyMedium
                ?.copyWith(color: c.textSecondary),
          ),
        ],
        if (_state == _TestState.waiting)
          Padding(
            padding: const EdgeInsets.only(top: 14),
            child: Row(
              children: <Widget>[
                SizedBox(
                  width: 22,
                  height: 22,
                  child: CircularProgressIndicator(
                    strokeWidth: 3,
                    color: c.accent,
                    backgroundColor: c.borderStrong,
                  ),
                ),
                const SizedBox(width: MayosSpacing.sm),
                Expanded(
                  child: MayosLoadingLines(
                    LoadingLinesCopy(language.startsWith('ar') ? 'ar' : 'en')
                        .testNotification,
                  ),
                ),
              ],
            ),
          ),
        if (!asking) ..._result(copy, c),
        if (widget.turnOff != null && _state != _TestState.deviceGone)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: widget.turnOff,
          ),
      ],
    );
  }

  Widget _sendButton(String label) => OutlinedButton(
        key: TestNotificationSection.sendKey,
        onPressed:
            widget.busy || _state == _TestState.waiting ? null : _send,
        child: Text(label),
      );

  List<Widget> _result(TestNotificationCopy copy, MayosThemeExtension c) {
    final (IconData icon, Color color, String title, String body) =
        switch (_state) {
      _TestState.shown => (
          Icons.check_circle_outline,
          c.success,
          copy.shownTitle,
          copy.shownBody
        ),
      _TestState.notShown => (
          Icons.error_outline,
          c.warning,
          copy.notShownTitle,
          copy.notShownBody
        ),
      _TestState.deviceGone => (
          Icons.error_outline,
          c.warning,
          copy.deviceGoneTitle,
          copy.deviceGoneBody
        ),
      _TestState.cantTell => (
          Icons.info_outline,
          c.textSecondary,
          copy.cantTellTitle,
          copy.cantTellBody
        ),
      _TestState.tooMany => (
          Icons.info_outline,
          c.textSecondary,
          copy.tooManyTitle,
          copy.tooManyBody
        ),
      _ => (Icons.error, c.danger, copy.notSentTitle, copy.notSentBody),
    };
    final TextStyle? secondary = Theme.of(context)
        .textTheme
        .bodyMedium
        ?.copyWith(color: c.textSecondary);
    final List<String> steps = _state != _TestState.notShown
        ? const <String>[]
        : widget.platform == TestNotificationPlatform.iphone
            ? copy.iphoneSteps
            : copy.phoneSteps;
    return <Widget>[
      Semantics(
        liveRegion: true,
        container: true,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            ExcludeSemantics(child: Icon(icon, color: color, size: 24)),
            const SizedBox(width: MayosSpacing.sm),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    title,
                    style: Theme.of(context)
                        .textTheme
                        .bodyMedium
                        ?.copyWith(fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 2),
                  Text(body, style: secondary),
                  if (steps.isNotEmpty) const SizedBox(height: MayosSpacing.xs),
                  for (int i = 0; i < steps.length; i++)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 4),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: <Widget>[
                          Text('${i + 1}. ', style: secondary),
                          Expanded(child: Text(steps[i], style: secondary)),
                        ],
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
      if (_state == _TestState.notShown &&
          widget.platform == TestNotificationPlatform.android) ...<Widget>[
        const SizedBox(height: 14),
        FilledButton(
          key: TestNotificationSection.phoneSettingsKey,
          onPressed: () =>
              unawaited(ref.read(openAppNotificationSettingsProvider)()),
          child: Text(copy.openPhoneSettings),
        ),
        const SizedBox(height: MayosSpacing.xs),
        _sendButton(copy.sendAnother),
      ] else if (_state == _TestState.deviceGone) ...<Widget>[
        const SizedBox(height: 14),
        FilledButton(
          key: TestNotificationSection.turnOnKey,
          onPressed: widget.busy ? null : _turnOn,
          child: Text(copy.turnOn),
        ),
      ] else if (_state != _TestState.tooMany) ...<Widget>[
        const SizedBox(height: 14),
        _sendButton(copy.sendAnother),
      ],
    ];
  }
}
