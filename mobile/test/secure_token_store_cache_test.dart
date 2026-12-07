// Home on build 11 stayed on placeholders for seconds after a cold start:
// every request read the token from the Android keystore again, and those
// reads are served one at a time (2026-12-07). The token is now read once.

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/token_store.dart';

/// Keystore in memory that counts reads.
class _CountingStorage extends FlutterSecureStorage {
  _CountingStorage(this.values);

  final Map<String, String> values;
  int reads = 0;

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    reads++;
    return values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    if (value == null) {
      values.remove(key);
    } else {
      values[key] = value;
    }
  }

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    MacOsOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    values.remove(key);
  }
}

void main() {
  test('the token is read from the keystore once for many requests', () async {
    final _CountingStorage storage =
        _CountingStorage(<String, String>{'mayos.access_token': 'tok-1'});
    final SecureTokenStore tokens = SecureTokenStore(storage: storage);

    final List<String?> seen =
        await Future.wait(<Future<String?>>[for (int i = 0; i < 12; i++) tokens.read()]);

    expect(seen, everyElement('tok-1'));
    expect(storage.reads, 1);
    expect(await tokens.read(), 'tok-1');
    expect(storage.reads, 1);
  });

  test('a saved token is read back at once, and a cleared one is gone', () async {
    final _CountingStorage storage = _CountingStorage(<String, String>{});
    final SecureTokenStore tokens = SecureTokenStore(storage: storage);

    await tokens.save('tok-2');
    expect(await tokens.read(), 'tok-2');
    await tokens.clear();
    expect(await tokens.read(), isNull);
    expect(storage.values.containsKey('mayos.access_token'), isFalse);
  });

  test('a logout during the first keystore read is not undone', () async {
    final _CountingStorage storage =
        _CountingStorage(<String, String>{'mayos.access_token': 'old'});
    final SecureTokenStore tokens = SecureTokenStore(storage: storage);

    final Future<String?> pending = tokens.read();
    await tokens.clear();
    await pending;

    expect(await tokens.read(), isNull);
  });

  test('a known account id needs no keystore read', () async {
    final _CountingStorage storage = _CountingStorage(<String, String>{});
    final SecureTokenStore tokens = SecureTokenStore(storage: storage);

    await tokens.saveAccountId('acct-9');
    final int before = storage.reads;
    expect(await tokens.readAccountId(), 'acct-9');
    expect(storage.reads, before);
  });
}
