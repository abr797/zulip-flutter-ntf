import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/events.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/api/route/channels.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import '../fake_async.dart';
import 'binding.dart';
import 'test_store.dart';

void main() {
  TestZulipBinding.ensureInitialized();

  test('group membership, channel permissions and self role invalidate topics on access changes', () => awaitFakeAsync((async) async {
    final self = eg.user(userId: eg.selfUser.userId, role: eg.selfUser.role);
    final group = eg.userGroup(members: [self.userId]);
    final channel = eg.stream(inviteOnly: true,
      canSubscribeGroup: GroupSettingValueNamed(group.id),
      canAddSubscribersGroup: eg.groupSetting());
    final id = channel.streamId;
    final store = eg.store(initialSnapshot: eg.initialSnapshot(
      streams: [channel], realmUserGroups: [group], realmUsers: [self]));
    final connection = store.connection as FakeApiConnection;
    final topics = store.topics;

    Future<void> fetch(String name) async {
      connection.prepare(json: GetChannelTopicsResult(topics: [
        eg.getChannelTopicsEntry(name: name),
      ]).toJson());
      final future = topics.getChannelTopics(id);
      async.elapse(Duration.zero);
      await future;
      check(topics.channelTopics(id)!.single.name).equals(eg.t(name));
    }

    check(store.selfHasContentAccess(store.streams[id]!)).isTrue();
    await fetch('before group change');
    await store.handleEvent(UserGroupRemoveMembersEvent(id: 1,
      groupId: group.id, userIds: [eg.selfUser.userId]));
    check(store.selfHasContentAccess(store.streams[id]!)).isFalse();
    check(topics.channelTopics(id)).isNull();
    await store.handleEvent(UserGroupAddMembersEvent(id: 2,
      groupId: group.id, userIds: [eg.selfUser.userId]));
    check(store.selfHasContentAccess(store.streams[id]!)).isTrue();
    check(topics.channelTopics(id)).isNull();
    await fetch('after group change');

    await store.updateChannel(id, ChannelPropertyName.canSubscribeGroup, eg.groupSetting());
    check(store.selfHasContentAccess(store.streams[id]!)).isFalse();
    check(topics.channelTopics(id)).isNull();
    await store.updateChannel(id, ChannelPropertyName.canSubscribeGroup, GroupSettingValueNamed(group.id));
    await fetch('after channel permission change');

    await store.handleEvent(RealmUserUpdateEvent(id: 3,
      userId: eg.selfUser.userId, role: UserRole.guest));
    check(store.selfHasContentAccess(store.streams[id]!)).isFalse();
    check(topics.channelTopics(id)).isNull();
    await store.handleEvent(RealmUserUpdateEvent(id: 4,
      userId: eg.selfUser.userId, role: eg.selfUser.role));
    check(store.selfHasContentAccess(store.streams[id]!)).isTrue();
    await fetch('after role change');
  }));

  test('subscription changes invalidate cache and supersede in-flight responses', () => awaitFakeAsync((async) async {
    final channel = eg.stream();
    final id = channel.streamId;
    final store = eg.store(initialSnapshot: eg.initialSnapshot(
      streams: [channel], subscriptions: [eg.subscription(channel)]));
    final connection = store.connection as FakeApiConnection;
    final topics = store.topics;

    void prepare(String name, {Duration delay = Duration.zero}) {
      connection.prepare(delay: delay,
        json: GetChannelTopicsResult(topics: [eg.getChannelTopicsEntry(name: name)]).toJson());
    }

    prepare('previous membership');
    final first = topics.getChannelTopics(id);
    async.elapse(Duration.zero);
    await first;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['previous membership']);
    await store.removeSubscription(id);
    check(topics.channelTopics(id)).isNull();
    await store.addSubscription(eg.subscription(channel));
    prepare('superseded response', delay: const Duration(seconds: 2));
    final old = topics.getChannelTopics(id);
    await store.removeSubscription(id);
    await store.addSubscription(eg.subscription(channel));
    prepare('current membership');
    final current = topics.getChannelTopics(id);
    async.elapse(Duration.zero);
    await current;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['current membership']);
    async.elapse(const Duration(seconds: 2));
    await old;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['current membership']);
  }));
}
