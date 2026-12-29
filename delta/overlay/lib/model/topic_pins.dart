import '../api/model/model.dart';
import 'local_pins.dart';

/// Channel ID and Zulip's canonical, case-insensitive topic identity.
class TopicPin {
  const TopicPin(this.channelId, this.topic, {this.stale = false});

  final int channelId;
  final TopicName topic;
  /// A confirmed move to an unavailable destination; never match a reused name.
  final bool stale;

  @override
  bool operator ==(Object other) => other is TopicPin
    && other.channelId == channelId && topic.isSameAs(other.topic);

  @override
  int get hashCode => Object.hash(channelId, topic.canonicalize());
}

class GlobalTopicPins extends AccountPinRegistry<TopicPins> {
  GlobalTopicPins(super.storage);

  TopicPins forAccount(int accountId) =>
    getOrCreate(accountId, () => TopicPins(storage, accountId: accountId));
}

class TopicPins extends LocalPins<TopicPin> {
  TopicPins(super.storage, {required super.accountId});

  @override
  TopicPin decode(Object? entry) {
    if (entry case [int id, String name] when id > 0) {
      return TopicPin(id, TopicName(name));
    }
    if (entry case [int id, String name, true] when id > 0) {
      return TopicPin(id, TopicName(name), stale: true);
    }
    throw const FormatException('Invalid topic pin');
  }

  @override
  Object encode(TopicPin entry) {
    if (entry.channelId <= 0) throw ArgumentError('Invalid topic pin channel');
    return [entry.channelId, entry.topic.apiName, if (entry.stale) true];
  }

  @override
  bool sameItems(List<TopicPin> a, List<TopicPin> b) => super.sameItems(a, b)
    && Iterable<int>.generate(a.length).every((i) => a[i].stale == b[i].stale);

  @override
  bool isPinned(TopicPin item) => items.any((pin) => pin == item && !pin.stale);

  @override
  Future<void> setPinned(TopicPin item, bool pinned) {
    if (!pinned) return super.setPinned(item, false);
    return edit((items) => items.any((pin) => pin == item && !pin.stale) ? items : [
      TopicPin(item.channelId, item.topic), ...items.where((pin) => pin != item),
    ]);
  }

  Future<void> markStale(TopicPin item) => edit((items) => [
    for (final pin in items)
      if (pin == item) TopicPin(pin.channelId, pin.topic, stale: true) else pin,
  ]);

  /// Only a whole-topic move/rename gives an unambiguous new identity.
  /// Preserve order; if both sides were pinned, keep one at the earlier slot.
  Future<void> move(TopicPin from, TopicPin to) => edit((items) {
    if (!items.any((pin) => pin == from && !pin.stale) || from == to) return items;
    return <TopicPin>{
      for (final item in items)
        if (!(item == to && item.stale)) item == from ? to : item,
    }.toList();
  });

  /// A confirmed channel deletion makes any pins in it meaningless.
  Future<void> removeChannels(Iterable<int> ids) => edit((items) =>
    items.where((pin) => !ids.contains(pin.channelId)).toList());
}
