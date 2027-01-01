import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/refetch_on_reconnect.dart';
import '../../core/app_failure.dart';
import '../../core/connectivity_message.dart';
import '../../core/display_language/copy_context.dart';
import '../../core/display_language/controller.dart';
import '../../core/display_language/chat_facts_copy.dart';
import '../../core/display_language/settings_copy.dart';
import '../../providers.dart';
import 'physique_notes_section.dart';

/// Lists what the assistant remembers: Assistant preferences, or with [facts]
/// the Player facts from chat (#899, #1341). Both can be edited and deleted.
class AssistantPreferencesScreen extends ConsumerStatefulWidget {
  const AssistantPreferencesScreen({super.key, this.facts = false, this.embedded = false});

  final bool facts;

  /// Inside the merged "How the assistant talks to you" page (#1023).
  final bool embedded;

  @override
  ConsumerState<AssistantPreferencesScreen> createState() =>
      _AssistantPreferencesScreenState();
}

class _AssistantPreferencesScreenState
    extends ConsumerState<AssistantPreferencesScreen>
    with RefetchOnReconnect<AssistantPreferencesScreen> {
  @override
  Future<void> refreshAfterReconnect() async {
    if (_writing) return;
    _reload();
    await _preferences;
  }

  late Future<List<Map<String, dynamic>>> _preferences;
  bool _writing = false;
  FailureMessage? _writeFailure;

  SettingsCopy get _copy => SettingsCopy(ref.read(displayLanguageProvider));
  bool get _facts => widget.facts;

  Future<List<Map<String, dynamic>>> _load() {
    final ApiClient api = ref.read(apiClientProvider);
    return _facts ? api.playerFacts() : api.assistantPreferences();
  }

  @override
  void initState() {
    super.initState();
    _preferences = _load();
  }

  void _reload() {
    if (!mounted) return;
    setState(() {
      _preferences = _load();
      _writeFailure = null;
    });
  }

  Future<FailureMessage?> _update(String id, String text) async {
    if (_writing) return null;
    setState(() {
      _writing = true;
      _writeFailure = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await (_facts ? api.updatePlayerFact(id, text) : api.updateAssistantPreference(id, text));
      if (!mounted) return null;
      _reload();
      return null;
    } on ApiException catch (error) {
      if (!mounted) return null;
      return apiFailureMessage(error);
    } finally {
      if (mounted) {
        setState(() => _writing = false);
      }
    }
  }

  Future<void> _delete(String id) async {
    if (_writing) return;
    setState(() {
      _writing = true;
      _writeFailure = null;
    });
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await (_facts ? api.deletePlayerFact(id) : api.deleteAssistantPreference(id));
      if (!mounted) return;
      _reload();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() => _writeFailure = apiFailureMessage(error));
    } finally {
      if (mounted) {
        setState(() => _writing = false);
      }
    }
  }

  Future<void> _edit(Map<String, dynamic> preference) async {
    if (_writing) return;
    await showDialog<void>(
      context: context,
      builder: (BuildContext context) => _AssistantPreferenceEditDialog(
        initialText: preference['text'] as String? ?? '',
        title: _facts ? _copy.editPlayerFact : _copy.editPreference,
        saveLabel: _facts ? _copy.savePlayerFact : _copy.savePreference,
        cancelLabel: _copy.cancel,
        onSave: (String text) => _update(preference['id'] as String, text),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    final Widget body = FutureBuilder<List<Map<String, dynamic>>>(
      future: _preferences,
      builder: _buildPreferences,
    );
    return widget.embedded ? body : Scaffold(body: body);
  }

  Widget _buildPreferences(
    BuildContext context,
    AsyncSnapshot<List<Map<String, dynamic>>> snapshot,
  ) {
    if (snapshot.connectionState != ConnectionState.done) {
      return const Center(child: CircularProgressIndicator());
    }
    if (snapshot.hasError) {
      return Center(
        child: Text(_facts ? _copy.playerFactsLoadFailed : _copy.assistantPreferencesLoadFailed),
      );
    }
    final List<Map<String, dynamic>> preferences =
        snapshot.data ?? <Map<String, dynamic>>[];
    if (_facts || widget.embedded) return _preferenceList(preferences);
    return preferences.isEmpty
        ? Center(child: Text(_copy.noAssistantPreferences))
        : _preferenceList(preferences);
  }

  Widget _preferenceList(List<Map<String, dynamic>> preferences) {
    final List<Widget> children = <Widget>[
          if (widget.embedded)
            Text(
              _copy.assistantPreferences,
              style: Theme.of(context).textTheme.titleMedium,
            ),
          Text(_facts ? _copy.playerFactsLead : _copy.assistantPreferencesLead),
          if (_facts) const _AutoSaveFactsSwitch(),
          if (preferences.isEmpty) ...<Widget>[
            const SizedBox(height: 12),
            Text(_facts ? _copy.noPlayerFacts : _copy.noAssistantPreferences),
          ],
          if (_writeFailure != null) ...<Widget>[
            const SizedBox(height: 8),
            Text(
              displayCopyOf(context).failureMessage(_writeFailure!),
              key: const Key('assistant-preference-write-error'),
            ),
          ],
          const SizedBox(height: 12),
          for (final Map<String, dynamic> preference in preferences)
            _preferenceTile(preference),
          // Physique photo notes live with the facts (#1025).
          if (_facts) const PhysiqueNotesSection(),
        ];
    if (widget.embedded) {
      return Column(
        key: const Key('assistant_preferences_section'),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: children,
      );
    }
    return ListView(padding: const EdgeInsets.all(16), children: children);
  }

  Widget _preferenceTile(Map<String, dynamic> preference) => Card(
        child: ListTile(
          title: Text(preference['text'] as String? ?? ''),
          trailing: Wrap(
            children: <Widget>[
              IconButton(
                tooltip: _facts ? _copy.editPlayerFact : _copy.editPreference,
                icon: const Icon(Icons.edit_outlined),
                onPressed: _writing ? null : () => _edit(preference),
              ),
              IconButton(
                tooltip: _facts ? _copy.deletePlayerFact : _copy.deletePreference,
                icon: const Icon(Icons.delete_outline),
                onPressed:
                    _writing ? null : () => _delete(preference['id'] as String),
              ),
            ],
          ),
        ),
      );
}

/// "Save facts from chat" (#1341). Hidden while the service does not offer it.
class _AutoSaveFactsSwitch extends ConsumerStatefulWidget {
  const _AutoSaveFactsSwitch();

  @override
  ConsumerState<_AutoSaveFactsSwitch> createState() =>
      _AutoSaveFactsSwitchState();
}

class _AutoSaveFactsSwitchState extends ConsumerState<_AutoSaveFactsSwitch> {
  bool? _on;
  bool _writing = false;
  FailureMessage? _failure;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      final bool? on = await ref.read(apiClientProvider).autoSaveFacts();
      if (mounted) setState(() => _on = on);
    } on ApiException {
      // The list below says when the service cannot be reached.
    }
  }

  Future<void> _change(bool on) async {
    setState(() {
      _writing = true;
      _failure = null;
    });
    try {
      final bool? saved = await ref.read(apiClientProvider).setAutoSaveFacts(on);
      if (mounted) setState(() => _on = saved);
    } on ApiException catch (error) {
      if (mounted) setState(() => _failure = apiFailureMessage(error));
    } finally {
      if (mounted) setState(() => _writing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bool? on = _on;
    if (on == null) return const SizedBox.shrink();
    final ChatFactsCopy copy = ChatFactsCopy(ref.watch(displayLanguageProvider));
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Card(
        margin: EdgeInsets.zero,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            SwitchListTile(
              key: const Key('auto_save_facts'),
              title: Text(copy.autoSave),
              subtitle: Text(copy.autoSaveNote(on: on)),
              value: on,
              onChanged: _writing ? null : _change,
            ),
            if (_failure != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                child: Text(
                  displayCopyOf(context).failureMessage(_failure!),
                  key: const Key('auto_save_facts_error'),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// How the assistant talks to the Player, learned from chat (#899); fixed choices only.
class PlayerToneCard extends ConsumerStatefulWidget {
  const PlayerToneCard();

  @override
  ConsumerState<PlayerToneCard> createState() => _PlayerToneCardState();
}

class _PlayerToneCardState extends ConsumerState<PlayerToneCard> {
  static const List<String> _dialects = <String>['egyptian', 'msa', 'franco', 'english'];
  static const List<String> _registers = <String>['street', 'friendly', 'formal'];

  late Future<Map<String, dynamic>> _tone =
      ref.read(apiClientProvider).playerTone();
  bool _writing = false;
  FailureMessage? _failure;

  SettingsCopy get _copy => SettingsCopy(ref.read(displayLanguageProvider));

  Future<void> _write(Future<Map<String, dynamic>> Function(ApiClient api) action) async {
    if (_writing) return;
    setState(() {
      _writing = true;
      _failure = null;
    });
    try {
      final Map<String, dynamic> tone = await action(ref.read(apiClientProvider));
      if (!mounted) return;
      setState(() {
        _tone = Future<Map<String, dynamic>>.value(tone);
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() => _failure = apiFailureMessage(error));
    } finally {
      if (mounted) setState(() => _writing = false);
    }
  }

  Future<void> _change(Map<String, dynamic> tone) async {
    final ({String? dialect, String? register})? chosen =
        await showDialog<({String? dialect, String? register})>(
      context: context,
      builder: (BuildContext context) => _PlayerToneDialog(
        copy: _copy,
        dialects: _dialects,
        registers: _registers,
        dialect: tone['dialect'] as String?,
        register: tone['register'] as String?,
      ),
    );
    if (chosen == null) return;
    await _write((ApiClient api) =>
        api.updatePlayerTone(dialect: chosen.dialect, register: chosen.register));
  }

  String _describe(Map<String, dynamic> tone) {
    final String? dialect = tone['dialect'] as String?;
    final String? register = tone['register'] as String?;
    if (dialect == null && register == null) return _copy.playerToneNotLearned;
    return <String>[
      if (dialect != null) _copy.playerToneDialect(dialect),
      if (register != null) _copy.playerToneRegisterLabel(register),
    ].join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    return FutureBuilder<Map<String, dynamic>>(
      future: _tone,
      builder: (BuildContext context, AsyncSnapshot<Map<String, dynamic>> snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const LinearProgressIndicator();
        }
        if (snapshot.hasError) return Text(_copy.playerToneLoadFailed);
        final Map<String, dynamic> tone = snapshot.data ?? <String, dynamic>{};
        return Card(
          key: const Key('player-tone-card'),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(_copy.playerTone, style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 4),
                Text(_copy.playerToneLead),
                const SizedBox(height: 8),
                Text(_describe(tone), key: const Key('player-tone-value')),
                if (_failure != null)
                  Text(
                    displayCopyOf(context).failureMessage(_failure!),
                    key: const Key('player-tone-error'),
                  ),
                Wrap(
                  spacing: 8,
                  children: <Widget>[
                    TextButton(
                      key: const Key('player-tone-change'),
                      onPressed: _writing ? null : () => _change(tone),
                      child: Text(_copy.changePlayerTone),
                    ),
                    TextButton(
                      key: const Key('player-tone-clear'),
                      onPressed: _writing ||
                              (tone['dialect'] == null && tone['register'] == null)
                          ? null
                          : () => _write((ApiClient api) async {
                                await api.clearPlayerTone();
                                return <String, dynamic>{'dialect': null, 'register': null};
                              }),
                      child: Text(_copy.clearPlayerTone),
                    ),
                  ],
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _PlayerToneDialog extends StatefulWidget {
  const _PlayerToneDialog({
    required this.copy,
    required this.dialects,
    required this.registers,
    required this.dialect,
    required this.register,
  });

  final SettingsCopy copy;
  final List<String> dialects;
  final List<String> registers;
  final String? dialect;
  final String? register;

  @override
  State<_PlayerToneDialog> createState() => _PlayerToneDialogState();
}

class _PlayerToneDialogState extends State<_PlayerToneDialog> {
  late String? _dialect = widget.dialect;
  late String? _register = widget.register;

  List<DropdownMenuItem<String?>> _items(List<String> values, String Function(String) label) =>
      <DropdownMenuItem<String?>>[
        DropdownMenuItem<String?>(child: Text(widget.copy.playerToneFromChat)),
        for (final String value in values)
          DropdownMenuItem<String?>(value: value, child: Text(label(value))),
      ];

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.copy.playerTone),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            DropdownButtonFormField<String?>(
              key: const Key('player-tone-dialect'),
              initialValue: _dialect,
              isExpanded: true,
              decoration: InputDecoration(labelText: widget.copy.playerToneLanguage),
              items: _items(widget.dialects, widget.copy.playerToneDialect),
              onChanged: (String? value) => setState(() => _dialect = value),
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String?>(
              key: const Key('player-tone-register'),
              initialValue: _register,
              isExpanded: true,
              decoration: InputDecoration(labelText: widget.copy.playerToneRegister),
              items: _items(widget.registers, widget.copy.playerToneRegisterLabel),
              onChanged: (String? value) => setState(() => _register = value),
            ),
          ],
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(widget.copy.cancel),
          ),
          FilledButton(
            key: const Key('player-tone-save'),
            onPressed: () => Navigator.of(context)
                .pop((dialect: _dialect, register: _register)),
            child: Text(widget.copy.savePlayerTone),
          ),
        ],
      );
}

class _AssistantPreferenceEditDialog extends StatefulWidget {
  const _AssistantPreferenceEditDialog({
    required this.initialText,
    required this.title,
    required this.saveLabel,
    required this.cancelLabel,
    required this.onSave,
  });

  final String initialText;
  final String title;
  final String saveLabel;
  final String cancelLabel;
  final Future<FailureMessage?> Function(String text) onSave;

  @override
  State<_AssistantPreferenceEditDialog> createState() =>
      _AssistantPreferenceEditDialogState();
}

class _AssistantPreferenceEditDialogState
    extends State<_AssistantPreferenceEditDialog> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.initialText);
  bool _saving = false;
  FailureMessage? _failure;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_saving) return;
    final String text = _controller.text.trim();
    if (text.isEmpty) return;
    setState(() {
      _saving = true;
      _failure = null;
    });
    final FailureMessage? failure = await widget.onSave(text);
    if (!mounted) return;
    if (failure != null) {
      setState(() {
        _saving = false;
        _failure = failure;
      });
      return;
    }
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            TextField(
              controller: _controller,
              maxLength: 200,
              maxLines: 3,
              autofocus: true,
            ),
            if (_failure != null)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Text(
                  displayCopyOf(context).failureMessage(_failure!),
                  key: const Key('assistant-preference-edit-error'),
                ),
              ),
          ],
        ),
        actions: <Widget>[
          TextButton(
            onPressed: _saving ? null : () => Navigator.of(context).pop(),
            child: Text(widget.cancelLabel),
          ),
          FilledButton(
            onPressed: _saving ? null : _save,
            child: _saving
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : Text(widget.saveLabel),
          ),
        ],
      );
}
