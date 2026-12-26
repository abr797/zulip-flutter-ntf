// Disposable QA fixture export, using the exact upstream test constructors.
// No production accounts, network, or changes to the APK source.
import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/initial_snapshot.dart';
import 'package:zulip/api/route/account.dart';
import 'example_data.dart' as eg;

void main() {
  test('export loopback-only synthetic realm', () {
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
      unreadMsgs: eg.unreadMsgs(count: 2,
        channels: [eg.unreadChannelMsgs(topic: 'qa-topic', streamId: 42,
          unreadMessageIds: [201])],
        dms: [UnreadDmSnapshot(otherUserId: eg.otherUser.userId, unreadMessageIds: [202])]));
    final account = eg.selfAccount;
    File(Platform.environment['QA_FIXTURE_PATH']!).writeAsStringSync(jsonEncode({
      'settings': settings.toJson(),
      'register': snapshot.toJson(),
      'login': FetchApiKeyResult(apiKey: account.apiKey, email: account.email,
        userId: account.userId).toJson(),
      'channel': channelMessage.toJson(),
      'dm': dm.toJson(),
      'emoji': eg.serverEmojiDataPopular.toJson(),
    }));
  });
}
