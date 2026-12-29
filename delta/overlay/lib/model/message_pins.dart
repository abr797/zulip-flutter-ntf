import 'package:flutter/foundation.dart';

import '../api/model/model.dart';
import 'local_pins.dart';
import 'narrow.dart';

/// Conversation identity, independent of topic spelling or a with: anchor.
SendableNarrow messagePinNarrow(SendableNarrow narrow) => switch (narrow) {
  TopicNarrow(:final channelId, :final topic) =>
    TopicNarrow(channelId, TopicName(topic.canonicalize())),
  DmNarrow() => narrow,
};

/// A local reference only; never persist message content.
class MessagePin {
  MessagePin(SendableNarrow narrow, this.messageId)
    : narrow = messagePinNarrow(narrow);

  final SendableNarrow narrow;
  final int messageId;

  @override
  bool operator ==(Object other) => other is MessagePin
    && other.messageId == messageId && other.narrow == narrow;

  @override
  int get hashCode => Object.hash(narrow, messageId);
}

class GlobalMessagePins extends AccountPinRegistry<MessagePins> {
  GlobalMessagePins(super.storage);

  MessagePins forAccount(int accountId, {required int selfUserId}) =>
    getOrCreate(accountId, () => MessagePins(storage,
      accountId: accountId, selfUserId: selfUserId));
}

class MessagePins extends LocalPins<MessagePin> {
  MessagePins(super.storage, {required super.accountId, required this.selfUserId});

  static const maxPerConversation = 10;
  final int selfUserId;

  List<MessagePin> forNarrow(SendableNarrow narrow) {
    final key = messagePinNarrow(narrow);
    return items.where((pin) => pin.narrow == key).take(maxPerConversation).toList();
  }

  @override
  MessagePin decode(Object? entry) {
    if (entry case ['topic', int channelId, String name, int id]
        when channelId > 0 && id > 0) {
      return MessagePin(TopicNarrow(channelId, TopicName(name)), id);
    }
    if (entry case ['dm', List<Object?> ids, int id]
        when id > 0 && ids.every((id) => id is int && id > 0)) {
      final recipients = ids.cast<int>();
      final narrow = DmNarrow.withUsers(recipients, selfUserId: selfUserId);
      if (listEquals(recipients, narrow.allRecipientIds)) {
        return MessagePin(narrow, id);
      }
    }
    throw const FormatException('Invalid message pin');
  }

  @override
  Object encode(MessagePin pin) {
    if (pin.messageId <= 0) throw ArgumentError('Invalid message pin ID');
    return switch (pin.narrow) {
      TopicNarrow(:final channelId, :final topic) when channelId > 0 =>
        ['topic', channelId, topic.apiName, pin.messageId],
      DmNarrow(:final allRecipientIds, :final otherRecipientIds)
        when allRecipientIds.contains(selfUserId)
          && !otherRecipientIds.contains(selfUserId) =>
        ['dm', allRecipientIds, pin.messageId],
      _ => throw ArgumentError('Invalid message pin conversation'),
    };
  }

  List<MessagePin> _limit(List<MessagePin> pins) {
    final counts = <SendableNarrow, int>{};
    final ids = <int>{};
    return [
      for (final pin in pins)
        if (ids.add(pin.messageId)
          && counts.update(pin.narrow, (count) => count + 1,
            ifAbsent: () => 1) <= maxPerConversation) pin,
    ];
  }

  // Transient invalidation, not another message store. A deleted ID stays
  // removable without revealing its former content or issuing another GET.
  final _revisions = <int, int>{};
  final _deleted = <int>{};
  final _unavailable = <int, (Object, int)>{};

  int revisionFor(int id) => _revisions[id] ?? 0;
  bool isKnownDeleted(int id) => _deleted.contains(id);

  /// No previews are shared or persisted, only a transient failed validation.
  /// Scope it to the live store and its channel access revision.
  bool previewUnavailable(int id, Object epoch, int accessRevision) =>
    _unavailable[id] == (epoch, accessRevision);

  /// A request may outlive its widget; only its exact durable pin occurrence
  /// (not another pin of the same ID) and authorization generation can act.
  bool isPreviewCurrent(MessagePin pin, int revision, Object epoch, int accessRevision) =>
    !closed && items.any((item) => identical(item, pin))
      && revisionFor(pin.messageId) == revision && !isKnownDeleted(pin.messageId)
      && !previewUnavailable(pin.messageId, epoch, accessRevision);

  void markPreviewUnavailable(int id, Object epoch, int accessRevision) {
    if (closed || !items.any((pin) => pin.messageId == id)
        || previewUnavailable(id, epoch, accessRevision)) {
      return;
    }
    _unavailable[id] = (epoch, accessRevision);
    _revisions.update(id, (value) => value + 1, ifAbsent: () => 1);
    notifyListeners();
  }

  /// Expanding the list is an explicit retry of unavailable previews.
  void retryUnavailableMessages(Iterable<int> ids) {
    if (closed) return;
    var changed = false;
    for (final id in ids) {
      if (_unavailable.remove(id) == null) continue;
      _revisions.update(id, (value) => value + 1, ifAbsent: () => 1);
      changed = true;
    }
    if (changed) notifyListeners();
  }

  void invalidateMessages(Iterable<int> ids, {bool deleted = false}) {
    if (closed) return;
    final pinnedIds = items.map((pin) => pin.messageId).toSet();
    _revisions.removeWhere((id, _) => !pinnedIds.contains(id));
    _deleted.removeWhere((id) => !pinnedIds.contains(id));
    _unavailable.removeWhere((id, _) => !pinnedIds.contains(id));
    var changed = false;
    for (final id in ids) {
      if (!pinnedIds.contains(id)) continue;
      _revisions.update(id, (value) => value + 1, ifAbsent: () => 1);
      if (deleted) _deleted.add(id);
      _unavailable.remove(id);
      changed = true;
    }
    if (changed) notifyListeners();
  }

  /// A move event identifies individual messages, even for partial-topic moves.
  /// Keep relative pin time, and apply the existing limit in the destination.
  Future<void> moveMessages(Iterable<int> ids, TopicNarrow destination) {
    final moved = ids.toSet();
    return edit((items) => _limit([
      for (final pin in items)
        if (pin.narrow is TopicNarrow && moved.contains(pin.messageId))
          MessagePin(destination, pin.messageId)
        else pin,
    ]));
  }

  @override
  Future<void> setPinned(MessagePin item, bool pinned) {
    encode(item);
    if (!pinned) return super.setPinned(item, false);
    // An explicit re-pin can refer to an authorization context that has
    // changed since the old pin was removed or moved.
    retryUnavailableMessages([item.messageId]);
    return edit((items) => items.contains(item) ? items : _limit([
      MessagePin(item.narrow, item.messageId),
      ...items.where((pin) => pin.messageId != item.messageId),
    ]));
  }
}
