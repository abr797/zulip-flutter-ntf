import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

import 'narrow.dart';

/// Local, account-scoped pin data. The storage contains recipient IDs only.
abstract interface class DmPinStorage {
  Future<String?> read(int accountId);
  Future<void> write(int accountId, String data);
  Future<void> delete(int accountId);
}

/// Keep pulse's small data file independent of upstream's database schema.
/// An atomic replacement preserves the previous contents if a write fails.
class FileDmPinStorage implements DmPinStorage {
  const FileDmPinStorage({this.directory = getApplicationSupportDirectory});

  final Future<Directory> Function() directory;

  Future<File> _file(int accountId) async {
    final dir = await directory();
    return File(p.join(dir.path, 'pulse-dm-pins-$accountId.json'));
  }

  @override
  Future<String?> read(int accountId) async {
    final file = await _file(accountId);
    try {
      return await file.readAsString();
    } on FileSystemException catch (error) {
      // ENOENT on Android/Linux: only absence is an empty store.
      if (error.osError?.errorCode == 2) return null;
      rethrow;
    }
  }

  @override
  Future<void> write(int accountId, String data) async {
    final file = await _file(accountId);
    final temporary = File('${file.path}.tmp');
    await temporary.writeAsString(data, flush: true);
    await temporary.rename(file.path);
  }

  @override
  Future<void> delete(int accountId) async {
    final file = await _file(accountId);
    for (final entry in [file, File('${file.path}.tmp')]) {
      try {
        await entry.delete();
      } on FileSystemException catch (error) {
        if (error.osError?.errorCode != 2) rethrow;
      }
    }
  }
}

/// One model per local account, independent of event-queue/store replacement.
class GlobalDmPins {
  GlobalDmPins(this._storage);

  final DmPinStorage _storage;
  final _accounts = <int, DmPins>{};

  DmPins forAccount(int accountId, {required int selfUserId}) =>
    _accounts.putIfAbsent(accountId, () {
      final pins = DmPins(_storage, accountId: accountId, selfUserId: selfUserId);
      unawaited(pins.load());
      return pins;
    });

  /// Stop outstanding UI mutations before deleting the account's data.
  Future<void> removeAccount(int accountId) async {
    final pins = _accounts.remove(accountId);
    if (pins != null) {
      pins.dispose();
      await pins._pendingWrites;
    }
    await _storage.delete(accountId);
  }

  void dispose() {
    for (final pins in _accounts.values) {
      pins.dispose();
    }
    _accounts.clear();
  }
}

/// Most recently pinned first; an existing pin is not moved by new messages.
/// Update the UI only after the local write succeeds.
class DmPins extends ChangeNotifier {
  DmPins(this._storage, {required this.accountId, required this.selfUserId});

  final DmPinStorage _storage;
  final int accountId;
  final int selfUserId;
  List<DmNarrow> _items = const [];
  List<DmNarrow> get items => _items;
  bool get ready => _ready;
  bool _ready = false;
  bool get loadFailed => _loadFailed;
  bool _loadFailed = false;
  bool _closed = false;
  Future<void>? _loading;
  Future<void> _pendingWrites = Future.value();

  Future<void> load() {
    if (_closed || _ready) return Future.value();
    return _loading ??= _read();
  }

  Future<void> _read() async {
    try {
      final raw = await _storage.read(accountId);
      final decoded = raw == null ? <Object?>[] : jsonDecode(raw);
      if (decoded is! List) throw const FormatException('Invalid DM pins');
      final values = <DmNarrow>{};
      for (final entry in decoded) {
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
        values.add(narrow);
      }
      if (_closed) return;
      _items = List.unmodifiable(values);
      _ready = true;
      _loadFailed = false;
    } catch (e) {
      // Do not replace malformed or unreadable data with an empty file.
      if (!_closed) _loadFailed = true;
    } finally {
      _loading = null;
      if (!_closed) notifyListeners();
    }
  }

  bool isPinned(DmNarrow narrow) => _items.contains(narrow);

  Future<void> setPinned(DmNarrow narrow, bool pinned) {
    final result = _pendingWrites.then((_) async {
      if (_closed || !_ready) throw StateError('DM pins unavailable');
      if (!narrow.allRecipientIds.contains(selfUserId)
          || narrow.otherRecipientIds.contains(selfUserId)) {
        throw ArgumentError('DM pin belongs to another account');
      }
      if (isPinned(narrow) == pinned) return;
      final next = [
        if (pinned) narrow,
        ..._items.where((item) => item != narrow),
      ];
      await _storage.write(accountId,
        jsonEncode(next.map((item) => item.allRecipientIds).toList()));
      if (_closed) return;
      _items = List.unmodifiable(next);
      notifyListeners();
    });
    // Preserve ordering after a failed write; the caller receives the error.
    _pendingWrites = result.then<void>((_) {}, onError: (Object _, StackTrace _) {});
    return result;
  }

  @override
  void dispose() {
    _closed = true;
    super.dispose();
  }
}
