import 'dart:async';
import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart' show AppLifecycleState;

import '../api/core.dart';
import '../api/model/model.dart';
import '../api/route/messages.dart';
import '../model/binding.dart';
import '../model/narrow.dart';
import '../model/store.dart';
import 'enrollment.dart';
import 'native.dart';

/// Applies to only one configured Android deployment; no runtime user settings.
bool ntfManages(Account account) => defaultTargetPlatform == TargetPlatform.android
  && (NtfDeployment.configured?.manages(account.realmUrl, account.userId) ?? false);

bool get ntfConfigured => defaultTargetPlatform == TargetPlatform.android
  && NtfDeployment.configured != null;

/// Suppress unstructured responses only for the configured realm.
String ntfSafeDiagnostic(Object value, Uri realm) => ntfConfigured
    && realm.origin == NtfDeployment.configured!.realmOrigin
  ? value.runtimeType.toString() : value.toString();

/// Origin + self user ID scope, plus this local account's lifetime (AUTOINCREMENT).
/// A re-login after a failed deletion must not reuse orphaned ciphertext.
String _accountKey(Account account) => sha256.convert(utf8.encode(jsonEncode([
  account.realmUrl.origin, account.userId, account.id,
]))).toString();

/// Single coordinator in the main UI isolate, not FCM's background isolate.
/// All configured accounts remain subscribed irrespective of the selected chat.
class NtfAccounts {
  static NtfAccounts? _instance;
  static bool _starting = false;
  static final Set<int> _earlyRemoving = {};
  static final Set<String> _failedCleanup = {};

  final GlobalStore _store;
  final NtfDeployment _deployment;
  final NtfNative _native;
  final Map<int, _NtfAccountTask> _tasks = {};
  final Set<int> _removing;
  bool _closed = false;
  bool _initialized = false;
  StreamSubscription<AppLifecycleState>? _lifecycle;

  NtfAccounts(this._store, this._deployment, this._native, {Set<int>? removing})
    : _removing = removing ?? {};

  bool _manages(Account account) => _deployment.manages(account.realmUrl, account.userId);

  @visibleForTesting
  static void debugReset() {
    assert(!_starting);
    _instance?.close();
    _instance = null;
    _earlyRemoving.clear();
    _failedCleanup.clear();
  }

  static Future<void> start() async {
    if (!ntfConfigured || _starting || _instance != null) return;
    _starting = true;
    try {
      final store = await ZulipBinding.instance.getGlobalStore();
      final manager = NtfAccounts(store, NtfDeployment.configured!,
        ZulipBinding.instance.ntfNative, removing: _earlyRemoving);
      // Publish before the async prune, so logout can cancel even during startup.
      _instance = manager;
      await manager.initialize();
    } catch (_) {
      _instance?.close();
      _instance = null;
      Timer(const Duration(minutes: 1), () { unawaited(start()); });
    } finally {
      _starting = false;
    }
  }

  Future<void> initialize() async {
    try {
      await _native.prune(_store.accounts.where(_manages).map(_accountKey).toList());
    } catch (_) {
      // An orphan must not block other accounts; their secure reads fail closed.
    }
    if (_closed) return;
    _initialized = true;
    _store.addListener(_sync);
    _lifecycle = ZulipBinding.instance.appLifecycleStateChanges.listen((state) {
      if (state == AppLifecycleState.resumed && !_closed) {
        // Android may have denied or stopped an earlier foreground start.
        // Revalidate the stored enrollment; no DM is sent for a valid record.
        for (final task in _tasks.values) {
          task.start();
        }
      }
    });
    _sync();
  }

  /// Resolve only a currently present, managed account of this exact lifetime.
  /// A pending tap from before logout must not route to a later re-login.
  static Account? accountForTap(GlobalStore store, String key) {
    for (final account in store.accounts) {
      if (ntfManages(account) && !_earlyRemoving.contains(account.id)
          && _accountKey(account) == key) {
        return account;
      }
    }
    return null;
  }

  /// Stop sending and showing before DB removal, even during startup.
  static Future<void> beforeRemove(Account account) async {
    if (!ntfManages(account)) return;
    _earlyRemoving.add(account.id);
    final key = _accountKey(account);
    final manager = _instance;
    try {
      if (manager != null) {
        await manager.prepareRemoval(account);
      } else {
        await ZulipBinding.instance.ntfNative.remove(key);
      }
    } catch (_) {
      _failedCleanup.add(key);
    }
  }

  /// If the DB removal failed the account is still live; restore enrollment.
  static void removalFailed(Account account) {
    if (!ntfManages(account)) return;
    _earlyRemoving.remove(account.id);
    _failedCleanup.remove(_accountKey(account));
    _instance?._sync();
  }

  /// A failed native cleanup must not prevent logout or leave an orphan until
  /// restart. Retry only after DB removal, never against a surviving account.
  static void afterRemove(Account account) {
    if (!ntfManages(account)) return;
    final key = _accountKey(account);
    if (_failedCleanup.remove(key)) {
      unawaited(_retryCleanup(ZulipBinding.instance.ntfNative, key));
    }
  }

  static Future<void> _retryCleanup(NtfNative native, String key) async {
    try {
      await native.remove(key);
    } catch (_) {
      Timer(const Duration(minutes: 1), () { unawaited(_retryCleanup(native, key)); });
    }
  }

  /// Prepare the account for logout before the DB deletion finishes.
  Future<void> prepareRemoval(Account account) async {
    _removing.add(account.id);
    _tasks.remove(account.id)?.cancel();
    await _native.remove(_accountKey(account));
  }

  void _sync() {
    if (_closed || !_initialized) return;
    final accounts = _store.accounts.where(_manages).toList();
    final liveIds = accounts.map((a) => a.id).toSet();
    _removing.retainAll(liveIds);
    for (final id in _tasks.keys.toList()) {
      if (!liveIds.contains(id)) {
        final task = _tasks.remove(id)!;
        task.cancel();
        unawaited(_retryCleanup(_native, task.key));
      }
    }
    for (final account in accounts) {
      if (_removing.contains(account.id) || _tasks.containsKey(account.id)) continue;
      final task = _NtfAccountTask(_store, account, _deployment, _native);
      _tasks[account.id] = task;
      task.start();
    }
  }

  void close() {
    _closed = true;
    if (_initialized) _store.removeListener(_sync);
    unawaited(_lifecycle?.cancel());
    for (final task in _tasks.values) {
      task.cancel();
    }
    _tasks.clear();
  }
}

/// One per-account enrollment, using the existing authenticated Zulip APIs.
class _NtfAccountTask implements NtfEnrollmentPort {
  final GlobalStore store;
  final Account account;
  final NtfDeployment deployment;
  final NtfNative native;
  late final String key = _accountKey(account);
  late final NtfEnrollment _enrollment = NtfEnrollment(deployment, this,
    nowSeconds: () => ZulipBinding.instance.utcNow().millisecondsSinceEpoch ~/ 1000);
  late final DmNarrow _dm = DmNarrow.withUser(deployment.botId, selfUserId: account.userId);

  bool _closed = false;
  int _checks = 0;
  bool _inProgress = false;
  Timer? _timer;
  ApiConnection? _connection;

  _NtfAccountTask(this.store, this.account, this.deployment, this.native);

  void start() {
    if (_closed || _inProgress) return;
    _timer?.cancel();
    _inProgress = true;
    unawaited(_try());
  }

  Future<void> _try() async {
    final activated = await _enrollment.tryOnce();
    _inProgress = false;
    if (!_closed && !activated) {
      // Fast initial wait for the bot's three messages, then slow polling.
      final delay = ++_checks <= 6 ? const Duration(seconds: 5)
        : const Duration(minutes: 1);
      _timer = Timer(delay, start);
    }
  }

  void cancel() {
    if (_closed) return;
    _closed = true;
    _enrollment.cancel();
    _timer?.cancel();
    _connection?.close();
    _connection = null;
  }

  Future<T> _usingConnection<T>(Future<T> Function(ApiConnection) operation) async {
    final current = store.getAccount(account.id);
    if (_closed || current == null || !deployment.manages(current.realmUrl, current.userId)) {
      throw StateError('NTF account no longer eligible');
    }
    final connection = store.apiConnectionFromAccount(current);
    _connection = connection;
    try {
      return await operation(connection);
    } finally {
      if (_connection == connection) {
        _connection = null;
        connection.close();
      }
    }
  }

  @override
  Future<NtfRecord?> read() async {
    final value = await native.read(key);
    return value == null ? null : NtfRecord.decode(value);
  }

  @override
  Future<void> write(NtfRecord record) => native.write(key, record.encode());

  @override
  Future<void> activate() => native.activate(key);

  @override
  Future<void> request() => _usingConnection((connection) =>
    requestNtfEnrollment(connection, _dm));

  @override
  Future<String?> findTopic() => _usingConnection((connection) =>
    findNtfTopicInHistory(connection, _dm, deployment, account.userId,
      isCancelled: () => _closed));
}

/// Reuse the authenticated Zulip message routes; never resolve the bot by name.
Future<void> requestNtfEnrollment(ApiConnection connection, DmNarrow dm) async {
  await sendMessage(connection, destination: dm.destination,
    content: 'Подключить уведомления Custom Zulip')
    .timeout(const Duration(seconds: 30));
}

/// Search newest to oldest in the exact DM, using raw Markdown and retaining the
/// two-message overlap needed for a triple crossing a page boundary.
Future<String?> findNtfTopicInHistory(ApiConnection connection, DmNarrow dm,
    NtfDeployment deployment, int selfId, {required bool Function() isCancelled}) async {
  Anchor anchor = AnchorCode.newest;
  List<NtfBotMessage> overlap = [];
  while (!isCancelled()) {
    final result = await getMessages(connection, narrow: dm.apiEncode(),
      anchor: anchor, includeAnchor: anchor is! NumericAnchor,
      numBefore: 100, numAfter: 0, applyMarkdown: false,
      allowEmptyTopicName: true).timeout(const Duration(seconds: 30));
    if (isCancelled()) return null;
    final page = result.messages
      .where((m) => anchor is! NumericAnchor || m.id < anchor.messageId)
      .map((m) => NtfBotMessage(id: m.id, senderId: m.senderId,
        recipientIds: m is DmMessage ? m.allRecipientIds : const [],
        content: m.content)).toList()
      ..sort((a, b) => a.id.compareTo(b.id));
    final window = [...page, ...overlap];
    final topic = findNtfTopic(deployment, selfId, window);
    if (topic != null) return topic;
    if (result.foundOldest) return null;
    if (page.isEmpty) throw StateError('Incomplete NTF history');
    overlap = window.take(2).toList();
    anchor = NumericAnchor(page.first.id);
  }
  return null;
}
