import 'dart:io';

import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/model/dm_pins.dart';
import 'package:zulip/model/local_pins.dart';
import 'package:zulip/model/narrow.dart';

void main() {
  test('local pins survive fresh model instances, stay ordered and isolated by account', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FileDmPinStorage(directory: () async => directory);
    final first = DmNarrow.withUser(2, selfUserId: 1);
    final group = DmNarrow.withOtherUsers([3, 2], selfUserId: 1);
    final canonicalGroup = DmNarrow.withOtherUsers([2, 3], selfUserId: 1);

    final original = GlobalDmPins(storage);
    final pins = original.forAccount(10, selfUserId: 1);
    await pins.load();
    check(pins.ready).isTrue();
    await pins.setPinned(first, true);
    await pins.setPinned(group, true);
    await pins.setPinned(canonicalGroup, true);
    check(pins.items).deepEquals([group, first]);
    original.dispose();

    final restarted = GlobalDmPins(storage);
    addTearDown(restarted.dispose);
    final restored = restarted.forAccount(10, selfUserId: 1);
    final otherAccount = restarted.forAccount(11, selfUserId: 1);
    await restored.load();
    await otherAccount.load();
    check(restored.items).deepEquals([group, first]);
    check(otherAccount.items).isEmpty();

    await restored.setPinned(canonicalGroup, false);
    await otherAccount.setPinned(group, true);
    await restarted.removeAccount(10);
    final afterLogout = GlobalDmPins(storage);
    addTearDown(afterLogout.dispose);
    final removed = afterLogout.forAccount(10, selfUserId: 1);
    final kept = afterLogout.forAccount(11, selfUserId: 1);
    await removed.load();
    await kept.load();
    check(removed.items).isEmpty();
    check(kept.items).deepEquals([group]);
  });

  test('corrupt local data is not overwritten; retry loads repaired data', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FileDmPinStorage(directory: () async => directory);
    await storage.write(10, '[[1,2], [1,1]]');
    final model = GlobalDmPins(storage);
    addTearDown(model.dispose);
    final pins = model.forAccount(10, selfUserId: 1);
    await pins.load();
    check(pins.loadFailed).isTrue();
    check(pins.ready).isFalse();
    await check(pins.setPinned(DmNarrow.withUser(2, selfUserId: 1), true))
      .throws<StateError>();
    check(await storage.read(10)).equals('[[1,2], [1,1]]');
    await storage.write(10, '[[1,2]]');
    await pins.load();
    check(pins.ready).isTrue();
    check(pins.loadFailed).isFalse();
    check(pins.items).deepEquals([DmNarrow.withUser(2, selfUserId: 1)]);
  });

  test('serial edits and logout do not restore a removed account', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FileDmPinStorage(directory: () async => directory);
    final model = GlobalDmPins(storage);
    addTearDown(model.dispose);
    final pins = model.forAccount(10, selfUserId: 1);
    await pins.load();
    final first = DmNarrow.withUser(2, selfUserId: 1);
    final second = DmNarrow.withUser(3, selfUserId: 1);
    await Future.wait([pins.setPinned(first, true), pins.setPinned(second, true),
      pins.setPinned(first, false)]);
    check(pins.items).deepEquals([second]);
    final pending = pins.setPinned(first, true);
    // Allow the write to start, then remove the account.
    await Future<void>.delayed(Duration.zero);
    await Future.wait([pending, model.removeAccount(10)]);
    check(await storage.read(10)).isNull();
  });

  test('logout attempts temporary deletion even if final file deletion fails', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final storage = FileDmPinStorage(directory: () async => directory);
    final path = '${directory.path}/pulse-dm-pins-10.json';
    // A nonempty directory at the final path forces a deletion error.
    await Directory(path).create();
    await File('$path/keep').writeAsString('not a pin file');
    final temporary = await File('$path.tmp').writeAsString('synthetic');
    await check(storage.delete(10)).throws<FileSystemException>();
    check(await temporary.exists()).isFalse();
  });

  test('startup removes orphan sidecars across kinds and preserves live and unrelated files', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    Future<File> file(String name) => File('${directory.path}/$name').writeAsString('synthetic');
    final orphaned = [for (final kind in ['dm', 'topic', 'message'])
      for (final suffix in ['', '.tmp']) await file('pulse-$kind-pins-10.json$suffix')];
    final preserved = [await file('pulse-topic-pins-11.json'),
      await file('pulse-message-pins-11.json.tmp'), await file('pulse-other-pins-10.json'),
      await file('pulse-dm-pins-10.json.bak')];
    final link = await Link('${directory.path}/pulse-dm-pins-12.json').create(preserved.first.path);
    await FilePinStorage.pruneOrphans({11}, directory: () async => directory);
    for (final entry in orphaned) { check(await entry.exists()).isFalse(); }
    for (final entry in preserved) { check(await entry.exists()).isTrue(); }
    check(await link.exists()).isTrue();
  });

  test('write failure leaves pins unchanged and another edit can succeed', () async {
    final directory = await Directory.systemTemp.createTemp('dm-pins-test');
    addTearDown(() => directory.delete(recursive: true));
    final disk = FileDmPinStorage(directory: () async => directory);
    final storage = _FailingWriteStorage(disk);
    final model = GlobalDmPins(storage);
    addTearDown(model.dispose);
    final pins = model.forAccount(10, selfUserId: 1);
    await pins.load();
    final first = DmNarrow.withUser(2, selfUserId: 1);
    final second = DmNarrow.withUser(3, selfUserId: 1);
    await pins.setPinned(first, true);
    storage.failWrite = true;
    await check(pins.setPinned(second, true)).throws<FileSystemException>();
    check(pins.items).deepEquals([first]);
    final restored = GlobalDmPins(disk);
    addTearDown(restored.dispose);
    final reloaded = restored.forAccount(10, selfUserId: 1);
    await reloaded.load();
    check(reloaded.items).deepEquals([first]);
    storage.failWrite = false;
    await pins.setPinned(second, true);
    check(pins.items).deepEquals([second, first]);
  });

}


class _FailingWriteStorage implements DmPinStorage {
  _FailingWriteStorage(this.disk);

  final DmPinStorage disk;
  bool failWrite = false;

  @override
  Future<String?> read(int accountId) => disk.read(accountId);

  @override
  Future<void> write(int accountId, String data) async {
    if (failWrite) throw const FileSystemException('synthetic write failure');
    await disk.write(accountId, data);
  }

  @override
  Future<void> delete(int accountId) => disk.delete(accountId);
}
