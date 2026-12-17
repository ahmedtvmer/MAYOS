import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';

void main() {
  test('profile buttons parse with their target and send nothing (#1014)', () {
    final ChatReplyAction? exercise = ChatReplyAction.tryFromJson(<String, dynamic>{
      'kind': 'open_exercise',
      'label_en': 'Open Pec Deck',
      'label_ar': 'افتح Pec Deck',
      'exercise_id': 'pecdeck',
    });
    expect(exercise?.exerciseId, 'pecdeck');
    expect(exercise?.isReply, isFalse);
    final ChatReplyAction? food = ChatReplyAction.tryFromJson(<String, dynamic>{
      'kind': 'open_food',
      'label_en': 'Open Koshary',
      'label_ar': 'افتح كشري',
      'food_id': 'koshary',
    });
    expect(food?.foodId, 'koshary');
    expect(
      ChatReplyAction.tryFromJson(<String, dynamic>{
        'kind': 'open_exercise',
        'label_en': 'Open',
        'label_ar': 'افتح',
      }),
      isNull,
    );
  });
}
