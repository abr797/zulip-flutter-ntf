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
import '../notifications/android_display.dart';
import 'enrollment.dart';
import 'native.dart';

/// Every Android HTTPS account may discover the bot, but only the native
/// durable activation record makes it managed (including in a cold isolate).
bool get ntfEnabled => defaultTargetPlatform == TargetPlatform.android;

bool ntfEligible(Account account) => ntfEnabled
  && account.realmUrl.scheme == 'https' && account.userId > 0;

Future<bool> ntfManages(Account account) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) return false;
  try {
    return await ZulipBinding.instance.ntfNative.managed(_accountKey(account));
  } catch (_) {
    return false;
  }
}

/// Read just the current account's native status. No enrollment or network I/O.
Future<NtfStatus?> ntfStatus(Account account) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) return null;
  final status = await ZulipBinding.instance.ntfNative.status(_accountKey(account));
  return NtfAccounts._earlyRemoving.contains(account.id) ? null : status;
}

/// Read diagnostics only for this exact, still-live account lifetime.
Future<NtfDiagnostics?> ntfDiagnostics(Account account) async {
  if (!ntfEligible(account)) return null;
  final store = await ZulipBinding.instance.getGlobalStore();
  Future<bool> live() async => store.getAccount(account.id) != null
    && await store.accountExists(account.id)
    && !NtfAccounts._earlyRemoving.contains(account.id);
  if (!await live()) return null;
  final snapshot = await ZulipBinding.instance.ntfNative.diagnostics(_accountKey(account));
  return await live() ? snapshot : null;
}

/// Explicit user action only; the native host rechecks managed ownership
/// under its existing operation lock before posting a local notification.
Future<NtfTestResult> ntfTestNotification(Account account, {required bool Function() canPost}) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) {
    return NtfTestResult.unavailable;
  }
  final store = await ZulipBinding.instance.getGlobalStore();
  if (store.getAccount(account.id) == null || !await store.accountExists(account.id)
      || NtfAccounts._earlyRemoving.contains(account.id) || !canPost()) {
    return NtfTestResult.unavailable;
  }
  final result = await ZulipBinding.instance.ntfNative.testNotification(_accountKey(account));
  return NtfAccounts._earlyRemoving.contains(account.id) ? NtfTestResult.unavailable : result;
}

/// Explicit settings launch for a still-live account. Recheck the calling
/// route immediately before IPC; the host checks durable managed ownership.
Future<NtfSoundSettingsResult> ntfOpenSoundSettings(Account account, int priority,
    {required bool Function() canOpen}) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) {
    return NtfSoundSettingsResult.unavailable;
  }
  final store = await ZulipBinding.instance.getGlobalStore();
  if (store.getAccount(account.id) == null || !await store.accountExists(account.id)
      || NtfAccounts._earlyRemoving.contains(account.id) || !canOpen()) {
    return NtfSoundSettingsResult.unavailable;
  }
  final result = await ZulipBinding.instance.ntfNative.openSoundSettings(_accountKey(account), priority);
  return NtfAccounts._earlyRemoving.contains(account.id) || store.getAccount(account.id) == null
    ? NtfSoundSettingsResult.unavailable : result;
}

/// Verify the exact account lifetime on either side of local IPC.
Future<bool> _personalSoundScopeLive(Account account, GlobalStore store) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) return false;
  final current = store.getAccount(account.id);
  return current != null && _accountKey(current) == _accountKey(account)
    && await store.accountExists(account.id)
    && !NtfAccounts._earlyRemoving.contains(account.id)
    && store.getAccount(account.id) != null;
}

Future<List<NtfPersonalSound>?> ntfPersonalSounds(Account account) async {
  final store = await ZulipBinding.instance.getGlobalStore();
  if (!await _personalSoundScopeLive(account, store)) return null;
  final result = await ZulipBinding.instance.ntfNative.personalSounds(_accountKey(account));
  return await _personalSoundScopeLive(account, store) ? result : null;
}

Future<NtfPersonalSoundSettingsResult> ntfOpenPersonalSound(Account account, int channelId,
    {required bool Function() canOpen}) async {
  final store = await ZulipBinding.instance.getGlobalStore();
  if (!await _personalSoundScopeLive(account, store) || !canOpen()) {
    return NtfPersonalSoundSettingsResult.unavailable;
  }
  // Origin comes only from the authenticated account, never the push click.
  final result = await ZulipBinding.instance.ntfNative.openPersonalSound(
    _accountKey(account), account.realmUrl.origin, channelId);
  return await _personalSoundScopeLive(account, store)
    ? result : NtfPersonalSoundSettingsResult.unavailable;
}

Future<NtfTestResult> ntfTestPersonalSound(Account account, int channelId,
    {required bool Function() canPost}) async {
  final store = await ZulipBinding.instance.getGlobalStore();
  if (!await _personalSoundScopeLive(account, store) || !canPost()) return NtfTestResult.unavailable;
  final result = await ZulipBinding.instance.ntfNative.testPersonalSound(_accountKey(account), channelId);
  return await _personalSoundScopeLive(account, store) ? result : NtfTestResult.unavailable;
}

Future<bool> ntfDisablePersonalSound(Account account, int channelId,
    {required bool Function() canDisable}) async {
  final store = await ZulipBinding.instance.getGlobalStore();
  if (!await _personalSoundScopeLive(account, store) || !canDisable()) return false;
  final changed = await ZulipBinding.instance.ntfNative.disablePersonalSound(_accountKey(account), channelId);
  return changed && await _personalSoundScopeLive(account, store);
}

/// Reconcile known local channel access, without loading a store or contacting
/// Zulip. Called synchronously after a relevant model update, before UI actions.
Future<void> ntfRetainPersonalSounds(Account account, List<int> accessible) async {
  if (!ntfEligible(account) || NtfAccounts._earlyRemoving.contains(account.id)) return;
  try {
    await ZulipBinding.instance.ntfNative.retainPersonalSounds(_accountKey(account), accessible);
  } catch (_) {
    // The local model remains authoritative; never translate this into a new
    // enrollment or a network request. Reconcile again at the next snapshot.
  }
}

/// Recheck the exact local lifetime, not just the realm/user, after async
/// notification preparation. Logout can have started before its DB deletion.
Future<bool> ntfOrdinaryDisplayAllowed(Account account) async {
  final store = await ZulipBinding.instance.getGlobalStore();
  Future<bool> live() async => store.getAccount(account.id) != null
    && !NtfAccounts._earlyRemoving.contains(account.id) && await store.accountExists(account.id);
  try {
    if (!await live()) return false;
    if (ntfEligible(account)
        && !await ZulipBinding.instance.ntfNative.ordinaryAllowed(_accountKey(account))) {
      return false;
    }
    return await live();
  } catch (_) {
    // Never display for a lifetime whose existence cannot be confirmed.
    return false;
  }
}

/// The bot reply can arrive before discovery; redact on all Android accounts.
String ntfSafeDiagnostic(Object value, Uri realm) => ntfEnabled
  ? value.runtimeType.toString() : value.toString();

/// Only an active generic, non-system bot from the authenticated realm catalog.
/// Name is discovery, not proof of bridge ownership.
int? resolveNtfBot(Iterable<User> users, int selfId, {required UserRole selfRole}) {
  // Zulip's pinned permission model guarantees all-user access to members
  // and above. Never interpret a partial guest directory as an exhaustive list.
  if (selfRole == UserRole.unknown || !selfRole.isAtLeast(UserRole.member)) {
    throw StateError('NTF catalog completeness unknown');
  }
  // Zulip's generic bot type is 1.
  final matches = users.where((u) => u.fullName == 'ntfy4zulip'
    && u.isActive && u.isBot && !u.isSystemBot && u.botType == 1
    && u.userId > 0 && u.userId != selfId);
  return matches.length == 1 ? matches.single.userId : null;
}

/// Origin + self user ID scope, plus this local account's lifetime (AUTOINCREMENT).
/// A re-login after a failed deletion must not reuse orphaned ciphertext.
String _accountKey(Account account) => sha256.convert(utf8.encode(jsonEncode([
  account.realmUrl.origin, account.userId, account.id,
]))).toString();

/// Single coordinator in the main UI isolate, not FCM's background isolate.
/// All enrolled accounts remain subscribed irrespective of the selected chat.
class NtfAccounts {
  static NtfAccounts? _instance;
  static bool _starting = false;
  static final Set<int> _earlyRemoving = {};
  static final Map<int, Object> _restoring = {};

  final GlobalStore _store;
  final NtfNative _native;
  final Map<int, _NtfAccountTask> _tasks = {};
  final Set<int> _removing;
  bool _closed = false;
  bool _initialized = false;
  StreamSubscription<AppLifecycleState>? _lifecycle;

  NtfAccounts(this._store, this._native, {Set<int>? removing})
    : _removing = removing ?? {};

  @visibleForTesting
  static void debugReset() {
    assert(!_starting);
    _instance?.close();
    _instance = null;
    _earlyRemoving.clear();
    _restoring.clear();
  }

  static Future<void> start() async {
    if (!ntfEnabled || _starting || _instance != null) return;
    _starting = true;
    try {
      final store = await ZulipBinding.instance.getGlobalStore();
      final manager = NtfAccounts(store, ZulipBinding.instance.ntfNative, removing: _earlyRemoving);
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
      await _native.prune(_store.accounts.where(ntfEligible).map(_accountKey).toList());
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
  static Future<Account?> accountForTap(GlobalStore store, String key) async {
    for (final account in store.accounts.toList()) {
      if (_accountKey(account) == key && await ntfManages(account)
          && store.getAccount(account.id) != null && !_earlyRemoving.contains(account.id)) {
        return account;
      }
    }
    return null;
  }

  /// Stop sending and showing before DB removal, even during startup.
  static Future<void> beforeRemove(Account account) async {
    if (!ntfEligible(account)) return;
    _earlyRemoving.add(account.id);
    _restoring.remove(account.id);
    final key = _accountKey(account);
    final manager = _instance;
    try {
      if (manager != null) {
        await manager.prepareRemoval(account);
      } else {
        await ZulipBinding.instance.ntfNative.prepareRemove(key);
      }
    } catch (_) {
      // Final cleanup is attempted after DB deletion even if suspension failed.
    }
  }

  /// Keep the original pin/cooldown for a surviving account lifetime. Retry a
  /// failed native restoration only until a subsequent logout starts.
  static Future<void> removalFailed(Account account) async {
    if (!ntfEligible(account)) return;
    final token = Object();
    _restoring[account.id] = token;
    await _restore(account, token);
  }

  static Future<void> _restore(Account account, Object token) async {
    if (_restoring[account.id] != token) return;
    try {
      await ZulipBinding.instance.ntfNative.restore(_accountKey(account));
    } catch (_) {
      Timer(const Duration(minutes: 1), () { unawaited(_restore(account, token)); });
      return;
    }
    if (_restoring[account.id] != token) return;
    _restoring.remove(account.id);
    _earlyRemoving.remove(account.id);
    _instance?._removing.remove(account.id);
    _instance?._sync();
  }

  /// Erase secrets only once the DB deletion of the lifetime is confirmed.
  static Future<void> afterRemove(Account account) async {
    if (!ntfEligible(account)) return;
    await _retryCleanup(ZulipBinding.instance.ntfNative, _accountKey(account));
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
    await _native.prepareRemove(_accountKey(account));
  }

  void _sync() {
    if (_closed || !_initialized) return;
    final accounts = _store.accounts.where(ntfEligible).toList();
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
      final task = _NtfAccountTask(_store, account, _native);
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
  final NtfNative native;
  late final String key = _accountKey(account);
  late final NtfEnrollment _enrollment = NtfEnrollment(this,
    nowSeconds: () => ZulipBinding.instance.utcNow().millisecondsSinceEpoch ~/ 1000);

  bool _closed = false;
  int _checks = 0;
  bool _inProgress = false;
  Timer? _timer;

  _NtfAccountTask(this.store, this.account, this.native);

  void start() {
    if (_closed || _inProgress) return;
    _timer?.cancel();
    _inProgress = true;
    unawaited(_try());
  }

  Future<void> _try() async {
    final activated = await _enrollment.tryOnce();
    if (!_closed) unawaited(store.perAccountSync(account.id)?.pushDevices.refreshNtfPolicy());
    _inProgress = false;
    if (!_closed) {
      // Fast initial wait for the bot's three messages, then slow polling.
      final delay = !activated && ++_checks <= 6 ? const Duration(seconds: 5)
        : const Duration(minutes: 1);
      _timer = Timer(delay, start);
    }
  }

  void cancel() {
    if (_closed) return;
    _closed = true;
    _enrollment.cancel();
    _timer?.cancel();
  }

  Future<T> _usingConnection<T>(Future<T> Function(ApiConnection) operation) async {
    final current = store.getAccount(account.id);
    if (_closed || current == null || !ntfEligible(current)) {
      throw StateError('NTF account no longer eligible');
    }
    final perAccount = await store.perAccount(account.id).timeout(const Duration(seconds: 30));
    if (_closed) throw StateError('NTF account closed');
    // The per-account store owns the authenticated connection and closes it on logout.
    return await operation(perAccount.connection);
  }

  @override
  Future<NtfRecord?> read() async {
    final value = await native.read(key);
    return value == null ? null : NtfRecord.decode(value);
  }

  @override
  Future<void> write(NtfRecord record) => native.write(key, record.encode());

  @override
  Future<void> activate() async {
    final wasManaged = await native.managed(key);
    if (_closed) return;
    await native.activate(key);
    if (!_closed && !wasManaged) {
      await AndroidNotificationDisplayManager.removeNotificationsForAccount(
        account.realmUrl, account.userId);
    }
  }

  @override
  Future<void> invalidate() async {
    await native.invalidate(key);
  }

  @override
  Future<int?> discoverBot() async {
    if (_closed) throw StateError('NTF account closed');
    final users = await store.perAccount(account.id).timeout(const Duration(seconds: 30));
    if (_closed) throw StateError('NTF account closed');
    return resolveNtfBot(users.allUsers, account.userId, selfRole: users.selfUser.role);
  }

  DmNarrow _dm(int botId) => DmNarrow.withUser(botId, selfUserId: account.userId);

  @override
  Future<void> request(int botId) async {
    if (await discoverBot() != botId) return;
    await _usingConnection((connection) => requestNtfEnrollment(connection, _dm(botId)));
  }

  @override
  Future<NtfSubscription?> findSubscription(int botId) async {
    final result = await _usingConnection((connection) =>
      findNtfSubscriptionInHistory(connection, _dm(botId), botId, account.userId,
        isCancelled: () => _closed));
    if (_closed || await discoverBot() != botId) return null;
    return result;
  }
}

/// Reuse the authenticated Zulip message routes; the caller supplies the pinned numeric bot identity.
Future<void> requestNtfEnrollment(ApiConnection connection, DmNarrow dm) async {
  await sendMessage(connection, destination: dm.destination,
    content: 'Подключить уведомления pulse')
    .timeout(const Duration(seconds: 30));
}

/// Search newest to oldest in the exact DM, using raw Markdown and retaining the
/// two-message overlap needed for a triple crossing a page boundary.
Future<NtfSubscription?> findNtfSubscriptionInHistory(ApiConnection connection, DmNarrow dm,
    int botId, int selfId, {required bool Function() isCancelled}) async {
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
    final subscription = findNtfSubscription(botId, selfId, window);
    if (subscription != null) return subscription;
    if (result.foundOldest) return null;
    if (page.isEmpty) throw StateError('Incomplete NTF history');
    overlap = window.take(2).toList();
    anchor = NumericAnchor(page.first.id);
  }
  return null;
}
