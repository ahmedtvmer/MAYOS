import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/app_failure.dart';
import '../../core/chat_models.dart';
import '../../core/connectivity_message.dart';
import '../../core/display_language/copy_context.dart';
import '../../core/display_language/feature_copy_context.dart';
import '../../core/models.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../core/ui/mayos_markdown.dart';
import '../../core/ui/mayos_selection_area.dart';
import '../../core/ui/mayos_card.dart';
import '../../core/ui/mayos_scaffold.dart';
import '../../core/ui/mayos_text_field.dart';
import '../../core/ui/assistant_feedback.dart';
import '../../core/ui/first_strong_direction.dart';
import '../../providers.dart';
import 'coach_assistant_state.dart';
import '../../core/ui/mayos_error_text.dart';

/// The coach assistant for ONE selected player (#45, ADR 049).
///
/// The transcript lives only in [coachAssistantControllerProvider]: the last
/// turns are sent with every question, nothing is written to disk, and the
/// transcript is dropped when the player changes, the assignment ends, the
/// session ends, or the app closes. The entry point exists only while
/// `GET /auth/me` reports `coach_ai_enabled`; a 404 here means the operator
/// turned the feature off after the screen was opened, a 403 that the player
/// is no longer assigned.
class CoachAssistantScreen extends ConsumerStatefulWidget {
  const CoachAssistantScreen({super.key, required this.entry});

  final CoachRosterEntry entry;

  @override
  ConsumerState<CoachAssistantScreen> createState() =>
      _CoachAssistantScreenState();
}

class _CoachAssistantScreenState extends ConsumerState<CoachAssistantScreen> {
  final TextEditingController _question = TextEditingController();
  bool _sending = false;
  FailureMessage? _error;
  String _draftAnswer = '';

  // Vote/report state per assistant turn index (#748). The transcript is
  // in-memory only, so this state dies with it; the signed contexts come
  // from each turn's done frame.
  final Map<int, AssistantFeedbackContext> _feedbackContexts =
      <int, AssistantFeedbackContext>{};
  final Map<int, String?> _votes = <int, String?>{};
  final Map<int, bool> _reported = <int, bool>{};
  final Set<int> _revealedReported = <int>{};

  String get _assignmentId => widget.entry.assignmentId;

  @override
  void initState() {
    super.initState();
    // One player at a time: selecting this player replaces any other
    // transcript. Deferred off the first frame so the provider change never
    // lands during the build that mounts this route.
    Future<void>.microtask(_selectPlayer);
  }

  /// Selects the player, then re-checks the roster: a revocation can land
  /// while the coach's roster view is stale, and a transcript for a player who
  /// is no longer assigned must never be shown (issue #45).
  Future<void> _selectPlayer() async {
    if (!mounted) return;
    final CoachAssistantController controller =
        ref.read(coachAssistantControllerProvider.notifier);
    controller.openFor(_assignmentId);
    try {
      final List<CoachRosterEntry> roster =
          await ref.read(apiClientProvider).coachAssignments();
      if (!mounted) return;
      final bool stillAssigned = roster
          .any((CoachRosterEntry row) => row.assignmentId == _assignmentId);
      if (!stillAssigned) {
        controller.clearFor(_assignmentId);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(coachCopyOf(context).playerAssignmentEnded)),
        );
        Navigator.of(context).pop();
      }
    } on ApiException {
      // A failed re-check changes nothing: the service still gates every send
      // with its own 403.
    }
  }

  @override
  void dispose() {
    _question.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final String question = _question.text.trim();
    if (question.isEmpty || _sending) {
      return;
    }
    final List<CoachAssistantTurn> history = ref
        .read(coachAssistantControllerProvider.notifier)
        .historyFor(_assignmentId);
    _beginSending();
    try {
      await _streamAssistant(question, history);
    } on ApiException catch (failure) {
      _showApiFailure(failure);
    }
  }

  void _beginSending() {
    setState(() {
      _sending = true;
      _error = null;
      _draftAnswer = '';
    });
  }

  Future<void> _streamAssistant(
    String question,
    List<CoachAssistantTurn> history,
  ) async {
    ChatDone? completion;
    await for (final ChatStreamEvent event
        in ref.read(apiClientProvider).streamCoachAssistant(
              assignmentId: _assignmentId,
              question: question,
              history: history,
            )) {
      if (!mounted) return;
      if (event is ChatToken) {
        setState(() => _draftAnswer += event.token);
      } else if (event is ChatDone) {
        final AiAllowance? allowance = event.coachAllowance;
        final String? accountId = ref
            .read(authControllerProvider)
            .session
            ?.account
            .accountId;
        if (allowance != null && accountId != null) {
          ref
              .read(authControllerProvider.notifier)
              .updateCoachAiAllowance(accountId, allowance);
        }
        if (event.outcome == 'truncated') {
          final String message = displayCopyOf(context).aiAnswerTruncated;
          _showStreamError(
            ChatError(
              message,
              messageCode: 'ai_allowance.answer_truncated.v1',
              messageParams: const <String, dynamic>{},
              messageFallback: message,
            ),
          );
          return;
        }
        completion = event;
      } else if (event is ChatError) {
        unawaited(ref.read(authControllerProvider.notifier).refreshAccount());
        _showStreamError(event);
        return;
      }
    }
    if (completion == null) {
      throw const ApiException(
        'The assistant stream ended before the answer was complete.',
        failureMessage: AppFailureMessage(
          AppFailureId.assistantDidNotFinish,
          'The assistant stream ended before the answer was complete.',
        ),
      );
    }
    _recordCompletedExchange(question, completion.responseContent, completion.feedbackContext);
  }

  void _recordCompletedExchange(
    String question,
    String answer,
    AssistantFeedbackContext? feedbackContext,
  ) {
    _question.clear();
    // The answer becomes transcript turn (count + 1) after recordExchange
    // appends the question and the answer.
    final CoachAssistantTranscript? transcript =
        ref.read(coachAssistantControllerProvider);
    final int assistantIndex = (transcript?.turns.length ?? 0) + 1;
    ref.read(coachAssistantControllerProvider.notifier).recordExchange(
          _assignmentId,
          question: question,
          answer: answer,
        );
    setState(() {
      _sending = false;
      _draftAnswer = '';
      if (feedbackContext != null) {
        _feedbackContexts[assistantIndex] = feedbackContext;
        _votes.remove(assistantIndex);
        _reported.remove(assistantIndex);
        _revealedReported.remove(assistantIndex);
      }
    });
  }

  Future<void> _voteOnReply(
    int turnIndex,
    String? vote, {
    List<String> reasons = const <String>[],
    String? note,
  }) async {
    final AssistantFeedbackContext? feedbackContext = _feedbackContexts[turnIndex];
    if (feedbackContext == null) return;
    try {
      await ref.read(apiClientProvider).coachVoteAssistantFeedback(
            assignmentId: _assignmentId,
            context: feedbackContext,
            vote: vote,
            reasons: reasons,
            note: note,
          );
    } on ApiException catch (failure) {
      _showApiFailure(failure);
      return;
    }
    if (!mounted) return;
    setState(() => _votes[turnIndex] = vote);
  }

  Future<void> _reportReply(
    int turnIndex,
    List<String> reasons,
    String? note,
  ) async {
    final AssistantFeedbackContext? feedbackContext = _feedbackContexts[turnIndex];
    if (feedbackContext == null) return;
    try {
      await ref.read(apiClientProvider).coachReportAssistantFeedback(
            assignmentId: _assignmentId,
            context: feedbackContext,
            reasons: reasons,
            note: note,
          );
    } on ApiException catch (failure) {
      _showApiFailure(failure);
      return;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      key: const Key('coach_assistant_report_sent'),
      content: Text(displayCopyOf(context).assistantFeedbackReportSent),
    ));
    setState(() => _reported[turnIndex] = true);
  }

  void _showStreamError(ChatError failure) {
    setState(() {
      _sending = false;
      _draftAnswer = '';
      _error = ServerFailureMessage(
        failure.detail,
        messageCode: failure.messageCode,
        messageParams: failure.messageParams,
        messageFallback: failure.messageFallback,
      );
    });
  }

  void _showApiFailure(ApiException failure) {
    if (!mounted) return;
    if (failure.statusCode == 403) {
      _leaveRevokedAssignment();
      return;
    }
    if (failure.statusCode == 404) {
      unawaited(ref.read(authControllerProvider.notifier).refreshAccount());
    }
    if (failure.statusCode == 429 || failure.statusCode == 503) {
      unawaited(ref.read(authControllerProvider.notifier).refreshAccount());
    }
    setState(() {
      _sending = false;
      _draftAnswer = '';
      _error = apiFailureMessage(failure);
    });
  }

  void _leaveRevokedAssignment() {
    ref.read(coachAssistantControllerProvider.notifier).clearFor(_assignmentId);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(coachCopyOf(context).playerAssignmentEnded)),
    );
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final CoachAssistantTranscript? transcript =
        ref.watch(coachAssistantControllerProvider);
    final List<CoachAssistantTurn> turns =
        transcript != null && transcript.assignmentId == _assignmentId
            ? transcript.turns
            : const <CoachAssistantTurn>[];
    final MayosThemeExtension c = MayosTheme.of(context);
    final copy = coachCopyOf(context);
    final AiAllowance? allowance = ref
        .watch(authControllerProvider)
        .session
        ?.account
        .coachAiAllowance;
    return MayosScaffold(
      title: copy.assistant,
      showBack: true,
      body: Column(
        children: <Widget>[
          if (allowance != null)
            CoachAllowanceNotice(allowance: allowance),
          Expanded(
            flex: 2,
            child: turns.isEmpty && !_sending
                ? _emptyState(c)
                : _transcript(turns, c),
          ),
          if (_error != null) _errorBanner(c),
          // The disclosure grows with what is sent; let it scroll inside the
          // space left after the composer so a body shrunk by the keyboard can
          // never overflow it (#315).
          Flexible(
            flex: 1,
            child: SingleChildScrollView(
              key: const Key('coach_assistant_disclosure'),
              child: _note(c),
            ),
          ),
          _composer(c),
        ],
      ),
    );
  }

  Widget _emptyState(MayosThemeExtension c) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.xl),
        child: Text(
          coachCopyOf(context).assistantNoHistory(widget.entry.playerUsername),
          textAlign: TextAlign.center,
          style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
        ),
      ),
    );
  }

  Widget _transcript(List<CoachAssistantTurn> turns, MayosThemeExtension c) {
    return ListView.builder(
      key: const Key('coach_assistant_transcript'),
      padding: const EdgeInsets.all(MayosSpacing.md),
      itemCount: turns.length + (_sending ? 1 : 0),
      itemBuilder: (BuildContext context, int index) {
        if (index >= turns.length) {
          return _bubble(role: 'assistant', child: _liveDraft(c));
        }
        final CoachAssistantTurn turn = turns[index];
        return _bubble(
          role: turn.role,
          child: turn.role == 'assistant'
              ? _assistantReply(turns, index, c)
              : FirstStrongDirection(
                  text: turn.content,
                  child: Text(
                    turn.content,
                    style: MayosTypography.of(context).bodySecondary.copyWith(
                      color: c.onAccent,
                    ),
                  ),
                ),
        );
      },
    );
  }

  /// One persisted-in-memory assistant turn plus its 👍/👎 bar and reported
  /// card. Voting needs the turn's signed context; without one the reply
  /// renders bare.
  Widget _assistantReply(
    List<CoachAssistantTurn> turns,
    int index,
    MayosThemeExtension c,
  ) {
    final CoachAssistantTurn turn = turns[index];
    final bool reported =
        (_reported[index] ?? false) && !_revealedReported.contains(index);
    if (reported) {
      return AssistantReportedCard(
        onShowAnyway: () => setState(() => _revealedReported.add(index)),
      );
    }
    final AssistantFeedbackContext? feedbackContext = _feedbackContexts[index];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosSelectionArea(
          child: MayosMarkdown(
            source: turn.content,
            bodyStyle: MayosTypography.of(context).bodySecondary,
            selectable: false,
          ),
        ),
        if (feedbackContext != null)
          AssistantFeedbackBar(
            replyText: turn.content,
            vote: _votes[index],
            onVote: (String? vote,
                    {List<String> reasons = const <String>[], String? note}) =>
                _voteOnReply(index, vote, reasons: reasons, note: note),
            onReport: (List<String> reasons, String? note) =>
                _reportReply(index, reasons, note),
          ),
      ],
    );
  }

  Widget _liveDraft(MayosThemeExtension c) {
    if (_draftAnswer.isEmpty) {
      return Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          const SizedBox(
            height: 14,
            width: 14,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: MayosSpacing.sm),
          Text(coachCopyOf(context).assistantThinking,
              style: MayosTypography.of(context).bodySecondary
                  .copyWith(color: c.textSecondary)),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        MayosSelectionArea(
          child: MayosMarkdown(
            key: const Key('coach_assistant_live_draft'),
            source: _draftAnswer,
            bodyStyle: MayosTypography.of(context).bodySecondary,
            selectable: false,
          ),
        ),
        const SizedBox(height: MayosSpacing.xs),
        const SizedBox(
          height: 14,
          width: 14,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
      ],
    );
  }

  Widget _bubble({required String role, required Widget child}) {
    final bool coach = role == 'coach';
    final MayosThemeExtension c = MayosTheme.of(context);
    return Align(
      alignment: coach
          ? AlignmentDirectional.centerEnd
          : AlignmentDirectional.centerStart,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: MayosSpacing.xxs),
        padding: const EdgeInsets.symmetric(
            horizontal: MayosSpacing.sm, vertical: MayosSpacing.xs),
        constraints:
            BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
        decoration: BoxDecoration(
          color: coach ? c.accent : c.secondarySurface,
          borderRadius: MayosRadii.mediumRadius,
          border: Border.all(color: coach ? c.accent : c.border),
        ),
        child: KeyedSubtree(
          key: role == 'assistant'
              ? const Key('coach_assistant_reply_bubble')
              : null,
          child: child,
        ),
      ),
    );
  }

  Widget _errorBanner(MayosThemeExtension c) {
    final String message = displayCopyOf(context).failureMessage(_error!);
    return Container(
      key: const Key('coach_assistant_error'),
      width: double.infinity,
      margin: const EdgeInsetsDirectional.fromSTEB(
          MayosSpacing.md, MayosSpacing.xs, MayosSpacing.md, 0),
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.md, vertical: MayosSpacing.xs),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: c.danger),
      ),
      child: FirstStrongDirection(
        text: message,
        child: MayosErrorText(
          message,
          style: MayosTypography.of(context).bodySecondary,
        ),
      ),
    );
  }

  /// The disclosure: figures in, prose out, nothing kept (issue #45).
  ///
  /// The note spans many lines at narrow widths and grows as more data is
  /// disclosed (#315). The caller bounds it with a flexible scroll area so the
  /// transcript and composer stay usable on a short, keyboard-shrunk screen.
  Widget _note(MayosThemeExtension c) {
    return Padding(
      padding: const EdgeInsetsDirectional.fromSTEB(
          MayosSpacing.md, MayosSpacing.xs, MayosSpacing.md, 0),
      child: Text(
        coachCopyOf(context).assistantNote(widget.entry.playerUsername),
        textAlign: TextAlign.center,
        style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
      ),
    );
  }

  Widget _composer(MayosThemeExtension c) {
    return SafeArea(
      key: const Key('coach_assistant_composer'),
      top: false,
      child: Padding(
        padding: const EdgeInsetsDirectional.fromSTEB(
            MayosSpacing.sm, MayosSpacing.xs, MayosSpacing.sm, MayosSpacing.xs),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: <Widget>[
            Expanded(
              child: MayosTextField(
                fieldKey: const Key('coach_assistant_question'),
                controller: _question,
                enabled: !_sending,
                minLines: 1,
                maxLines: 4,
                maxLength: coachAssistantQuestionMaxChars,
                textInputAction: TextInputAction.newline,
                hint: coachCopyOf(context).askAboutPlayer,
                onChanged: (_) => setState(() {}),
              ),
            ),
            const SizedBox(width: MayosSpacing.xs),
            Semantics(
              label: coachCopyOf(context).send,
              button: true,
              child: IconButton.filled(
                key: const Key('coach_assistant_send'),
                tooltip: coachCopyOf(context).send,
                style: IconButton.styleFrom(
                  backgroundColor: c.accent,
                  foregroundColor: c.onAccent,
                  disabledBackgroundColor: c.surfaceSunken,
                  disabledForegroundColor: c.textDisabled,
                  minimumSize:
                      const Size(kMayosMinTapTarget, kMayosMinTapTarget),
                ),
                onPressed:
                    _sending || _question.text.trim().isEmpty ? null : _send,
                icon: _sending
                    ? SizedBox(
                        height: 18,
                        width: 18,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: c.onAccent,
                        ),
                      )
                    : const Icon(Icons.send),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Persistent launch-state warning shared by the Coach assistant entry points.
class CoachAllowanceNotice extends StatelessWidget {
  const CoachAllowanceNotice({super.key, required this.allowance});

  final AiAllowance allowance;

  String _allowanceMessage(BuildContext context) {
    final copy = displayCopyOf(context);
    final int remaining = allowance.requestsRemaining ?? 0;
    return switch (allowance.status) {
      'warning' => copy.coachAllowanceWarning(remaining, allowance.resetAt),
      'resource_cutoff' =>
        copy.coachAllowanceCutoff(remaining, allowance.resetAt),
      'requests_exhausted'
          when allowance.resourceUsed >= allowance.resourceLimit =>
        copy.coachAllowanceCutoff(remaining, allowance.resetAt),
      _ => copy.coachAllowanceExhausted(allowance.resetAt),
    };
  }

  @override
  Widget build(BuildContext context) {
    if (allowance.mode != 'launch' ||
        !<String>{'warning', 'resource_cutoff', 'requests_exhausted'}
            .contains(allowance.status)) {
      return const SizedBox.shrink();
    }
    final String message = _allowanceMessage(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsetsDirectional.fromSTEB(
        MayosSpacing.md,
        MayosSpacing.xs,
        MayosSpacing.md,
        0,
      ),
      child: MayosCard(
        child: FirstStrongDirection(
          text: message,
          child: Text(
            message,
            key: const Key('coach_allowance_notice'),
            style: MayosTypography.of(context)
                .bodySecondary
                .copyWith(color: colors.textPrimary),
          ),
        ),
      ),
    );
  }
}
