import 'package:flutter/material.dart';

/// A [SelectionArea] that steps aside while its page is covered by another
/// page.
///
/// A page covered by an opaque route is kept in the tree but is not laid out,
/// while streamed or reloaded text can still rebuild it. Text that joins a
/// [SelectionArea] is sorted by its on-screen position right after the frame,
/// and text that was never laid out then throws "RenderBox was not laid out:
/// RenderParagraph" (Sentry MAYOS-APP-4). The navigator turns a covered page's
/// tickers off, so selection is switched off exactly while the page is covered
/// and comes back once the page is on screen again. The child keeps its state
/// (scroll position included) across the switch.
class MayosSelectionArea extends StatefulWidget {
  const MayosSelectionArea({super.key, required this.child});

  final Widget child;

  @override
  State<MayosSelectionArea> createState() => _MayosSelectionAreaState();
}

class _MayosSelectionAreaState extends State<MayosSelectionArea> {
  final GlobalKey _childKey = GlobalKey(debugLabel: 'MayosSelectionArea.child');

  @override
  Widget build(BuildContext context) {
    final Widget child = KeyedSubtree(key: _childKey, child: widget.child);
    if (!TickerMode.valuesOf(context).enabled) {
      return SelectionContainer.disabled(child: child);
    }
    return SelectionArea(child: child);
  }
}
