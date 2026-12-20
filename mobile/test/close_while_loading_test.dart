import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';
import 'package:mayos_mobile/src/features/player/chat/chat_screen.dart';
import 'package:mayos_mobile/src/features/player/dashboard/dashboard_tab.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/player/progress/progress_tab.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_logger_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/close_while_loading.dart';

void main() {
  testWidgets('closing Home while its program loads throws no exception', (
    WidgetTester tester,
  ) async {
    await pumpAndCloseWhileLoading<DashboardTab>(
      tester,
      screen: const DashboardTab(),
      holdPath: '/programs/active',
    );
  });

  testWidgets('closing Nutrition while its plan loads throws no exception', (
    WidgetTester tester,
  ) async {
    await pumpAndCloseWhileLoading<NutritionTab>(
      tester,
      screen: const NutritionTab(),
      holdPath: '/nutrition',
    );
  });

  testWidgets('closing Progress while its exercises load throws no exception', (
    WidgetTester tester,
  ) async {
    await pumpAndCloseWhileLoading<ProgressTab>(
      tester,
      screen: const ProgressTab(),
      holdPath: '/dashboard/exercises',
    );
  });

  testWidgets(
    'closing the workout logger while its program loads throws no exception',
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
        beforeClose: (WidgetTester tester, ProviderContainer container) async {
          final Finder composer = find.byKey(const Key('chat_composer'));
          for (int i = 0; i < 40; i++) {
            if (composer.evaluate().isNotEmpty &&
                tester.widget<TextField>(composer).enabled != false) {
              break;
            }
            await tester.pump(const Duration(milliseconds: 50));
          }
          await tester.enterText(composer, 'How should I bench?');
          await tester.pump();
          await tester.tap(find.byKey(const Key('chat_send')));
          await tester.pump();
        },
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      final List<ChatMessage> history =
          await result.chatCache.readHistory(result.accountId);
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
        beforeClose: (WidgetTester tester, ProviderContainer container) async {
          final Finder composer = find.byKey(const Key('chat_composer'));
          for (int i = 0; i < 40; i++) {
            if (composer.evaluate().isNotEmpty &&
                tester.widget<TextField>(composer).enabled != false) {
              break;
            }
            await tester.pump(const Duration(milliseconds: 50));
          }
          await tester.enterText(composer, 'How should I bench?');
          await tester.pump();
          await tester.tap(find.byKey(const Key('chat_send')));
          await tester.pump();
        },
        onClose: (WidgetTester tester, ProviderContainer container) async {
          await container.read(authControllerProvider.notifier).logout();
        },
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      expect(await result.chatCache.readHistory(result.accountId), isEmpty);
    },
  );

  testWidgets(
    'closing Chat by sign-out during a program-updating reply writes no cached program',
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
        beforeClose: (WidgetTester tester, ProviderContainer container) async {
          final Finder composer = find.byKey(const Key('chat_composer'));
          for (int i = 0; i < 40; i++) {
            if (composer.evaluate().isNotEmpty &&
                tester.widget<TextField>(composer).enabled != false) {
              break;
            }
            await tester.pump(const Duration(milliseconds: 50));
          }
          await tester.enterText(composer, 'Swap bench for incline.');
          await tester.pump();
          await tester.tap(find.byKey(const Key('chat_send')));
          await tester.pump();
        },
        onClose: (WidgetTester tester, ProviderContainer container) async {
          await container.read(authControllerProvider.notifier).logout();
        },
      );

      expect(result.container.read(playerChatStreamingProvider), isFalse);
      expect(await result.chatCache.readHistory(result.accountId), isEmpty);
      expect(await result.workoutCache.readProgram(result.accountId), isNull);
      expect(result.container.read(playerProgramUpdateProvider), isNull);
    },
  );
}
