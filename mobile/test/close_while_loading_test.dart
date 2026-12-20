import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/features/player/chat/chat_screen.dart';
import 'package:mayos_mobile/src/features/player/dashboard/dashboard_tab.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/player/progress/progress_tab.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_logger_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/close_while_loading.dart';

const Timeout _kCloseWhileLoadingTimeout = Timeout(Duration(seconds: 60));

Future<void> _sendChatMessage(
  WidgetTester tester,
  String text,
) async {
  final Finder composer = find.byKey(const Key('chat_composer'));
  await pumpUntilCondition(
    tester,
    () =>
        composer.evaluate().isNotEmpty &&
        tester.widget<TextField>(composer).enabled != false,
    label: 'Chat composer to become enabled',
  );
  await tester.enterText(composer, text);
  await tester.pump();
  await tester.tap(find.byKey(const Key('chat_send')));
  await tester.pump();
}

void main() {
  testWidgets(
    'closing Home while its program loads throws no exception',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      await pumpAndCloseWhileLoading<DashboardTab>(
        tester,
        screen: const DashboardTab(),
        holdPath: '/programs/active',
      );
    },
  );

  testWidgets(
    'closing Nutrition while its plan loads throws no exception',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      await pumpAndCloseWhileLoading<NutritionTab>(
        tester,
        screen: const NutritionTab(),
        holdPath: '/nutrition',
      );
    },
  );

  testWidgets(
    'closing Progress while its exercises load throws no exception',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      await pumpAndCloseWhileLoading<ProgressTab>(
        tester,
        screen: const ProgressTab(),
        holdPath: '/dashboard/exercises',
      );
    },
  );

  testWidgets(
    'closing the workout logger while its program loads throws no exception',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      await pumpAndCloseWhileLoading<WorkoutLoggerScreen>(
        tester,
        screen: const WorkoutLoggerScreen(dayOrder: 1),
        holdPath: '/programs/active',
      );
    },
  );

  testWidgets(
    'closing Chat during a streaming reply saves the reply and clears streaming',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      final CloseWhileLoadingResult result =
          await pumpAndCloseWhileLoading<ChatScreen>(
        tester,
        screen: const ChatScreen(),
        holdPath: '/chat/messages',
        configureApi: (fake) {
          fake.chatConsent = true;
          fake.chatReplyChunks = <String>['Keep your ', 'elbows tucked.'];
        },
        beforeClose: (WidgetTester tester, ProviderContainer container) =>
            _sendChatMessage(tester, 'How should I bench?'),
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      final List<ChatMessage> history = await pumpUntilDone<List<ChatMessage>>(
        tester,
        result.chatCache.readHistory(result.accountId),
        label: 'reading persisted chat history',
      );
      expect(
        history.any(
          (ChatMessage m) =>
              m.role == 'assistant' && m.content == 'Keep your elbows tucked.',
        ),
        isTrue,
        reason: 'Expected the finished reply to be persisted in chat history.',
      );
    },
  );

  testWidgets(
    'closing Chat by sign-out during a streaming reply writes no chat history',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      final CloseWhileLoadingResult result =
          await pumpAndCloseWhileLoading<ChatScreen>(
        tester,
        screen: const ChatScreen(),
        holdPath: '/chat/messages',
        configureApi: (fake) {
          fake.chatConsent = true;
          fake.chatReplyChunks = <String>['Keep your ', 'elbows tucked.'];
        },
        beforeClose: (WidgetTester tester, ProviderContainer container) =>
            _sendChatMessage(tester, 'How should I bench?'),
        onClose: (WidgetTester tester, ProviderContainer container) =>
            pumpUntilDone<void>(
          tester,
          container.read(authControllerProvider.notifier).logout(),
          label: 'AuthController.logout()',
        ),
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      final List<ChatMessage> history = await pumpUntilDone<List<ChatMessage>>(
        tester,
        result.chatCache.readHistory(result.accountId),
        label: 'reading chat history after sign-out',
      );
      expect(history, isEmpty);
    },
  );

  testWidgets(
    'closing Chat by sign-out during a program-updating reply writes no cached program',
    timeout: _kCloseWhileLoadingTimeout,
    (WidgetTester tester) async {
      final CloseWhileLoadingResult result =
          await pumpAndCloseWhileLoading<ChatScreen>(
        tester,
        screen: const ChatScreen(),
        holdPath: '/chat/messages',
        configureApi: (fake) {
          fake.chatConsent = true;
          fake.chatProgramUpdated = true;
          fake.chatReplyChunks = <String>['Updated your program.'];
        },
        beforeClose: (WidgetTester tester, ProviderContainer container) =>
            _sendChatMessage(tester, 'Swap bench for incline.'),
        onClose: (WidgetTester tester, ProviderContainer container) =>
            pumpUntilDone<void>(
          tester,
          container.read(authControllerProvider.notifier).logout(),
          label: 'AuthController.logout()',
        ),
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      final List<ChatMessage> history = await pumpUntilDone<List<ChatMessage>>(
        tester,
        result.chatCache.readHistory(result.accountId),
        label: 'reading chat history after program-updating sign-out',
      );
      expect(history, isEmpty);
      final TrainingProgram? cachedProgram =
          await pumpUntilDone<TrainingProgram?>(
        tester,
        result.workoutCache.readProgram(result.accountId),
        label: 'reading workout cache program after sign-out',
      );
      expect(cachedProgram, isNull);
      expect(result.container.read(playerProgramUpdateProvider), isNull);
    },
  );
}
