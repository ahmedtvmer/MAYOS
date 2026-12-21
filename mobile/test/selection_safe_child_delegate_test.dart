import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/ui/mayos_selection_area.dart';
import 'package:mayos_mobile/src/core/ui/selection_safe_child_delegate.dart';

// Sentry MAYOS-APP-7 (and MAYOS-APP-4): text selected in a list item, the
// item scrolled out of view, then new text built in it. Flutter's own delegate
// keeps the item alive without laying it out, and sorting the new text for
// the selection throws "RenderBox was not laid out: RenderParagraph". With
// SliverChildBuilderDelegate in place of ours, the first test below fails.
void main() {
  Future<void> selectText(WidgetTester tester, Finder text) async {
    final TestGesture gesture = await tester.startGesture(
      tester.getTopLeft(text) + const Offset(2, 5),
      kind: PointerDeviceKind.mouse,
    );
    addTearDown(gesture.removePointer);
    await tester.pump();
    await gesture.moveTo(tester.getTopRight(text) + const Offset(-2, 5));
    await tester.pumpAndSettle();
    await gesture.up();
    await tester.pumpAndSettle();
  }

  Future<void> pumpList(
    WidgetTester tester, {
    required SliverChildDelegate Function(NullableIndexedWidgetBuilder) delegate,
    required ValueNotifier<String> streamed,
    required ScrollController scroll,
    bool withField = false,
  }) {
    return tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: MayosSelectionArea(
          child: CustomScrollView(
            controller: scroll,
            slivers: <Widget>[
              SliverList(
                delegate: delegate((BuildContext context, int index) {
                  if (index == 0) {
                    return ValueListenableBuilder<String>(
                      valueListenable: streamed,
                      builder: (_, String text, __) => Column(
                        children: <Widget>[
                          const Text('answer start'),
                          for (final String word in text.split(' '))
                            if (word.isNotEmpty) Text(word),
                          if (withField)
                            const TextField(key: Key('item_field')),
                        ],
                      ),
                    );
                  }
                  return SizedBox(height: 100, child: Text('item $index'));
                }),
              ),
            ],
          ),
        ),
      ),
    ));
  }

  testWidgets('text arriving in a selected item scrolled out of view is safe',
      (tester) async {
    final ValueNotifier<String> streamed = ValueNotifier<String>('');
    final ScrollController scroll = ScrollController();
    addTearDown(streamed.dispose);
    addTearDown(scroll.dispose);
    await pumpList(
      tester,
      delegate: (NullableIndexedWidgetBuilder b) =>
          SelectionSafeChildBuilderDelegate(b, childCount: 60),
      streamed: streamed,
      scroll: scroll,
    );
    await selectText(tester, find.text('answer start'));
    scroll.jumpTo(3000);
    await tester.pumpAndSettle();
    // Not kept alive for its selection: the item is gone while away.
    expect(find.text('answer start', skipOffstage: false), findsNothing);

    streamed.value = 'more words arrive';
    await tester.pump();
    await tester.pump();
    expect(tester.takeException(), isNull);

    scroll.jumpTo(0);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('arrive'), findsOneWidget);
    // Text in the item can be selected again.
    await selectText(tester, find.text('answer start'));
    expect(tester.takeException(), isNull);
  });

  testWidgets('a focused text field still keeps its item alive',
      (tester) async {
    final ValueNotifier<String> streamed = ValueNotifier<String>('');
    final ScrollController scroll = ScrollController();
    addTearDown(streamed.dispose);
    addTearDown(scroll.dispose);
    await pumpList(
      tester,
      delegate: (NullableIndexedWidgetBuilder b) =>
          SelectionSafeChildBuilderDelegate(b, childCount: 60),
      streamed: streamed,
      scroll: scroll,
      withField: true,
    );
    await tester.enterText(find.byKey(const Key('item_field')), '80');
    await tester.pump();
    scroll.jumpTo(3000);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('item_field'), skipOffstage: false),
        findsOneWidget);
    scroll.jumpTo(0);
    await tester.pumpAndSettle();
    expect(find.text('80'), findsOneWidget);
  });
}
