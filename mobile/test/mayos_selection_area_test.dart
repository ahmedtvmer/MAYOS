import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/ui/mayos_selection_area.dart';

// Sentry MAYOS-APP-4: text that changes while its page is covered by another
// page must not crash the selection area, and selection comes back on return.
void main() {
  testWidgets('selection steps aside while its page is covered', (tester) async {
    final ValueNotifier<List<String>> lines =
        ValueNotifier<List<String>>(<String>['first']);
    final GlobalKey<NavigatorState> navigator = GlobalKey<NavigatorState>();
    await tester.pumpWidget(MaterialApp(
      navigatorKey: navigator,
      home: Scaffold(
        body: MayosSelectionArea(
          key: const Key('area'),
          child: ValueListenableBuilder<List<String>>(
            valueListenable: lines,
            builder: (_, List<String> value, __) =>
                ListView(children: <Widget>[for (final String l in value) Text(l)]),
          ),
        ),
      ),
    ));
    expect(find.byType(SelectionArea), findsOneWidget);

    navigator.currentState!.push(MaterialPageRoute<void>(
      builder: (_) => const Scaffold(body: Text('cover')),
    ));
    await tester.pumpAndSettle();

    // Streamed text arrives while the page is covered.
    lines.value = <String>['first', 'second', 'third'];
    await tester.pump();
    await tester.pump();
    expect(tester.takeException(), isNull);
    expect(find.byType(SelectionArea, skipOffstage: false), findsNothing);

    navigator.currentState!.pop();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.byType(SelectionArea), findsOneWidget);
    expect(find.text('third'), findsOneWidget);
  });
}
