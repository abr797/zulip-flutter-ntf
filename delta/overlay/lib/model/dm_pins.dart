import 'package:flutter/foundation.dart';

import 'local_pins.dart';
import 'narrow.dart';

export 'local_pins.dart' show PinStorage;

typedef DmPinStorage = PinStorage;

/// Preserve NAV-03's existing filename and wire format unchanged.
class FileDmPinStorage extends FilePinStorage {
  const FileDmPinStorage({super.directory}) : super('dm');
}

class GlobalDmPins extends AccountPinRegistry<DmPins> {
  GlobalDmPins(super.storage);

  DmPins forAccount(int accountId, {required int selfUserId}) =>
    getOrCreate(accountId, () => DmPins(storage,
      accountId: accountId, selfUserId: selfUserId));
}

class DmPins extends LocalPins<DmNarrow> {
  DmPins(super.storage, {required super.accountId, required this.selfUserId});

  final int selfUserId;

  @override
  DmNarrow decode(Object? entry) {
    if (entry is! List || entry.any((id) => id is! int || id <= 0)) {
      throw const FormatException('Invalid DM pin recipients');
    }
    final ids = entry.cast<int>();
    final narrow = DmNarrow.withUsers(ids, selfUserId: selfUserId);
    if (!ids.contains(selfUserId)
        || ids.length != narrow.allRecipientIds.length
        || !listEquals(ids, narrow.allRecipientIds)) {
      throw const FormatException('Invalid DM pin identity');
    }
    return narrow;
  }

  @override
  Object encode(DmNarrow entry) {
    if (!entry.allRecipientIds.contains(selfUserId)
        || entry.otherRecipientIds.contains(selfUserId)) {
      throw ArgumentError('DM pin belongs to another account');
    }
    return entry.allRecipientIds;
  }

  @override
  Future<void> setPinned(DmNarrow item, bool pinned) async {
    // Validate before comparing narrow identities (which assert same self-user).
    encode(item);
    await super.setPinned(item, pinned);
  }
}
