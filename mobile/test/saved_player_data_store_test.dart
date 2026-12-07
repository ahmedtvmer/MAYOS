// Home on build 11 showed placeholders on every launch: its saved draw read
// the whole encrypted account blob once per request, queued behind the live
// load's writes, so the saved Home always arrived too late (2026-12-07).

import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/saved_player_data.dart';
import 'package:mayos_mobile/src/core/secure_store.dart';

/// Device storage in memory that counts reads and can hold writes.
class _CountingSecureStore extends SecureStore {
  final Map<String, Object> values = <String, Object>{};
  int reads = 0;
  Completer<void>? writeGate;

  @override
  Future<dynamic> readJson(String key) async {
    reads++;
    return values[key];
  }

  @override
  Future<void> writeJson({required String key, required Object value}) async {
    final Completer<void>? gate = writeGate;
    if (gate != null) await gate.future;
    values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    values.remove(key);
  }
}

void main() {
  const String account = 'acct-1';

  test('many reads decrypt the account once', () async {
    final _CountingSecureStore secure = _CountingSecureStore();
    final SavedPlayerDataStore store = SavedPlayerDataStore(secure: secure);
    await store.write(account, '/programs/active', <String, dynamic>{'body': 1}, store.generation);
    final int afterWrite = secure.reads;

    for (int i = 0; i < 8; i++) {
      expect(await store.read(account, '/programs/active'), <String, dynamic>{'body': 1});
    }
    expect(secure.reads, afterWrite);
  });

  test('a read never waits behind a slow device write', () async {
    final _CountingSecureStore secure = _CountingSecureStore();
    final SavedPlayerDataStore store = SavedPlayerDataStore(secure: secure);
    await store.read(account, '/dashboard/volume');
    secure.writeGate = Completer<void>();

    final Future<void> slowWrite = store.write(
      account, '/dashboard/volume', <String, dynamic>{'body': 'new'}, store.generation,
    );
    final Map<String, dynamic>? seen = await store
        .read(account, '/dashboard/volume')
        .timeout(const Duration(milliseconds: 200));

    expect(seen, <String, dynamic>{'body': 'new'});
    secure.writeGate!.complete();
    await slowWrite;
    expect(secure.values.isNotEmpty, isTrue);
  });

  test('clearing an account forgets its saved copies in memory too', () async {
    final _CountingSecureStore secure = _CountingSecureStore();
    final SavedPlayerDataStore store = SavedPlayerDataStore(secure: secure);
    await store.write(account, 'session', <String, dynamic>{'body': 'x'}, store.generation);
    expect(await store.read(account, 'session'), isNotNull);

    await store.clearAccount(account);

    expect(await store.read(account, 'session'), isNull);
  });

  test('a write from before a logout is dropped', () async {
    final _CountingSecureStore secure = _CountingSecureStore();
    final SavedPlayerDataStore store = SavedPlayerDataStore(secure: secure);
    final int before = store.generation;
    await store.clearAccount(account);

    await store.write(account, 'session', <String, dynamic>{'body': 'late'}, before);

    expect(await store.read(account, 'session'), isNull);
  });
}
