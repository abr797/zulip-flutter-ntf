import 'package:checks/checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/route/channels.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import '../fake_async.dart';
import 'binding.dart';
import 'test_store.dart';

void main() {
  TestZulipBinding.ensureInitialized();

  test('subscription changes invalidate cache and supersede in-flight responses', () => awaitFakeAsync((async) async {
    final channel = eg.stream();
    final id = channel.streamId;
    final store = eg.store(initialSnapshot: eg.initialSnapshot(
      streams: [channel], subscriptions: [eg.subscription(channel)]));
    final connection = store.connection as FakeApiConnection;
    final topics = store.topics;

    void prepare(String name, {Duration delay = Duration.zero}) {
      connection.prepare(delay: delay,
        json: GetChannelTopicsResult(topics: [eg.getChannelTopicsEntry(name: name)]).toJson());
    }

    prepare('previous membership');
    final first = topics.getChannelTopics(id);
    async.elapse(Duration.zero);
    await first;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['previous membership']);
    await store.removeSubscription(id);
    check(topics.channelTopics(id)).isNull();
    await store.addSubscription(eg.subscription(channel));
    prepare('superseded response', delay: const Duration(seconds: 2));
    final old = topics.getChannelTopics(id);
    await store.removeSubscription(id);
    await store.addSubscription(eg.subscription(channel));
    prepare('current membership');
    final current = topics.getChannelTopics(id);
    async.elapse(Duration.zero);
    await current;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['current membership']);
    async.elapse(const Duration(seconds: 2));
    await old;
    check(topics.channelTopics(id)!.map((entry) => entry.name.displayName))
      .deepEquals(['current membership']);
  }));
}
