import 'package:mayos_mobile/src/features/player/tour/tab_guide_controller.dart';

class FakeGuidesSeenRetryStore implements GuidesSeenRetryStore {
  final Map<String, Set<String>> pending = <String, Set<String>>{};

  @override
  Future<Set<String>> read(String accountId) async =>
      Set<String>.of(pending[accountId] ?? <String>{});

  @override
  Future<void> write(String accountId, Set<String> guides) async {
    pending[accountId] = guides;
  }
}
