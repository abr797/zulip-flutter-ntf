// Disposable QA fixture export, using the exact upstream test constructors.
// No production accounts, network, or changes to the APK source.
import 'dart:convert';
import 'dart:io';
import 'package:drift/drift.dart' show Value;
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/initial_snapshot.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/api/route/events.dart';
import 'api/fake_api.dart';
import 'package:zulip/api/route/account.dart';
import 'package:zulip/widgets/home.dart';
import 'package:zulip/widgets/inbox.dart';
import 'model/binding.dart';
import 'widgets/test_app.dart';
import 'example_data.dart' as eg;

void main() {
  TestZulipBinding.ensureInitialized();
  test('export and validate loopback-only synthetic API wire format', () async {
    final realm = Uri.parse('http://127.0.0.1:18765');
    final channel = eg.stream(streamId: 42, name: 'qa-channel', firstMessageId: 201);
    final channelMessage = eg.streamMessage(id: 201, sender: eg.otherUser,
      stream: channel, topic: 'qa-topic', content: '<p>QA channel marker</p>');
    final dm = eg.dmMessage(id: 202, from: eg.otherUser, to: [eg.selfUser],
      content: '<p>QA DM marker</p>');
    final settings = eg.serverSettings(realmUrl: realm, realmName: 'QA Only',
      realmIcon: realm.resolve('/static/icon.png'), pushNotificationsEnabled: false);
    final snapshot = eg.initialSnapshot(realmName: 'QA Only',
      realmIconUrl: realm.resolve('/static/icon.png'),
      serverEmojiDataUrl: realm.resolve('/static/emoji.json'),
      realmPresenceDisabled: true,
      realmUsers: [eg.selfUser, eg.otherUser], streams: [channel],
      subscriptions: [eg.subscription(channel)],
      // Inbox lists unread DMs by iterating the recent-conversations model,
      // not unread_msgs alone. Populate both as a real register response does.
      recentPrivateConversations: [RecentDmConversation(
        userIds: [eg.otherUser.userId], maxMessageId: dm.id)],
      unreadMsgs: eg.unreadMsgs(count: 2,
        channels: [eg.unreadChannelMsgs(topic: 'qa-topic', streamId: 42,
          unreadMessageIds: [201])],
        dms: [UnreadDmSnapshot(otherUserId: eg.otherUser.userId, unreadMessageIds: [202])]));
    // toJson() is a model serializer, not a fully symmetric server fixture.
    // Subscription.fromJson._readColor expects the Zulip API's #rrggbb string,
    // while Subscription.toJson writes the internal ARGB integer.
    final register = jsonDecode(jsonEncode(snapshot.toJson())) as Map<String, dynamic>;
    for (final item in register['subscriptions'] as List<dynamic>) {
      final sub = item as Map<String, dynamic>;
      final color = sub['color'] as int;
      sub['color'] = '#${(color & 0xffffff).toRadixString(16).padLeft(6, '0')}';
    }
    final parsed = InitialSnapshot.fromJson(register);
    expect(parsed.subscriptions.single.color, snapshot.subscriptions.single.color);
    expect(parsed.unreadMsgs.count, 2);
    expect(parsed.recentPrivateConversations.single.userIds, [eg.otherUser.userId]);
    expect(parsed.recentPrivateConversations.single.maxMessageId, dm.id);
    expect(parsed.realmUsers.map((u) => u.userId), contains(eg.selfUser.userId));
    // Exercise the real pinned API response parser before any APK build.
    await FakeApiConnection.with_((connection) async {
      connection.prepare(json: {'result': 'success', 'msg': '', ...register});
      final response = await registerQueue(connection, idleQueueTimeout: .mobile);
      expect(response.subscriptions.single.color, snapshot.subscriptions.single.color);
      expect(response.unreadMsgs.count, 2);
    });
    final channelWire = jsonDecode(jsonEncode(channelMessage.toJson())) as Map<String, dynamic>;
    final dmWire = jsonDecode(jsonEncode(dm.toJson())) as Map<String, dynamic>;
    expect(Message.fromJson(channelWire).id, 201);
    expect(Message.fromJson(dmWire).id, 202);
    final account = eg.selfAccount;
    File(Platform.environment['QA_FIXTURE_PATH']!).writeAsStringSync(jsonEncode({
      'settings': settings.toJson(),
      'register': register,
      'login': FetchApiKeyResult(apiKey: account.apiKey, email: account.email,
        userId: account.userId).toJson(),
      'channel': channelWire,
      'dm': dmWire,
      'emoji': eg.serverEmojiDataPopular.toJson(),
    }));
  });

  testWidgets('raw register payload exposes channel and recent DM in Inbox', (tester) async {
    addTearDown(testBinding.reset);
    final fixture = jsonDecode(File(Platform.environment['QA_FIXTURE_PATH']!).readAsStringSync())
      as Map<String, dynamic>;
    final parsed = InitialSnapshot.fromJson(fixture['register'] as Map<String, dynamic>);
    // Match the persisted realm metadata populated by the real login flow.
    // PerAccountStore.fromInitialSnapshot enforces this invariant.
    final account = eg.selfAccount.copyWith(
      realmUrl: Uri.parse('http://127.0.0.1:18765'),
      realmName: Value(parsed.realmName),
      realmIcon: Value(parsed.realmIconUrl));
    // Regression for run 7: require the actual pinned Inbox to expose both
    // rows from the exact parsed register payload, before building the APK.
    await testBinding.globalStore.add(account, parsed);
    await tester.pumpWidget(TestZulipApp(accountId: account.id, child: const HomePage()));
    await tester.pumpAndSettle();
    expect(find.text('qa-topic'), findsOneWidget);
    expect(find.ancestor(of: find.textContaining(eg.otherUser.fullName),
      matching: find.byType(InboxDmItem)), findsOneWidget);
  });
}
