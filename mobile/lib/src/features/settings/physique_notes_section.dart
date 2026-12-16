import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/display_language/controller.dart';
import '../../core/display_language/settings_copy.dart';
import '../../core/ui/first_strong_direction.dart';
import '../../providers.dart';

/// The physique photo notes under "What I know about you" (#1025): text the
/// assistant kept from its last 5 ratings, each deletable. No photo is kept.
class PhysiqueNotesSection extends ConsumerStatefulWidget {
  const PhysiqueNotesSection({super.key});

  static const Key sectionKey = Key('physique_notes_section');

  @override
  ConsumerState<PhysiqueNotesSection> createState() => _PhysiqueNotesSectionState();
}

class _PhysiqueNotesSectionState extends ConsumerState<PhysiqueNotesSection> {
  List<Map<String, dynamic>>? _notes;
  bool _failed = false;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final List<Map<String, dynamic>> notes =
          await ref.read(apiClientProvider).physiqueNotes();
      if (mounted) setState(() => _notes = notes);
    } on ApiException {
      if (mounted) setState(() => _failed = true);
    }
  }

  Future<void> _delete(String id) async {
    setState(() => _busy = true);
    try {
      await ref.read(apiClientProvider).deletePhysiqueNote(id);
      if (mounted) {
        setState(() => _notes = <Map<String, dynamic>>[
              for (final Map<String, dynamic> note in _notes ?? <Map<String, dynamic>>[])
                if (note['id'] != id) note,
            ]);
      }
    } on ApiException {
      // The note stays listed; the Player can try again.
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _summary(Map<String, dynamic> note, SettingsCopy copy) {
    final String parts = (note['body_parts'] as String? ?? '').trim();
    final String good = (note['good'] as String? ?? '').trim();
    final String focus = (note['next_focus'] as String? ?? '').trim();
    return <String>[
      if (parts.isNotEmpty) parts,
      if (good.isNotEmpty) good,
      if (focus.isNotEmpty) copy.physiqueNoteFocus(focus),
    ].join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final SettingsCopy copy = SettingsCopy(ref.watch(displayLanguageProvider));
    if (_failed) return const SizedBox.shrink();
    final List<Map<String, dynamic>>? notes = _notes;
    return Column(
      key: PhysiqueNotesSection.sectionKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        const SizedBox(height: 24),
        Text(copy.physiqueNotes, style: Theme.of(context).textTheme.titleMedium),
        Text(copy.physiqueNotesLead),
        const SizedBox(height: 8),
        if (notes == null)
          const LinearProgressIndicator()
        else if (notes.isEmpty)
          Text(copy.noPhysiqueNotes)
        else
          for (final Map<String, dynamic> note in notes)
            Card(
              child: ListTile(
                title: Text('\u2066${(note['created_at'] as String? ?? '').split('T').first}\u2069'),
                subtitle: Builder(builder: (BuildContext context) {
                  final String text = _summary(note, copy);
                  return FirstStrongDirection(text: text, child: Text(text));
                }),
                trailing: IconButton(
                  key: Key('physique_note_delete_${note['id']}'),
                  tooltip: copy.deletePhysiqueNote,
                  icon: const Icon(Icons.delete_outline),
                  onPressed: _busy ? null : () => _delete(note['id'] as String),
                ),
              ),
            ),
      ],
    );
  }
}
