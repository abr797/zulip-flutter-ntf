
import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:zulip/api/model/events.dart';
import 'package:zulip/ntf/native.dart';
import 'package:zulip/widgets/ntf_personal_sounds.dart';
import 'package:zulip/widgets/ntf_sound_settings.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import '../model/binding.dart';
import 'test_app.dart';

void main() {
  TestZulipBinding.ensureInitialized();
  const channel = MethodChannel('com.zulip.flutter/ntf');

  testWidgets('choose a channel explicitly, test and return to ordinary sound', (tester) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    addTearDown(testBinding.reset);
    final messenger = tester.binding.defaultBinaryMessenger;
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final rules = <int, Map<String, Object>>{};
    final actions = <String>[];
    String? scope;
    var limit = false;
    messenger.setMockMethodCallHandler(channel, (call) async {
      final args = call.arguments as Map<Object?, Object?>;
      final key = args['key'] as String;
      scope ??= key;
      expect(key, scope);
      if (call.method == 'retainPersonalSounds') {
        final accessible = args['channelIds'] as List<Object?>;
        rules.removeWhere((id, _) => !accessible.contains(id));
        return null;
      }
      switch (call.method) {
        case 'personalSounds':
          return rules.values.toList();
        case 'openPersonalSound':
          expect(args['origin'], eg.selfAccount.realmUrl.origin);
          final id = args['channelId'] as int;
          actions.add('open:$id');
          if (limit) return 'limitReached';
          rules[id] = {'channelId': id, 'code': 'abcdef123456', 'state': 'enabled'};
          return 'channel';
        case 'testPersonalSound':
          actions.add('test:${args['channelId']}');
          return 'submitted';
        case 'disablePersonalSound':
          final id = args['channelId'] as int;
          actions.add('disable:$id');
          rules.remove(id);
          return true;
        default:
          fail('Unexpected NTF operation ${call.method}');
      }
    });
    testBinding.debugNtfNative = const MethodChannelNtfNative();
    final channels = [
      eg.subscription(eg.stream(streamId: 42, name: 'Operations')),
      eg.subscription(eg.stream(streamId: 43, name: 'Projects')),
      eg.subscription(eg.stream(streamId: 44, name: 'Archived ops', isArchived: true)),
    ];
    await testBinding.globalStore.add(eg.selfAccount, eg.initialSnapshot(
      streams: channels, subscriptions: channels));
    final store = await testBinding.globalStore.perAccount(eg.selfAccount.id);
    final api = store.connection as FakeApiConnection;
    api.takeRequests();
    await tester.pumpWidget(TestZulipApp(accountId: eg.selfAccount.id,
      child: NtfSoundSettingsPage(account: eg.selfAccount)));
    await tester.pumpAndSettle();
    // A built ListView child may still be outside the viewport. Settle the
    // scroll before tapping so the test exercises the real hit target.
    Future<void> tapInList(Finder target) async {
      await tester.scrollUntilVisible(target, 100);
      await tester.ensureVisible(target);
      await tester.pumpAndSettle();
      expect(target.hitTestable(), findsOneWidget);
      await tester.tap(target);
      await tester.pumpAndSettle();
    }

    await tapInList(find.text('Individual sounds'));
    expect(find.text('No individual rules configured'), findsOneWidget);
    expect(actions, isEmpty);

    Future<void> select(String name) async {
      await tapInList(find.text('Add'));
      await tester.enterText(find.byType(TextField), name);
      await tester.pumpAndSettle();
    }
    await select('opeRA');
    expect(find.text('Operations'), findsOneWidget);
    expect(find.text('Projects'), findsNothing);
    expect(find.text('Archived ops'), findsNothing);
    final operations = find.widgetWithText(ListTile, 'Operations');
    expect(operations.hitTestable(), findsOneWidget);
    await tester.tap(operations);
    await tester.pumpAndSettle();
    expect(actions, isEmpty);
    await tester.tap(find.widgetWithText(TextButton, 'Configure in Android').last);
    await tester.pumpAndSettle();
    expect(actions, ['open:42']);
    expect(find.text('Operations'), findsOneWidget);
    expect(find.textContaining('abcdef123456'), findsOneWidget);
    expect(find.text('Projects'), findsNothing);
    await tapInList(find.text('Test'));
    expect(actions, ['open:42', 'test:42']);
    expect(find.textContaining('not a delivery test'), findsOneWidget);

    await tapInList(find.text('Use ordinary sound'));
    expect(actions, ['open:42', 'test:42']);
    await tester.tap(find.text('Remove rule'));
    await tester.pumpAndSettle();
    expect(actions, ['open:42', 'test:42', 'disable:42']);
    expect(find.text('No individual rules configured'), findsOneWidget);
    expect(rules, isEmpty);

    limit = true;
    await select('Projects');
    // The exact query is also rendered by EditableText. Tap only the
    // matching channel result, never the editable search input.
    final projects = find.widgetWithText(ListTile, 'Projects');
    expect(projects.hitTestable(), findsOneWidget);
    await tester.tap(projects);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(TextButton, 'Configure in Android').last);
    await tester.pumpAndSettle();
    expect(actions.last, 'open:43');
    expect(find.textContaining('Limit: 20 rules per installation'), findsOneWidget);
    expect(rules, isEmpty);
    expect(api.takeRequests(), isEmpty);
  });

  testWidgets('known channel loss cannot restore a stale in-flight rule list', (tester) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    addTearDown(testBinding.reset);
    final messenger = tester.binding.defaultBinaryMessenger;
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    final stale = Completer<Object?>();
    final row = {'channelId': 42, 'code': 'abcdef123456', 'state': 'enabled'};
    var rules = [row];
    var reads = 0;
    messenger.setMockMethodCallHandler(channel, (call) async {
      final args = call.arguments as Map<Object?, Object?>;
      if (call.method == 'retainPersonalSounds') {
        final accessible = args['channelIds'] as List<Object?>;
        rules = rules.where((rule) => accessible.contains(rule['channelId'])).toList();
        return null;
      }
      expect(call.method, 'personalSounds');
      return ++reads == 1 ? stale.future : rules;
    });
    testBinding.debugNtfNative = const MethodChannelNtfNative();
    final channel42 = eg.subscription(eg.stream(streamId: 42, name: 'Operations'));
    await testBinding.globalStore.add(eg.selfAccount, eg.initialSnapshot(
      streams: [channel42], subscriptions: [channel42]));
    final store = await testBinding.globalStore.perAccount(eg.selfAccount.id);
    await tester.pumpWidget(TestZulipApp(accountId: eg.selfAccount.id,
      child: NtfPersonalSoundsPage(account: eg.selfAccount)));
    await tester.pump();
    await tester.pump(Duration.zero);
    expect(reads, 1);
    // Synthetic reuse of the numeric ID exercises the same stale-read race as
    // a revoke/restore before the old IPC returns. It must not restore a rule.
    await store.handleEvent(ChannelDeleteEvent(id: 1, channelIds: [42]));
    await tester.pump();
    await store.handleEvent(ChannelCreateEvent(id: 2, streams: [eg.stream(streamId: 42, name: 'Operations')]));
    await tester.pump();
    stale.complete([row]);
    await tester.pumpAndSettle();
    expect(reads, greaterThanOrEqualTo(2));
    expect(rules, isEmpty);
    expect(find.text('No individual rules configured'), findsOneWidget);
    expect(find.textContaining('abcdef123456'), findsNothing);
  });
}
