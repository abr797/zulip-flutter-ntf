import 'dart:async';

import 'package:test/test.dart';
import 'package:zulip/ntf/enrollment.dart';

const topic = 'zulip_0123456789abcdefghijklmnopqrstuv';
const baseUrl = 'https://ntfy.example.invalid';
const realmUrl = 'https://zulip.example.invalid';
const now = 1000000;
const subscription = (baseUrl: baseUrl, topic: topic);

NtfBotMessage bot(int id, String content, {int sender = 77,
    List<int> recipients = const [42, 77]}) =>
  NtfBotMessage(id: id, senderId: sender, recipientIds: recipients, content: content);

List<NtfBotMessage> reply({int start = 1, String url = baseUrl, String token = topic}) => [
  bot(start, ntfInstructionSent),
  bot(start + 1, url),
  bot(start + 2, token),
];

class FakeEnrollmentPort implements NtfEnrollmentPort {
  NtfRecord? saved;
  NtfSubscription? historySubscription;
  int? discoveredBot = 77;
  bool discoveryFails = false;
  int invalidations = 0;
  bool storageFails = false;
  bool writeFails = false;
  Completer<NtfSubscription?>? waitingHistory;
  int reads = 0;
  int searches = 0;
  int sends = 0;
  int starts = 0;
  @override
  Future<NtfRecord?> read() async {
    reads++;
    if (storageFails) throw StateError('test storage failure');
    return saved;
  }

  @override
  Future<void> write(NtfRecord record) async {
    if (writeFails) throw StateError('test write failure');
    saved = record;
  }

  @override
  Future<int?> discoverBot() async {
    if (discoveryFails) throw StateError('synthetic catalog failure');
    return discoveredBot;
  }

  @override
  Future<NtfSubscription?> findSubscription(int botId) async {
    searches++;
    if (waitingHistory != null) return waitingHistory!.future;
    return historySubscription;
  }

  @override
  Future<void> request(int botId) async { sends++; }

  @override
  Future<void> activate() async {
    starts++;
    final r = saved!;
    saved = NtfRecord(botId: r.botId, baseUrl: r.baseUrl, retryAt: r.retryAt,
      topic: r.topic, managed: true);
  }

  @override
  Future<void> invalidate() async {
    invalidations++;
    saved = NtfRecord(botId: saved!.botId, retryAt: saved!.retryAt);
  }
}

void main() {
  test('only safe HTTPS base URLs, including prefix, are accepted', () {
    expect(ntfHttpsBase('https://another.invalid/prefix/'), 'https://another.invalid/prefix');
    for (final url in ['http://ntfy.example.invalid', 'https://x.invalid/a/../b',
        'https://x.invalid?topic=secret', 'https://user@x.invalid',
        'https://x.invalid:65536', 'https://x.invalid/%2e', 'https://x.invalid/#a']) {
      expect(ntfHttpsBase(url), isNull);
    }
  });

  test('latest complete exact trusted triple, not partial or spoofed', () {
    final history = [
      ...reply(start: 10),
      bot(13, ntfInstructionSent),
      bot(14, baseUrl),
      bot(15, topic, sender: 42),
      ...reply(start: 16, url: 'http://untrusted.invalid'),
      bot(19, ntfInstructionSent),
    ];
    expect(findNtfSubscription(77, 42, history), subscription);
    expect(findNtfSubscription(77, 42, [
      bot(1, ntfInstructionSent), bot(2, baseUrl), bot(3, 'short'),
    ]), isNull);
    expect(findNtfSubscription(77, 42, [
      bot(1, ntfInstructionSent), bot(2, baseUrl),
      bot(3, topic, recipients: [42, 77, 88]),
    ]), isNull);
    expect(findNtfSubscription(77, 42, [
      bot(1, ntfInstructionSent), bot(2, 'something else'),
      bot(3, baseUrl), bot(4, topic),
    ]), isNull);
    expect(findNtfSubscription(77, 42, [
      bot(1, ntfInstructionFailed), bot(2, baseUrl), bot(3, topic),
    ]), subscription); // The test push's failure does not invalidate a valid reply.
  });

  test('pre-existing complete reply activates without a new DM', () async {
    final port = FakeEnrollmentPort()..historySubscription = subscription;
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isTrue);
    expect(port.saved!.topic, topic);
    expect(port.sends, 0);
    expect(port.starts, 1);
  });

  test('no history requests exactly once across restart and activates on reply', () async {
    final port = FakeEnrollmentPort();
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.sends, 1);
    expect(port.saved!.topic, isNull);
    final afterRestart = NtfEnrollment(port, nowSeconds: () => now + 30);
    expect(await afterRestart.tryOnce(), isFalse);
    expect(port.sends, 1);
    port.historySubscription = subscription;
    expect(await afterRestart.tryOnce(), isTrue);
    expect(port.starts, 1);
    final reopened = NtfEnrollment(port, nowSeconds: () => now + 31);
    final searches = port.searches;
    expect(await reopened.tryOnce(), isTrue);
    expect(port.searches, searches);
    expect(port.sends, 1);
  });

  test('storage failure blocks both requests and activation', () async {
    final port = FakeEnrollmentPort()..storageFails = true;
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.sends, 0);
    expect(port.starts, 0);
    port.storageFails = false;
    port.writeFails = true;
    port.historySubscription = subscription;
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.starts, 0);
    port.historySubscription = null;
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.sends, 0);
  });

  test('in-flight guard and cancellation prevent late activation or DM', () async {
    final port = FakeEnrollmentPort()..waitingHistory = Completer<NtfSubscription?>();
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    final first = enrollment.tryOnce();
    final second = enrollment.tryOnce();
    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);
    expect(port.searches, 1);
    enrollment.cancel();
    port.waitingHistory!.complete(subscription);
    expect(await first, isFalse);
    expect(await second, isFalse);
    expect(port.starts, 0);
    expect(port.sends, 0);
    expect(port.saved!.topic, isNull);
  });

  test('absent bot will not send or create a pin; replacement cannot take over', () async {
    final port = FakeEnrollmentPort()..discoveredBot = null;
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.saved, isNull);
    expect(port.sends, 0);
    port.discoveredBot = 77;
    port.historySubscription = subscription;
    expect(await enrollment.tryOnce(), isTrue);
    port.discoveredBot = 88;
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.invalidations, 1);
    expect(port.saved!.botId, 77);
    expect(port.saved!.topic, isNull);
    expect(port.sends, 0);
    port.discoveredBot = 77;
    expect(await enrollment.tryOnce(), isTrue);
  });

  test('transient discovery failure preserves active enrollment', () async {
    final port = FakeEnrollmentPort()..historySubscription = subscription;
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isTrue);
    port.discoveryFails = true;
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.saved!.managed, isTrue);
    expect(port.invalidations, 0);
    expect(port.sends, 0);
  });

  test('retry is bounded and invalid stored settings cannot activate', () async {
    final port = FakeEnrollmentPort()
      ..saved = NtfRecord(botId: 77, baseUrl: 'http://wrong.invalid',
        retryAt: now, topic: topic);
    final enrollment = NtfEnrollment(port, nowSeconds: () => now);
    expect(await enrollment.tryOnce(), isFalse);
    expect(port.starts, 0);
    expect(port.sends, 1);
    final retry = NtfEnrollment(port,
      nowSeconds: () => now + NtfEnrollment.retrySeconds);
    expect(await retry.tryOnce(), isFalse);
    expect(port.sends, 2);
  });
}
