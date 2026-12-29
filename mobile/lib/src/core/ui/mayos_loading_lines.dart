import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../theme/mayos_spacing.dart';
import '../theme/mayos_theme.dart';

/// One line of text that changes every 2 seconds while the Player waits (#1254).
///
/// It keeps the room of its longest line, so nothing around it moves. Screen
/// readers hear the first line once. The text swaps without an animation.
/// Remove the widget when the work finishes or fails, and it stops.
class MayosLoadingLines extends StatefulWidget {
  const MayosLoadingLines(this.lines,
      {this.style, this.centered = false, super.key});

  final List<String> lines;
  final TextStyle? style;
  final bool centered;

  static const Duration interval = Duration(seconds: 2);

  @override
  State<MayosLoadingLines> createState() => _MayosLoadingLinesState();
}

class _MayosLoadingLinesState extends State<MayosLoadingLines> {
  Timer? _timer;
  int _index = 0;

  @override
  void initState() {
    super.initState();
    _start();
  }

  @override
  void didUpdateWidget(MayosLoadingLines oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!listEquals(oldWidget.lines, widget.lines)) _start();
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _start() {
    _timer?.cancel();
    _index = 0;
    _timer = Timer.periodic(MayosLoadingLines.interval,
        (_) => setState(() => _index = (_index + 1) % widget.lines.length));
  }

  @override
  Widget build(BuildContext context) => Semantics(
        liveRegion: true,
        label: widget.lines.first,
        child: ExcludeSemantics(
          child: IndexedStack(
            index: _index,
            alignment: widget.centered
                ? Alignment.center
                : AlignmentDirectional.topStart,
            children: <Widget>[
              for (final String line in widget.lines)
                Text(line,
                    style: widget.style,
                    textAlign: widget.centered ? TextAlign.center : null),
            ],
          ),
        ),
      );
}

/// A spinner and its changing line, inside a button that is saving.
class MayosLoadingButtonContent extends StatelessWidget {
  const MayosLoadingButtonContent(this.lines, {super.key});

  final List<String> lines;

  /// Keeps a saving button red, so its line stays easy to read.
  static ButtonStyle style(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return FilledButton.styleFrom(
        disabledBackgroundColor: c.accent, disabledForegroundColor: c.onAccent);
  }

  @override
  Widget build(BuildContext context) => Row(
        mainAxisSize: MainAxisSize.min,
        mainAxisAlignment: MainAxisAlignment.center,
        children: <Widget>[
          SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(
                strokeWidth: 2, color: MayosTheme.of(context).onAccent),
          ),
          const SizedBox(width: MayosSpacing.xs),
          Flexible(child: MayosLoadingLines(lines, centered: true)),
        ],
      );
}
