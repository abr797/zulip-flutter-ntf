import 'dart:io';

import 'package:checks/checks.dart';
import 'package:flutter_checks/flutter_checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/api/route/channels.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/model/store.dart';
import 'package:zulip/widgets/home.dart';
import 'package:zulip/widgets/icons.dart';
import 'package:zulip/widgets/message_list.dart';
import 'package:zulip/widgets/subscription_list.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import '../model/binding.dart';
import '../model/test_store.dart';
import 'test_app.dart';

void main() {
  TestZulipBinding.ensureInitialized();
  late PerAccountStore store;
  late FakeApiConnection connection;

  Future<void> prepare(WidgetTester tester, List<Subscription> subscriptions) async {
    addTearDown(testBinding.reset);
    await testBinding.globalStore.add(eg.selfAccount, eg.initialSnapshot(
      subscriptions: subscriptions, streams: subscriptions.toList()));
    store = await testBinding.globalStore.perAccount(eg.selfAccount.id);
    connection = store.connection as FakeApiConnection;
    await tester.pumpWidget(TestZulipApp(accountId: eg.selfAccount.id,
      child: const HomePage()));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    await tester.tap(find.byIcon(ZulipIcons.hash_italic));
    await tester.pump();
  }

  void prepareTopics(List<String> names, {Duration delay = Duration.zero}) {
    connection.prepare(delay: delay,
      json: GetChannelTopicsResult(topics: [
        for (final (i, name) in names.indexed)
          eg.getChannelTopicsEntry(maxId: i + 1, name: name),
      ]).toJson());
  }

  testWidgets('finds channel and topic names across subscriptions, not message content', (tester) async {
    await prepare(tester, [
      eg.subscription(eg.stream(streamId: 1, name: 'Release notes')),
      eg.subscription(eg.stream(streamId: 2, name: 'Engineering')),
    ]);
    await store.addMessages([eg.streamMessage(
      stream: store.subscriptions[2], topic: 'Other topic',
      content: '<p>Release in the message body only</p>')]);
    check(connection.takeRequests()).isEmpty();
    prepareTopics(['General']);
    prepareTopics(['Android release', 'Other topic']);
    await tester.enterText(find.byType(TextField), 'ReLeAsE');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('Release notes')).findsOne();
    check(find.text('Android release')).findsOne();
    check(find.text('Engineering')).findsOne(); // parent channel of topic
    check(find.text('Other topic')).findsNothing();
    check(connection.takeRequests().map((r) => r.url.path)).unorderedEquals([
      '/api/v1/users/me/1/topics', '/api/v1/users/me/2/topics',
    ]);
  });

  testWidgets('shows cached matches immediately, reports failed topics, retries and clears', (tester) async {
    await prepare(tester, [
      eg.subscription(eg.stream(streamId: 1, name: 'Release notes')),
      eg.subscription(eg.stream(streamId: 2, name: 'Project')),
    ]);
    prepareTopics(['Release cached']);
    final cached = store.topics.getChannelTopics(1);
    await tester.pump(Duration.zero);
    await cached;
    connection.takeRequests();
    connection.prepare(httpException: const SocketException('offline'),
      delay: const Duration(seconds: 1));
    await tester.enterText(find.byType(TextField), 'release');
    await tester.pump();
    check(find.text('Release cached')).findsOne();
    check(find.text('Loading topics… Results are incomplete.')).findsOne();
    check(find.text('No matching channels or topics.')).findsNothing();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('Could not load some topics. Results are incomplete.')).findsOne();
    check(find.text('Release cached')).findsOne();
    check(connection.takeRequests().map((r) => r.url.path)).deepEquals(['/api/v1/users/me/2/topics']);
    prepareTopics(['Release retry']);
    await tester.tap(find.text('Retry'));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('Release retry')).findsOne();
    check(find.text('Retry')).findsNothing();
    check(connection.takeRequests().map((r) => r.url.path)).deepEquals(['/api/v1/users/me/2/topics']);
    await tester.enterText(find.byType(TextField), 'does not exist');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('No matching channels or topics.')).findsOne();
    check(connection.takeRequests()).isEmpty();
    await tester.tap(find.byTooltip('Clear'));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.byType(SubscriptionItem)).findsExactly(2);
    check(find.text('Release cached')).findsNothing();
  });

  testWidgets('bounded fetches, fast edits, clearing stops further requests', (tester) async {
    await prepare(tester, [
      for (var id = 1; id <= 5; id++)
        eg.subscription(eg.stream(streamId: id, name: 'Channel $id')),
    ]);
    for (var i = 0; i < 3; i++) {
      prepareTopics(['old result'], delay: const Duration(seconds: 1));
    }
    await tester.enterText(find.byType(TextField), 'old');
    await tester.pump();
    check(connection.takeRequests()).length.equals(3);
    await tester.enterText(find.byType(TextField), 'new');
    await tester.pump();
    check(connection.takeRequests()).isEmpty();
    await tester.tap(find.byTooltip('Clear'));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(connection.takeRequests()).isEmpty();
    check(find.text('old result')).findsNothing();
    check(find.byType(SubscriptionItem)).findsExactly(5);
    prepareTopics(['new result']);
    prepareTopics(['another topic']);
    await tester.enterText(find.byType(TextField), 'new');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('new result')).findsOne();
    check(find.text('old result')).findsNothing();
    check(connection.takeRequests().map((r) => r.url.path)).unorderedEquals([
      '/api/v1/users/me/4/topics', '/api/v1/users/me/5/topics',
    ]);
  });

  testWidgets('same-name topics display parent and open correct narrow; ignore archived channels', (tester) async {
    await prepare(tester, [
      eg.subscription(eg.stream(streamId: 1, name: 'First')),
      eg.subscription(eg.stream(streamId: 2, name: 'Second')),
      eg.subscription(eg.stream(streamId: 3, name: 'Archived release', isArchived: true)),
    ]);
    prepareTopics(['shared release']);
    prepareTopics(['shared release']);
    await tester.enterText(find.byType(TextField), 'release');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.text('shared release')).findsExactly(2);
    check(find.text('First')).findsOne();
    check(find.text('Second')).findsOne();
    check(find.text('Archived release')).findsNothing();
    check(connection.takeRequests().map((r) => r.url.path)).unorderedEquals([
      '/api/v1/users/me/1/topics', '/api/v1/users/me/2/topics',
    ]);
    connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
    await tester.tap(find.widgetWithText(ListTile, 'Second'));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    final page = tester.widget<MessageListPage>(find.byType(MessageListPage));
    check(page.initNarrow).equals(TopicNarrow(2, eg.t('shared release')));
  });

  testWidgets('a rendered search row cannot navigate after its topic has disappeared', (tester) async {
    final channel = eg.subscription(eg.stream(streamId: 1, name: 'Channel'));
    await prepare(tester, [channel]);
    prepareTopics(['Old result']);
    await tester.enterText(find.byType(TextField), 'old');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    final oldTap = tester.widget<ListTile>(find.widgetWithText(ListTile, 'Old result')).onTap!;
    connection.takeRequests();
    await store.handleEvent(eg.deleteMessageEvent([
      eg.streamMessage(id: 1, stream: channel, topic: 'Old result'),
    ]));
    // The old tile has not yet been rebuilt.
    oldTap();
    prepareTopics([]);
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(find.byType(MessageListPage)).findsNothing();
    check(find.text('No matching channels or topics.')).findsOne();
    check(connection.takeRequests().map((r) => r.url.path)).deepEquals(['/api/v1/users/me/1/topics']);
  });

  testWidgets('channel result opens the standard channel feed', (tester) async {
    await prepare(tester, [eg.subscription(eg.stream(streamId: 1, name: 'Release channel'))]);
    prepareTopics([]);
    await tester.enterText(find.byType(TextField), 'release');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
    await tester.tap(find.text('Release channel'));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    check(tester.widget<MessageListPage>(find.byType(MessageListPage)).initNarrow).equals(ChannelNarrow(1));
  });

  testWidgets('switching accounts discards prior query and delayed results', (tester) async {
    await prepare(tester, [eg.subscription(eg.stream(streamId: 1, name: 'First realm'))]);
    final another = eg.account(id: 2000, user: eg.selfUser,
      realmUrl: Uri.parse('https://another.example.com'));
    final anotherChannel = eg.subscription(eg.stream(streamId: 1, name: 'Second realm'));
    await testBinding.globalStore.add(another, eg.initialSnapshot(
      subscriptions: [anotherChannel], streams: [anotherChannel]));
    final anotherStore = await testBinding.globalStore.perAccount(another.id);
    final anotherConnection = anotherStore.connection as FakeApiConnection;
    prepareTopics(['Secret first realm result'], delay: const Duration(seconds: 1));
    await tester.enterText(find.byType(TextField), 'realm');
    await tester.pump();
    HomePage.navigate(tester.element(find.byType(HomePage)), accountId: another.id);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump(const Duration(milliseconds: 350));
    if (find.byType(TextField).evaluate().isEmpty) {
      await tester.tap(find.byIcon(ZulipIcons.hash_italic));
      await tester.pump();
    }
    check(tester.widget<TextField>(find.byType(TextField)).controller!.text).isEmpty();
    check(find.text('Secret first realm result')).findsNothing();
    check(find.text('Second realm')).findsOne();
    check(anotherConnection.takeRequests()).isEmpty();
  });

  testWidgets('cached offline search is explicitly incomplete', (tester) async {
    await prepare(tester, [eg.subscription(eg.stream(streamId: 1, name: 'Channel'))]);
    prepareTopics(['cached']);
    await tester.enterText(find.byType(TextField), 'cached');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
    check(find.widgetWithText(ListTile, 'cached')).findsOne();
    store.isRecoveringEventStream = true;
    await tester.enterText(find.byType(TextField), 'missing');
    await tester.pump();
    check(find.text('Reconnecting… Results may be incomplete.')).findsOne();
    check(find.text('No matching channels or topics.')).findsNothing();
    store.isRecoveringEventStream = false;
    await tester.pump();
    check(find.text('No matching channels or topics.')).findsOne();
  });

  testWidgets('rejoin discards cached topics and late results from previous access', (tester) async {
    final channel = eg.stream(streamId: 1, name: 'Project');
    await prepare(tester, [eg.subscription(channel)]);
    prepareTopics(['release old']);
    await tester.enterText(find.byType(TextField), 'release');
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
    check(find.text('release old')).findsOne();
    await store.removeSubscription(1);
    await tester.pump();
    check(find.text('release old')).findsNothing();
    prepareTopics(['release delayed'], delay: const Duration(seconds: 1));
    await store.addSubscription(eg.subscription(channel));
    await tester.pump();
    check(find.text('release old')).findsNothing();
    await store.removeSubscription(1);
    await tester.pump();
    prepareTopics(['release fresh']);
    await store.addSubscription(eg.subscription(channel));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(Duration.zero);
    await tester.pump();
    check(find.text('release delayed')).findsNothing();
    await tester.pump(Duration.zero);
    await tester.pump();
    check(find.text('release fresh')).findsOne();
    check(connection.takeRequests().map((r) => r.url.path)).deepEquals([
      '/api/v1/users/me/1/topics', '/api/v1/users/me/1/topics', '/api/v1/users/me/1/topics',
    ]);
  });

  testWidgets('failure from previous access does not suppress current access', (tester) async {
    final channel = eg.stream(streamId: 1, name: 'Project');
    await prepare(tester, [eg.subscription(channel)]);
    connection.prepare(httpException: const SocketException('old access'),
      delay: const Duration(seconds: 1));
    await tester.enterText(find.byType(TextField), 'release');
    await tester.pump();
    await store.removeSubscription(1);
    await tester.pump();
    prepareTopics(['release fresh']);
    await store.addSubscription(eg.subscription(channel));
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(Duration.zero);
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
    check(find.text('release fresh')).findsOne();
    check(find.text('Retry')).findsNothing();
    check(connection.takeRequests()).length.equals(2);
  });

  testWidgets('leave channels tab dismisses focus and pauses pending fetches', (tester) async {
    await prepare(tester, [
      for (var id = 1; id <= 4; id++)
        eg.subscription(eg.stream(streamId: id, name: 'Channel $id')),
    ]);
    for (var i = 0; i < 3; i++) {
      prepareTopics(['result'], delay: const Duration(seconds: 1));
    }
    await tester.enterText(find.byType(TextField), 'result');
    await tester.pump();
    check(tester.widget<EditableText>(find.byType(EditableText)).focusNode.hasFocus).isTrue();
    check(connection.takeRequests()).length.equals(3);
    await tester.tap(find.text('Inbox').last);
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    check(tester.widget<EditableText>(find.byType(EditableText, skipOffstage: false)).focusNode.hasFocus).isFalse();
    check(connection.takeRequests()).isEmpty();
    prepareTopics(['result']);
    await tester.tap(find.byIcon(ZulipIcons.hash_italic));
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
    check(connection.takeRequests()).length.equals(1);
  });
}
