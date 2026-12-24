export 'shopping_list_share_platform_stub.dart'
    if (dart.library.js_interop) 'shopping_list_share_platform_web.dart';

enum ShoppingListShareOutcome {
  shared,
  dismissed,
  unavailable,
}
