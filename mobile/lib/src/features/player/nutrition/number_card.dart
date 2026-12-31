import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/secure_store.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';

/// Remembers, per account on this device, that the card was opened once (#1338).
class NumberCardStore {
  NumberCardStore({SecureStore? store}) : _store = store ?? SecureStore();

  final SecureStore _store;

  static String key(String accountId) => 'mayos.number_card.seen.$accountId';

  /// A storage failure counts as seen: a closed row is never in the way.
  Future<bool> seen(String accountId) async {
    try {
      return await _store.readString(key(accountId)) != null;
    } on Object {
      return true;
    }
  }

  Future<void> markSeen(String accountId) async {
    try {
      await _store.writeString(key(accountId), '1');
    } on Object {
      // Best effort: the card may open by itself once more.
    }
  }
}

final Provider<NumberCardStore> numberCardStoreProvider =
    Provider<NumberCardStore>((ref) => NumberCardStore());

/// "How we got your number" under the calorie ring (#1338).
///
/// The server builds every word, so the assistant gives the same explanation.
class NumberCard extends ConsumerStatefulWidget {
  const NumberCard(
      {required this.explanation, this.startOpen = false, super.key});

  final Map<String, dynamic> explanation;

  /// The Player came here from the link in Nutrition, so show the card at once.
  final bool startOpen;

  @override
  ConsumerState<NumberCard> createState() => _NumberCardState();
}

class _NumberCardState extends ConsumerState<NumberCard>
    with AutomaticKeepAliveClientMixin<NumberCard> {
  /// Scrolling away and back keeps the card as the Player left it.
  @override
  bool get wantKeepAlive => true;

  late bool _open = widget.startOpen;
  bool _touched = false;

  @override
  void initState() {
    super.initState();
    unawaited(_openTheFirstTime());
    if (widget.startOpen) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(Scrollable.ensureVisible(context));
      });
    }
  }

  Future<void> _openTheFirstTime() async {
    final String? account =
        ref.read(authControllerProvider).session?.account.accountId;
    if (account == null) return;
    final NumberCardStore store = ref.read(numberCardStoreProvider);
    if (await store.seen(account)) return;
    await store.markSeen(account);
    if (mounted && !_touched) setState(() => _open = true);
  }

  String? _text(String key) => widget.explanation[key] as String?;

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final TextTheme text = Theme.of(context).textTheme;
    final MayosThemeExtension tokens = MayosTheme.of(context);
    final String? note = _text('note');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        const Divider(),
        Semantics(
          button: true,
          expanded: _open,
          child: InkWell(
            key: const Key('number_card_toggle'),
            onTap: () => setState(() {
              _touched = true;
              _open = !_open;
            }),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 48),
              child: Row(children: <Widget>[
                Expanded(
                    child: Text(_text('title') ?? '', style: text.titleMedium)),
                Icon(_open ? Icons.expand_less : Icons.expand_more),
              ]),
            ),
          ),
        ),
        if (_open) ...<Widget>[
          ..._steps(text),
          for (final String key in <String>['text', 'cardio'])
            if (_text(key) != null)
              Padding(
                padding: const EdgeInsets.only(top: MayosSpacing.xs),
                child: Text(_text(key)!, style: text.bodyMedium),
              ),
          if (note != null)
            Container(
              margin: const EdgeInsets.only(top: MayosSpacing.sm),
              padding: const EdgeInsets.all(MayosSpacing.sm),
              decoration: BoxDecoration(
                  color: tokens.surfaceSunken,
                  borderRadius: MayosRadii.mediumRadius),
              child: Text(note, style: text.bodyMedium),
            ),
          if (_text('estimate') != null)
            Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.sm),
              child: Text(_text('estimate')!, style: text.bodySmall),
            ),
        ],
      ],
    );
  }

  List<Widget> _steps(TextTheme text) {
    final List<Map<String, dynamic>> steps =
        (widget.explanation['steps'] as List<dynamic>? ?? <dynamic>[])
            .whereType<Map<String, dynamic>>()
            .toList();
    return <Widget>[
      for (int index = 0; index < steps.length; index++) ...<Widget>[
        if (index > 0) const Divider(),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              // Wraps at large text sizes instead of overflowing.
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                spacing: MayosSpacing.sm,
                children: <Widget>[
                  Text(steps[index]['label'] as String? ?? '',
                      style: text.titleSmall),
                  Text(steps[index]['value'] as String? ?? '',
                      style: index == steps.length - 1
                          ? text.titleMedium
                          : text.titleSmall),
                ],
              ),
              Text(steps[index]['reason'] as String? ?? '',
                  style: text.bodySmall),
            ],
          ),
        ),
      ],
    ];
  }
}
