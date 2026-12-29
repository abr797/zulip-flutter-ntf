import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

/// Local, account-scoped pin data. Each pin kind keeps its own file.
abstract interface class PinStorage {
  Future<String?> read(int accountId);
  Future<void> write(int accountId, String data);
  Future<void> delete(int accountId);
}

/// Keep pulse's small data file independent of upstream's database schema.
/// An atomic replacement preserves the previous contents if a write fails.
class FilePinStorage implements PinStorage {
  const FilePinStorage(this.kind, {this.directory = getApplicationSupportDirectory});

  final String kind;

  final Future<Directory> Function() directory;

  Future<File> _file(int accountId) async {
    final dir = await directory();
    return File(p.join(dir.path, 'pulse-$kind-pins-$accountId.json'));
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
    FileSystemException? failure;
    for (final entry in [file, File('${file.path}.tmp')]) {
      try {
        await entry.delete();
      } on FileSystemException catch (error) {
        if (error.osError?.errorCode != 2) failure ??= error;
      }
    }
    if (failure != null) throw failure;
  }

  /// Startup recovery after interrupted logout. Run before the global store
  /// is exposed, using the authoritative account IDs from the database.
  static Future<void> pruneOrphans(Set<int> accountIds, {
    Future<Directory> Function() directory = getApplicationSupportDirectory,
  }) async {
    final names = RegExp(r'^pulse-(dm|topic|message)-pins-([1-9][0-9]*)\.json(\.tmp)?$');
    final dir = await directory();
    await for (final entry in dir.list(followLinks: false)) {
      if (entry is! File) continue;
      final match = names.firstMatch(p.basename(entry.path));
      if (match == null) continue;
      final id = int.tryParse(match.group(2)!);
      if (id == null || accountIds.contains(id)) continue;
      try {
        await entry.delete();
      } on FileSystemException catch (error) {
        // Keep scanning: one failed deletion must not prevent the others.
        // Another startup will retry the still-existing orphan.
        if (error.osError?.errorCode != 2) {
          debugPrint('Could not remove orphan local pin file');
        }
      }
    }
  }
}

/// One model per local account, independent of event-queue/store replacement.
abstract class AccountPinRegistry<P extends LocalPins<Object>> {
  AccountPinRegistry(this.storage);

  @protected
  final PinStorage storage;
  final _accounts = <int, P>{};

  @protected
  P getOrCreate(int accountId, P Function() create) =>
    _accounts.putIfAbsent(accountId, () {
      final pins = create();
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
    try {
      await storage.delete(accountId);
    } catch (_) {
      // Retry once in this lifetime; startup reconciliation covers interruption
      // or persistent filesystem errors without blocking future logins.
      await storage.delete(accountId);
    }
  }

  void dispose() {
    for (final pins in _accounts.values) {
      pins.dispose();
    }
    _accounts.clear();
  }
}

/// Most recently pinned first. Both pin kinds share load, write ordering,
/// error handling and lifecycle. A successful durable edit updates listeners.
abstract class LocalPins<T extends Object> extends ChangeNotifier {
  LocalPins(this._storage, {required this.accountId});

  final PinStorage _storage;
  final int accountId;
  List<T> _items = const [];
  List<T> get items => _items;
  bool get ready => _ready;
  bool _ready = false;
  bool get loadFailed => _loadFailed;
  bool _loadFailed = false;
  bool _closed = false;

  /// Subclasses with transient state must not notify after account disposal.
  @protected
  bool get closed => _closed;

  Future<void>? _loading;
  Future<void> _pendingWrites = Future.value();

  @protected
  T decode(Object? entry);

  @protected
  Object encode(T entry);

  Future<void> load() {
    if (_closed || _ready) return Future.value();
    return _loading ??= _read();
  }

  Future<void> _read() async {
    try {
      final raw = await _storage.read(accountId);
      final decoded = raw == null ? <Object?>[] : jsonDecode(raw);
      if (decoded is! List) throw const FormatException('Invalid local pins');
      final values = <T>{};
      for (final entry in decoded) {
        values.add(decode(entry));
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

  bool isPinned(T item) => _items.contains(item);

  Future<void> setPinned(T item, bool pinned) => edit((items) =>
    items.contains(item) == pinned ? items : [
      if (pinned) item,
      ...items.where((existing) => existing != item),
    ]);

  @protected
  bool sameItems(List<T> a, List<T> b) => listEquals(a, b);

  /// Apply a transformation to the latest durable list (never a stale snapshot).
  @protected
  Future<void> edit(List<T> Function(List<T>) transform) {
    final result = _pendingWrites.then((_) async {
      if (_closed || !_ready) throw StateError('Local pins unavailable');
      final next = transform(_items);
      if (sameItems(next, _items)) return;
      await _storage.write(accountId, jsonEncode(next.map(encode).toList()));
      if (_closed) return;
      _items = List.unmodifiable(next);
      notifyListeners();
    });
    _pendingWrites = result.then<void>((_) {}, onError: (Object _, StackTrace _) {});
    return result;
  }

  @override
  void dispose() {
    _closed = true;
    super.dispose();
  }
}
