import 'package:flutter/material.dart';

import '../../../core/api_client.dart';
import '../../../core/app_failure.dart';
import '../../../core/chat_models.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/chat_facts_copy.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/first_strong_direction.dart';
import '../../../core/ui/mayos_button.dart';

/// What the chat saved from the Player's message, under the reply (#1341).
/// Each fact has its own Undo; a health detail waits for a yes.
class ChatFactUpdates extends StatelessWidget {
  const ChatFactUpdates({
    required this.updates,
    required this.onDecision,
    this.onOpenMeals,
    super.key,
  });

  final List<ChatFactUpdate> updates;

  /// Sends the Player's tap. Throws [ApiException] when it did not go through.
  final Future<void> Function(ChatFactUpdate update, String decision) onDecision;

  /// Opens the Nutrition tab, from the line about changed meals (#1377).
  final VoidCallback? onOpenMeals;

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          for (final ChatFactUpdate update in updates)
            _FactUpdate(
              key: ValueKey<String>('chat_fact_${update.id}'),
              update: update,
              onDecision: onDecision,
              onOpenMeals: onOpenMeals,
            ),
        ],
      );
}

class _FactUpdate extends StatefulWidget {
  const _FactUpdate({
    required this.update,
    required this.onDecision,
    this.onOpenMeals,
    super.key,
  });

  final ChatFactUpdate update;
  final Future<void> Function(ChatFactUpdate update, String decision) onDecision;
  final VoidCallback? onOpenMeals;

  @override
  State<_FactUpdate> createState() => _FactUpdateState();
}

class _FactUpdateState extends State<_FactUpdate> {
  bool _busy = false;
  FailureMessage? _failure;

  Future<void> _decide(String decision) async {
    if (_busy) return;
    setState(() => _busy = true);
    FailureMessage? failure;
    try {
      await widget.onDecision(widget.update, decision);
    } on ApiException catch (error) {
      failure = apiFailureMessage(error);
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _failure = failure;
    });
  }

  @override
  Widget build(BuildContext context) =>
      widget.update.state == ChatFactState.asked
          ? _question(context)
          : Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                _line(context),
                if (widget.update.meals case final ChatMealNote note)
                  _mealNote(context, note),
              ],
            );

  Widget _mealNote(BuildContext context, ChatMealNote note) {
    final ChatFactsCopy copy = _copy(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final (IconData icon, Color color) = switch (note.tone) {
      ChatMealNoteTone.warn => (Icons.warning_amber_rounded, colors.warning),
      ChatMealNoteTone.done => (Icons.check, colors.success),
      ChatMealNoteTone.info => (Icons.undo, colors.textSecondary),
    };
    return Semantics(
      liveRegion: true,
      container: true,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 48),
        child: Padding(
          padding: const EdgeInsetsDirectional.only(start: MayosSpacing.xs),
          child: Row(
            children: <Widget>[
              Icon(icon, size: 18, color: color),
              const SizedBox(width: MayosSpacing.xs),
              Expanded(
                child: Text(
                  copy.mealNote(note),
                  key: Key('chat_fact_meals_${widget.update.id}'),
                  style: MayosTypography.of(context)
                      .caption
                      .copyWith(color: colors.textPrimary),
                ),
              ),
              if (note.opensMeals && widget.onOpenMeals != null)
                TextButton(
                  key: Key('chat_fact_open_meals_${widget.update.id}'),
                  style: TextButton.styleFrom(
                    minimumSize: const Size(48, 48),
                    foregroundColor: colors.textPrimary,
                    textStyle: MayosTypography.of(context).label.copyWith(
                          decoration: TextDecoration.underline,
                        ),
                  ),
                  onPressed: widget.onOpenMeals,
                  child: Text(copy.mealLink(note)),
                ),
            ],
          ),
        ),
      ),
    );
  }

  ChatFactsCopy _copy(BuildContext context) =>
      ChatFactsCopy(displayCopyOf(context).languageCode);

  Widget _line(BuildContext context) {
    final ChatFactsCopy copy = _copy(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final ChatFactUpdate update = widget.update;
    final bool saved = update.state == ChatFactState.saved;
    final bool failed = saved && _failure != null;
    final TextStyle style =
        MayosTypography.of(context).caption.copyWith(color: colors.textSecondary);
    final String text =
        update.state == ChatFactState.undone && update.previousText != null
            ? update.previousText!
            : update.text;
    return Semantics(
      liveRegion: true,
      container: true,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 48),
        child: Padding(
          padding: const EdgeInsetsDirectional.only(start: MayosSpacing.xs),
          child: Row(
            children: <Widget>[
              Icon(
                failed
                    ? Icons.warning_amber_rounded
                    : saved
                        ? Icons.check
                        : Icons.undo,
                size: 18,
                color: failed
                    ? colors.warning
                    : saved
                        ? colors.success
                        : colors.textSecondary,
              ),
              const SizedBox(width: MayosSpacing.xs),
              Expanded(
                child: Text.rich(
                  TextSpan(
                    text: '${failed ? copy.undoFailed : copy.label(update)} ',
                    children: <InlineSpan>[
                      TextSpan(
                        text: text,
                        style: saved ? TextStyle(color: colors.textPrimary) : null,
                      ),
                    ],
                  ),
                  style: style,
                ),
              ),
              if (saved)
                TextButton(
                  key: Key('chat_fact_undo_${update.id}'),
                  style: TextButton.styleFrom(
                    minimumSize: const Size(48, 48),
                    foregroundColor: colors.textPrimary,
                    textStyle: MayosTypography.of(context).label.copyWith(
                          decoration: TextDecoration.underline,
                        ),
                  ),
                  onPressed: _busy ? null : () => _decide('undo'),
                  child: Text(copy.undo),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _question(BuildContext context) {
    final ChatFactsCopy copy = _copy(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final ChatFactUpdate update = widget.update;
    return Container(
      margin: const EdgeInsets.only(top: MayosSpacing.xxs, bottom: MayosSpacing.sm),
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: colors.borderStrong),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Text(copy.askTitle, style: type.body.copyWith(
                  color: colors.textPrimary, fontWeight: FontWeight.w600)),
          const SizedBox(height: MayosSpacing.xxs),
          FirstStrongDirection(
            text: update.text,
            child: Text(update.text,
                style: type.body.copyWith(color: colors.textPrimary)),
          ),
          if (update.meals case final ChatMealNote note) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(copy.mealNote(note),
                key: Key('chat_fact_meals_${update.id}'),
                style: type.body.copyWith(color: colors.textPrimary)),
          ],
          const SizedBox(height: MayosSpacing.xs),
          Text(copy.askWhy,
              style: type.caption.copyWith(color: colors.textSecondary)),
          if (_failure case final FailureMessage failure) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              displayCopyOf(context).failureMessage(failure),
              key: Key('chat_fact_error_${update.id}'),
              style: type.caption.copyWith(color: colors.warning),
            ),
          ],
          const SizedBox(height: MayosSpacing.sm),
          Row(
            children: <Widget>[
              Expanded(
                child: MayosButton(
                  key: Key('chat_fact_yes_${update.id}'),
                  label: copy.yes,
                  onPressed: _busy ? null : () => _decide('yes'),
                ),
              ),
              const SizedBox(width: MayosSpacing.xs),
              Expanded(
                child: MayosButton(
                  key: Key('chat_fact_no_${update.id}'),
                  label: copy.no,
                  variant: MayosButtonVariant.secondary,
                  onPressed: _busy ? null : () => _decide('no'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
