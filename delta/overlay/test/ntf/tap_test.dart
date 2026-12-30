import 'dart:convert';
import 'dart:io';

import 'package:checks/checks.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/host/notifications.dart';
import 'package:zulip/model/localizations.dart';
import 'package:zulip/model/message_list.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/model/push_device.dart';
import 'package:zulip/model/store.dart';
import 'package:zulip/notifications/open.dart';
import 'package:zulip/ntf/enrollment.dart';
import 'fake_native.dart';
import 'package:zulip/ntf/tap.dart';
import 'package:zulip/widgets/app.dart';
import 'package:zulip/widgets/message_list.dart';
import 'package:zulip/widgets/page.dart';

import '../api/fake_api.dart';
import '../example_data.dart' as eg;
import '../model/binding.dart';
import '../test_navigation.dart';

const realm = 'https://zulip.example.invalid';

String scope(Account account) => sha256.convert(utf8.encode(jsonEncode([
  account.realmUrl.origin, account.userId, account.id,
]))).toString();

Uri eventUrl(Account account, String click) => Uri(
  scheme: 'zulip', host: 'notification',
  pathSegments: ['ntf', scope(account), 'synthetic001'],
  queryParameters: {'click': click});

void main() {
  TestZulipBinding.ensureInitialized();
  final user1 = eg.user(userId: 42);
  final user2 = eg.user(userId: 43);
  final first = eg.account(id: 1, realmUrl: Uri.parse(realm), user: user1);
  final second = eg.account(id: 2, realmUrl: Uri.parse(realm), user: user2);
  final other = eg.account(id: 3, realmUrl: Uri.parse('https://other.invalid'), user: user1);

  void setManaged(List<Account> accounts) {
    final native = FakeNative();
    for (final account in accounts) {
      native.records[scope(account)] = const NtfRecord(botId: 77,
        baseUrl: 'https://ntfy.invalid', topic: 'zulip_0123456789abcdefghijklmnopqrstuv',
        retryAt: 0, managed: true).encode();
    }
    testBinding.debugNtfNative = native;
    addTearDown(() async {
      testBinding.debugNtfNative = null;
      await native.changed.close();
    });
  }

  test('channel click contract shared with native sound routing', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    final port = eg.account(id: 4, realmUrl: Uri.parse('$realm:8443'), user: user1);
    final accounts = [first, other, port];
    final store = eg.globalStore(accounts: accounts);
    addTearDown(store.dispose);
    setManaged(accounts);
    final fixture = File('android/app/src/test/resources/ntf-channel-clicks.tsv');
    final lines = await fixture.readAsLines();
    expect(lines, hasLength(36));
    for (final (index, line) in lines.indexed) {
      final [expected, origin, click] = line.split('\t');
      final account = accounts.singleWhere((a) => a.realmUrl.origin == origin);
      final result = await parseNtfTap(eventUrl(account, click), store);
      final narrow = result?.narrow;
      expect(narrow is TopicNarrow ? narrow.channelId : null,
        expected == '-' ? null : int.parse(expected), reason: 'Fixture ${index + 1}');
    }
  });

  group('account-scoped NTF tap', () {
    late GlobalStore store;

    setUp(() {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      store = eg.globalStore(accounts: [first, second, other]);
      setManaged([first, second]);
      addTearDown(() {
        store.dispose();
        debugDefaultTargetPlatformOverride = null;
      });
    });

    test('use stable channel ID and Unicode topic, including empty topic', () async {
      for (final (operand, topic) in [
        ('.C3.BC.20.2F.20.25.28.29.2E', 'ü / %().'),
        ('', ''),
      ]) {
        final destination = (await parseNtfTap(eventUrl(second,
          '$realm/#narrow/channel/3-dev-ops/topic/$operand/near/101'), store))!;
        check(destination.account.id).equals(second.id);
        check(destination.narrow).equals(TopicNarrow(3, TopicName(topic)));
        check(destination.messageId).equals(101);
      }
    });

    test('keep full DM membership and target account', () async {
      for (final (operand, ids) in [('43', [43]), ('10,43', [10, 43]), ('10,42,43-group', [10, 42, 43])]) {
        final destination = (await parseNtfTap(eventUrl(second,
          '$realm/#narrow/dm/$operand/near/102'), store))!;
        check(destination.account.id).equals(second.id);
        check(destination.narrow).equals(DmNarrow(allRecipientIds: ids, selfUserId: 43));
        check(destination.messageId).equals(102);
      }
    });

    test('reject wrong origin, incomplete/malformed addressing, stale account and unrelated realm', () async {
      for (final click in [
        'http://zulip.example.invalid/#narrow/dm/10,43/near/1',
        'https://other.invalid/#narrow/dm/10,43/near/1',
        'https://user@zulip.example.invalid/#narrow/dm/10,43/near/1',
        '$realm:444/#narrow/dm/10,43/near/1',
        '$realm/?q=1#narrow/dm/10,43/near/1',
        '$realm/#narrow/dm/10,43/near/0',
        '$realm/#narrow/dm/10,43/near/9223372036854775808',
        '$realm/#narrow/dm/10,42/near/1',
        '$realm/#narrow/dm/10,43,43-group/near/1',
        '$realm/#narrow/dm/43,10/near/1',
        '$realm/#narrow/dm/10,43-group/near/1',
        '$realm/#narrow/channel/-3-dev/topic/a/near/1',
        '$realm/#narrow/channel/3-dev/topic/.FF/near/1',
        '$realm/#narrow/channel/3-dev/topic/test%2Fnear/near/1',
        '$realm/#narrow/channel/3-dev/topic/a/near/1/is/starred',
        'https://zulip.example.invalid.evil.invalid/#narrow/dm/10,43/near/1',
        'javascript:alert(1)',
        '',
      ]) {
        check(await parseNtfTap(eventUrl(second, click), store)).isNull();
      }
      final valid = '$realm/#narrow/dm/10,43/near/1';
      final stale = second.copyWith(id: 1002);
      check(await parseNtfTap(eventUrl(stale, valid), store)).isNull();
      check(await parseNtfTap(eventUrl(other, valid), store)).isNull();
      check(await parseNtfTap(eventUrl(second, valid).replace(query: 'click=x&click=y'), store)).isNull();
      check(await parseNtfTap(eventUrl(second, valid).replace(query: ''), store)).isNull();
    });
  });

  test('explain request failure for a managed account and numeric anchor',
    () async {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      setManaged([first]);
      final global = eg.globalStore();
      addTearDown(global.dispose);
      await global.add(first, eg.initialSnapshot(realmUsers: [user1, user2]));
      final store = await global.perAccount(first.id);
      final connection = store.connection as FakeApiConnection;
      final model = MessageListView.init(store: store,
        narrow: TopicNarrow(123456, TopicName('unavailable')), anchor: NumericAnchor(101));
      addTearDown(model.dispose);
      connection.prepare(httpStatus: 400,
        json: {'result': 'error', 'msg': 'Invalid channel', 'code': 'BAD_REQUEST'});
      await model.fetchInitial();
      check(model.initialFetchFailed).isTrue();
      check(model.fetched).isFalse();
    });

  testWidgets('open the correct account and message before navigator ready',
    variant: const TargetPlatformVariant({TargetPlatform.android}), (tester) async {
      addTearDown(testBinding.reset);
      setManaged([first, second]);
      addTearDown(NotificationOpenService.debugReset);
      PushDeviceManager.debugAutoPause = true;
      addTearDown(() => PushDeviceManager.debugAutoPause = false);
      MessageListPage.debugEnableMarkReadOnScroll = false;
      addTearDown(MessageListPage.debugReset);
      await testBinding.globalStore.add(first, eg.initialSnapshot(realmUsers: [user1, user2]));
      await testBinding.globalStore.add(second, eg.initialSnapshot(realmUsers: [user1, user2]));
      await testBinding.globalStore.setLastVisitedAccount(first.id);
      final pushed = <Route<dynamic>>[];
      final observer = TestNavigatorObserver()..onPushed = (route, previous) => pushed.add(route);
      NotificationOpenService.instance.start();
      await tester.pumpWidget(ZulipApp(navigatorObservers: [observer]));
      testBinding.notificationPigeonApi.addNotificationTapEvent(AndroidNotificationTapEvent(
        dataUrl: eventUrl(second, '$realm/#narrow/dm/42,43/near/101').toString()));
      await tester.idle();
      check(ZulipApp.ready.value).isFalse();
      await tester.pump();
      final route = pushed.whereType<MaterialAccountWidgetRoute>()
        .lastWhere((route) => route.page is MessageListPage);
      check(route.accountId).equals(second.id);
      final page = route.page as MessageListPage;
      check(page.initNarrow).equals(DmNarrow.withUser(42, selfUserId: 43));
      check(page.initAnchorMessageId).equals(101);
    });

  testWidgets('explain an inaccessible conversation on a warm tap',
    variant: const TargetPlatformVariant({TargetPlatform.android}), (tester) async {
      addTearDown(testBinding.reset);
      setManaged([first, second]);
      addTearDown(NotificationOpenService.debugReset);
      PushDeviceManager.debugAutoPause = true;
      addTearDown(() => PushDeviceManager.debugAutoPause = false);
      MessageListPage.debugEnableMarkReadOnScroll = false;
      addTearDown(MessageListPage.debugReset);
      await testBinding.globalStore.add(first, eg.initialSnapshot(realmUsers: [user1, user2]));
      final store = await testBinding.globalStore.perAccount(first.id);
      final connection = store.connection as FakeApiConnection;
      NotificationOpenService.instance.start();
      await tester.pumpWidget(ZulipApp());
      await tester.pumpAndSettle();
      check(ZulipApp.ready.value).isTrue();

      connection.prepare(httpStatus: 400,
        json: {'result': 'error', 'msg': 'Invalid channel', 'code': 'BAD_REQUEST'});
      testBinding.notificationPigeonApi.addNotificationTapEvent(AndroidNotificationTapEvent(
        dataUrl: eventUrl(first, '$realm/#narrow/channel/123456-unknown/topic/a/near/101').toString()));
      await tester.pumpAndSettle();

      check(find.text(GlobalLocalizations.zulipLocalizations.errorNetworkRequestFailed)
        .evaluate()).length.equals(1);
      check(find.byType(MessageListPage).evaluate()).length.equals(1);
    });

}
