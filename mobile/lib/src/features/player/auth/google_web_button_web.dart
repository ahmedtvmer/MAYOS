import 'package:flutter/widgets.dart';
import 'package:google_sign_in_web/web_only.dart';

import '../../../core/theme/mayos_spacing.dart';

Widget renderGoogleWebButton({
  required bool darkTheme,
  required double width,
  required String locale,
}) =>
    SizedBox(
      key: ValueKey<String>('google_web_button_$locale'),
      height: kMayosMinTapTarget,
      child: renderButton(
        configuration: GSIButtonConfiguration(
          type: GSIButtonType.standard,
          theme:
              darkTheme ? GSIButtonTheme.filledBlack : GSIButtonTheme.outline,
          size: GSIButtonSize.large,
          text: GSIButtonText.continueWith,
          minimumWidth: width,
          locale: locale,
        ),
      ),
    );
