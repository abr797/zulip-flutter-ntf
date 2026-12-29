import 'dart:io';

import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/model/local_pins.dart';
import 'package:zulip/model/message_pins.dart';
import 'package:zulip/model/narrow.dart';

void main() {
  test('ten per conversation, newest pin first, repeated pin is a no-op, survives restart and logout isolates', () async {
    final directory = await Directory.systemTemp.createTemp('message-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FilePinStorage('message', directory: () async => directory);
    final original = GlobalMessagePins(storage);
    final pins = original.forAccount(10, selfUserId: 1);
    final foreign = original.forAccount(20, selfUserId: 1);
    await pins.load();
    await foreign.load();
    final dm = DmNarrow.withUser(2, selfUserId: 1);
    final group = DmNarrow.withOtherUsers([2, 3], selfUserId: 1);
    final topic = TopicNarrow(42, const TopicName('Planning'));
    final topicMixedCase = TopicNarrow(42, const TopicName('PLANNING'), with_: 5);
    // IDs deliberately not in send order.
    final values = [20, 10, 30, 40, 50, 60, 70, 80, 90, 100, 1];
    for (final id in values) {
      await pins.setPinned(MessagePin(dm, id), true);
    }
    await pins.setPinned(MessagePin(dm, 10), true);
    check(pins.forNarrow(dm).map((p) => p.messageId)).deepEquals(
      [1, 100, 90, 80, 70, 60, 50, 40, 30, 10]);
    await pins.setPinned(MessagePin(group, 999), true);
    await pins.setPinned(MessagePin(topic, 101), true);
    await pins.setPinned(MessagePin(topicMixedCase, 102), true);
    await pins.setPinned(MessagePin(topicMixedCase, 101), true);
    check(pins.forNarrow(topic).map((p) => p.messageId)).deepEquals([102, 101]);
    check(pins.forNarrow(group).map((p) => p.messageId)).deepEquals([999]);
    check(foreign.items).isEmpty();
    await foreign.setPinned(MessagePin(dm, 20), true);
    original.dispose();

    final restarted = GlobalMessagePins(storage);
    addTearDown(restarted.dispose);
    final restored = restarted.forAccount(10, selfUserId: 1);
    final otherAccount = restarted.forAccount(20, selfUserId: 1);
    await restored.load();
    await otherAccount.load();
    check(restored.forNarrow(dm).map((p) => p.messageId)).deepEquals(
      [1, 100, 90, 80, 70, 60, 50, 40, 30, 10]);
    await restored.setPinned(MessagePin(dm, 1), false);
    check(restored.forNarrow(dm).first.messageId).equals(100);
    await restarted.removeAccount(10);
    final afterLogout = GlobalMessagePins(storage);
    addTearDown(afterLogout.dispose);
    final removed = afterLogout.forAccount(10, selfUserId: 1);
    final kept = afterLogout.forAccount(20, selfUserId: 1);
    await removed.load();
    await kept.load();
    check(removed.items).isEmpty();
    check(kept.forNarrow(dm).map((p) => p.messageId)).deepEquals([20]);
  });

  test('failed preview is scoped to store and access revision; explicit re-pin retries', () async {
    final directory = await Directory.systemTemp.createTemp('message-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final registry = GlobalMessagePins(FilePinStorage('message', directory: () async => directory));
    addTearDown(registry.dispose);
    final pins = registry.forAccount(10, selfUserId: 1);
    await pins.load();
    final pin = MessagePin(TopicNarrow(42, const TopicName('Old topic')), 1);
    await pins.setPinned(pin, true);
    final epoch = Object();
    final revisionBefore = pins.revisionFor(1);
    pins.markPreviewUnavailable(1, epoch, 0);
    check(pins.previewUnavailable(1, epoch, 0)).isTrue();
    check(pins.previewUnavailable(1, Object(), 0)).isFalse();
    check(pins.previewUnavailable(1, epoch, 1)).isFalse();
    check(pins.revisionFor(1)).isGreaterThan(revisionBefore);
    await pins.setPinned(pin, false);
    final replacement = MessagePin(TopicNarrow(43, const TopicName('New topic')), 1);
    await pins.setPinned(replacement, true);
    check(pins.previewUnavailable(1, epoch, 0)).isFalse();
    check(pins.items).deepEquals([replacement]);
  });

  test('confirmed message move transfers only the addressed IDs and preserves pin order and cap', () async {
    final directory = await Directory.systemTemp.createTemp('message-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final registry = GlobalMessagePins(FilePinStorage('message', directory: () async => directory));
    addTearDown(registry.dispose);
    final pins = registry.forAccount(10, selfUserId: 1);
    await pins.load();
    final source = TopicNarrow(42, const TopicName('Old topic'));
    final destination = TopicNarrow(43, const TopicName('New topic'));
    await pins.setPinned(MessagePin(source, 1), true);
    await pins.setPinned(MessagePin(source, 2), true);
    for (var id = 10; id < 20; id++) {
      await pins.setPinned(MessagePin(destination, id), true);
    }
    await pins.setPinned(MessagePin(source, 3), true);
    await pins.moveMessages([2, 3], destination);
    check(pins.forNarrow(source).map((p) => p.messageId)).deepEquals([1]);
    check(pins.forNarrow(destination).map((p) => p.messageId)).deepEquals(
      [3, 19, 18, 17, 16, 15, 14, 13, 12, 11]);
  });
}
