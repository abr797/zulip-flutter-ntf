import 'dart:async';
import 'dart:convert';

import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/widgets.dart' show AppLifecycleState;
import 'package:http/http.dart' as http;
import 'package:zulip/api/route/messages.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/ntf/accounts.dart';
import 'package:zulip/ntf/enrollment.dart';
import 'package:zulip/model/push_device.dart';
import 'fake_native.dart';
import 'tap_test.dart' show scope;

import '../model/binding.dart';
import '../model/controlled_pin_storage.dart';
import '../model/test_store.dart';
import 'package:zulip/ntf/native.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;

const baseUrl = 'https://ntfy.example.invalid';
const topic = 'zulip_0123456789abcdefghijklmnopqrstuv';
const realmUrl = 'https://zulip.example.invalid';
final self = eg.user(userId: 42);
final bot = eg.user(userId: 77, isBot: true, botType: 1, fullName: 'ntfy4zulip');
final dm = DmNarrow.withUser(bot.userId, selfUserId: self.userId);


void main() {
  TestZulipBinding.ensureInitialized();

  test('discover the uniquely matching active Generic bot from authenticated directory', () {
    expect(resolveNtfBot([self, bot], self.userId, selfRole: UserRole.member), 77);
    expect(resolveNtfBot([self], self.userId, selfRole: UserRole.member), isNull);
    expect(() => resolveNtfBot([self, bot], self.userId, selfRole: UserRole.guest), throwsStateError);
    expect(resolveNtfBot([self, eg.user(fullName: 'ntfy4zulip')], self.userId, selfRole: UserRole.member), isNull);
    expect(resolveNtfBot([self, eg.user(fullName: 'ntfy4zulip', isBot: true,
      botType: 1, isActive: false)], self.userId, selfRole: UserRole.member), isNull);
    expect(resolveNtfBot([self, bot, eg.user(fullName: 'ntfy4zulip', isBot: true,
      botType: 1)], self.userId, selfRole: UserRole.member), isNull);
  });

  test('read exact bot DM as raw Markdown across pages without sending', () async {
    await FakeApiConnection.with_((connection) async {
      final instruction = eg.dmMessage(id: 1, from: bot, to: [self],
        contentMarkdown: ntfInstructionSent);
      final url = eg.dmMessage(id: 2, from: bot, to: [self],
        contentMarkdown: baseUrl);
      final token = eg.dmMessage(id: 3, from: bot, to: [self],
        contentMarkdown: topic);
      connection.prepare(json: eg.newestGetMessagesResult(
        foundOldest: false, messages: [url, token]).toJson());
      connection.prepare(json: eg.getMessagesResult(
        anchor: const NumericAnchor(2), foundNewest: false,
        foundOldest: true, messages: [instruction]).toJson());

      expect(await findNtfSubscriptionInHistory(connection, dm, bot.userId, self.userId,
        isCancelled: () => false), (baseUrl: baseUrl, topic: topic));
      final requests = connection.client.takeRequests();
      expect(requests, hasLength(2));
      for (final request in requests) {
        expect(request.method, 'GET');
        expect(request.url.path, '/api/v1/messages');
        expect(jsonDecode(request.url.queryParameters['narrow']!), [
          {'operator': 'dm', 'operand': [42, 77]},
        ]);
        expect(request.url.queryParameters['apply_markdown'], 'false');
      }
      expect(requests.first.url.queryParameters['anchor'], 'newest');
      expect(requests.last.url.queryParameters['anchor'], '2');
      expect(requests.last.url.queryParameters['include_anchor'], 'false');
    });
  });

  test('request is sent only to exact 1:1 bot conversation', () async {
    await FakeApiConnection.with_((connection) async {
      connection.prepare(json: SendMessageResult(id: 1).toJson());
      await requestNtfEnrollment(connection, dm);
      final request = connection.lastRequest as http.Request;
      expect(request.method, 'POST');
      expect(request.url.path, '/api/v1/messages');
      expect(request.bodyFields['type'], 'direct');
      expect(jsonDecode(request.bodyFields['to']!), [42, 77]);
      expect(request.bodyFields['content'], isNotEmpty);
    });
  });
  test('coordinator uses Zulip history for both accounts, isolates other realm and logout', () async {
    final realm = Uri.parse(realmUrl);
    final first = eg.account(id: 1, realmUrl: realm, user: self);
    final secondUser = eg.user(userId: 43);
    final second = eg.account(id: 2, realmUrl: Uri.parse('https://second.invalid'), user: secondUser);
    final secondBot = eg.user(userId: 88, isBot: true, botType: 1, fullName: 'ntfy4zulip');
    const secondBase = 'https://other-ntfy.invalid/prefix';
    final unrelated = eg.account(id: 3, user: self,
      realmUrl: Uri.parse('https://unrelated.invalid'));
    final store = eg.globalStore()..useCachedApiConnections = true;
    PushDeviceManager.debugAutoPause = true;
    addTearDown(() => PushDeviceManager.debugAutoPause = false);
    await store.add(first, eg.initialSnapshot(realmUsers: [self, bot]));
    await store.add(second, eg.initialSnapshot(realmUsers: [secondUser, secondBot]));
    await store.add(unrelated, eg.initialSnapshot(realmUsers: [self]));
    final native = FakeNative();
    testBinding.debugNtfNative = native;
    addTearDown(testBinding.reset);
    final manager = NtfAccounts(store, native);
    addTearDown(() async {
      manager.close();
      store.dispose();
      await native.changed.close();
    });
    for (final (account, user, replyBot, url) in [(first, self, bot, baseUrl), (second, secondUser, secondBot, secondBase)]) {
      final connection = store.apiConnectionFromAccount(account) as FakeApiConnection;
      connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: [
        eg.dmMessage(id: 1, from: replyBot, to: [user], contentMarkdown: ntfInstructionSent),
        eg.dmMessage(id: 2, from: replyBot, to: [user], contentMarkdown: url),
        eg.dmMessage(id: 3, from: replyBot, to: [user], contentMarkdown: topic),
      ]).toJson());
    }
    final unrelatedConnection = store.apiConnectionFromAccount(unrelated) as FakeApiConnection;
    await manager.initialize();
    await native.waitForActive(2);
    expect(native.retained, hasLength(3));
    expect(native.records, hasLength(2));
    final subscriptions = native.records.values.map(NtfRecord.decode);
    expect(subscriptions.map((r) => (r.botId, r.baseUrl)).toSet(),
      {(77, baseUrl), (88, secondBase)});
    expect(unrelatedConnection.client.requestHistory, isEmpty);
    expect(native.records.values.map(NtfRecord.decode).every((r) => r.topic == topic), isTrue);

    // Simulate Android stopping the service while the Flutter engine survives.
    // Coming back to the app restores the valid saved records without bot traffic.
    await Future<void>.delayed(Duration.zero);
    native.active.clear();
    testBinding.notifyAppLifecycleStateChanged(AppLifecycleState.resumed);
    await native.waitForActive(2);
    check(native.records.values.map(NtfRecord.decode).every((r) => r.topic == topic)).isTrue();
    final firstKey = native.retained.first;
    final secondKey = native.retained[1];

    // Normal store removal triggers the coordinator and only the departing key.
    await store.removeAccount(first.id);
    await native.waitForActive(1);
    expect(native.records.containsKey(firstKey), isFalse);
    expect(native.active, {secondKey});
    expect(store.getAccount(unrelated.id), isNotNull);
  });

  test('logout during native startup prune cannot start an account again', () async {
    final account = eg.account(id: 1, realmUrl: Uri.parse(realmUrl), user: self);
    final store = eg.globalStore(accounts: [account]);
    final native = FakeNative()..pruneGate = Completer<void>();
    testBinding.debugNtfNative = native;
    addTearDown(testBinding.reset);
    final manager = NtfAccounts(store, native);
    addTearDown(() async {
      manager.close();
      store.dispose();
      await native.changed.close();
    });
    final starting = manager.initialize();
    await manager.prepareRemoval(account);
    // DB still contains the account during startup completion.
    native.pruneGate!.complete();
    await starting;
    expect(native.reads, isEmpty);
    expect(native.active, isEmpty);
    await store.removeAccount(account.id);
    expect(native.records, isEmpty);
  });

  test('failed DB logout restores the original bot pin and cooldown, rejects late writes', () async {
    final account = eg.account(id: 1, realmUrl: Uri.parse(realmUrl), user: self);
    final native = FakeNative();
    testBinding.debugNtfNative = native;
    addTearDown(() async {
      NtfAccounts.debugReset();
      testBinding.reset();
      await native.changed.close();
    });
    final key = scope(account);
    final record = NtfRecord(botId: 77, baseUrl: baseUrl, topic: topic,
      managed: true, retryAt: 12345).encode();
    native.records[key] = record;
    native.active.add(key);
    await NtfAccounts.beforeRemove(account);
    expect(await native.ordinaryAllowed(key), isFalse);
    expect(native.active, isEmpty);
    await expectLater(native.write(key, NtfRecord(botId: 88, retryAt: 0).encode()), throwsStateError);
    await expectLater(native.activate(key), throwsStateError);
    expect(native.records[key], record);
    await NtfAccounts.removalFailed(account);
    expect(await native.read(key), record);
  });

  test('native credentials are erased while local pin deletion is still pending', () async {
    final account = eg.account(id: 1, realmUrl: Uri.parse(realmUrl), user: self);
    final deleting = Completer<void>();
    final gate = Completer<void>();
    final storage = ControlledPinStorage()..beforeDelete = () async {
      deleting.complete();
      await gate.future;
    };
    final store = TestGlobalStore(accounts: [], dmPinStorage: storage);
    testBinding.setGlobalStoreForTest(store);
    final native = FakeNative();
    testBinding.debugNtfNative = native;
    addTearDown(() async {
      if (!gate.isCompleted) gate.complete();
      testBinding.reset();
      await native.changed.close();
    });
    await store.add(account, eg.initialSnapshot());
    final key = scope(account);
    native.records[key] = 'synthetic encrypted record';
    final removal = store.removeAccount(account.id);
    await deleting.future.timeout(const Duration(seconds: 5));
    // Give native IPC completion a turn without releasing sidecar deletion.
    await Future<void>.delayed(Duration.zero);
    expect(store.getAccount(account.id), isNull);
    expect(native.records, isEmpty);
    gate.complete();
    await removal;
  });

  test('test notification checks current foreground route before native IPC', () async {
    final account = eg.account(id: 1, realmUrl: Uri.parse(realmUrl), user: self);
    final native = FakeNative();
    testBinding.debugNtfNative = native;
    addTearDown(() async {
      testBinding.reset();
      await native.changed.close();
    });
    await testBinding.globalStore.add(account, eg.initialSnapshot());
    native.records[scope(account)] = const NtfRecord(botId: 77, baseUrl: baseUrl,
      topic: topic, retryAt: 0, managed: true).encode();
    expect(await ntfTestNotification(account, canPost: () => false), NtfTestResult.unavailable);
    expect(await ntfTestNotification(account, canPost: () => true), NtfTestResult.submitted);
  });

  test('actual startup/logout hooks retry failed native cleanup after DB removal',
    () async {
      final account = eg.account(id: 1, realmUrl: Uri.parse(realmUrl), user: self);
      final store = testBinding.globalStore;
      await store.add(account, eg.initialSnapshot());
      final native = FakeNative()..pruneGate = Completer<void>();
      testBinding.debugNtfNative = native;
      addTearDown(() async {
        NtfAccounts.debugReset();
        testBinding.reset();
        await native.changed.close();
      });
      final starting = NtfAccounts.start();
      await native.pruneStarted.future.timeout(const Duration(seconds: 5));
      final key = native.retained.single;
      native.records[key] = 'synthetic encrypted record';
      native.active.add(key);
      native.failNextRemoval = true;
      await store.removeAccount(account.id);
      expect(store.getAccount(account.id), isNull);
      await native.waitForActive(0);
      expect(native.removeAttempts, 2);
      expect(native.records, isEmpty);
      native.pruneGate!.complete();
      await starting;
      expect(native.reads, isEmpty);
    });

}
