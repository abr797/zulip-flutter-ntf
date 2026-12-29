import '../api/model/model.dart';
import 'local_pins.dart';

/// Channel ID and Zulip's canonical, case-insensitive topic identity.
class TopicPin {
  const TopicPin(this.channelId, this.topic, {this.stale = false});

  final int channelId;
  final TopicName topic;
  /// A confirmed disappearance or move to an unavailable destination;
  /// never match a reused name.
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

  // Keep confirmed disappearance non-navigable even if the sidecar cannot
  // be read/written right now. The key is a reference, never message data.
  final _confirmedMissing = <TopicPin>{};
  bool get staleWriteFailed => _staleWriteFailed && _confirmedMissing.isNotEmpty;
  bool _staleWriteFailed = false;

  bool isStale(TopicPin pin) => pin.stale || _confirmedMissing.contains(pin);

  @override
  bool isPinned(TopicPin item) => items.any((pin) => pin == item && !isStale(pin));

  @override
  Future<void> setPinned(TopicPin item, bool pinned) async {
    await load();
    if (!pinned) {
      await super.setPinned(item, false);
    } else {
      await edit((items) => items.any((pin) => pin == item && !isStale(pin)) ? items : [
        TopicPin(item.channelId, item.topic), ...items.where((pin) => pin != item),
      ]);
    }
    if (_confirmedMissing.remove(item) && !closed) notifyListeners();
  }

  /// Record a confirmed disappearance before starting local I/O. Failed edits
  /// stay suppressed in this account lifetime and can be retried from Settings.
  Future<void> confirmMissing(Iterable<TopicPin> missing) async {
    if (closed) return;
    _confirmedMissing.addAll(missing.where((pin) =>
      !ready || items.any((existing) => existing == pin && !existing.stale)));
    if (_confirmedMissing.isNotEmpty) notifyListeners();
    await load();
  }

  Future<void> markStale(TopicPin item) => confirmMissing([item]);

  @override
  Future<void> load() async {
    await super.load();
    if (!ready || closed || _confirmedMissing.isEmpty) return;
    // Serialize with explicit pin edits; suppress only existing references.
    final pending = Set<TopicPin>.of(_confirmedMissing);
    final observed = items.where(pending.contains).toList();
    try {
      await edit((items) => [
        for (final pin in items)
          if (observed.any((old) => identical(old, pin)) && _confirmedMissing.contains(pin))
            TopicPin(pin.channelId, pin.topic, stale: true)
          else pin,
      ]);
      if (closed) return;
      _confirmedMissing.removeAll(pending);
      _staleWriteFailed = false;
      notifyListeners();
    } catch (_) {
      // Do not lose evidence on a storage failure; no active match is shown.
      if (!closed) {
        _staleWriteFailed = true;
        notifyListeners();
      }
    }
  }

  /// Only a whole-topic move/rename gives an unambiguous new identity.
  /// Preserve order; if both sides were pinned, keep one at the earlier slot.
  Future<void> move(TopicPin from, TopicPin to) async {
    bool moved = false;
    await edit((items) {
      if (!items.any((pin) => pin == from && !isStale(pin)) || from == to) return items;
      moved = true;
      return <TopicPin>{
        for (final item in items)
          if (!(item == to && isStale(item))) item == from ? to : item,
      }.toList();
    });
    if (moved && _confirmedMissing.remove(to) && !closed) notifyListeners();
  }

  /// A confirmed channel deletion makes any pins in it meaningless.
  Future<void> removeChannels(Iterable<int> ids) => edit((items) =>
    items.where((pin) => !ids.contains(pin.channelId)).toList());
}
