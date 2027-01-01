// Hosted player-assistant chat models (ADR 016/036).

import 'dart:typed_data';

import 'models.dart';

/// Signed, account-bound context for voting on or reporting one assistant
/// reply (#748). The server signs it into the chat done frame; the client
/// sends it back unchanged with a vote or report, or omits it for a reply
/// restored from history (the server then re-derives it from the message id).
class AssistantFeedbackContext {
  const AssistantFeedbackContext({
    required this.messageId,
    required this.questionText,
    required this.replyText,
    required this.language,
    required this.route,
    this.model,
    this.promptVersion,
    this.redactTerms = const <String>[],
    required this.signature,
  });

  factory AssistantFeedbackContext.fromJson(Map<String, dynamic> json) =>
      AssistantFeedbackContext(
        messageId: json['message_id'] is String ? json['message_id'] as String : '',
        questionText: json['question_text'] is String
            ? json['question_text'] as String
            : '',
        replyText:
            json['reply_text'] is String ? json['reply_text'] as String : '',
        language: json['language'] is String ? json['language'] as String : 'en',
        route: json['route'] is String ? json['route'] as String : 'assistant',
        model: json['model'] is String ? json['model'] as String : null,
        promptVersion: json['prompt_version'] is String
            ? json['prompt_version'] as String
            : null,
        redactTerms: json['redact_terms'] is List<dynamic>
            ? List<String>.from(json['redact_terms'] as List<dynamic>)
            : const <String>[],
        signature:
            json['signature'] is String ? json['signature'] as String : '',
      );

  final String messageId;
  final String questionText;
  final String replyText;
  final String language;
  final String route;
  final String? model;
  final String? promptVersion;
  final List<String> redactTerms;
  final String signature;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'message_id': messageId,
        'question_text': questionText,
        'reply_text': replyText,
        'language': language,
        'route': route,
        if (model != null) 'model': model,
        if (promptVersion != null) 'prompt_version': promptVersion,
        'redact_terms': redactTerms,
        'signature': signature,
      };
}

/// This account's own vote/report state for one assistant reply, as the
/// history endpoint annotates it. Coaches and other accounts never see it.
class ChatFeedbackState {
  const ChatFeedbackState({
    required this.feedbackId,
    this.vote,
    this.reported = false,
  });

  factory ChatFeedbackState.fromJson(Map<String, dynamic> json) =>
      ChatFeedbackState(
        feedbackId:
            json['feedback_id'] is String ? json['feedback_id'] as String : '',
        vote: json['vote'] is String ? json['vote'] as String : null,
        reported: json['reported'] == true,
      );

  final String feedbackId;
  final String? vote;
  final bool reported;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'feedback_id': feedbackId,
        if (vote != null) 'vote': vote,
        'reported': reported,
      };
}

/// One photo attached to a chat message: JPEG bytes ready to upload (#901).
///
/// The bytes exist only on the sending device for this session; the service
/// never returns photos, so restored history carries a `photoCount` instead.
class ChatPhoto {
  const ChatPhoto({required this.bytes, required this.mediaType});

  final Uint8List bytes;
  final String mediaType;
}

/// What `GET /chat/capabilities` reports about chat photo support (#901).
///
/// [off] is also the answer to any transport failure, refusal (including a
/// 404 from a service older than the feature), or malformed body: photos are
/// simply hidden and no error is surfaced for this call.
class ChatCapabilities {
  const ChatCapabilities({
    required this.photos,
    required this.maxPhotos,
    required this.maxPhotoBytes,
  });

  const ChatCapabilities.off()
      : photos = false,
        maxPhotos = 0,
        maxPhotoBytes = 0;

  factory ChatCapabilities.fromJson(Map<String, dynamic> json) {
    final dynamic maxPhotos = json['max_photos'];
    final dynamic maxPhotoBytes = json['max_photo_bytes'];
    if (json['photos'] != true ||
        maxPhotos is! int ||
        maxPhotoBytes is! int ||
        maxPhotos < 1 ||
        maxPhotoBytes < 1) {
      return const ChatCapabilities.off();
    }
    return ChatCapabilities(
      photos: true,
      maxPhotos: maxPhotos,
      maxPhotoBytes: maxPhotoBytes,
    );
  }

  final bool photos;
  final int maxPhotos;
  final int maxPhotoBytes;
}

/// The reply-action kinds the app knows how to render (#1013).
/// Extensible by [kind] for downstream navigation actions such as #1014
/// (`open_exercise`, `open_food`); unknown kinds are dropped safely.
const Set<String> chatReplyActionKinds = <String>{
  'reply',
  // Profile buttons (#1014): open an exercise or food profile; send nothing.
  'open_exercise',
  'open_food',
};

/// One structured server-attached action rendered under an assistant reply
/// (#1013). Only deterministic server code produces actions; the model never
/// emits them.
class ChatReplyAction {
  const ChatReplyAction({
    required this.kind,
    required this.labelEn,
    required this.labelAr,
    this.answer,
    this.offerId,
    this.offerKind,
    this.style,
    this.raw = const <String, dynamic>{},
  });

  final String kind;
  final String labelEn;
  final String labelAr;
  final String? answer;
  final String? offerId;
  final String? offerKind;
  final String? style;
  final Map<String, dynamic> raw;

  String label({required bool arabic}) => arabic ? labelAr : labelEn;

  /// The exercise or food a profile button opens (#1014).
  String? get exerciseId => _nonEmpty(raw['exercise_id']);
  String? get foodId => _nonEmpty(raw['food_id']);

  bool get isReply =>
      kind == 'reply' &&
      answer != null &&
      answer!.isNotEmpty &&
      offerId != null &&
      offerId!.isNotEmpty;

  Map<String, dynamic> toJson() => <String, dynamic>{
        ...raw,
        'kind': kind,
        'label_en': labelEn,
        'label_ar': labelAr,
        if (answer != null) 'answer': answer,
        if (offerId != null) 'offer_id': offerId,
        if (offerKind != null) 'offer_kind': offerKind,
        if (style != null) 'style': style,
      };

  static ChatReplyAction? tryFromJson(dynamic value) {
    if (value is! Map<String, dynamic>) return null;
    final String kind = value['kind'] is String ? (value['kind'] as String).trim() : '';
    if (!chatReplyActionKinds.contains(kind)) return null;
    final String labelEn =
        value['label_en'] is String ? (value['label_en'] as String).trim() : '';
    final String labelAr =
        value['label_ar'] is String ? (value['label_ar'] as String).trim() : '';
    if (labelEn.isEmpty || labelAr.isEmpty) return null;
    final String? answer =
        value['answer'] is String ? (value['answer'] as String).trim() : null;
    final String? offerId =
        value['offer_id'] is String ? (value['offer_id'] as String).trim() : null;
    final String? offerKind =
        value['offer_kind'] is String ? (value['offer_kind'] as String).trim() : null;
    final String? style =
        value['style'] is String ? (value['style'] as String).trim() : null;
    if (kind == 'reply' &&
        (answer == null || answer.isEmpty || offerId == null || offerId.isEmpty)) {
      return null;
    }
    if (kind == 'open_exercise' && _nonEmpty(value['exercise_id']) == null) return null;
    if (kind == 'open_food' && _nonEmpty(value['food_id']) == null) return null;
    return ChatReplyAction(
      kind: kind,
      labelEn: labelEn,
      labelAr: labelAr,
      answer: answer,
      offerId: offerId,
      offerKind: offerKind != null && offerKind.isNotEmpty ? offerKind : null,
      style: style != null && style.isNotEmpty ? style : null,
      raw: Map<String, dynamic>.unmodifiable(value),
    );
  }
}

/// Parses `actions` from an SSE done frame or `GET /chat/history` message;
/// unknown kinds and malformed entries are dropped safely.
List<ChatReplyAction> parseChatReplyActions(dynamic value) {
  if (value is! List<dynamic>) return const <ChatReplyAction>[];
  return <ChatReplyAction>[
    for (final dynamic item in value)
      if (ChatReplyAction.tryFromJson(item) case final ChatReplyAction parsed) parsed,
  ];
}

enum ChatFactState { asked, saved, undone, declined }

/// A fact the chat saved from a message, or asks about, shown under the reply
/// (#1341). [previousText] is the fact it replaced.
enum ChatMealNoteTone { info, done, warn }

/// What a yes to a food allergy does, or did, to the meals (#1377). The
/// service writes the sentence; [opensMeals] adds a way to the Nutrition tab.
class ChatMealNote {
  const ChatMealNote({
    required this.english,
    required this.arabic,
    required this.tone,
    this.link,
  });

  static ChatMealNote? tryFromJson(dynamic value) {
    if (value is! Map<String, dynamic>) return null;
    final dynamic english = value['en'];
    final dynamic arabic = value['ar'];
    if (english is! String || arabic is! String) return null;
    final dynamic link = value['link'];
    return ChatMealNote(
      english: english,
      arabic: arabic,
      tone: ChatMealNoteTone.values.asNameMap()[value['tone']] ??
          ChatMealNoteTone.info,
      link: link is String ? link : null,
    );
  }

  final String english;
  final String arabic;
  final ChatMealNoteTone tone;

  /// 'see' when the meals changed, 'open' when the Player must change them.
  final String? link;

  bool get opensMeals => link == 'see' || link == 'open';

  Map<String, dynamic> toJson() => <String, dynamic>{
        'en': english,
        'ar': arabic,
        'tone': tone.name,
        if (link != null) 'link': link,
      };
}

class ChatFactUpdate {
  const ChatFactUpdate({
    required this.id,
    required this.text,
    required this.state,
    this.previousText,
    this.meals,
  });

  static ChatFactUpdate? tryFromJson(dynamic value) {
    if (value is! Map<String, dynamic>) return null;
    final dynamic id = value['id'];
    final dynamic text = value['text'];
    final ChatFactState? state = ChatFactState.values.asNameMap()[value['state']];
    if (id is! String || id.isEmpty || text is! String || text.isEmpty || state == null) {
      return null;
    }
    final dynamic previous = value['previous_text'];
    return ChatFactUpdate(
      id: id,
      text: text,
      state: state,
      previousText: previous is String && previous.isNotEmpty ? previous : null,
      meals: ChatMealNote.tryFromJson(value['meals']),
    );
  }

  final String id;
  final String text;
  final ChatFactState state;
  final String? previousText;
  final ChatMealNote? meals;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'text': text,
        'state': state.name,
        if (previousText != null) 'previous_text': previousText,
        if (meals case final ChatMealNote note) 'meals': note.toJson(),
      };
}

List<ChatFactUpdate> parseChatFactUpdates(dynamic value) => <ChatFactUpdate>[
      if (value is List<dynamic>)
        for (final dynamic item in value)
          if (ChatFactUpdate.tryFromJson(item) case final ChatFactUpdate parsed) parsed,
    ];

/// One persisted turn in the player's chat history (`GET /chat/history`).
class ChatMessage {
  const ChatMessage({
    required this.id,
    required this.role,
    required this.content,
    this.createdAt,
    this.kind = 'message',
    this.requestSuggestion,
    this.programEditPreview,
    this.feedback,
    this.feedbackContext,
    this.photoCount = 0,
    this.photos,
    this.photoProposals = const <Map<String, dynamic>>[],
    this.actions = const <ChatReplyAction>[],
    this.factUpdates = const <ChatFactUpdate>[],
  });

  factory ChatMessage.fromJson(Map<String, dynamic> json) => ChatMessage(
        id: _string(json['id']),
        role: _string(json['role']),
        content: _string(json['content']),
        createdAt:
            json['created_at'] is String ? json['created_at'] as String : null,
        kind: json['kind'] is String ? json['kind'] as String : 'message',
        programEditPreview: json['program_edit_preview'] is Map<String, dynamic>
            ? json['program_edit_preview'] as Map<String, dynamic>
            : null,
        feedback: json['feedback'] is Map<String, dynamic>
            ? ChatFeedbackState.fromJson(
                json['feedback'] as Map<String, dynamic>)
            : null,
        feedbackContext: json['feedback_context'] is Map<String, dynamic>
            ? AssistantFeedbackContext.fromJson(
                json['feedback_context'] as Map<String, dynamic>)
            : null,
        photoCount: _count(json['photo_count']),
        actions: parseChatReplyActions(json['actions']),
        factUpdates: parseChatFactUpdates(json['fact_updates']),
      );

  final String id;
  final String role;
  final String content;
  final String? createdAt;

  /// How many photos the user attached to this message (#901). Absent or zero
  /// means none; photos themselves are never returned by the service.
  final int photoCount;

  /// The photos this session sent with the message, for the local bubble's
  /// thumbnails. Never serialized: restored history shows placeholder chips
  /// per [photoCount] instead.
  final List<ChatPhoto>? photos;

  /// Confirm-before-save cards from this reply's photo turn (#901 §3). Like
  /// [requestSuggestion] they are transient: never stored, never restored.
  final List<Map<String, dynamic>> photoProposals;

  /// Code-attached reply actions persisted with this assistant reply (#1013).
  final List<ChatReplyAction> actions;

  /// Facts saved from the message this reply answers (#1341).
  final List<ChatFactUpdate> factUpdates;

  /// The server's classification of this message: `debrief` for a
  /// session-logged pointer written at workout commit (ADR 033/036), else
  /// `message`. The client never re-derives it from the wording.
  final String kind;

  /// A transient action from this streamed reply; never part of stored history.
  final ProgramRequestDraft? requestSuggestion;
  final Map<String, dynamic>? programEditPreview;

  /// This account's vote/report state for the reply, and the signed context
  /// to vote or report with (fresh replies only; history restores the state).
  final ChatFeedbackState? feedback;
  final AssistantFeedbackContext? feedbackContext;

  bool get isUser => role == 'user';

  /// A session-commit pointer written at workout commit (ADR 033). Rendered as
  /// a distinct debrief card rather than a normal assistant bubble.
  bool get isDebriefPointer => kind == 'debrief';

  ChatMessage copyWith({
    ChatFeedbackState? feedback,
    AssistantFeedbackContext? feedbackContext,
    List<ChatFactUpdate>? factUpdates,
  }) =>
      ChatMessage(
        id: id,
        role: role,
        content: content,
        createdAt: createdAt,
        kind: kind,
        requestSuggestion: requestSuggestion,
        programEditPreview: programEditPreview,
        feedback: feedback ?? this.feedback,
        feedbackContext: feedbackContext ?? this.feedbackContext,
        photoCount: photoCount,
        photos: photos,
        photoProposals: photoProposals,
        actions: actions,
        factUpdates: factUpdates ?? this.factUpdates,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
        'id': id,
        'role': role,
        'content': content,
        if (createdAt != null) 'created_at': createdAt,
        'kind': kind,
        if (photoCount > 0) 'photo_count': photoCount,
        if (programEditPreview != null)
          'program_edit_preview': programEditPreview,
        if (feedback != null) 'feedback': feedback!.toJson(),
        if (feedbackContext != null) 'feedback_context': feedbackContext!.toJson(),
        if (actions.isNotEmpty)
          'actions': <Map<String, dynamic>>[
            for (final ChatReplyAction action in actions) action.toJson(),
          ],
        if (factUpdates.isNotEmpty)
          'fact_updates': <Map<String, dynamic>>[
            for (final ChatFactUpdate update in factUpdates) update.toJson(),
          ],
      };

  static String _string(dynamic value) => value is String ? value : '';

  /// Tolerant parse of a JSON count: absent, null, or a non-numeric value is
  /// zero (#901); whole-number doubles are accepted too.
  static int _count(dynamic value) {
    if (value is num && value > 0) return value.toInt();
    return 0;
  }
}

/// One event decoded from the `POST /chat/messages` SSE stream.
sealed class ChatStreamEvent {
  const ChatStreamEvent();
}

/// A streamed assistant token chunk; append it to the live draft.
class ChatToken extends ChatStreamEvent {
  const ChatToken(this.token);

  final String token;
}

/// A transient server status while a read-only player tool is running.
class ChatStatus extends ChatStreamEvent {
  const ChatStatus(this.status);

  final String status;
}

/// Facts saved from the Player's message (#1341). Comes after [ChatDone], when
/// the reply is already on the screen.
class ChatFactsSaved extends ChatStreamEvent {
  const ChatFactsSaved(this.updates);

  final List<ChatFactUpdate> updates;
}

/// The turn finished: the reply is final and may have changed the program.
class ChatDone extends ChatStreamEvent {
  const ChatDone({
    required this.responseContent,
    required this.programUpdated,
    this.movementRestrictionsUpdated = false,
    this.nutritionUpdated = false,
    this.outcome = 'completed',
    this.lifterAllowance,
    this.coachAllowance,
    this.requestSuggestion,
    this.programEditPreview,
    this.photoProposals = const <Map<String, dynamic>>[],
    this.actions = const <ChatReplyAction>[],
    this.feedbackContext,
  });

  final String responseContent;
  final bool programUpdated;
  final bool movementRestrictionsUpdated;

  /// Chat saved a Nutrition plan rebuild (#861).
  final bool nutritionUpdated;
  final String outcome;
  final AiAllowance? lifterAllowance;
  final AiAllowance? coachAllowance;
  final ProgramRequestDraft? requestSuggestion;
  final Map<String, dynamic>? programEditPreview;

  /// Confirm-before-save cards the model proposed from this turn's photos (#901).
  final List<Map<String, dynamic>> photoProposals;

  /// Structured code-made reply actions attached to this assistant turn (#1013).
  final List<ChatReplyAction> actions;

  /// Signed context to vote on or report this reply (#748); null when the
  /// server could not sign one, which simply hides the feedback bar.
  final AssistantFeedbackContext? feedbackContext;
}

/// The turn failed; [detail] is the service's fixed, non-leaking message.
class ChatError extends ChatStreamEvent {
  const ChatError(
    this.detail, {
    this.messageCode,
    this.messageParams,
    this.messageFallback,
  });

  final String detail;
  final String? messageCode;
  final Map<String, dynamic>? messageParams;
  final String? messageFallback;
}

/// The proposal kinds the app knows how to show (#901 §3).
const Set<String> chatPhotoProposalKinds = <String>{
  'food',
  'sets',
  'cardio',
  'body_composition',
};

/// Parses a done frame's `photo_proposals`; unknown kinds and malformed
/// entries are dropped, so a newer service never breaks an older app.
List<Map<String, dynamic>> parseChatPhotoProposals(dynamic value) {
  if (value is! List<dynamic>) return const <Map<String, dynamic>>[];
  return <Map<String, dynamic>>[
    for (final dynamic item in value)
      if (item is Map<String, dynamic> &&
          item['id'] is String &&
          chatPhotoProposalKinds.contains(item['kind']))
        item,
  ];
}

String? _nonEmpty(Object? value) {
  if (value is! String) return null;
  final String trimmed = value.trim();
  return trimmed.isEmpty ? null : trimmed;
}
