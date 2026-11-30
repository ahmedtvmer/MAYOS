import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sign_in_with_apple/sign_in_with_apple.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../providers.dart';

/// Apple's own "Sign in with Apple" button, on iOS only (#919). App Review
/// requires it beside Google sign-in (guideline 4.8).
class AppleSignInSection extends ConsumerWidget {
  const AppleSignInSection({super.key, required this.onPressed, this.loading = false});

  final VoidCallback? onPressed;
  final bool loading;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!ref.watch(appleAuthGatewayProvider).isAvailable) return const SizedBox.shrink();
    final bool arabic = displayCopyOf(context).isArabic;
    return Padding(
      padding: const EdgeInsets.only(top: 8, bottom: 8),
      child: SizedBox(
        height: 48,
        child: SignInWithAppleButton(
          key: const ValueKey<String>('apple_sign_in_button'),
          text: arabic ? 'تسجيل الدخول باستخدام Apple' : 'Sign in with Apple',
          style: Theme.of(context).brightness == Brightness.dark
              ? SignInWithAppleButtonStyle.white
              : SignInWithAppleButtonStyle.black,
          onPressed: loading || onPressed == null ? () {} : onPressed!,
        ),
      ),
    );
  }
}
