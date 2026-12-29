import 'dart:io';

import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/model/dm_pins.dart';
import 'package:zulip/model/local_pins.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/model/topic_pins.dart';

void main() {
  test('topic pins persist with case-insensitive identity, per channel and account', () async {
    final directory = await Directory.systemTemp.createTemp('topic-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FilePinStorage('topic', directory: () async => directory);
    final original = GlobalTopicPins(storage);
    final pins = original.forAccount(10);
    await pins.load();
    final first = TopicPin(1, const TopicName('Planning'));
    final second = TopicPin(2, const TopicName('Planning'));
    final empty = TopicPin(1, const TopicName(''));
    await pins.setPinned(first, true);
    await pins.setPinned(second, true);
    await pins.setPinned(empty, true);
    await pins.setPinned(TopicPin(1, const TopicName('PLANNING')), true);
    check(pins.items).deepEquals([empty, second, first]);
    original.dispose();

    final restarted = GlobalTopicPins(storage);
    addTearDown(restarted.dispose);
    final restored = restarted.forAccount(10);
    final otherAccount = restarted.forAccount(11);
    await restored.load();
    await otherAccount.load();
    check(restored.items).deepEquals([empty, second, first]);
    check(otherAccount.items).isEmpty();

    await restored.move(first, second);
    check(restored.items).deepEquals([empty, second]);
    final renamed = TopicPin(1, const TopicName('New title'));
    await restored.move(empty, renamed);
    check(restored.items).deepEquals([renamed, second]);
    await restored.removeChannels([1]);
    check(restored.items).deepEquals([second]);
    await otherAccount.setPinned(first, true);
    await restarted.removeAccount(10);

    final afterLogout = GlobalTopicPins(storage);
    addTearDown(afterLogout.dispose);
    final removed = afterLogout.forAccount(10);
    final kept = afterLogout.forAccount(11);
    await removed.load();
    await kept.load();
    check(removed.items).isEmpty();
    check(kept.items).deepEquals([first]);
  });

  test('known stale pin persists, never transfers, and can be removed or explicitly repinned', () async {
    final directory = await Directory.systemTemp.createTemp('topic-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FilePinStorage('topic', directory: () async => directory);
    final firstStore = GlobalTopicPins(storage);
    final pin = TopicPin(1, const TopicName('Old topic'));
    final other = TopicPin(2, const TopicName('Moved'));
    final first = firstStore.forAccount(10);
    await first.load();
    await first.setPinned(pin, true);
    await first.markStale(pin);
    check(first.isPinned(pin)).isFalse();
    check(first.items.single.stale).isTrue();
    firstStore.dispose();

    final restarted = GlobalTopicPins(storage);
    addTearDown(restarted.dispose);
    final restored = restarted.forAccount(10);
    await restored.load();
    check(restored.items.single.stale).isTrue();
    await restored.move(pin, other);
    check(restored.isPinned(other)).isFalse();
    check(restored.items.single.stale).isTrue();
    await restored.setPinned(pin, true);
    check(restored.isPinned(pin)).isTrue();
    check(restored.items.single.stale).isFalse();
    await restored.markStale(pin);
    await restored.setPinned(pin, false);
    check(restored.items).isEmpty();
  });

  test('NAV-03 existing DM file and topic file coexist without migration or overwrite', () async {
    final directory = await Directory.systemTemp.createTemp('topic-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final dmFile = File('${directory.path}/pulse-dm-pins-10.json');
    await dmFile.writeAsString('[[1,2],[1,3,4]]');
    final dmStore = GlobalDmPins(FileDmPinStorage(directory: () async => directory));
    addTearDown(dmStore.dispose);
    final dm = dmStore.forAccount(10, selfUserId: 1);
    await dm.load();
    check(dm.items).deepEquals([
      DmNarrow.withUser(2, selfUserId: 1),
      DmNarrow.withOtherUsers([3,4], selfUserId: 1),
    ]);
    final topicStore = GlobalTopicPins(FilePinStorage('topic', directory: () async => directory));
    addTearDown(topicStore.dispose);
    final topics = topicStore.forAccount(10);
    await topics.load();
    await topics.setPinned(TopicPin(42, const TopicName('Important')), true);
    check(await dmFile.readAsString()).equals('[[1,2],[1,3,4]]');
    await topicStore.removeAccount(10);
    check(await dmFile.readAsString()).equals('[[1,2],[1,3,4]]');
  });
}
