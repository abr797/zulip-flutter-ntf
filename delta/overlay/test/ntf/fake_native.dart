import 'dart:async';
import 'package:zulip/ntf/enrollment.dart';
import 'package:zulip/ntf/native.dart';

class FakeNative implements NtfNative {
  final records = <String, String>{};
  final active = <String>{};
  final removed = <String>{};
  final reads = <String>[];
  List<String> retained = [];
  Completer<void>? pruneGate;
  final pruneStarted = Completer<void>();
  bool failNextRemoval = false;
  int removeAttempts = 0;
  final changed = StreamController<void>.broadcast();

  @override
  Future<void> prune(List<String> keys) async {
    retained = keys;
    if (!pruneStarted.isCompleted) pruneStarted.complete();
    if (pruneGate != null) await pruneGate!.future;
    records.removeWhere((key, _) => !keys.contains(key));
  }

  @override
  Future<String?> read(String key) async {
    if (removed.contains(key)) throw StateError('suspended account');
    reads.add(key);
    return records[key];
  }

  @override
  Future<void> write(String key, String record) async {
    if (removed.contains(key)) throw StateError('suspended account');
    records[key] = record;
  }

  @override
  Future<void> activate(String key) async {
    if (removed.contains(key)) throw StateError('suspended account');
    final r = NtfRecord.decode(records[key]!);
    records[key] = NtfRecord(botId: r.botId, baseUrl: r.baseUrl,
      topic: r.topic, retryAt: r.retryAt, managed: true).encode();
    active.add(key);
    changed.add(null);
  }

  @override
  Future<bool> managed(String key) async => !removed.contains(key) && records[key] != null
    && NtfRecord.decode(records[key]!).managed;

  @override
  Future<NtfStatus?> status(String key) async => await managed(key)
    ? (connection: NtfConnectionState.unknown, notificationsAllowed: null) : null;

  @override
  Future<NtfDiagnostics?> diagnostics(String key) async => null;

  @override
  Future<NtfTestResult> testNotification(String key) async => await managed(key)
    ? NtfTestResult.submitted : NtfTestResult.unavailable;

  @override
  Future<NtfSoundSettingsResult> openSoundSettings(String key, int priority) async =>
    NtfSoundSettingsResult.unavailable;

  @override
  Future<List<NtfPersonalSound>?> personalSounds(String key) async => null;
  @override
  Future<NtfPersonalSoundSettingsResult> openPersonalSound(String key, String origin, int channelId) async =>
    NtfPersonalSoundSettingsResult.unavailable;
  @override
  Future<NtfTestResult> testPersonalSound(String key, int channelId) async => NtfTestResult.unavailable;
  @override
  Future<bool> disablePersonalSound(String key, int channelId) async => false;
  @override
  Future<void> retainPersonalSounds(String key, List<int> channelIds) async {}

  @override
  Future<bool> ordinaryAllowed(String key) async => !removed.contains(key) && !await managed(key);

  @override
  Future<void> restore(String key) async { removed.remove(key); }

  @override
  Future<void> invalidate(String key) async {
    if (removed.contains(key)) throw StateError('suspended account');
    final r = NtfRecord.decode(records[key]!);
    records[key] = NtfRecord(botId: r.botId, retryAt: r.retryAt).encode();
    active.remove(key);
    changed.add(null);
  }

  @override
  Future<void> prepareRemove(String key) async {
    removeAttempts++;
    removed.add(key);
    if (failNextRemoval) {
      failNextRemoval = false;
      throw StateError('synthetic cleanup failure');
    }
    active.remove(key);
    changed.add(null);
  }

  @override
  Future<void> remove(String key) async {
    await prepareRemove(key);
    records.remove(key);
  }

  Future<void> waitForActive(int count) async {
    if (active.length == count) return;
    await changed.stream.firstWhere((_) => active.length == count)
      .timeout(const Duration(seconds: 5));
  }
}

