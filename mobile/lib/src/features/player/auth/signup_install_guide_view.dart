import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/browser_install_facts_stub.dart'
    if (dart.library.js_interop) '../../../core/browser_install_facts_web.dart'
    as facts;
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/signup_install_copy.dart';
import '../../../core/signup_install_guide.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../router.dart';
import 'auth_widgets.dart';

/// The guide the sign-up page shows instead of its form, or null (#1029).
final Provider<SignupInstallGuide?> signupInstallGuideProvider =
    Provider<SignupInstallGuide?>((ref) {
  if (!kIsWeb) return null;
  final facts.BrowserInstallFacts browser = facts.currentBrowserInstallFacts();
  return signupInstallGuideFor(
    isWeb: true,
    userAgent: browser.userAgent,
    iPadDesktop: browser.iPadDesktop,
    isStandalone: browser.isStandalone,
  );
});

/// The address copied for pasting into Safari: this same sign-up page, so it
/// opens on the install guide there.
final Provider<String> signupInstallLinkProvider =
    Provider<String>((ref) => Uri.base.toString());

/// Install first, then sign up: the steps for this browser, with no browser
/// sign-up form. Existing accounts still reach the login page.
class SignupInstallGuideView extends ConsumerStatefulWidget {
  const SignupInstallGuideView({super.key, required this.guide, this.onDone});

  final SignupInstallGuide guide;

  /// When opened from Home for an already signed-in Player (#1199), replaces
  /// the login link with a Done button that closes the guide.
  final VoidCallback? onDone;

  @override
  ConsumerState<SignupInstallGuideView> createState() =>
      _SignupInstallGuideViewState();
}

class _SignupInstallGuideViewState
    extends ConsumerState<SignupInstallGuideView> {
  bool _copied = false;

  Future<void> _copyLink() async {
    await Clipboard.setData(
        ClipboardData(text: ref.read(signupInstallLinkProvider)));
    if (mounted) setState(() => _copied = true);
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final SignupInstallCopy copy = SignupInstallCopy(language);
    final MayosCopy appCopy = MayosCopy(language);
    final bool inApp = widget.guide == SignupInstallGuide.inAppBrowser;
    final bool fromHome = widget.onDone != null;
    final String finalStepText = fromHome ? copy.openAndLogIn : copy.openAndSignUp;
    final Widget secondaryAction = fromHome
        ? MayosButton(
            key: const Key('signup_install_done'),
            label: language.startsWith('ar') ? 'تمام' : 'Done',
            onPressed: widget.onDone,
          )
        : AuthLink(
            key: const Key('signup_install_login'),
            label: appCopy.alreadyHaveAccount,
            onPressed: () => context.go(carryingLocation(context, loginPath)),
          );
    final List<Widget> steps = switch (widget.guide) {
      SignupInstallGuide.safari || SignupInstallGuide.safariMore => <Widget>[
          if (widget.guide == SignupInstallGuide.safari)
            _Step(copy.step(1), Icons.menu, copy.safariMenu,
                hint: copy.safariMenuHint)
          else
            _Step(copy.step(1), Icons.more_horiz, copy.safariMore,
                hint: copy.safariMenuHint),
          _Step(copy.step(2), Icons.ios_share, copy.safariShare),
          _Step(copy.step(3), Icons.expand_circle_down_outlined, copy.viewMore,
              hint: copy.viewMoreHint),
          _Step(copy.step(4), Icons.add_box_outlined, copy.addToHomeScreen,
              hint: copy.addHint),
          _Step(copy.step(5), Icons.touch_app_outlined, finalStepText),
        ],
      SignupInstallGuide.safariBar => <Widget>[
          _Step(copy.step(1), Icons.ios_share, copy.safariShareBar),
          _Step(copy.step(2), Icons.add_box_outlined, copy.addToHomeScreen,
              hint: copy.addHint),
          _Step(copy.step(3), Icons.touch_app_outlined, finalStepText),
        ],
      SignupInstallGuide.topBar => <Widget>[
          _Step(copy.step(1), Icons.ios_share, copy.shareTop),
          _Step(copy.step(2), Icons.expand_circle_down_outlined, copy.viewMore,
              hint: copy.viewMoreHint),
          _Step(copy.step(3), Icons.add_box_outlined, copy.addToHomeScreen,
              hint: copy.addHint),
          _Step(copy.step(4), Icons.touch_app_outlined, finalStepText),
        ],
      SignupInstallGuide.inAppBrowser => <Widget>[
          _Step(copy.step(1), Icons.more_horiz, copy.inAppStep1),
          _Step(copy.step(2), Icons.explore_outlined, copy.inAppStep2),
          _Step(copy.step(3), Icons.add_box_outlined, copy.inAppStep3),
        ],
    };
    return AuthScaffold(
      key: Key('signup_install_guide_${widget.guide.name}'),
      title: inApp ? copy.inAppTitle : (fromHome ? copy.homeTitle : copy.title),
      lead: inApp ? copy.inAppWhy : (fromHome ? copy.homeWhy : copy.why),
      wallpaper: true,
      primary: inApp
          ? MayosButton(
              key: const Key('signup_install_copy_link'),
              label: _copied ? copy.linkCopied : copy.copyLink,
              icon: Icons.link,
              onPressed: _copyLink,
            )
          : secondaryAction,
      links: inApp ? <Widget>[secondaryAction] : const <Widget>[],
      children: <Widget>[
        ...steps,
        if (inApp) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          Text(copy.inAppFallback,
              style: MayosTypography.of(context).caption.copyWith(
                    color: MayosTheme.of(context).textMuted,
                  )),
        ],
      ],
    );
  }
}

class _Step extends StatelessWidget {
  const _Step(this.number, this.icon, this.text, {this.hint});

  final String number;
  final IconData icon;
  final String text;
  final String? hint;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(vertical: MayosSpacing.sm),
      decoration: BoxDecoration(
        border: BorderDirectional(top: BorderSide(color: c.border)),
      ),
      child: Row(
        children: <Widget>[
          Container(
            width: 40,
            height: 40,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: c.surfaceElevated,
              borderRadius: BorderRadius.circular(11),
            ),
            child: Icon(icon, size: 22, color: c.textPrimary),
          ),
          const SizedBox(width: MayosSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text('$number · $text',
                    style: type.body.copyWith(
                        color: c.textPrimary, fontWeight: FontWeight.w600)),
                if (hint != null)
                  Text(hint!,
                      style: type.caption.copyWith(color: c.textMuted)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
