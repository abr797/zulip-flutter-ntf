// QA-only synthetic account snapshots and messages, exported from pinned constructors.
import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/initial_snapshot.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/api/route/account.dart';
import 'example_data.dart' as eg;

void main() {
  test('export two managed synthetic accounts', () {
    final personalSounds = Platform.environment['QA_PERSONAL_SOUND_FIXTURE'] == '1';
    final first = eg.user(userId: 101, deliveryEmail: 'qa-first@example.invalid', fullName: 'QA First');
    final second = eg.user(userId: 102, deliveryEmail: 'qa-second@example.invalid', fullName: 'QA Second');
    final other = eg.user(userId: 103, deliveryEmail: 'qa-other@example.invalid', fullName: 'QA Sender');
    final channel = eg.stream(streamId: 42, name: 'qa-channel', firstMessageId: 201,
      canSendMessageGroup: eg.groupSetting(members: [first.userId, second.userId]));
    final channels = [
      channel,
      if (personalSounds)
        eg.stream(streamId: 43, name: 'qa-projects', firstMessageId: 201,
          canSendMessageGroup: eg.groupSetting(members: [first.userId, second.userId])),
      if (personalSounds)
        eg.stream(streamId: 44, name: 'qa-unconfigured', firstMessageId: 201,
          canSendMessageGroup: eg.groupSetting(members: [first.userId, second.userId])),
      if (personalSounds)
        for (var channelId = 45; channelId <= 53; channelId++)
          eg.stream(streamId: channelId, name: 'qa-zz-$channelId', firstMessageId: 201,
            inviteOnly: channelId == 45, historyPublicToSubscribers: channelId != 45,
            canAddSubscribersGroup: channelId == 45 ? eg.groupSetting() : null,
            canSubscribeGroup: channelId == 45 ? eg.groupSetting() : null,
            canSendMessageGroup: eg.groupSetting(members: [first.userId, second.userId])),
    ];
    final accounts = [first, second].map((self) {
      final realm = Uri.parse(self.userId == 101 ? 'https://127.0.0.1:18765' : 'https://127.0.0.1:18768');
      final bot = eg.user(userId: self.userId == 101 ? 77 : 88,
        deliveryEmail: 'qa-bot@example.invalid', fullName: 'ntfy4zulip', isBot: true, botType: 1);
      final settings = eg.serverSettings(realmUrl: realm, realmName: 'QA Managed',
        realmIcon: realm.resolve('/static/icon.png'), pushNotificationsEnabled: false);
      final account = eg.account(user: self, realmUrl: realm, apiKey: 'synthetic-api-${self.userId}');
      final id = self.userId * 100;
      final channelMessage = eg.streamMessage(id: id + 1, sender: other,
        stream: channel, topic: 'qa-topic', content: '<p>QA channel ${self.userId}</p>');
      final dm = eg.dmMessage(id: id + 2, from: other, to: [self],
        content: '<p>QA DM ${self.userId}</p>');
      final group = eg.dmMessage(id: id + 3, from: other, to: [first, second],
        content: '<p>QA group ${self.userId}</p>');
      final unicodeTopic = eg.streamMessage(id: id + 4, sender: other,
        stream: channel, topic: 'Темa QA', content: '<p>QA Unicode ${self.userId}</p>');
      final emptyTopic = eg.streamMessage(id: id + 5, sender: other,
        stream: channel, topic: '', content: '<p>QA empty ${self.userId}</p>');
      final botReply = eg.dmMessage(id: id + 80, from: bot, to: [self], content: '<p>placeholder</p>');
      final botRequest = eg.dmMessage(id: id + 79, from: self, to: [bot], content: '<p>placeholder</p>');
      final snapshot = eg.initialSnapshot(queueId: 'qa-${self.userId}', realmName: 'QA Managed',
        realmIconUrl: realm.resolve('/static/icon.png'),
        serverEmojiDataUrl: realm.resolve('/static/emoji.json'),
        realmPresenceDisabled: true, realmUsers: [first, second, bot, other],
        streams: channels, subscriptions: [for (final item in channels) eg.subscription(item)],
        recentPrivateConversations: [RecentDmConversation(
          userIds: [other.userId], maxMessageId: dm.id),
          RecentDmConversation(userIds: [if (self.userId == 101) second.userId else first.userId, other.userId],
            maxMessageId: group.id)],
        unreadMsgs: eg.unreadMsgs(count: 2,
          channels: [eg.unreadChannelMsgs(topic: 'qa-topic', streamId: 42,
            unreadMessageIds: [id + 1])],
          dms: [UnreadDmSnapshot(otherUserId: other.userId, unreadMessageIds: [id + 2])]));
      final register = jsonDecode(jsonEncode(snapshot.toJson())) as Map<String, dynamic>;
      for (final item in register['subscriptions'] as List<dynamic>) {
        final sub = item as Map<String, dynamic>;
        final color = sub['color'] as int;
        sub['color'] = '#${(color & 0xffffff).toRadixString(16).padLeft(6, '0')}';
      }
      final parsed = InitialSnapshot.fromJson(register);
      expect(parsed.subscriptions.map((s) => s.streamId), unorderedEquals(channels.map((s) => s.streamId)));
      expect(parsed.streams.map((s) => s.streamId), unorderedEquals(channels.map((s) => s.streamId)));
      // Explicitly assert both synthetic identities may post in each channel.
      // eg.stream otherwise defaults to the unrelated eg.selfUser fixture.
      for (final sub in parsed.subscriptions) {
        final expected = snapshot.subscriptions.singleWhere((s) => s.streamId == sub.streamId);
        final stream = parsed.streams.singleWhere((s) => s.streamId == sub.streamId);
        expect(sub.color, expected.color);
        final posting = sub.canSendMessageGroup as GroupSettingValueNameless;
        expect(posting.directMembers, unorderedEquals([first.userId, second.userId]));
        expect(posting.directSubgroups, isEmpty);
        expect(stream.canSendMessageGroup!.toJson(), posting.toJson());
        if (sub.streamId == 45) {
          expect(sub.inviteOnly, isTrue);
          expect(stream.inviteOnly, isTrue);
          expect(sub.isWebPublic, isFalse);
          expect(sub.historyPublicToSubscribers, isFalse);
          for (final group in [sub.canAddSubscribersGroup, sub.canSubscribeGroup,
              stream.canAddSubscribersGroup, stream.canSubscribeGroup]) {
            final empty = group as GroupSettingValueNameless;
            expect(empty.directMembers, isEmpty);
            expect(empty.directSubgroups, isEmpty);
          }
        }
      }
      expect(parsed.recentPrivateConversations.first.userIds, [other.userId]);
      expect(parsed.recentPrivateConversations.first.maxMessageId, dm.id);
      expect(parsed.recentPrivateConversations.last.maxMessageId, group.id);
      expect(parsed.unreadMsgs.count, 2);
      // The mixed channel/DM list otherwise infers Object in pinned Dart.
      final messages = <Message>[channelMessage, dm, group, unicodeTopic, emptyTopic,
        eg.streamMessage(id: id + 11, sender: other, stream: channel, topic: 'qa-topic', content: '<p>QA neighbor channel</p>'),
        eg.dmMessage(id: id + 12, from: other, to: [self], content: '<p>QA neighbor DM</p>'),
        eg.dmMessage(id: id + 13, from: other, to: [first, second], content: '<p>QA neighbor group</p>'),
        eg.streamMessage(id: id + 14, sender: other, stream: channel, topic: 'Темa QA', content: '<p>QA neighbor Unicode</p>'),
        eg.streamMessage(id: id + 15, sender: other, stream: channel, topic: '', content: '<p>QA neighbor empty</p>')];
      if (personalSounds) {
        // All nineteen exact numeric anchors are independent of legacy message IDs.
        final cases = [(21, 0), (22, 1), (23, 2), (24, 0), (25, 1),
          (26, 2), (27, 2), (28, 2), (29, 2),
          for (var index = 3; index <= 11; index++) (index + 27, index), (39, 3)];
        for (final (offset, index) in cases) {
          final message = eg.streamMessage(id: id + offset, sender: other,
            stream: channels[index], topic: 'qa-sounds', content: '<p>QA personal fixture ${self.userId} $offset</p>');
          final wire = jsonDecode(jsonEncode(message.toJson())) as Map<String, dynamic>;
          expect(wire['stream_id'], channels[index].streamId);
          expect(wire['display_recipient'], channels[index].name);
          expect(wire['subject'], 'qa-sounds');
          expect(Message.fromJson(wire).id, id + offset);
          messages.add(message);
        }
        expect(messages.map((m) => m.id).toSet().length, messages.length);
      }
      for (final m in <Message>[...messages, botReply, botRequest]) {
        final wire = jsonDecode(jsonEncode(m.toJson())) as Map<String, dynamic>;
        expect(Message.fromJson(wire).id, m.id);
      }
      return {if (personalSounds) 'personal_sounds': true,
        'realm': realm.toString(), 'bot_id': bot.userId, 'settings': settings.toJson(), 'login': FetchApiKeyResult(apiKey: account.apiKey, email: account.email,
          userId: account.userId).toJson(), 'register': register,
        'messages': messages.map((m) => m.toJson()).toList(),
        'bot_reply': botReply.toJson(), 'bot_request': botRequest.toJson()};
    }).toList();
    File(Platform.environment['QA_MANAGED_FIXTURE_PATH']!).writeAsStringSync(jsonEncode({
      'accounts': accounts,
      'emoji': eg.serverEmojiDataPopular.toJson(),
    }));
  });
}
