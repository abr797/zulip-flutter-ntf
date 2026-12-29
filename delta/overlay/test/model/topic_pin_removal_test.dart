import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/route/channels.dart';
import 'package:zulip/model/topic_pins.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import 'binding.dart';
import 'controlled_pin_storage.dart';
import 'test_store.dart';

void main() {
  TestZulipBinding.ensureInitialized();

  for (final failRead in [false, true]) {
    test('cold-cache deletion is confirmed and stays stale through ${failRead ? 'read' : 'write'} failure', () async {
      final channel = eg.subscription(eg.stream());
      final pin = TopicPin(channel.streamId, eg.t('Original topic'));
      final storage = ControlledPinStorage()
        ..failRead = failRead;
      final global = TestGlobalStore(accounts: [], topicPinStorage: storage);
      addTearDown(global.dispose);
      await global.add(eg.selfAccount, eg.initialSnapshot(
        streams: [channel], subscriptions: [channel]));
      final store = await global.perAccount(eg.selfAccount.id);
      final pins = store.topicPins;
      if (failRead) {
        storage.data[eg.selfAccount.id] = '[[${channel.streamId},"Original topic"]]';
        await pins.load();
        check(pins.loadFailed).isTrue();
      } else {
        await pins.load();
        await pins.setPinned(pin, true);
        storage.failWrite = true;
      }
      final deleted = eg.streamMessage(id: 10, stream: channel, topic: 'Original topic');
      check(store.topics.channelTopics(channel.streamId)).isNull();
      await store.handleEvent(eg.deleteMessageEvent([deleted]));
      final connection = store.connection as FakeApiConnection;
      connection.prepare(json: GetChannelTopicsResult(topics: []).toJson());
      await store.topics.getChannelTopics(channel.streamId);
      await pins.load();
      // Same name is re-created, but the prior reference is not active.
      await store.addMessage(eg.streamMessage(id: 20, stream: channel, topic: 'Original topic'));
      check(pins.isPinned(pin)).isFalse();
      storage.failRead = false;
      storage.failWrite = false;
      await pins.load();
      check(pins.items.single.stale).isTrue();
      check(pins.isPinned(pin)).isFalse();
      final restarted = GlobalTopicPins(storage);
      addTearDown(restarted.dispose);
      final restored = restarted.forAccount(eg.selfAccount.id);
      await restored.load();
      check(restored.items.single.stale).isTrue();
      await pins.setPinned(pin, true); // explicit repin, not automatic attachment
      check(pins.isPinned(pin)).isTrue();
    });
  }
  test('whole-topic move while reading pins fails never reattaches old name', () async {
    final channel = eg.subscription(eg.stream());
    final destination = eg.stream(inviteOnly: true);
    final storage = ControlledPinStorage()..failRead = true;
    storage.data[eg.selfAccount.id] = '[[${channel.streamId},"Source"]]';
    final global = TestGlobalStore(accounts: [], topicPinStorage: storage);
    addTearDown(global.dispose);
    await global.add(eg.selfAccount, eg.initialSnapshot(
      streams: [channel, destination], subscriptions: [channel]));
    final store = await global.perAccount(eg.selfAccount.id);
    final pins = store.topicPins;
    await pins.load();
    final old = eg.streamMessage(stream: channel, topic: 'Source');
    await store.handleEvent(eg.updateMessageEventMoveFrom(
      origMessages: [old], newStreamId: destination.streamId,
      newTopicStr: 'Destination', propagateMode: .changeAll));
    storage.failRead = false;
    await pins.load();
    check(pins.items.single.stale).isTrue();
    check(pins.isPinned(TopicPin(channel.streamId, eg.t('Source')))).isFalse();
  });
}
