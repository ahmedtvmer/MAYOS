import 'package:flutter/widgets.dart';

/// A [SliverChildBuilderDelegate] for lists inside a [SelectionArea] whose
/// items can rebuild with new text while scrolled away, like the chat.
///
/// Flutter's own delegate keeps an item alive once text in it is selected.
/// A kept-alive item that has scrolled out of view is not laid out, but text
/// it builds still joins the selection, which sorts it by on-screen position
/// right after the frame. Text that was never laid out then throws "RenderBox
/// was not laid out: RenderParagraph" (Sentry MAYOS-APP-4, MAYOS-APP-7): for
/// example, select part of the reply that is still streaming, scroll up to
/// read, and the next words crash the app.
///
/// This delegate keeps the other keep-alive Flutter gives list items (a
/// focused text field keeps its item) and drops only the one for selection.
/// A selection in an item that scrolls far out of view is cleared instead.
class SelectionSafeChildBuilderDelegate extends SliverChildBuilderDelegate {
  const SelectionSafeChildBuilderDelegate(
    super.builder, {
    super.findChildIndexCallback,
    super.childCount,
    super.addRepaintBoundaries,
    super.addSemanticIndexes,
    super.semanticIndexCallback,
    super.semanticIndexOffset,
  }) : super(addAutomaticKeepAlives: false);

  @override
  Widget? build(BuildContext context, int index) {
    final Widget? built = super.build(context, index);
    if (built == null) return null;
    // [SliverChildBuilderDelegate.build] always returns a KeyedSubtree that
    // carries the item's key. AutomaticKeepAlive goes right inside it, where
    // Flutter's delegate puts it, so its KeepAlive reaches the list's child.
    final KeyedSubtree keyed = built as KeyedSubtree;
    return KeyedSubtree(
      key: keyed.key,
      child: AutomaticKeepAlive(child: keyed.child),
    );
  }
}
