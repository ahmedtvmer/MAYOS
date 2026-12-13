import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/ui/mayos_selection_area.dart';

// Sentry MAYOS-APP-4: text that changes while its page is covered by another
// page must not crash the selection area, and selection comes back on return.
void main() {
  testWidgets('selection steps aside while its page is covered', (tester) async {
    final ValueNotifier<List<String>> lines =
        ValueNotifier<List<String>>(<String>['first']);
    final GlobalKey<NavigatorState> navigator = GlobalKey<NavigatorState>();
    final ScrollController scroll = ScrollController();
    addTearDown(scroll.dispose);
    await tester.pumpWidget(MaterialApp(
      navigatorKey: navigator,
      home: Scaffold(
        body: MayosSelectionArea(
          key: const Key('area'),
          child: ValueListenableBuilder<List<String>>(
            valueListenable: lines,
            builder: (_, List<String> value, __) => ListView(
              controller: scroll,
              children: <Widget>[
                for (final String l in value) SizedBox(height: 400, child: Text(l)),
              ],
            ),
          ),
        ),
      ),
    ));
    // The list sits right under the area; its own scroll container registers
    // with whatever registrar the area hands it.
    SelectionRegistrar? registrar() => SelectionContainer.maybeOf(
        tester.element(find.byType(ListView, skipOffstage: false)));

    expect(registrar(), isNot(offScreenSelectionRegistrar));
    lines.value = <String>['first', 'second'];
    await tester.pump();
    scroll.jumpTo(200);
    await tester.pump();

    navigator.currentState!.push(MaterialPageRoute<void>(
      builder: (_) => const Scaffold(body: Text('cover')),
    ));
    await tester.pumpAndSettle();
    expect(registrar(), offScreenSelectionRegistrar);

    // Streamed text arrives while the page is covered.
    lines.value = <String>['first', 'second', 'third'];
    await tester.pump();
    await tester.pump();
    expect(tester.takeException(), isNull);

    navigator.currentState!.pop();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(registrar(), isNot(offScreenSelectionRegistrar));
    // The list kept its state across the switch.
    expect(scroll.offset, 200);
  });
}
