import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/display_language/catalog.dart';
import '../../core/display_language/controller.dart';
import '../../core/models.dart';
import '../../core/recovery_email_reminder_store.dart';
import '../../providers.dart';
import '../../router.dart';
import '../player/auth/auth_controller.dart';
import '../player/dashboard/home_question_store.dart';

const Duration recoveryEmailReminderCooldown = Duration(days: 7);

final Provider<Set<String>> _remindedAccountsProvider =
    Provider<Set<String>>((ref) => <String>{});

/// Offers the recovery-email reminder at most once every 7 days per account
/// on this device, falling back to once per app run if local storage fails.
class RecoveryEmailLaunchReminder extends ConsumerStatefulWidget {
  const RecoveryEmailLaunchReminder({
    super.key,
    required this.path,
    required this.child,
  });

  final String path;
  final Widget child;

  @override
  ConsumerState<RecoveryEmailLaunchReminder> createState() =>
      _RecoveryEmailLaunchReminderState();
}

class _RecoveryEmailLaunchReminderState
    extends ConsumerState<RecoveryEmailLaunchReminder> {
  String? _scheduledAccountId;

  @override
  Widget build(BuildContext context) {
    _scheduleReminder(ref.watch(authControllerProvider));
    return widget.child;
  }

  void _scheduleReminder(AuthState auth) {
    final Account? account = auth.session?.account;
    final Set<String> remindedAccounts = ref.read(_remindedAccountsProvider);
    if (account == null ||
        account.recoveryEmailVerified ||
        !_isLandedAppPath(widget.path) ||
        remindedAccounts.contains(account.accountId) ||
        _scheduledAccountId == account.accountId) {
      return;
    }

    _scheduledAccountId = account.accountId;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      unawaited(_showReminderIfEligible(account.accountId, widget.path));
    });
  }

  Future<void> _showReminderIfEligible(String accountId, String path) async {
    try {
      if (!_isEligibleNow(accountId, path)) {
        return;
      }

      DateTime? lastShown;
      try {
        lastShown = await ref
            .read(recoveryEmailReminderStoreProvider)
            .lastShownAt(accountId);
      } on Object {
        // Storage failure: fall back to once per app run via the in-memory set.
      }

      if (!mounted) {
        return;
      }
      final AccountSession? session = ref.read(authControllerProvider).session;
      final Account? account = session?.account;
      final router = ref.read(routerProvider);
      final String currentPath =
          router.routerDelegate.currentConfiguration.uri.path;
      final Set<String> remindedAccounts = ref.read(_remindedAccountsProvider);
      if (session == null ||
          account == null ||
          account.accountId != accountId ||
          account.recoveryEmailVerified ||
          currentPath != path ||
          remindedAccounts.contains(accountId)) {
        return;
      }

      final DateTime now = ref.read(clockProvider)().toUtc();
      if (lastShown != null) {
        final Duration elapsed = now.difference(lastShown.toUtc());
        if (!elapsed.isNegative && elapsed < recoveryEmailReminderCooldown) {
          return;
        }
      }

      final RecoveryEmailReminderStore store =
          ref.read(recoveryEmailReminderStoreProvider);
      remindedAccounts.add(accountId);
      unawaited(_recordShown(store, accountId, now));
      ref.read(recoveryEmailDialogActiveProvider.notifier).state = true;
      unawaited(
        showDialog<void>(
          context: context,
          barrierDismissible: true,
          builder: (BuildContext dialogContext) => _RecoveryEmailReminderDialog(
            hasRecoveryEmail: session.hasRecoveryEmail,
            onLater: () => Navigator.of(dialogContext).pop(),
            onAction: () {
              Navigator.of(dialogContext).pop();
              router.go(recoveryEmailPath);
            },
          ),
        ).whenComplete(() {
          if (mounted) {
            ref.read(recoveryEmailDialogActiveProvider.notifier).state = false;
          }
        }),
      );
    } finally {
      if (_scheduledAccountId == accountId) {
        _scheduledAccountId = null;
      }
    }
  }

  bool _isEligibleNow(String accountId, String path) {
    if (!mounted) {
      return false;
    }
    final Account? account = ref.read(authControllerProvider).session?.account;
    final router = ref.read(routerProvider);
    final String currentPath =
        router.routerDelegate.currentConfiguration.uri.path;
    final Set<String> remindedAccounts = ref.read(_remindedAccountsProvider);
    return account != null &&
        account.accountId == accountId &&
        !account.recoveryEmailVerified &&
        currentPath == path &&
        !remindedAccounts.contains(accountId);
  }

  Future<void> _recordShown(
    RecoveryEmailReminderStore store,
    String accountId,
    DateTime shownAt,
  ) async {
    try {
      await store.markShown(accountId, shownAt);
    } on Object {
      // Storage failure: the in-memory set still prevents repeats this run.
    }
  }

  bool _isLandedAppPath(String path) =>
      path != splashPath &&
      path != loginPath &&
      path != registerPath &&
      path != googleSignupPath &&
      path != recoveryEmailPath &&
      path != forgotPasswordPath &&
      path != resetPasswordPath &&
      path != appUpdateRequiredPath;
}

class _RecoveryEmailReminderDialog extends ConsumerWidget {
  const _RecoveryEmailReminderDialog({
    required this.hasRecoveryEmail,
    required this.onLater,
    required this.onAction,
  });

  final bool hasRecoveryEmail;
  final VoidCallback onLater;
  final VoidCallback onAction;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final MayosCopy copy = MayosCopy(ref.watch(displayLanguageProvider));
    return AlertDialog(
      title: Text(
        hasRecoveryEmail
            ? copy.recoveryEmailReminderTitle
            : copy.addRecoveryEmailReminderTitle,
      ),
      content: Text(
        hasRecoveryEmail
            ? copy.recoveryEmailReminderBody
            : copy.addRecoveryEmailReminderBody,
      ),
      actions: <Widget>[
        TextButton(onPressed: onLater, child: Text(copy.later)),
        FilledButton(
          onPressed: onAction,
          child: Text(hasRecoveryEmail ? copy.verifyNow : copy.addEmail),
        ),
      ],
    );
  }
}
