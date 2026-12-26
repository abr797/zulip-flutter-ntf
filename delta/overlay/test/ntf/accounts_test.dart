import 'dart:async';
import 'dart:convert';

import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/widgets.dart' show AppLifecycleState;
import 'package:http/http.dart' as http;
import 'package:zulip/api/route/messages.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/ntf/accounts.dart';
import 'package:zulip/ntf/enrollment.dart';
import 'package:zulip/ntf/native.dart';

import '../model/binding.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;

const baseUrl = 'https://ntfy.example.invalid';
const topic = 'zulip_0123456789abcdefghijklmnopqrstuv';
final deployment = NtfDeployment.parse('https://zulip.example.invalid', '77', baseUrl)!;
final self = eg.user(userId: 42);
final bot = eg.user(userId: 77, isBot: true);
final dm = DmNarrow.withUser(bot.userId, selfUserId: self.userId);

class FakeNative implements NtfNative {
  final records = <String, String>{};
  final active = <String>{};
  final reads = <String>[];
  List<String> retained = [];
  Completer<void>? pruneGate;
  final pruneStarted = Completer<void>();
  bool failNextRemoval = false;
  int removeAttempts = 0;
  final changed = StreamController<void>.broadcast();

  @override
  Future<void> prune(List<String> keys) async {
    retained = keys;
    if (!pruneStarted.isCompleted) pruneStarted.complete();
    if (pruneGate != null) await pruneGate!.future;
    records.removeWhere((key, _) => !keys.contains(key));
  }

  @override
  Future<String?> read(String key) async {
    reads.add(key);
    return records[key];
  }

  @override
  Future<void> write(String key, String record) async { records[key] = record; }

  @override
  Future<void> activate(String key) async {
    active.add(key);
    changed.add(null);
  }

  @override
  Future<void> remove(String key) async {
    removeAttempts++;
    if (failNextRemoval) {
      failNextRemoval = false;
      throw StateError('synthetic cleanup failure');
    }
    active.remove(key);
    records.remove(key);
    changed.add(null);
  }

  Future<void> waitForActive(int count) async {
    if (active.length == count) return;
    await changed.stream.firstWhere((_) => active.length == count)
      .timeout(const Duration(seconds: 5));
  }
}

void main() {
  TestZulipBinding.ensureInitialized();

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

      expect(await findNtfTopicInHistory(connection, dm, deployment, self.userId,
        isCancelled: () => false), topic);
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
    final realm = Uri.parse(deployment.realmOrigin);
    final first = eg.account(id: 1, realmUrl: realm, user: self);
    final secondUser = eg.user(userId: 43);
    final second = eg.account(id: 2, realmUrl: realm, user: secondUser);
    final unrelated = eg.account(id: 3, user: self,
      realmUrl: Uri.parse('https://unrelated.invalid'));
    final store = eg.globalStore(accounts: [first, second, unrelated])
      ..useCachedApiConnections = true;
    final native = FakeNative();
    testBinding.debugNtfNative = native;
    addTearDown(testBinding.reset);
    final manager = NtfAccounts(store, deployment, native);
    addTearDown(() async {
      manager.close();
      store.dispose();
      await native.changed.close();
    });
    for (final (account, user) in [(first, self), (second, secondUser)]) {
      final connection = store.apiConnectionFromAccount(account) as FakeApiConnection;
      connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: [
        eg.dmMessage(id: 1, from: bot, to: [user], contentMarkdown: ntfInstructionSent),
        eg.dmMessage(id: 2, from: bot, to: [user], contentMarkdown: baseUrl),
        eg.dmMessage(id: 3, from: bot, to: [user], contentMarkdown: topic),
      ]).toJson());
    }
    final unrelatedConnection = store.apiConnectionFromAccount(unrelated) as FakeApiConnection;
    await manager.initialize();
    await native.waitForActive(2);
    expect(native.retained, hasLength(2));
    expect(native.records, hasLength(2));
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
    final secondKey = native.retained.last;

    // Normal store removal triggers the coordinator and only the departing key.
    await store.removeAccount(first.id);
    await native.waitForActive(1);
    expect(native.records.containsKey(firstKey), isFalse);
    expect(native.active, {secondKey});
    expect(store.getAccount(unrelated.id), isNotNull);
  });

  test('logout during native startup prune cannot start an account again', () async {
    final account = eg.account(id: 1, realmUrl: Uri.parse(deployment.realmOrigin), user: self);
    final store = eg.globalStore(accounts: [account]);
    final native = FakeNative()..pruneGate = Completer<void>();
    testBinding.debugNtfNative = native;
    addTearDown(testBinding.reset);
    final manager = NtfAccounts(store, deployment, native);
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

  test('actual startup/logout hooks retry failed native cleanup after DB removal',
    skip: !ntfConfigured, () async {
      final config = NtfDeployment.configured!;
      final account = eg.account(id: 1, realmUrl: Uri.parse(config.realmOrigin), user: self);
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
