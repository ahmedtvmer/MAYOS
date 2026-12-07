import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';

import 'browser_key_value_store.dart';
import 'models.dart';
import 'secure_store.dart';

/// Last successful Player reads, never pending writes (ADR 112). Android uses
/// the same keystore helper as chat; web uses account-scoped browser storage.
/// Cache I/O is best effort: unavailable storage means no offline snapshot.
class SavedPlayerDataStore extends ChangeNotifier {
  SavedPlayerDataStore({BrowserKeyValueStore? browser, SecureStore? secure})
      : _browser = browser,
        _secure = browser == null ? secure ?? SecureStore() : null,
        _usesPlatformStorage = browser == null && secure == null;

  final BrowserKeyValueStore? _browser;
  final SecureStore? _secure;
  final bool _usesPlatformStorage;
  int _generation = 0;
  Future<void> _storageQueue = Future<void>.value();
  bool _offline = false;

  /// Each account's saved copies, decrypted once and then kept in memory.
  /// Home's saved draw makes about eight reads while the live load writes
  /// eight answers; reading the whole encrypted blob behind every write made
  /// the saved Home arrive after the live one, so Home showed placeholders
  /// until the network answered (Thomas, build 11, 2026-12-07).
  final Map<String, Map<String, dynamic>> _memory =
      <String, Map<String, dynamic>>{};
  final Map<String, Future<Map<String, dynamic>>> _loading =
      <String, Future<Map<String, dynamic>>>{};
  bool _disposed = false;

  bool get offline => _offline;
  int get generation => _generation;
  bool get usesPlatformStorage => _usesPlatformStorage;

  void useSavedData() {
    if (_offline || _disposed) return;
    _offline = true;
    notifyListeners();
  }

  void confirmSession() {
    if (!_offline || _disposed) return;
    _offline = false;
    notifyListeners();
  }

  static String _key(String accountId) =>
      'saved_player_data.${Uri.encodeComponent(accountId)}';

  Future<T> _serialized<T>(Future<T> Function() action) {
    final Completer<T> completion = Completer<T>();
    _storageQueue = _storageQueue.then((_) async {
      try {
        completion.complete(await action());
      } catch (error, stack) {
        completion.completeError(error, stack);
      }
    });
    return completion.future;
  }

  Future<Map<String, dynamic>> _readAccount(String accountId) async {
    try {
      final BrowserKeyValueStore? browser = _browser;
      final dynamic decoded = browser == null
          ? await _secure!.readJson(_key(accountId))
          : jsonDecode(browser.getItem(_key(accountId)) ?? '{}');
      return decoded is Map<String, dynamic> ? decoded : <String, dynamic>{};
    } on Object {
      return <String, dynamic>{};
    }
  }

  /// The account's saved copies: from memory, or one storage read shared by
  /// every caller. It never waits behind queued writes.
  Future<Map<String, dynamic>> _account(String accountId) {
    final Map<String, dynamic>? cached = _memory[accountId];
    if (cached != null) return Future<Map<String, dynamic>>.value(cached);
    final int loadGeneration = _generation;
    return _loading[accountId] ??= _readAccount(accountId).then(
      (Map<String, dynamic> snapshots) {
        _loading.remove(accountId);
        // A logout or deletion during the read must not bring data back.
        if (_generation != loadGeneration) return <String, dynamic>{};
        return _memory[accountId] ??= snapshots;
      },
    );
  }

  Future<Map<String, dynamic>?> read(String accountId, String resource) async {
    final Map<String, dynamic> snapshots = await _account(accountId);
    final dynamic snapshot = snapshots[resource];
    return snapshot is Map<String, dynamic> ? snapshot : null;
  }

  Future<void> write(String accountId, String resource,
      Map<String, dynamic> snapshot, int expectedGeneration) async {
    if (generation != expectedGeneration) return;
    final Map<String, dynamic> snapshots = await _account(accountId);
    if (generation != expectedGeneration) return;
    // Readers see the new copy at once; the device copy follows in order.
    snapshots[resource] = snapshot;
    final Map<String, dynamic> persisted = Map<String, dynamic>.of(snapshots);
    return _serialized(() async {
      if (generation != expectedGeneration) return;
      try {
        final BrowserKeyValueStore? browser = _browser;
        if (browser != null) {
          browser.setItem(_key(accountId), jsonEncode(persisted));
        } else {
          await _secure!.writeJson(key: _key(accountId), value: persisted);
        }
      } on Object {
        // The online result still succeeds when storage is unavailable.
      }
    });
  }

  /// Invalidate outstanding reads before erasure so a late response cannot
  /// recreate an account's saved data after logout or deletion.
  Future<void> clearAccount(String accountId) {
    _generation++;
    _memory.remove(accountId);
    _loading.remove(accountId);
    return _serialized(() async {
      try {
        final BrowserKeyValueStore? browser = _browser;
        if (browser != null) {
          browser.removeItem(_key(accountId));
        } else {
          await _secure!.delete(_key(accountId));
        }
      } on Object {
        // Like chat cleanup, a storage failure must not block logout.
      }
    });
  }

  Future<void> saveSession(
    AccountSession session, {
    int? expectedGeneration,
  }) async {
    final String accountId = session.account.accountId;
    final int revision = expectedGeneration ?? generation;
    if (generation != revision) return;
    final Map<String, dynamic>? account = await read(accountId, '/auth/me');
    if (account == null || generation != revision) return;
    await write(accountId, 'session', <String, dynamic>{
      'account': account['body'],
      'onboarded': session.onboarded,
      'has_recovery_email': session.hasRecoveryEmail,
      'recovery_email': session.recoveryEmail,
    }, revision);
  }

  Future<AccountSession?> session(String accountId) async {
    final Map<String, dynamic>? snapshot = await read(accountId, 'session');
    if (snapshot == null) return null;
    try {
      final Account account =
          Account.fromJson(snapshot['account'] as Map<String, dynamic>);
      if (account.accountId != accountId) return null;
      return AccountSession(
        account: account,
        onboarded: snapshot['onboarded'] as bool,
        hasRecoveryEmail: snapshot['has_recovery_email'] as bool,
        recoveryEmail: snapshot['recovery_email'] as String?,
      );
    } on Object {
      // A corrupt or older snapshot must never select an account.
      return null;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
