import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';

import '../../../core/api_client.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/chat_models.dart';
import '../../../core/chat_message_limit.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/chat_storage.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_markdown.dart';
import '../../../core/ui/mayos_selection_area.dart';
import '../../../core/ui/mayos_scaffold.dart';
import '../../../core/ui/mayos_text_field.dart';
import '../../../core/ui/selection_safe_child_delegate.dart';
import '../../../core/ui/assistant_feedback.dart';
import '../../../core/ui/first_strong_direction.dart';
import '../../../core/workout_storage.dart';
import 'package:go_router/go_router.dart';

import '../../../providers.dart';
import '../../../router.dart' show exerciseDetailPath, homePath;
import '../nutrition/food_profile_screen.dart' show openFoodProfile;
import '../assignment/program_request_dialog.dart';
import '../auth/auth_controller.dart';
import '../tour/tour_targets.dart';
import '../workout/workout_share_card.dart'
    show WorkoutImagePicker, workoutImagePickerProvider;
import '../../../core/display_language/assistant_welcome_copy.dart';
import 'assistant_welcome.dart';
import 'chat_fact_updates.dart';
import 'chat_photo.dart';
import 'chat_photo_proposal_card.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

/// Hosted player-assistant chat (#37, ADR 016/036).
///
/// Reads and writes go through `POST/GET/DELETE /chat/*`. Chat requires
/// connectivity: the composer disables with an explanatory message once a load
/// or send fails with a network error, and sends are never queued. The
/// last-loaded history is cached per account so it stays readable offline.
MayosCopy _chatCopy(BuildContext context) => MayosCopy(
      ProviderScope.containerOf(context).read(displayLanguageProvider),
    );


/// A tapped Yes/No button sends `yes <offer-id>` so the server can match the
/// offer; the Player's bubble shows the button's label instead (#1060).
final RegExp _offerDecisionText = RegExp(
  r'^\s*(yes|no)\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})\s*$',
  caseSensitive: false,
);

String chatUserBubbleText(String content, {required bool arabic}) {
  final RegExpMatch? match = _offerDecisionText.firstMatch(content);
  if (match == null) return content;
  final bool yes = match.group(1)!.toLowerCase() == 'yes';
  if (arabic) return yes ? 'أيوه' : 'لا';
  return yes ? 'Yes' : 'No';
}

class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key});

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ProgramEditPreviewCard extends StatefulWidget {
  const _ProgramEditPreviewCard({
    required this.preview,
    required this.arabic,
    required this.onDecision,
  });

  final Map<String, dynamic> preview;
  final bool arabic;
  final Future<bool> Function(bool confirm, List<String> selectedOptional)
      onDecision;

  @override
  State<_ProgramEditPreviewCard> createState() =>
      _ProgramEditPreviewCardState();
}

class _ProgramEditPreviewCardState extends State<_ProgramEditPreviewCard> {
  final Set<String> _selected = <String>{};
  bool _busy = false;

  String _exercisePrescription(Map<String, dynamic> exercise) {
    final List<dynamic> groups = exercise['set_groups'] is List<dynamic>
        ? exercise['set_groups'] as List<dynamic>
        : <dynamic>[];
    if (groups.length > 1) {
      final String prescriptions = groups
          .whereType<Map<String, dynamic>>()
          .map((Map<String, dynamic> group) =>
              '${group['sets']} × ${group['reps_min']}-${group['reps_max']} '
              '${widget.arabic ? 'تكرار' : 'reps'}, ${group['rir']} RIR')
          .join('; ');
      return '${exercise['name']} · $prescriptions · '
          '${widget.arabic ? 'راحة' : 'rest'} ${exercise['rest_seconds']}s';
    }
    final String optional = exercise['optional'] == true
        ? (widget.arabic ? 'اختياري: ' : 'Optional: ')
        : '';
    if (widget.arabic) {
      return '$optional${exercise['name']} · ${exercise['sets']} مجموعات · '
          '${exercise['reps_min']}-${exercise['reps_max']} تكرار · '
          '${exercise['rir']} RIR · راحة ${exercise['rest_seconds']} ثانية';
    }
    return '$optional${exercise['name']} · ${exercise['sets']} sets · '
        '${exercise['reps_min']}-${exercise['reps_max']} reps · '
        '${exercise['rir']} RIR · ${exercise['rest_seconds']}s';
  }

  Future<void> _decide(bool confirm) async {
    setState(() => _busy = true);
    final bool resolved =
        await widget.onDecision(confirm, _selected.toList(growable: false));
    if (!mounted) return;
    setState(() => _busy = false);
    if (!resolved) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(widget.arabic
            ? 'المعاينة انتهت أو حصل خطأ. حدّث المحادثة.'
            : 'The preview expired or could not be saved. Refresh chat.'),
      ));
    }
  }

  @override
  Widget build(BuildContext context) {
    final List<dynamic> days = widget.preview['days'] is List<dynamic>
        ? widget.preview['days'] as List<dynamic>
        : <dynamic>[];
    final List<dynamic> optional = widget.preview['optional'] is List<dynamic>
        ? widget.preview['optional'] as List<dynamic>
        : <dynamic>[];
    final List<dynamic> warnings = widget.preview['warnings'] is List<dynamic>
        ? widget.preview['warnings'] as List<dynamic>
        : <dynamic>[];
    return Card(
      key: const Key('chat_program_edit_preview'),
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(widget.arabic ? 'معاينة تعديل البرنامج' : 'Program edit preview',
                style: Theme.of(context).textTheme.titleSmall),
            for (final dynamic day in days)
              if (day is Map<String, dynamic>) ...<Widget>[
                const SizedBox(height: MayosSpacing.xs),
                Text(day['week_order'] == null
                    ? (day['day_name']?.toString() ?? '')
                    : '${widget.arabic ? 'الأسبوع' : 'Week'} ${day['week_order']} · ${day['day_name']}'),
                for (final dynamic exercise in
                    (day['exercises'] is List<dynamic>
                        ? day['exercises'] as List<dynamic>
                        : <dynamic>[]))
                  if (exercise is Map<String, dynamic>)
                    Padding(
                      padding: const EdgeInsets.only(left: MayosSpacing.sm),
                      child: Text(_exercisePrescription(exercise)),
                    ),
              ],
            for (final dynamic option in optional)
              if (option is Map<String, dynamic>)
                CheckboxListTile(
                  key: Key('chat_program_edit_optional_${option['exercise_id']}'),
                  contentPadding: EdgeInsets.zero,
                  value: _selected.contains(option['exercise_id']?.toString()),
                  title: Text(
                    '${widget.arabic ? 'اختياري' : 'Optional'}: ${option['name']} '
                    '(${option['sets']} ${widget.arabic ? 'مجموعات' : 'sets'})',
                  ),
                  onChanged: _busy
                      ? null
                      : (bool? checked) {
                          final String id = option['exercise_id'].toString();
                          setState(() {
                            if (checked == true) {
                              _selected.add(id);
                            } else {
                              _selected.remove(id);
                            }
                          });
                        },
                ),
            for (final dynamic warning in warnings)
              if (warning is Map<String, dynamic>)
                Text(widget.arabic
                    ? 'مراجعة الحجم: ${warning['muscle']}'
                    : 'Volume review: ${warning['muscle']}'),
            const SizedBox(height: MayosSpacing.sm),
            Wrap(
              spacing: MayosSpacing.sm,
              children: <Widget>[
                MayosButton(
                  key: const Key('chat_program_edit_confirm'),
                  label: widget.arabic ? 'تأكيد' : 'Confirm',
                  expand: false,
                  onPressed: _busy ? null : () => _decide(true),
                ),
                MayosButton(
                  key: const Key('chat_program_edit_cancel'),
                  label: widget.arabic ? 'إلغاء' : 'Cancel',
                  variant: MayosButtonVariant.tertiary,
                  expand: false,
                  onPressed: _busy ? null : () => _decide(false),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _ChatScreenState extends ConsumerState<ChatScreen>
    with RefetchOnReconnect<ChatScreen> {
  @override
  Future<void> refreshAfterReconnect() async {
    if (!_sending) await _loadHistory();
  }

  final TextEditingController _controller = TextEditingController();

  bool _disposed = false;
  StreamSubscription<ChatStreamEvent>? _subscription;

  bool _disclosureLoaded = false;
  bool _disclosureAccepted = false;
  bool _loadingHistory = true;
  bool _offline = false;
  FailureMessage? _historyFailure;
  List<ChatMessage> _messages = <ChatMessage>[];

  /// Who the welcome greets and what it offers (#1350); null until known.
  ({String? name, bool hasProgram})? _starter;
  Future<void>? _starterLoad;

  /// The physique example was tapped and still needs its photo.
  bool _photoWanted = false;
  bool _sending = false;
  String? _streamingText;
  String? _streamingMessageId;
  String? _toolStatus;
  String? _sendError;
  FailureMessage? _sendFailure;
  String? _failedContent;
  // Photos of the failed turn, kept so Retry re-sends them (#901).
  List<ChatPhoto>? _failedPhotos;
  bool _retryAddsBubble = true;
  // Photos staged above the composer, ready to send with the next message.
  List<ChatPhoto> _pendingPhotos = const <ChatPhoto>[];
  // `GET /chat/capabilities` is best-effort: photos start off and turn on
  // only after a successful fetch (#901).
  ChatCapabilities _photoCapabilities = const ChatCapabilities.off();
  final Set<String> _resolvedProgramEditPreviews = <String>{};
  // What the Player did with each photo card this session (#901 §3).
  final Map<String, ChatPhotoProposalOutcome> _photoProposalOutcomes =
      <String, ChatPhotoProposalOutcome>{};

  /// Open food cards a typed short "yes" can save (#1053), newest last.
  final Map<String, Future<bool> Function()> _foodCardQuickSaves =
      <String, Future<bool> Function()>{};
  final Set<String> _revealedReported = <String>{};
  late StateController<bool> _playerChatStreaming;
  // The chat opens at the latest message and follows new ones while the
  // Player is at the bottom; scrolling up to read stops the following (#1049).
  final ScrollController _scroll = ScrollController();
  bool _followLatest = true;
  // Never jump while a finger is on the list: it would cancel the drag.
  bool _dragging = false;

  String? get _accountId =>
      ref.read(authControllerProvider).session?.account.accountId;

  ChatCacheStore get _store => ref.read(chatCacheStoreProvider);

  @override
  void initState() {
    super.initState();
    _playerChatStreaming = ref.read(playerChatStreamingProvider.notifier);
    _takePrefill(ref.read(chatComposerPrefillProvider));
    _init();
  }

  /// Puts a waiting question in the composer (#1048): editable, unsent, and
  /// never over text the Player already typed.
  void _takePrefill(String? question) {
    if (question == null || question.isEmpty) return;
    if (_controller.text.trim().isEmpty) {
      _controller.value = TextEditingValue(
        text: question,
        selection: TextSelection.collapsed(offset: question.length),
      );
    }
    Future<void>.microtask(() {
      if (!mounted) return;
      final StateController<String?> prefill =
          ref.read(chatComposerPrefillProvider.notifier);
      if (prefill.state == question) prefill.state = null;
    });
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(Future<void>.microtask(() {
      if (_playerChatStreaming.mounted) {
        _playerChatStreaming.state = false;
      }
    }));
    unawaited(_subscription?.cancel());
    _controller.dispose();
    _scroll.dispose();
    super.dispose();
  }

  /// Marks state dirty only while the widget is mounted, so an in-flight
  /// stream that resolves after dispose never calls [setState].
  void _setStateIfMounted(VoidCallback update) {
    if (_disposed || !mounted) return;
    setState(update);
  }

  Future<void> _init() async {
    final String? accountId = _accountId;
    if (accountId == null) {
      _setStateIfMounted(() {
        _disclosureLoaded = true;
        _loadingHistory = false;
        _historyFailure = const AppFailureMessage(
          AppFailureId.chatAccountNotSignedIn,
          'You are not signed in.',
        );
      });
      return;
    }
    // Secure-storage reads are best-effort: a keystore failure must still let
    // the screen render (treated as no acceptance and an empty cache).
    bool accepted = false;
    List<ChatMessage> cached = <ChatMessage>[];
    // Read providers before any await: the screen can be disposed mid-load
    // (#894), and `ref` must not be used after that.
    final ChatCacheStore store = _store;
    final ApiClient api = ref.read(apiClientProvider);
    try {
      accepted = await store.readDisclosureAccepted(accountId);
      cached = await store.readHistory(accountId);
    } on Object {
      accepted = false;
      cached = <ChatMessage>[];
    }
    // The agreement lives on the server: given once after sign-up, never asked
    // again on any device. A phone that agreed before carries it over.
    bool? serverAccepted;
    try {
      serverAccepted = await api.chatConsent();
      if (!serverAccepted && accepted) {
        await api.recordChatConsent();
        serverAccepted = true;
      }
    } on Object {
      serverAccepted = null; // offline: the phone's own answer stands
    }
    if (serverAccepted == true && !accepted) {
      try {
        await store.writeDisclosureAccepted(accountId);
      } on Object {
        // Best effort; the server already holds it.
      }
    }
    final bool agreed = accepted || serverAccepted == true;
    _setStateIfMounted(() {
      _disclosureAccepted = agreed;
      _disclosureLoaded = true;
      _messages = cached;
    });
    if (!mounted) return;
    if (cached.isEmpty) unawaited(_ensureStarter());
    if (!agreed && serverAccepted == false) {
      // Asked once, as a dialog: a card at the top of a long chat scrolls out
      // of sight and leaves the text box locked with no reason shown.
      unawaited(_askConsentOnce());
    }
    await _loadHistory();
  }

  Future<void> _askConsentOnce() async {
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (BuildContext dialogContext) => Dialog(
        child: SingleChildScrollView(child: _disclosureCard(dialogContext)),
      ),
    );
    // If the Player backed out of the dialog without agreeing, leave chat
    // rather than stranding them on a locked composer with no dialog visible.
    if (mounted && !_disclosureAccepted && Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
    }
  }

  Future<void> _loadHistory() async {
    if (!mounted) return;
    final String? accountId = _accountId;
    if (accountId == null) return;
    // Read providers before any await (#894): the screen can be disposed while
    // history loads, and `ref` must not be used after that.
    final ApiClient api = ref.read(apiClientProvider);
    final ChatCacheStore store = _store;
    final AuthController auth = ref.read(authControllerProvider.notifier);
    _setStateIfMounted(() {
      _loadingHistory = true;
      _historyFailure = null;
    });
    // Fetched next to the history load whenever the screen opens or reloads
    // (#901); never throws and never shows an error.
    unawaited(api.chatCapabilities().then((ChatCapabilities capabilities) {
      _setStateIfMounted(() => _photoCapabilities = capabilities);
    }));
    try {
      final List<ChatMessage> fresh = await api.chatHistory();
      await store.writeHistory(accountId, fresh);
      _setStateIfMounted(() {
        _messages = fresh;
        if (fresh.isEmpty) unawaited(_ensureStarter());
        _offline = false;
        _historyFailure = null;
        _loadingHistory = false;
      });
      unawaited(auth.refreshAccount());
    } on ApiException catch (error) {
      _setStateIfMounted(() {
        _loadingHistory = false;
        if (error.statusCode == null) {
          // Network failure: keep the cached history and read-only offline.
          _offline = true;
        } else {
          _offline = false;
          _historyFailure = apiFailureMessage(error);
        }
      });
    }
  }

  /// Best effort: without an answer the welcome greets no one by name and
  /// assumes a program, which is what most Players have.
  Future<void> _ensureStarter() => _starterLoad ??= _loadStarter();

  Future<void> _loadStarter() async {
    const Duration wait = Duration(seconds: 3);
    final ApiClient api = ref.read(apiClientProvider);
    final Future<String?> name = api
        .profile()
        .then<String?>((PlayerProfile profile) => profile.preferredName)
        .timeout(wait)
        .catchError((Object _) => null);
    final Future<bool> hasProgram = api
        .activeProgram()
        .then((TrainingProgram? program) => program != null)
        .timeout(wait)
        .catchError((Object _) => true);
    final ({String? name, bool hasProgram}) starter =
        (name: await name, hasProgram: await hasProgram);
    _setStateIfMounted(() => _starter = starter);
  }

  int? get _messagesLeft => ref
      .read(authControllerProvider)
      .session
      ?.account
      .lifterAiAllowance
      ?.requestsRemaining;

  AssistantWelcomeCopy get _welcomeCopy =>
      AssistantWelcomeCopy(ref.read(displayLanguageProvider));

  /// Fills the text box and never sends. Text the Player already typed can be
  /// brought back.
  void _pickExample(AssistantExample example) {
    final AssistantWelcomeCopy copy = _welcomeCopy;
    ref.read(analyticsClientProvider).assistantExampleTapped(example.id);
    final TextEditingValue before = _controller.value;
    final bool typed = before.text.trim().isNotEmpty &&
        !AssistantExample.values.any((AssistantExample other) =>
            other.text(arabic: copy.arabic) == before.text);
    final String text = example.text(arabic: copy.arabic);
    _setStateIfMounted(() {
      _controller.value = TextEditingValue(
        text: text,
        selection: TextSelection.collapsed(offset: text.length),
      );
      _photoWanted = example == AssistantExample.physiquePhoto;
    });
    final ScaffoldMessengerState messenger = ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar();
    if (!typed) return;
    messenger.showSnackBar(
      SnackBar(
        content: Text(copy.textReplaced),
        action: SnackBarAction(
          label: copy.undo,
          onPressed: () => _setStateIfMounted(() {
            _controller.value = before;
            _photoWanted = false;
          }),
        ),
      ),
    );
  }

  Future<void> _openExamples() async {
    await _ensureStarter();
    if (!mounted) return;
    final AssistantWelcomeCopy copy = _welcomeCopy;
    final AssistantExample? example =
        await showModalBottomSheet<AssistantExample>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (BuildContext sheetContext) => SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
              MayosSpacing.md, 0, MayosSpacing.md, MayosSpacing.md),
          child: Column(
            key: const Key('assistant_examples_sheet'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(copy.whatCanYouDo,
                  style: Theme.of(sheetContext).textTheme.titleLarge),
              const SizedBox(height: MayosSpacing.sm),
              AssistantExampleList(
                copy: copy,
                hasProgram: _starter?.hasProgram ?? true,
                photos: _photoCapabilities.photos,
                messagesLeft: _messagesLeft,
                onPick: (AssistantExample picked) =>
                    Navigator.of(sheetContext).pop(picked),
              ),
            ],
          ),
        ),
      ),
    );
    if (example != null && mounted) _pickExample(example);
  }

  /// The offline banner's retry: reload from the server and, on success, leave
  /// the offline state so the composer re-enables.
  Future<void> _retryHistory() => _loadHistory();

  void _refreshAllowanceAfterIncompleteTurn([
    AuthController? auth,
    String? accountId,
  ]) {
    if (auth != null) {
      if (accountId == null || !auth.ownsAccount(accountId)) return;
      unawaited(auth.refreshAccount());
      return;
    }
    if (_disposed || !mounted) return;
    unawaited(ref.read(authControllerProvider.notifier).refreshAccount());
  }

  Future<void> _acceptDisclosure([BuildContext? dialogContext]) async {
    final String? accountId = _accountId;
    if (accountId == null) return;
    if (dialogContext != null && Navigator.of(dialogContext).canPop()) {
      Navigator.of(dialogContext).pop();
    }
    if (!mounted) return;
    final ApiClient api = ref.read(apiClientProvider);
    _setStateIfMounted(() => _disclosureAccepted = true);
    try {
      await _store.writeDisclosureAccepted(accountId);
    } on Object {
      // Not fatal: acceptance still applies for this session.
    }
    try {
      await api.recordChatConsent();
    } on Object {
      // Offline: the phone's answer is carried over on the next chat open.
    }
  }

  Future<void> _send() async {
    final String content = _controller.text.trim();
    if (_sending || !_disclosureAccepted || _offline) {
      return;
    }
    if (content.isEmpty && _pendingPhotos.isEmpty) {
      return;
    }
    final List<ChatPhoto> photos = List<ChatPhoto>.of(_pendingPhotos);
    _controller.clear();
    _photoWanted = false;
    _retryAddsBubble = true;
    // «تمام سجله» / "i confirm" under an unedited food card saves it, like Save (#1053);
    // the reply then confirms what was saved.
    if (photos.isEmpty && isFoodCardConfirmation(content)) {
      final Iterable<String> open = _foodCardQuickSaves.keys
          .where((String id) => _photoProposalOutcomes[id] == null);
      if (open.isNotEmpty) await _foodCardQuickSaves[open.last]!();
    }
    await _sendContent(content, photos: photos);
  }

  Future<void> _retry() async {
    final String? content = _failedContent;
    if (content == null || _sending) return;
    await _sendContent(content, photos: _failedPhotos ?? const <ChatPhoto>[]);
  }

  /// Sends [content] with [photos]. A fresh send shows the user's message
  /// immediately as a local bubble; a retry does not (the failed attempt's
  /// user message was reloaded from the server, so it must not appear twice).
  Future<void> _sendContent(
    String content, {
    List<ChatPhoto> photos = const <ChatPhoto>[],
  }) async {
    final String? accountId = _accountId;
    if (accountId == null) return;
    final ApiClient api = ref.read(apiClientProvider);
    final ChatCacheStore store = _store;
    final AuthController auth = ref.read(authControllerProvider.notifier);
    final WorkoutCacheStore workoutCache = ref.read(workoutCacheStoreProvider);
    final StateController<PlayerProgramUpdate?> programUpdate =
        ref.read(playerProgramUpdateProvider.notifier);
    final activeWorkout = ref.read(activeWorkoutControllerProvider.notifier);
    final StateController<int> nutritionRevision =
        ref.read(playerNutritionRevisionProvider.notifier);
    final String initialLanguage = ref.read(displayLanguageProvider);
    if (_playerChatStreaming.mounted) {
      _playerChatStreaming.state = true;
    }
    final String assistantMessageId =
        'local-assistant-${DateTime.now().microsecondsSinceEpoch}';
    final bool addUserBubble = _retryAddsBubble;
    final List<ChatPhoto> sentPhotos = List<ChatPhoto>.of(photos);
    _followLatest = true;
    _setStateIfMounted(() {
      _sending = true;
      _sendError = null;
      _sendFailure = null;
      _failedContent = null;
      _failedPhotos = null;
      _streamingText = '';
      _streamingMessageId = assistantMessageId;
      _toolStatus = null;
      if (addUserBubble) {
        _messages = <ChatMessage>[
          ..._messages,
          ChatMessage(
            id: 'local-user-${DateTime.now().microsecondsSinceEpoch}',
            role: 'user',
            content: content,
            photoCount: sentPhotos.length,
            // The bytes ride the local bubble this session; a reloaded
            // history shows placeholder chips per photoCount instead.
            photos: sentPhotos.isEmpty ? null : sentPhotos,
          ),
        ];
      }
    });

    String buffer = '';
    bool finished = false;
    // The pending thumbnails clear once the send has demonstrably started
    // producing frames; a turn that never starts keeps them staged (#901).
    bool pendingPhotosCleared = sentPhotos.isEmpty;
    try {
      await for (final ChatStreamEvent event
          in api.streamChatMessage(content, photos: sentPhotos)) {
        if (!pendingPhotosCleared) {
          pendingPhotosCleared = true;
          _setStateIfMounted(() => _pendingPhotos = const <ChatPhoto>[]);
        }
        switch (event) {
          case ChatToken(:final String token):
            buffer += token;
            _setStateIfMounted(() {
              _streamingText = buffer;
              _toolStatus = null;
            });
          case ChatStatus(:final String status):
            _setStateIfMounted(() => _toolStatus = status);
          case ChatDone(
              :final String responseContent,
              :final bool programUpdated,
              :final bool movementRestrictionsUpdated,
              :final bool nutritionUpdated,
              :final String outcome,
              :final AiAllowance? lifterAllowance,
              :final ProgramRequestDraft? requestSuggestion,
              :final Map<String, dynamic>? programEditPreview,
              :final List<Map<String, dynamic>> photoProposals,
              :final List<ChatReplyAction> actions,
              :final AssistantFeedbackContext? feedbackContext
            ):
            if (outcome == 'truncated') {
              finished = true;
              _refreshAllowanceAfterIncompleteTurn(auth, accountId);
              final String language =
                  mounted ? ref.read(displayLanguageProvider) : initialLanguage;
              final String message = MayosCopy(language).aiAnswerTruncated;
              await _failTurn(content, message, photos: sentPhotos);
              return;
            }
            finished = true;
            if (_playerChatStreaming.mounted) {
              _playerChatStreaming.state = false;
            }
            if (!auth.ownsAccount(accountId)) {
              return;
            }
            if (lifterAllowance != null) {
              auth.updateLifterAiAllowance(
                accountId,
                lifterAllowance,
              );
            } else {
              unawaited(auth.refreshAccount());
            }
            final String reply =
                responseContent.isNotEmpty ? responseContent : buffer;
            final List<ChatMessage> updatedMessages = <ChatMessage>[
              ..._messages,
              ChatMessage(
                id: assistantMessageId,
                role: 'assistant',
                content: reply,
                requestSuggestion: requestSuggestion,
                programEditPreview: programEditPreview,
                photoProposals: photoProposals,
                actions: actions,
                feedbackContext: feedbackContext,
              ),
            ];
            _setStateIfMounted(() {
              _messages = updatedMessages;
              _streamingText = null;
              _streamingMessageId = null;
              _toolStatus = null;
              _sending = false;
              _offline = false;
              _historyFailure = null;
            });
            if (!auth.ownsAccount(accountId)) return;
            await store.writeHistory(accountId, updatedMessages);
            if (!auth.ownsAccount(accountId)) return;
            if (programUpdated) {
              unawaited(_refreshProgramCache(
                accountId: accountId,
                api: api,
                cache: workoutCache,
                programUpdate: programUpdate,
                auth: auth,
              ));
            }
            if (movementRestrictionsUpdated) {
              unawaited(
                activeWorkout.refreshMovementRestrictionAnnotations(),
              );
            }
            if (nutritionUpdated && nutritionRevision.mounted) {
              nutritionRevision.state++;
            }
          case ChatFactsSaved(:final List<ChatFactUpdate> updates):
            if (!auth.ownsAccount(accountId)) return;
            _setFactUpdates(assistantMessageId, updates);
          case ChatError(
              :final String detail,
              :final String? messageCode,
              :final Map<String, dynamic>? messageParams,
              :final String? messageFallback
            ):
            finished = true;
            _refreshAllowanceAfterIncompleteTurn(auth, accountId);
            final ServerFailureMessage failure = ServerFailureMessage(
              detail,
              messageCode: messageCode,
              messageParams: messageParams,
              messageFallback: messageFallback,
            );
            final String language =
                mounted ? ref.read(displayLanguageProvider) : initialLanguage;
            await _failTurn(
              content,
              MayosCopy(language).failureMessage(failure),
              failure: failure,
              photos: sentPhotos,
            );
            return;
        }
      }
    } on ApiException catch (error) {
      // The reply is complete; only the check for facts was cut off (#1341).
      if (finished) return;
      _refreshAllowanceAfterIncompleteTurn(auth, accountId);
      final bool offline = error.statusCode == null;
      final FailureMessage failure = offline
          ? const AppFailureMessage(
              AppFailureId.chatReconnectRetry,
              'Chat needs a connection. Reconnect and retry.',
            )
          : apiFailureMessage(error);
      final String language =
          mounted ? ref.read(displayLanguageProvider) : initialLanguage;
      await _failTurn(
        content,
        MayosCopy(language).failureMessage(failure),
        offline: offline,
        failure: failure,
        photos: sentPhotos,
      );
      return;
    } on Object {
      if (finished) return;
      _refreshAllowanceAfterIncompleteTurn(auth, accountId);
      const FailureMessage failure = AppFailureMessage(
        AppFailureId.assistantDidNotFinish,
        'The assistant did not finish. Please retry.',
      );
      final String language =
          mounted ? ref.read(displayLanguageProvider) : initialLanguage;
      await _failTurn(
        content,
        MayosCopy(language).failureMessage(failure),
        failure: failure,
        photos: sentPhotos,
      );
      return;
    }
    if (!finished && _sending) {
      const FailureMessage failure = AppFailureMessage(
        AppFailureId.assistantDidNotFinish,
        'The assistant did not finish. Please retry.',
      );
      final String language =
          mounted ? ref.read(displayLanguageProvider) : initialLanguage;
      await _failTurn(
        content,
        MayosCopy(language).failureMessage(failure),
        failure: failure,
        photos: sentPhotos,
      );
    }
  }

  /// Records a failed turn: shows the error, reloads the server history so the
  /// persisted (unanswered) user message appears exactly once, and arms Retry.
  /// A retry re-sends the same content and photos without adding another local
  /// bubble (#901).
  Future<void> _failTurn(String content, String message,
      {bool offline = false,
      FailureMessage? failure,
      List<ChatPhoto> photos = const <ChatPhoto>[]}) async {
    if (_playerChatStreaming.mounted) {
      _playerChatStreaming.state = false;
    }
    _setStateIfMounted(() {
      _streamingText = null;
      _streamingMessageId = null;
      _toolStatus = null;
      _sending = false;
      _offline = _offline || offline;
      _sendError = message;
      _sendFailure = failure;
      _failedContent = content;
      _failedPhotos = photos.isEmpty ? null : List<ChatPhoto>.of(photos);
      // The reloaded server history already contains the user's message, so a
      // retry must not insert it again.
      _retryAddsBubble = false;
    });
    await _loadHistory();
  }

  /// A program-changing turn refreshes the offline program cache so the logger
  /// and Program tab see the change (ADR 020/036). Best-effort only.
  Future<void> _refreshProgramCache({
    String? accountId,
    ApiClient? api,
    WorkoutCacheStore? cache,
    StateController<PlayerProgramUpdate?>? programUpdate,
    AuthController? auth,
  }) async {
    final String? resolvedAccountId = accountId ?? _accountId;
    if (resolvedAccountId == null) return;
    final ApiClient resolvedApi = api ?? ref.read(apiClientProvider);
    final WorkoutCacheStore resolvedCache =
        cache ?? ref.read(workoutCacheStoreProvider);
    final StateController<PlayerProgramUpdate?> resolvedProgramUpdate =
        programUpdate ?? ref.read(playerProgramUpdateProvider.notifier);
    final AuthController resolvedAuth =
        auth ?? ref.read(authControllerProvider.notifier);
    try {
      final TrainingProgram? program = await resolvedApi.activeProgram();
      if (program == null || !resolvedAuth.ownsAccount(resolvedAccountId)) {
        return;
      }
      if (resolvedProgramUpdate.mounted) {
        resolvedProgramUpdate.state = PlayerProgramUpdate(
          accountId: resolvedAccountId,
          program: program,
          fromCache: false,
        );
      }
      if (!resolvedAuth.ownsAccount(resolvedAccountId)) return;
      await resolvedCache.writeProgram(resolvedAccountId, program);
      final ProgramDay? nextWorkout =
          program.days.isEmpty ? null : program.days.first;
      if (nextWorkout != null && resolvedAuth.ownsAccount(resolvedAccountId)) {
        try {
          final prescription =
              await resolvedApi.prescription(nextWorkout.dayOrder);
          if (!resolvedAuth.ownsAccount(resolvedAccountId)) return;
          await resolvedCache.writePrescription(
              resolvedAccountId, nextWorkout.dayOrder, prescription);
        } on Object {
          // Keep the existing next-workout prescription if refresh fails.
        }
      }
    } on Object {
      // The online Program tab still fetches the authoritative copy.
    }
  }

  Future<void> _confirmClear() async {
    final MayosCopy copy = MayosCopy(ref.read(displayLanguageProvider));
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) => AlertDialog(
        title: Text(copy.clearChatHistoryQuestion),
        content: Text(copy.clearChatHistoryConfirmation),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(copy.cancel),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(copy.clear),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final String? accountId = _accountId;
    if (accountId == null) return;
    _setStateIfMounted(() {
      _sendError = null;
      _sendFailure = null;
    });
    try {
      await ref.read(apiClientProvider).clearChatHistory();
      await _store.clearHistory(accountId);
      _setStateIfMounted(() {
        _messages = <ChatMessage>[];
        _failedContent = null;
        _failedPhotos = null;
        _pendingPhotos = const <ChatPhoto>[];
        _photoWanted = false;
        _offline = false;
      });
      unawaited(_ensureStarter());
    } on ApiException catch (error) {
      _setStateIfMounted(() {
        _sendFailure = error.statusCode == null
            ? const AppFailureMessage(
                AppFailureId.clearingHistoryNeedsConnection,
                'Clearing history needs a connection.',
              )
            : apiFailureMessage(error);
        _sendError = copy.failureMessage(_sendFailure!);
      });
    }
  }

  bool get _composerEnabled =>
      _disclosureLoaded && _disclosureAccepted && !_sending && !_offline;

  @override
  Widget build(BuildContext context) {
    ref.watch(authControllerProvider);
    // The chat can already be open when a question is handed to it.
    ref.listen<String?>(chatComposerPrefillProvider,
        (String? _, String? question) => _takePrefill(question));
    final MayosCopy copy = MayosCopy(ref.watch(displayLanguageProvider));
    return MayosScaffold(
      title: copy.assistant,
      showBack: true,
      actions: <Widget>[
        if (_messages.isNotEmpty && _disclosureAccepted)
          TourTarget(
            id: 'assistant_welcome',
            child: IconButton(
              key: const Key('chat_what_can_you_do'),
              tooltip: _welcomeCopy.whatCanYouDo,
              onPressed: _openExamples,
              icon: const Icon(Icons.help_outline),
            ),
          ),
        IconButton(
          key: const Key('chat_clear'),
          tooltip: copy.clearChatHistory,
          onPressed: _messages.isEmpty ? null : _confirmClear,
          icon: const Icon(Icons.delete_outline),
        ),
      ],
      body: Column(
              children: <Widget>[
                // The gate, banners, and history share one scroll view so the
                // composer stays docked at the bottom at any text scale (#54).
                Expanded(child: _scrollableBody()),
                if (_sendError != null)
                  _ErrorBanner(
                    key: const Key('chat_send_error'),
                    message: _sendFailure == null
                        ? _sendError!
                        : copy.failureMessage(_sendFailure!),
                    onRetry: _failedContent == null ? null : _retry,
                  ),
                TourTarget(
                  id: 'whats_new_edit_program_chat',
                  child: _composer(),
                ),
              ],
            ),
    );
  }

  Widget _disclosureCard([BuildContext? dialogContext]) {
    final BuildContext ctx = dialogContext ?? context;
    final MayosCopy copy = displayCopyOf(ctx);
    final MayosThemeExtension c = MayosTheme.of(ctx);
    return Padding(
      padding: const EdgeInsets.all(MayosSpacing.md),
      child: MayosCard(
        key: const Key('chat_disclosure'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Icon(Icons.privacy_tip_outlined, size: 18, color: c.accent),
                const SizedBox(width: MayosSpacing.xs),
                Expanded(
                  child: Text(copy.beforeYouStart,
                      style: Theme.of(ctx).textTheme.titleMedium),
                ),
              ],
            ),
            const SizedBox(height: MayosSpacing.xs),
            Text(copy.hostedChatDisclosure),
            const SizedBox(height: MayosSpacing.sm),
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: MayosButton(
                key: const Key('chat_disclosure_accept'),
                label: copy.understood,
                expand: false,
                onPressed: () => _acceptDisclosure(dialogContext),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// The disclosure gate, transient banners, and message history in one
  /// scroll view. A short history is anchored to the top of the remaining
  /// space; the composer below is always pinned to the bottom (#54).
  Widget _scrollableBody() {
    final AiAllowance? allowance =
        ref.read(authControllerProvider).session?.account.lifterAiAllowance;
    final bool empty = _messages.isEmpty && _streamingText == null;
    final bool welcome = empty && _disclosureAccepted;
    final List<Widget> banners = <Widget>[
      // Offline with no answer yet: the card stays in view (the dialog needs the server).
      if (!_disclosureAccepted && _offline) _disclosureCard(),
      // The welcome says how many messages are left; at zero this says when
      // they come back.
      if (allowance?.mode == 'launch' &&
          (!welcome || allowance!.requestsRemaining == 0))
        _AllowanceBanner(
          key: const Key('chat_allowance_summary'),
          message: allowance!.requestsRemaining == 0
              ? displayCopyOf(context).lifterAllowanceExhausted(allowance.resetAt)
              : displayCopyOf(context).lifterAllowanceSummary(
                  allowance.requestsRemaining ?? 0,
                  allowance.resetAt,
                ),
        ),
      if (allowance?.status == 'warning')
        _AllowanceBanner(
          key: const Key('chat_allowance_warning'),
          message: displayCopyOf(context).aiAllowanceWarning(
            allowance!.requestsRemaining ?? 0,
            allowance.resetAt,
          ),
        ),
      if (allowance?.status == 'resource_cutoff')
        _AllowanceBanner(
          key: const Key('chat_allowance_cutoff'),
          message: displayCopyOf(context).aiAllowanceCutoff(
            allowance!.requestsRemaining ?? 0,
            allowance.resetAt,
          ),
        ),
      if (_offline) _OfflineChatBanner(onRetry: _retryHistory),
      if (_historyFailure != null)
        _ErrorBanner(
          message: displayCopyOf(context).failureMessage(_historyFailure!),
          onRetry: _loadHistory,
        ),
    ];
    // A welcome taller than the screen starts at its greeting.
    if (!empty) _scheduleFollowLatest();
    // Any chat text can be selected and copied, Player and assistant alike (#935).
    return MayosSelectionArea(
      key: const Key('chat_selection_area'),
      child: NotificationListener<ScrollMetricsNotification>(
      // Content grew without a rebuild (an image or markdown settling).
      onNotification: (ScrollMetricsNotification n) {
        if (n.depth == 0) _scheduleFollowLatest();
        return false;
      },
      child: NotificationListener<ScrollNotification>(
      onNotification: _trackReadingPosition,
      child: CustomScrollView(
      key: const Key('chat_scroll'),
      controller: _scroll,
      slivers: <Widget>[
        if (banners.isNotEmpty)
          SliverToBoxAdapter(
            child: Column(children: banners),
          ),
        if (_messages.isEmpty &&
            (_loadingHistory || (welcome && _starter == null)))
          const SliverFillRemaining(
            hasScrollBody: false,
            child: Center(child: CircularProgressIndicator()),
          )
        else if (empty)
          SliverFillRemaining(
            hasScrollBody: false,
            child: _emptyState(),
          )
        else
          SliverPadding(
            padding: const EdgeInsets.all(MayosSpacing.md),
            sliver: SliverList(
              // Selected text must not keep a message alive off screen:
              // a reply streaming into it would crash (MAYOS-APP-7).
              delegate: SelectionSafeChildBuilderDelegate(
                _buildMessageItem,
                childCount: _messages.length + (_streamingText != null ? 1 : 0),
              ),
            ),
          ),
      ],
      ),
      ),
      ),
    );
  }

  /// A drag by the Player decides whether new messages are followed: up to
  /// read stops it, back to the bottom turns it on again (#1049).
  bool _trackReadingPosition(ScrollNotification n) {
    if (n.depth != 0) return false;
    if (n is ScrollStartNotification && n.dragDetails != null) {
      _dragging = true;
    } else if (n is ScrollUpdateNotification && n.dragDetails != null) {
      _followLatest = n.metrics.extentAfter < _bottomSlack;
    } else if (n is ScrollEndNotification) {
      _dragging = false;
      _followLatest = n.metrics.extentAfter < _bottomSlack;
    }
    return false;
  }

  static const double _bottomSlack = 48;

  void _scheduleFollowLatest() {
    if (!_followLatest) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_followLatest || _dragging || !_scroll.hasClients) {
        return;
      }
      final ScrollPosition position = _scroll.position;
      if (position.pixels < position.maxScrollExtent) {
        _scroll.jumpTo(position.maxScrollExtent);
      }
    });
    // A size change alone schedules no frame; ask for one so the jump lands.
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  Widget _emptyState() {
    if (_disclosureAccepted) {
      return TourTarget(
        id: 'assistant_welcome',
        child: AssistantWelcome(
          key: const Key('assistant_welcome'),
          copy: _welcomeCopy,
          name: _starter?.name,
          hasProgram: _starter?.hasProgram ?? true,
          photos: _photoCapabilities.photos,
          messagesLeft: _messagesLeft,
          onPick: _pickExample,
        ),
      );
    }
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.xl),
        // Show me for the welcome lands here until the notice is accepted.
        child: TourTarget(
          id: 'assistant_welcome',
          child: Text(
            displayCopyOf(context).acceptDisclosureToStartChatting,
            textAlign: TextAlign.center,
          ),
        ),
      ),
    );
  }

  Widget _buildMessageItem(BuildContext context, int index) {
    if (index >= _messages.length) {
      final String text = _streamingText ?? '';
      final MayosThemeExtension colors = MayosTheme.of(context);
      return _bubble(
        context,
        role: 'assistant',
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            if (text.isEmpty) ...<Widget>[
              // What the assistant is really looking up replaces the general line.
              if (_toolStatus == null) const _TypingIndicator(),
            ] else
              MayosMarkdown(
                key: ValueKey<String>(_streamingMessageId!),
                source: text,
              ),
            if (_toolStatus != null) ...<Widget>[
              const SizedBox(height: MayosSpacing.xxs),
              Text(
                _toolStatus!,
                key: const Key('chat_tool_status'),
                style: MayosTypography.of(context)
                    .caption
                    .copyWith(color: colors.textSecondary),
              ),
            ],
          ],
        ),
      );
    }
    final ChatMessage message = _messages[index];
    if (message.isDebriefPointer) {
      return _DebriefCard(message: message);
    }
    final Widget bubble = _bubble(
      context,
      role: message.role,
      child: message.role == 'assistant'
          ? _assistantReplyContent(message)
          : _userMessageContent(message),
    );
    if (message.factUpdates.isEmpty) return bubble;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        bubble,
        ChatFactUpdates(
          updates: message.factUpdates,
          onDecision: (ChatFactUpdate update, String decision) =>
              _decideFact(message.id, update, decision),
          onOpenMeals: _openMeals,
        ),
      ],
    );
  }

  void _openMeals() {
    ref.read(playerShellTabProvider.notifier).state =
        PlayerShellTab.nutrition.index;
    context.go(homePath);
  }

  Future<void> _decideFact(
      String messageId, ChatFactUpdate update, String decision) async {
    final String? accountId = _accountId;
    // A yes or an Undo for a food allergy changes the meals (#1377).
    final StateController<int> nutritionRevision =
        ref.read(playerNutritionRevisionProvider.notifier);
    final ChatFactUpdate? result = await ref
        .read(apiClientProvider)
        .decideFactUpdate(update.id, decision);
    if (update.meals != null && decision != 'no' && nutritionRevision.mounted) {
      nutritionRevision.state++;
    }
    if (_disposed || accountId == null || _accountId != accountId) return;
    final Iterable<ChatMessage> shown =
        _messages.where((ChatMessage item) => item.id == messageId);
    if (shown.isEmpty) return;
    _setFactUpdates(messageId, <ChatFactUpdate>[
      for (final ChatFactUpdate item in shown.first.factUpdates)
        if (item.id != update.id) item else if (result != null) result,
    ]);
  }

  /// Puts the fact lines under one reply and keeps them for the next opening.
  void _setFactUpdates(String messageId, List<ChatFactUpdate> updates) {
    if (_disposed) return;
    _setStateIfMounted(() {
      _messages = <ChatMessage>[
        for (final ChatMessage item in _messages)
          if (item.id == messageId) item.copyWith(factUpdates: updates) else item,
      ];
    });
    final String? accountId = _accountId;
    if (accountId != null) {
      unawaited(_store.writeHistory(accountId, _messages));
    }
  }

  /// A user bubble shows the photos it was sent with as thumbnails this
  /// session; restored history carries no bytes, so each [ChatMessage
  /// .photoCount] renders as a placeholder chip instead (#901).
  Widget _userMessageContent(ChatMessage message) {
    final MayosCopy copy = _chatCopy(context);
    final MayosThemeExtension c = MayosTheme.of(context);
    final List<ChatPhoto>? photos = message.photos;
    final String shown =
        chatUserBubbleText(message.content, arabic: copy.isArabic);
    final List<Widget> rows = <Widget>[
      if (shown.isNotEmpty)
        FirstStrongDirection(
          text: shown,
          child: Text(shown),
        ),
      if (photos != null && photos.isNotEmpty)
        Wrap(
          spacing: MayosSpacing.xs,
          runSpacing: MayosSpacing.xs,
          children: <Widget>[
            for (final ChatPhoto photo in photos)
              ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: Image.memory(
                  photo.bytes,
                  width: 96,
                  height: 96,
                  fit: BoxFit.cover,
                ),
              ),
          ],
        )
      else if (message.photoCount > 0)
        Wrap(
          spacing: MayosSpacing.xs,
          runSpacing: MayosSpacing.xs,
          children: <Widget>[
            for (int index = 0; index < message.photoCount; index++)
              Container(
                key: Key('chat_photo_chip_$index'),
                padding: const EdgeInsets.symmetric(
                    horizontal: MayosSpacing.sm, vertical: MayosSpacing.xxs),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(color: c.onAccent),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    Icon(Icons.photo_outlined, size: 14, color: c.onAccent),
                    const SizedBox(width: MayosSpacing.xxs),
                    Text(copy.chatPhoto),
                  ],
                ),
              ),
          ],
        ),
    ];
    if (rows.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: rows,
    );
  }

  /// The message as the Player reads it: hidden offer markers removed (#935).
  static String _copyableText(String content) =>
      content.replaceAll(RegExp(r'<!--[^>]*-->'), '').trim();


  void _sendReplyAction(ChatReplyAction action) {
    final String? answer = action.answer;
    if (answer == null || answer.isEmpty || _sending || _offline) return;
    _retryAddsBubble = true;
    unawaited(_sendContent(answer));
  }

  /// Renders code-attached reply actions under an assistant message (#1013).
  /// `reply` actions answer only while this message is still the latest
  /// message in chat (disabled as soon as the Player sends a next message).
  Widget _replyActionsBar(ChatMessage message) {
    final bool arabic = _chatCopy(context).isArabic;
    final bool replyOpen = !_sending &&
        _streamingText == null &&
        _messages.isNotEmpty &&
        _messages.last.id == message.id;
    final List<Widget> buttons = <Widget>[];
    for (int index = 0; index < message.actions.length; index++) {
      final ChatReplyAction action = message.actions[index];
      final String label = action.label(arabic: arabic);
      final Key key = Key('chat_action_${action.offerId ?? message.id}_$index');
      switch (action.kind) {
        case 'reply':
          final VoidCallback? onPressed =
              replyOpen && action.isReply ? () => _sendReplyAction(action) : null;
          if (action.style == 'primary') {
            buttons.add(FilledButton(
              key: key,
              onPressed: onPressed,
              child: Text(label),
            ));
          } else {
            buttons.add(OutlinedButton(
              key: key,
              onPressed: onPressed,
              child: Text(label),
            ));
          }
        // Profile buttons (#1014) open a profile and send nothing, so they
        // keep working on older messages.
        case 'open_exercise':
          final String? exerciseId = action.exerciseId;
          if (exerciseId != null) {
            buttons.add(TextButton.icon(
              key: Key('chat_open_exercise_${message.id}_$index'),
              icon: const Icon(Icons.fitness_center, size: 18),
              label: Text(label),
              onPressed: () => context.push(
                  '$exerciseDetailPath/${Uri.encodeComponent(exerciseId)}'),
            ));
          }
        case 'open_food':
          final String? foodId = action.foodId;
          if (foodId != null) {
            buttons.add(TextButton.icon(
              key: Key('chat_open_food_${message.id}_$index'),
              icon: const Icon(Icons.restaurant, size: 18),
              label: Text(label),
              onPressed: () => openFoodProfile(context, foodId: foodId),
            ));
          }
      }
    }
    if (buttons.isEmpty) return const SizedBox.shrink();
    return Wrap(
      key: Key('chat_reply_actions_${message.id}'),
      spacing: MayosSpacing.xs,
      runSpacing: MayosSpacing.xs,
      children: buttons,
    );
  }

  Widget _assistantReplyContent(ChatMessage message) {
    final ProgramRequestDraft? suggestion = message.requestSuggestion;
    final Map<String, dynamic>? editPreview = message.programEditPreview;
    final bool reported =
        message.feedback?.reported == true && !_revealedReported.contains(message.id);
    if (reported) {
      return AssistantReportedCard(
        onShowAnyway: () =>
            _setStateIfMounted(() => _revealedReported.add(message.id)),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosMarkdown(
          key: ValueKey<String>(message.id),
          source: message.content,
          // The chat's SelectionArea selects across paragraphs and messages (#935).
          selectable: false,
        ),
        if (message.actions.isNotEmpty) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          _replyActionsBar(message),
        ],
        if (suggestion != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          MayosButton(
            key: const Key('chat_request_from_coach'),
            label: _chatCopy(context).requestFromCoach,
            icon: Icons.edit_note,
            variant: MayosButtonVariant.tertiary,
            expand: false,
            onPressed: () => _openRequestSuggestion(suggestion),
          ),
        ],
        if (editPreview != null &&
            !_resolvedProgramEditPreviews.contains(editPreview['id']))
          _ProgramEditPreviewCard(
            preview: editPreview,
            arabic: _chatCopy(context).isArabic,
            onDecision: (bool confirm, List<String> selected) =>
                _decideProgramEdit(editPreview, confirm, selected),
          ),
        for (final Map<String, dynamic> proposal in message.photoProposals)
          ChatPhotoProposalCard(
            key: ValueKey<String>('photo-proposal-${proposal['id']}'),
            proposal: proposal,
            arabic: _chatCopy(context).isArabic,
            outcome: _photoProposalOutcomes[proposal['id']],
            onResolved: (ChatPhotoProposalOutcome outcome, {String? chatMessage}) {
              _setStateIfMounted(
                  () => _photoProposalOutcomes[proposal['id'] as String] = outcome);
              if (outcome == ChatPhotoProposalOutcome.saved) {
                _appendCardOutcomeMessage(chatMessage);
              }
            },
            onQuickSave: (Future<bool> Function()? save) {
              final String id = proposal['id'] as String;
              _foodCardQuickSaves.remove(id);
              if (save != null) _foodCardQuickSaves[id] = save;
            },
          ),
        if (message.feedback != null || message.feedbackContext != null)
          TourTarget(
            id: 'assistant_feedback_vote_buttons',
            child: AssistantFeedbackBar(
              replyText: _copyableText(message.content),
              vote: message.feedback?.vote,
              onVote: (String? vote,
                      {List<String> reasons = const <String>[], String? note}) =>
                  _voteOnReply(message, vote, reasons: reasons, note: note),
              onReport: (List<String> reasons, String? note) =>
                  _reportReply(message, reasons, note),
            ),
          ),
      ],
    );
  }

  /// Applies one feedback state to a stored message and re-caches the history,
  /// so a restart restores the vote/report bar exactly as left.
  void _applyFeedbackState(String messageId, ChatFeedbackState feedback) {
    _setStateIfMounted(() {
      _messages = <ChatMessage>[
        for (final ChatMessage item in _messages)
          if (item.id == messageId) item.copyWith(feedback: feedback) else item,
      ];
    });
    final String? accountId = _accountId;
    if (accountId != null) {
      unawaited(_store.writeHistory(accountId, _messages));
    }
  }

  Future<void> _voteOnReply(
    ChatMessage message,
    String? vote, {
    List<String> reasons = const <String>[],
    String? note,
  }) async {
    try {
      await ref.read(apiClientProvider).voteChatFeedback(
            context: message.feedbackContext,
            messageId: message.feedbackContext == null ? message.id : null,
            vote: vote,
            reasons: reasons,
            note: note,
          );
    } on ApiException catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(
          displayCopyOf(context).failureMessage(apiFailureMessage(error)),
        ),
      ));
      return;
    }
    _applyFeedbackState(
      message.id,
      ChatFeedbackState(
        feedbackId: message.feedback?.feedbackId ?? message.id,
        vote: vote,
        reported: message.feedback?.reported ?? false,
      ),
    );
  }

  Future<void> _reportReply(ChatMessage message, List<String> reasons, String? note) async {
    try {
      await ref.read(apiClientProvider).reportChatFeedback(
            context: message.feedbackContext,
            messageId: message.feedbackContext == null ? message.id : null,
            reasons: reasons,
            note: note,
          );
    } on ApiException catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(
          displayCopyOf(context).failureMessage(apiFailureMessage(error)),
        ),
      ));
      return;
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      key: const Key('chat_report_sent'),
      content: Text(displayCopyOf(context).assistantFeedbackReportSent),
    ));
    _applyFeedbackState(
      message.id,
      ChatFeedbackState(
        feedbackId: message.feedback?.feedbackId ?? message.id,
        vote: message.feedback?.vote,
        reported: true,
      ),
    );
  }

  void _appendCardOutcomeMessage(String? chatMessage) {
    final String trimmed = (chatMessage ?? '').trim();
    if (trimmed.isEmpty || !mounted) return;
    final String? accountId = _accountId;
    final List<ChatMessage> updated = <ChatMessage>[
      ..._messages,
      ChatMessage(
        id: 'local-card-outcome-${DateTime.now().microsecondsSinceEpoch}',
        role: 'assistant',
        content: trimmed,
      ),
    ];
    _setStateIfMounted(() => _messages = updated);
    if (accountId != null) {
      unawaited(_store.writeHistory(accountId, updated));
    }
  }

  Future<bool> _decideProgramEdit(
    Map<String, dynamic> preview,
    bool confirm,
    List<String> selectedOptional,
  ) async {
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final Map<String, dynamic> result = await api.decideChatProgramEditPreview(
        previewId: preview['id'] as String,
        confirm: confirm,
        includeOptional: selectedOptional,
      );
      if (!mounted) return true;
      final dynamic rawChatMessage = result['chat_message'];
      final String? chatMessage =
          rawChatMessage is String && rawChatMessage.trim().isNotEmpty
              ? rawChatMessage.trim()
              : null;
      _setStateIfMounted(
          () => _resolvedProgramEditPreviews.add(preview['id'] as String));
      _appendCardOutcomeMessage(chatMessage);
      if (confirm && mounted) unawaited(_refreshProgramCache());
      return true;
    } on Object {
      if (mounted) unawaited(_loadHistory());
      return false;
    }
  }

  Future<void> _openRequestSuggestion(ProgramRequestDraft initialDraft) async {
    try {
      final ProgramRequest? created = await requestProgramChange(
        context,
        ref,
        initialDraft: initialDraft,
      );
      if (created == null || !mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(displayCopyOf(context).programChangeRequestSent)),
      );
    } on ApiException catch (error) {
      if (!mounted) return;
      final String message = displayCopyOf(context).failureMessage(
        apiFailureMessage(error),
      );
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  Widget _bubble(BuildContext context,
      {required String role, required Widget child}) {
    final bool user = role == 'user';
    final MayosThemeExtension c = MayosTheme.of(context);
    return Align(
      alignment: user
          ? AlignmentDirectional.centerEnd
          : AlignmentDirectional.centerStart,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: MayosSpacing.xxs),
        padding: const EdgeInsets.symmetric(
            horizontal: MayosSpacing.sm, vertical: MayosSpacing.xs),
        constraints:
            BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
        decoration: BoxDecoration(
          color: user ? c.accent : c.secondarySurface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: user ? c.accent : c.border),
        ),
        child: DefaultTextStyle.merge(
          style: TextStyle(color: user ? c.onAccent : c.textPrimary),
          child: child,
        ),
      ),
    );
  }

  Widget _composer() {
    final MayosCopy copy = MayosCopy(ref.read(displayLanguageProvider));
    final int typedCharacters = _controller.text.runes.length;
    final String? helper = _offline && !_disclosureAccepted
        ? null
        : !_disclosureAccepted
            ? copy.acceptDisclosureToEnableChat
            : _offline
                ? copy.chatNeedsConnection
                : null;
    final List<String> helperLines = <String>[
      if (helper != null) helper,
      if (typedCharacters >= chatMessageCounterStart)
        copy.chatCharactersLeft(chatMessageMaxChars - typedCharacters),
    ];
    final String? helperText =
        helperLines.isEmpty ? null : helperLines.join('\n');
    final MayosThemeExtension c = MayosTheme.of(context);
    // The "Rate assistant replies" spotlight targets the vote bar, which only
    // exists under an assistant reply. With no rateable reply yet (an empty
    // chat), the composer carries the same TourTarget id so Show me still
    // lands here — where the first rated reply's bar will appear.
    final bool hasRateableReply = _messages.any(
      (ChatMessage message) =>
          message.role == 'assistant' &&
          !message.isDebriefPointer &&
          (message.feedback != null || message.feedbackContext != null),
    );
    final bool photoButtonEnabled = _composerEnabled &&
        _pendingPhotos.length < _photoCapabilities.maxPhotos;
    final Widget composerRow = Row(
      crossAxisAlignment: CrossAxisAlignment.end,
      children: <Widget>[
        Expanded(
          child: TourTarget(
            id: 'whats_new_assistant_why',
            child: MayosTextField(
              fieldKey: const Key('chat_composer'),
              controller: _controller,
              enabled: _composerEnabled,
              minLines: 1,
              maxLines: 4,
              maxLength: chatMessageMaxChars,
              maxLengthEnforcement: MaxLengthEnforcement.enforced,
              inputFormatters: const <TextInputFormatter>[
                ChatMessageCodePointLengthFormatter(),
              ],
              hideCounter: true,
              textInputAction: TextInputAction.newline,
              hint: _offline ? copy.offline : copy.messageAssistant,
              helperText: helperText,
              onChanged: (_) => _setStateIfMounted(() {}),
              onSubmitted: (_) => _send(),
            ),
          ),
        ),
        const SizedBox(width: MayosSpacing.xs),
        // The photo button exists only while the service reports photos on
        // (#901); the tour target is absent with it, so the tour skips the
        // step the way it skips other conditionally-registered targets.
        if (_photoCapabilities.photos)
          TourTarget(
            id: 'chat_photos',
            child: IconButton(
              key: const Key('chat_photos_button'),
              tooltip: copy.chatAddPhotos,
              onPressed: photoButtonEnabled ? _chooseChatPhoto : null,
              icon: const Icon(Icons.add_photo_alternate_outlined),
            ),
          ),
        const SizedBox(width: MayosSpacing.xs),
        Semantics(
          label: copy.send,
          button: true,
          child: IconButton.filled(
            key: const Key('chat_send'),
            tooltip: copy.send,
            style: IconButton.styleFrom(
              backgroundColor: c.accent,
              foregroundColor: c.onAccent,
              disabledBackgroundColor: c.surfaceSunken,
              disabledForegroundColor: c.textDisabled,
              minimumSize: const Size(kMayosMinTapTarget, kMayosMinTapTarget),
            ),
            // _send ignores a message with no text and no photo (#901).
            onPressed: _composerEnabled ? _send : null,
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
    );
    return SafeArea(
      key: const Key('chat_composer_bar'),
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(MayosSpacing.sm, MayosSpacing.xxs,
            MayosSpacing.sm, MayosSpacing.xs),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            if (_pendingPhotos.isNotEmpty)
              _PendingPhotoStrip(
                photos: _pendingPhotos,
                removeLabel: copy.chatRemovePhoto,
                onRemove: _removePendingPhoto,
              )
            else if (_photoWanted && _controller.text.trim().isNotEmpty)
              Container(
                key: const Key('chat_add_your_photo'),
                margin: const EdgeInsets.only(bottom: MayosSpacing.xxs),
                padding: const EdgeInsets.symmetric(
                  horizontal: MayosSpacing.sm,
                  vertical: MayosSpacing.xs,
                ),
                decoration: BoxDecoration(
                  color: c.selectedSurface,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Text(_welcomeCopy.addYourPhoto),
              ),
            // One TourTarget whose id switches (TourTarget unregisters the old
            // id and registers the new one in didUpdateWidget, keeping this
            // subtree mounted): while no rateable reply exists it carries the
            // feedback entry's target id so Show me lands here; once a reply's
            // vote bar exists, the bar takes the id over and the composer
            // falls back to a stable unused id — so the composer never
            // remounts and never loses focus or text when the first rateable
            // reply arrives (#748).
            TourTarget(
              id: hasRateableReply
                  ? 'chat_composer'
                  : 'assistant_feedback_vote_buttons',
              child: composerRow,
            ),
          ],
        ),
      ),
    );
  }

  /// The Camera/Gallery choice for a chat photo (#901). On web, image_picker
  /// may fall back to the gallery when the camera is unavailable.
  Future<void> _chooseChatPhoto() async {
    final MayosCopy copy = _chatCopy(context);
    final ImageSource? source = await showModalBottomSheet<ImageSource>(
      context: context,
      builder: (BuildContext sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            ListTile(
              key: const Key('chat_photo_source_camera'),
              leading: const Icon(Icons.photo_camera_outlined),
              title: Text(copy.chatPhotoCamera),
              onTap: () => Navigator.of(sheetContext).pop(ImageSource.camera),
            ),
            ListTile(
              key: const Key('chat_photo_source_gallery'),
              leading: const Icon(Icons.photo_library_outlined),
              title: Text(copy.chatPhotoGallery),
              onTap: () => Navigator.of(sheetContext).pop(ImageSource.gallery),
            ),
          ],
        ),
      ),
    );
    if (source == null || !mounted) return;
    await _pickChatPhoto(source);
  }

  /// Picks one photo, shrinks it to the chat upload limits, and stages it
  /// above the composer. A photo that cannot be decoded or that stays over
  /// the size limit is refused with a message; nothing is sent (#901).
  Future<void> _pickChatPhoto(ImageSource source) async {
    final ChatCapabilities capabilities = _photoCapabilities;
    final WorkoutImagePicker picker = ref.read(workoutImagePickerProvider);
    final Uint8List bytes;
    try {
      final XFile? picked = await picker(source);
      if (picked == null || !mounted) return;
      bytes = await picked.readAsBytes();
    } on Object {
      if (mounted) {
        _showChatPhotoSnack(_chatCopy(context).chatPhotoUnsupported);
      }
      return;
    }
    if (!mounted) return;
    final ChatPhotoPreparer preparer = ref.read(chatPhotoPreparerProvider);
    final ChatPhotoPreparationResult prepared = await preparer(
      bytes,
      maxPhotoBytes: capabilities.maxPhotoBytes,
    );
    if (!mounted) return;
    switch (prepared.status) {
      case ChatPhotoPreparationStatus.ready:
        _setStateIfMounted(
          () => _pendingPhotos = <ChatPhoto>[..._pendingPhotos, prepared.photo!],
        );
      case ChatPhotoPreparationStatus.undecodable:
        _showChatPhotoSnack(_chatCopy(context).chatPhotoUnsupported);
      case ChatPhotoPreparationStatus.tooLarge:
        _showChatPhotoSnack(_chatCopy(context).chatPhotoTooLarge);
    }
  }

  void _removePendingPhoto(int index) {
    _setStateIfMounted(() {
      final List<ChatPhoto> remaining = List<ChatPhoto>.of(_pendingPhotos)
        ..removeAt(index);
      _pendingPhotos = remaining;
    });
  }

  void _showChatPhotoSnack(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
  }
}

class _AllowanceBanner extends StatelessWidget {
  const _AllowanceBanner({super.key, required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.all(MayosSpacing.md),
      child: MayosCard(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Icon(Icons.info_outline, size: 20, color: colors.accent),
            const SizedBox(width: MayosSpacing.xs),
            Expanded(
              child: Text(
                message,
                style: MayosTypography.of(context).body.copyWith(
                      color: colors.textPrimary,
                    ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _DebriefCard extends StatelessWidget {
  const _DebriefCard({required this.message});

  final ChatMessage message;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
      child: MayosCard(
        key: const Key('chat_debrief'),
        color: c.surfaceElevated,
        borderColor: c.selectedBorder,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Icon(Icons.assignment_turned_in_outlined, color: c.accent),
            const SizedBox(width: MayosSpacing.sm),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(_chatCopy(context).sessionDebrief,
                      style: Theme.of(context).textTheme.titleSmall),
                  const SizedBox(height: MayosSpacing.xxs),
                  MayosMarkdown(source: message.content),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TypingIndicator extends StatelessWidget {
  const _TypingIndicator();

  @override
  Widget build(BuildContext context) =>
      MayosLoadingLines(LoadingLinesCopy(_chatCopy(context).languageCode).chat);
}

class _OfflineChatBanner extends StatelessWidget {
  const _OfflineChatBanner({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      key: const Key('chat_offline_banner'),
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(
          MayosSpacing.md, MayosSpacing.sm, MayosSpacing.md, 0),
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.md, vertical: MayosSpacing.xs),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: c.border),
      ),
      child: Row(
        children: <Widget>[
          Icon(Icons.cloud_off, size: 18, color: c.textSecondary),
          const SizedBox(width: MayosSpacing.xs),
          Expanded(
            child: Text(
              _chatCopy(context).offlineChatSaved,
              style: Theme.of(context)
                  .textTheme
                  .bodySmall
                  ?.copyWith(color: c.textSecondary),
            ),
          ),
          MayosButton(
            key: const Key('chat_offline_retry'),
            label: _chatCopy(context).retry,
            variant: MayosButtonVariant.tertiary,
            expand: false,
            onPressed: onRetry,
          ),
        ],
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({super.key, required this.message, this.onRetry});

  final String message;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.fromLTRB(
          MayosSpacing.md, MayosSpacing.sm, MayosSpacing.md, 0),
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.md, vertical: MayosSpacing.xs),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: c.danger),
      ),
      child: Row(
        children: <Widget>[
          Expanded(
            child: FirstStrongDirection(
              text: message,
              child: Text(
                message,
                style: Theme.of(context)
                    .textTheme
                    .bodySmall
                    ?.copyWith(color: c.danger),
              ),
            ),
          ),
          if (onRetry != null)
            MayosButton(
              key: const Key('chat_retry'),
              label: _chatCopy(context).retry,
              variant: MayosButtonVariant.tertiary,
              expand: false,
              onPressed: onRetry,
            ),
        ],
      ),
    );
  }
}

/// The staged photos waiting to ride the next message (#901). Each thumbnail
/// has a remove button with a semantics label (the tooltip).
class _PendingPhotoStrip extends StatelessWidget {
  const _PendingPhotoStrip({
    required this.photos,
    required this.removeLabel,
    required this.onRemove,
  });

  final List<ChatPhoto> photos;
  final String removeLabel;
  final void Function(int index) onRemove;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return SizedBox(
      key: const Key('chat_pending_photos'),
      height: 84,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.only(
            top: MayosSpacing.xxs, bottom: MayosSpacing.xxs),
        itemCount: photos.length,
        separatorBuilder: (BuildContext context, int index) =>
            const SizedBox(width: MayosSpacing.sm),
        // The remove button's 48 px tap area stays inside the item, so it
        // receives taps; only its 24 px circle is drawn.
        itemBuilder: (BuildContext context, int index) => SizedBox(
          width: 76,
          height: 76,
          child: Stack(
            children: <Widget>[
              PositionedDirectional(
                start: 0,
                bottom: 0,
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Image.memory(
                    photos[index].bytes,
                    key: Key('chat_pending_photo_$index'),
                    width: 64,
                    height: 64,
                    fit: BoxFit.cover,
                  ),
                ),
              ),
              PositionedDirectional(
                top: 0,
                end: 0,
                child: IconButton(
                  key: Key('chat_pending_photo_remove_$index'),
                  tooltip: removeLabel,
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(
                      minWidth: kMayosMinTapTarget,
                      minHeight: kMayosMinTapTarget),
                  onPressed: () => onRemove(index),
                  icon: Container(
                    width: 24,
                    height: 24,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: c.surfaceElevated,
                    ),
                    child: Icon(Icons.close, size: 16, color: c.textPrimary),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
