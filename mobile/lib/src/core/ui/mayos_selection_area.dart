import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';

/// A [SelectionArea] that steps aside while its page is covered by another
/// page.
///
/// A page covered by an opaque route is kept in the tree but is not laid out,
/// while streamed or reloaded text can still rebuild it. Text that joins a
/// [SelectionArea] is sorted by its on-screen position right after the frame,
/// and text that was never laid out then throws "RenderBox was not laid out:
/// RenderParagraph" (Sentry MAYOS-APP-4). The navigator turns a covered page's
/// tickers off, so while they are off the text registers with a registrar
/// that keeps nothing, and it rejoins the real one once the page is on screen
/// again.
///
/// The widget tree keeps the same shape in both states, so the child keeps
/// its state (scroll position included) and nothing is reparented.
class MayosSelectionArea extends StatelessWidget {
  const MayosSelectionArea({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final bool onScreen = TickerMode.valuesOf(context).enabled;
    return SelectionArea(
      child: Builder(
        builder: (BuildContext inner) => SelectionRegistrarScope(
          registrar: onScreen
              ? SelectionContainer.maybeOf(inner) ?? offScreenSelectionRegistrar
              : offScreenSelectionRegistrar,
          child: child,
        ),
      ),
    );
  }
}

/// Holds no selectables: text added while its page is covered is never sorted.
@visibleForTesting
const SelectionRegistrar offScreenSelectionRegistrar = _OffScreenRegistrar();

class _OffScreenRegistrar implements SelectionRegistrar {
  const _OffScreenRegistrar();

  @override
  void add(Selectable selectable) {}

  @override
  void remove(Selectable selectable) {}
}
