import 'dart:convert';

import 'package:checks/checks.dart';
import 'package:flutter_checks/flutter_checks.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';
import 'package:zulip/api/model/events.dart';
import 'package:zulip/api/model/model.dart';
import 'package:zulip/api/route/channels.dart';
import 'package:zulip/api/route/messages.dart';
import 'package:zulip/model/internal_link.dart';
import 'package:zulip/model/localizations.dart';
import 'package:zulip/model/narrow.dart';
import 'package:zulip/model/message_pins.dart';
import 'package:zulip/model/typing_status.dart';
import 'package:zulip/widgets/action_sheet.dart';
import 'package:zulip/widgets/compose_box.dart';
import 'package:zulip/widgets/content.dart';
import 'package:zulip/widgets/forward_message.dart';
import 'package:zulip/widgets/icons.dart';
import 'package:zulip/widgets/image.dart';
import 'package:zulip/widgets/message_list.dart';
import 'package:zulip/widgets/new_dm_sheet.dart';
import 'package:zulip/widgets/recent_dm_conversations.dart';
import 'package:zulip/widgets/share.dart';
import '../api/fake_api.dart';

import '../example_data.dart' as eg;
import '../model/binding.dart';
import '../model/test_store.dart';
import '../stdlib_checks.dart';
import '../test_images.dart';
import 'dialog_checks.dart';
import 'finders.dart';

import 'action_sheet_test.dart' show store, connection, setupToMessageActionSheet;

void main() {
  TestZulipBinding.ensureInitialized();
  TestWidgetsFlutterBinding.ensureInitialized();
  MessageListPage.debugEnableMarkReadOnScroll = false;
  group('pulse message actions', () {
    Finder findButtonForLabel(String label) =>
      find.descendant(of: find.byType(BottomSheet), matching: find.text(label));

    testWidgets('personal message pin action shows a compact topic header', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read],
        content: '<p>Important decision</p>');
      await setupToMessageActionSheet(tester, message: message, narrow: TopicNarrow.ofMessage(message),
        sender: eg.selfUser);
      connection.takeRequests();
      final button = findButtonForLabel('Pin message');
      check(button).findsOne();
      await tester.ensureVisible(button);
      connection.prepare(json: GetMessageResult(message: message).toJson());
      await tester.tap(button);
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsOne();
      check(connection.takeRequests()).single.isA<http.Request>()
        ..method.equals('GET')
        ..url.path.equals('/api/v1/messages/${message.id}');
    });

    testWidgets('personal message pins expand, open an unloaded anchor, and unpin', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read],
        content: '<p>Latest message</p>');
      final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser, flags: [MessageFlag.read],
        content: '<p>Earlier important message</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pumpAndSettle();
        });
      connection.takeRequests();
      final button = findButtonForLabel('Pin message');
      await tester.ensureVisible(button);
      connection.prepare(json: GetMessageResult(message: message).toJson());
      await tester.tap(button);
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (2)')).findsOne();
      connection.takeRequests();

      connection.prepare(json: GetMessageResult(message: message).toJson());
      connection.prepare(json: GetMessageResult(message: earlier).toJson());
      await tester.tap(find.byTooltip('Pinned messages (2)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Earlier important message'))).findsOne();
      connection.takeRequests();
      connection.prepare(json: eg.nearGetMessagesResult(anchor: earlier.id, foundOldest: true,
        foundNewest: true, messages: [earlier, message]).toJson());
      await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.text('Earlier important message')));
      await tester.pumpAndSettle();
      check(connection.takeRequests()).single.isA<http.Request>()
        ..method.equals('GET')
        ..url.path.equals('/api/v1/messages')
        ..url.queryParameters['anchor'].equals(earlier.id.toString());
      check(find.byType(BottomSheet)).findsNothing();

      connection.prepare(json: GetMessageResult(message: message).toJson());
      connection.prepare(json: GetMessageResult(message: earlier).toJson());
      await tester.tap(find.byTooltip('Pinned messages (2)'));
      await tester.pumpAndSettle();
      final unpin = find.byTooltip('Unpin message').first;
      // The next newest pin becomes the header. Revalidate it from the server.
      connection.prepare(json: GetMessageResult(message: earlier).toJson());
      await tester.tap(unpin);
      await tester.pumpAndSettle();
      await tester.tap(find.byTooltip('Unpin message').first);
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
      check(find.byTooltip('Pinned messages (2)')).findsNothing();
    });

    for (final groupDm in [false, true]) {
      testWidgets('personal message pin in ${groupDm ? 'group' : '1:1'} DM and context unpin', (tester) async {
        final recipients = [eg.otherUser, if (groupDm) eg.user()];
        final message = eg.dmMessage(from: eg.selfUser, to: recipients, flags: [MessageFlag.read],
          content: '<p>Private decision</p>');
        final narrow = DmNarrow.ofMessage(message, selfUserId: eg.selfUser.userId);
        await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser);
        connection.takeRequests();
        final button = findButtonForLabel('Pin message');
        await tester.ensureVisible(button);
        connection.prepare(json: GetMessageResult(message: message).toJson());
        await tester.tap(button);
        await tester.pumpAndSettle();
        check(find.byTooltip('Pinned messages (1)')).findsOne();
        check(connection.takeRequests()).single.isA<http.Request>().method.equals('GET');
        await tester.longPress(find.byType(MessageContent), warnIfMissed: false);
        await tester.pumpAndSettle();
        final unpin = findButtonForLabel('Unpin message');
        await tester.ensureVisible(unpin);
        await tester.tap(unpin);
        await tester.pumpAndSettle();
        check(find.byTooltip('Pinned messages (1)')).findsNothing();
        check(connection.takeRequests()).isEmpty();
      });
    }

    testWidgets('personal message pin action stays out of combined feed', (tester) async {
      final message = eg.streamMessage();
      await setupToMessageActionSheet(tester, message: message, narrow: const CombinedFeedNarrow());
      check(findButtonForLabel('Pin message')).findsNothing();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
    });

    testWidgets('personal message pin deletion hides a delayed preview and keeps unpin available', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
      final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser,
        flags: [MessageFlag.read], content: '<p>Do not reveal deleted text</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(delay: const Duration(seconds: 5), json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pump();
        });
      connection.takeRequests();
      await store.handleEvent(eg.deleteMessageEvent([earlier]));
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 6));
      check(find.text('Do not reveal deleted text')).findsNothing();
      check(find.text('Message unavailable')).findsOne();
      check(find.byTooltip('Pinned messages (1)')).findsOne();

      await tester.tap(find.byTooltip('Pinned messages (1)'));
      await tester.pumpAndSettle();
      final unavailable = find.descendant(of: find.byType(BottomSheet), matching: find.text('Message unavailable'));
      check(unavailable).findsOne();
      await tester.tap(unavailable);
      await tester.pumpAndSettle();
      check(find.byType(BottomSheet)).findsOne();
      await tester.tap(find.byTooltip('Unpin message'));
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
      check(connection.takeRequests()).isEmpty();
    });

    testWidgets('personal message pin API rejection never uses cached message text', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read],
        content: '<p>Content still in the ordinary history</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser);
      connection.takeRequests();
      connection.prepare(apiException: eg.apiBadRequest(message: 'Message unavailable'));
      await tester.ensureVisible(findButtonForLabel('Pin message'));
      await tester.tap(findButtonForLabel('Pin message'));
      await tester.pumpAndSettle();
      check(find.text('Message unavailable')).findsOne();
      check(connection.takeRequests()).single.isA<http.Request>().method.equals('GET');
      connection.prepare(apiException: eg.apiBadRequest(message: 'Message unavailable'));
      connection.prepare(apiException: eg.apiBadRequest(message: 'Message unavailable'));
      await tester.tap(find.byTooltip('Pinned messages (1)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet),
        matching: find.text('Content still in the ordinary history'))).findsNothing();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Message unavailable'))).findsOne();
      await tester.tap(find.byTooltip('Unpin message'));
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
      check(connection.takeRequests()).length.equals(2);
    });

    testWidgets('personal message pin loses access before delayed response and remains removable', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
      final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser,
        flags: [MessageFlag.read], content: '<p>Private preview after revocation</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final channel = store.streams[message.streamId]!;
          await store.handleEvent(ChannelUpdateEvent(id: 1, streamId: channel.streamId,
            name: channel.name, property: ChannelPropertyName.inviteOnly, value: true));
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(delay: const Duration(seconds: 5), json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pump();
        });
      connection.takeRequests();
      await store.handleEvent(SubscriptionRemoveEvent(id: 2, channelIds: [message.streamId]));
      check(store.selfHasContentAccess(store.streams[message.streamId]!)).isFalse();
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 6));
      check(find.text('Private preview after revocation')).findsNothing();
      check(find.text('Message unavailable')).findsOne();
      await tester.tap(find.byTooltip('Pinned messages (1)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Message unavailable'))).findsOne();
      await tester.tap(find.byTooltip('Unpin message'));
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
      check(connection.takeRequests()).isEmpty();
    });

    testWidgets('personal message pin follows a confirmed partial topic move', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
      final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser,
        flags: [MessageFlag.read], content: '<p>Moved important message</p>');
      final narrow = TopicNarrow.ofMessage(message);
      final destination = TopicNarrow(message.streamId, const TopicName('New topic'));
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pumpAndSettle();
        });
      connection.takeRequests();
      await store.handleEvent(eg.updateMessageEventMoveFrom(origMessages: [earlier],
        newTopic: destination.topic));
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (1)')).findsNothing();
      check(store.messagePins.forNarrow(narrow)).isEmpty();
      check(store.messagePins.forNarrow(destination).map((p) => p.messageId)).deepEquals([earlier.id]);
      check(connection.takeRequests()).isEmpty();
    });

    testWidgets('personal message pins show all ten after FIFO eviction', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
      final narrow = TopicNarrow.ofMessage(message);
      final examples = [for (var index = 1; index <= 11; index++)
        eg.streamMessage(id: message.id - index, sender: eg.selfUser,
          flags: [MessageFlag.read], content: '<p>Pin number $index</p>')];
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final pins = store.messagePins;
          await pins.load();
          for (final example in examples) {
            await pins.setPinned(MessagePin(narrow, example.id), true);
          }
          connection.prepare(json: GetMessageResult(message: examples.last).toJson());
          await tester.pumpAndSettle();
        });
      connection.takeRequests();
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      check(find.byTooltip('Pinned messages (10)')).findsOne();
      check(find.text('Pin number 11')).findsOne();
      for (final example in examples.skip(1).toList().reversed) {
        connection.prepare(json: GetMessageResult(message: example).toJson());
      }
      await tester.tap(find.byTooltip('Pinned messages (10)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Pin number 11'))).findsOne();
      final oldest = find.descendant(of: find.byType(BottomSheet), matching: find.text('Pin number 2'));
      await tester.scrollUntilVisible(oldest, 150,
        scrollable: find.descendant(of: find.byType(BottomSheet), matching: find.byType(Scrollable)));
      await tester.pumpAndSettle();
      check(oldest).findsOne();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Pin number 1'))).findsNothing();
      final requests = connection.takeRequests().whereType<http.Request>().toList();
      check(requests.map((request) => request.url.path).toSet().toList()..sort()).deepEquals(
        examples.skip(1).map((example) => '/api/v1/messages/${example.id}').toList()..sort());
      check(requests.every((request) => request.method == 'GET')).isTrue();
    });

    testWidgets('personal message pin denial in list invalidates header and permits retry', (tester) async {
      final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
      final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser,
        flags: [MessageFlag.read], content: '<p>Formerly authorized preview</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
        beforeLongPress: () async {
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pumpAndSettle();
        });
      connection.takeRequests();
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      check(find.text('Formerly authorized preview')).findsOne();
      connection.prepare(apiException: eg.apiBadRequest(message: 'Message unavailable'));
      await tester.tap(find.byTooltip('Pinned messages (1)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Message unavailable'))).findsOne();
      await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.text('Close')));
      await tester.pumpAndSettle();
      check(find.text('Formerly authorized preview')).findsNothing();
      check(find.text('Message unavailable')).findsOne();
      check(connection.takeRequests()).single.isA<http.Request>().method.equals('GET');

      // One fresh header GET and one fresh list GET, neither reusing old text.
      final updated = eg.streamMessage(id: earlier.id, sender: eg.selfUser,
        flags: [MessageFlag.read], content: '<p>Newly authorized preview</p>');
      connection.prepare(json: GetMessageResult(message: updated).toJson());
      connection.prepare(json: GetMessageResult(message: updated).toJson());
      await tester.tap(find.byTooltip('Pinned messages (1)'));
      await tester.pumpAndSettle();
      check(find.descendant(of: find.byType(BottomSheet), matching: find.text('Newly authorized preview'))).findsOne();
      await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.text('Close')));
      await tester.pumpAndSettle();
      check(find.text('Newly authorized preview')).findsOne();
      check(connection.takeRequests()).length.equals(2);
    });

    testWidgets('personal message pin revalidates after batched role changes', (tester) async {
      final self = eg.user(role: UserRole.member);
      final message = eg.streamMessage(sender: self, flags: [MessageFlag.read]);
      final earlier = eg.streamMessage(id: message.id - 1, sender: self,
        flags: [MessageFlag.read], content: '<p>Old response before revocation</p>');
      final narrow = TopicNarrow.ofMessage(message);
      await setupToMessageActionSheet(tester, message: message, narrow: narrow, selfUser: self, sender: self,
        subscribeChannel: false, beforeLongPress: () async {
          check(store.selfHasContentAccess(store.streams[message.streamId]!)).isTrue();
          final pins = store.messagePins;
          await pins.load();
          connection.prepare(delay: const Duration(seconds: 5), json: GetMessageResult(message: earlier).toJson());
          await pins.setPinned(MessagePin(narrow, earlier.id), true);
          await tester.pump();
        });
      connection.takeRequests();
      final originalRole = store.selfUser.role;
      await store.handleEvent(RealmUserUpdateEvent(id: 2, userId: store.selfUserId, role: UserRole.guest));
      check(store.selfHasContentAccess(store.streams[message.streamId]!)).isFalse();
      await store.handleEvent(RealmUserUpdateEvent(id: 3, userId: store.selfUserId, role: originalRole));
      check(store.selfHasContentAccess(store.streams[message.streamId]!)).isTrue();
      final updated = eg.streamMessage(id: earlier.id, sender: self,
        flags: [MessageFlag.read], content: '<p>Fresh response after restore</p>');
      connection.prepare(json: GetMessageResult(message: updated).toJson());
      await tester.tap(find.byType(BottomSheetDismissButton));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 6));
      check(find.text('Old response before revocation')).findsNothing();
      check(find.text('Fresh response after restore')).findsOne();
      check(connection.takeRequests()).single.isA<http.Request>().method.equals('GET');
    });

    for (final repin in [false, true]) {
      testWidgets('personal message pin late denial after list close ${repin ? 'ignores re-pin' : 'invalidates header'}', (tester) async {
        final message = eg.streamMessage(sender: eg.selfUser, flags: [MessageFlag.read]);
        final earlier = eg.streamMessage(id: message.id - 1, sender: eg.selfUser,
          flags: [MessageFlag.read], content: '<p>Previously visible preview</p>');
        final narrow = TopicNarrow.ofMessage(message);
        final pin = MessagePin(narrow, earlier.id);
        await setupToMessageActionSheet(tester, message: message, narrow: narrow, sender: eg.selfUser,
          beforeLongPress: () async {
            final pins = store.messagePins;
            await pins.load();
            connection.prepare(json: GetMessageResult(message: earlier).toJson());
            await pins.setPinned(pin, true);
            await tester.pumpAndSettle();
          });
        connection.takeRequests();
        await tester.tap(find.byType(BottomSheetDismissButton));
        await tester.pumpAndSettle();
        check(find.text('Previously visible preview')).findsOne();
        connection.prepare(delay: const Duration(seconds: 5),
          apiException: eg.apiBadRequest(message: 'Message unavailable'));
        await tester.tap(find.byTooltip('Pinned messages (1)'));
        await tester.pumpAndSettle();
        await tester.tap(find.descendant(of: find.byType(BottomSheet), matching: find.text('Close')));
        await tester.pumpAndSettle();
        if (repin) {
          await store.messagePins.setPinned(pin, false);
          await store.messagePins.setPinned(pin, true);
          final updated = eg.streamMessage(id: earlier.id, sender: eg.selfUser,
            flags: [MessageFlag.read], content: '<p>Newly pinned preview</p>');
          connection.prepare(json: GetMessageResult(message: updated).toJson());
          await tester.pumpAndSettle();
          // Flush the new GET's zero-duration response, without advancing
          // the still outstanding older request to its rejection.
          await tester.pump(const Duration(milliseconds: 100));
          await tester.pumpAndSettle();
          check(find.text('Newly pinned preview')).findsOne();
        }
        await tester.pump(const Duration(seconds: 6));
        await tester.pumpAndSettle();
        check(find.text('Previously visible preview')).findsNothing();
        check(find.text(repin ? 'Newly pinned preview' : 'Message unavailable')).findsOne();
        check(connection.takeRequests()).length.equals(repin ? 2 : 1);
      });
    }

    group('ForwardMessageButton', () {
      final l10n = GlobalLocalizations.zulipLocalizations;

      Future<void> tapForward(WidgetTester tester, {bool settle = true}) async {
        prepareBoringImageHttpClient();
        addTearDown(() { debugNetworkImageHttpClientProvider = null; });
        final button = findButtonForLabel('Forward message');
        await tester.ensureVisible(button);
        await tester.tap(button);
        await tester.pump();
        if (settle) await tester.pumpAndSettle();
      }

      Iterable<http.Request> sends(List<http.BaseRequest> requests) => requests
        .whereType<http.Request>()
        .where((r) => r.method == 'POST' && r.url.path == '/api/v1/messages');

      ComposeBoxController composer(WidgetTester tester) =>
        tester.state<ComposeBoxState>(find.byType(ComposeBox)).controller;

      testWidgets('forward is offered from combined feed without a compose box', (tester) async {
        final message = eg.streamMessage();
        await setupToMessageActionSheet(tester, message: message,
          narrow: const CombinedFeedNarrow());
        check(findButtonForLabel('Forward message')).findsOne();
      });

      for (final groupDm in [false, true]) {
        testWidgets('forward private message to ${groupDm ? 'group' : '1:1'} DM only after Send', (tester) async {
          TypingNotifier.debugEnable = false;
          addTearDown(TypingNotifier.debugReset);
          final sender = eg.user(fullName: 'Original Sender');
          final recipients = [eg.user(fullName: 'First Recipient'),
            if (groupDm) eg.user(fullName: 'Second Recipient')];
          final source = eg.dmMessage(from: sender, to: [eg.selfUser]);
          final sourceNarrow = DmNarrow.withUser(sender.userId, selfUserId: eg.selfUser.userId);
          final target = DmNarrow.withOtherUsers(recipients.map((u) => u.userId).toList(),
            selfUserId: eg.selfUser.userId);
          const markdown = '**original**\n```\ncode\n```';
          await setupToMessageActionSheet(tester, message: source, narrow: sourceNarrow,
            sender: sender, beforeLongPress: () async {
              await store.addUser(sender); // Replace the helper's generic DM-recipient fixture.
              await store.addUsers(recipients);
              if (groupDm) {
                final otherSelf = eg.user();
                await testBinding.globalStore.add(eg.account(id: 2001, user: otherSelf,
                  realmUrl: Uri.parse('https://other.example')),
                  eg.initialSnapshot(realmUsers: [otherSelf]), markLastVisited: false);
              }
              await store.addMessages([eg.dmMessage(from: eg.selfUser, to: recipients)]);
              composer(tester).content.text = 'source unsent draft';
              await tester.pump();
            });
          connection.takeRequests();
          connection.prepare(json: GetMessageResult(message: eg.dmMessage(id: source.id,
            from: sender, to: [eg.selfUser], contentMarkdown: markdown)).toJson());
          await tapForward(tester);
          check(find.textContaining('including from private chats')).findsOne();
          if (groupDm) {
            await tester.tap(find.descendant(of: find.byType(ShareSheet),
              matching: find.byType(RealmContentNetworkImage)));
            await tester.pumpAndSettle();
            check(find.byType(ChooseAccountForShareModal)).findsNothing();
          }
          check(connection.takeRequests()).single.isA<http.Request>()
            ..method.equals('GET')
            ..url.path.equals('/api/v1/messages/${source.id}')
            ..url.queryParameters['apply_markdown'].equals('false');

          await tester.tap(find.text(l10n.recentDmConversationsPageShortLabel));
          await tester.pumpAndSettle();
          connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
          final row = find.byWidgetPredicate((w) => w is RecentDmConversationsItem && w.narrow == target);
          check(row).findsOne();
          await tester.tap(row);
          await tester.pumpAndSettle();
          check(tester.widget<MessageListPage>(find.byType(MessageListPage)).initNarrow).equals(target);
          final quote = composer(tester).content.text;
          check(quote).contains('@_**Original Sender|${sender.userId}**');
          check(quote).contains('[said](${narrowLink(store, sourceNarrow, nearMessageId: source.id)}):');
          check(quote).contains(markdown);
          check(sends(connection.takeRequests())).isEmpty();

          connection.prepare(apiException: eg.apiBadRequest(message: 'synthetic rejected send'));
          await tester.tap(find.byIcon(ZulipIcons.send));
          await tester.pump(Duration.zero);
          final send = sends(connection.takeRequests()).single;
          check(send.bodyFields['type']).equals('direct');
          check(jsonDecode(send.bodyFields['to']!) as List).deepEquals(
            [eg.selfUser.userId, ...recipients.map((u) => u.userId)]..sort());
          check(send.bodyFields['content']).equals(quote.trim());
          await tester.tap(find.byWidget(checkErrorDialog(tester, expectedTitle: 'Message not sent')));
          await tester.pumpAndSettle();
          await tester.tap(find.text(l10n.messageNotSentLabel));
          await tester.pump();
          check(composer(tester).content.text).equals(quote.trim());
          check(sends(connection.takeRequests())).isEmpty();

          // Cancelling the recovered draft won't overwrite the source draft.
          await tester.pageBack();
          await tester.pumpAndSettle();
          check(composer(tester).content.text).equals('source unsent draft');
          check(sends(connection.takeRequests())).isEmpty();
          debugNetworkImageHttpClientProvider = null;
        });
      }

      testWidgets('forward to channel requires explicit topic and preserves Markdown', (tester) async {
        TypingNotifier.debugEnable = false;
        addTearDown(TypingNotifier.debugReset);
        final sourceChannel = eg.stream();
        final target = eg.stream(name: 'Forward destination', topicsPolicy: .disableEmptyTopic);
        final source = eg.streamMessage(stream: sourceChannel, topic: 'Source topic', sender: eg.selfUser);
        await setupToMessageActionSheet(tester, message: source, narrow: TopicNarrow.ofMessage(source),
          sender: eg.selfUser, beforeLongPress: () async {
            await store.addStream(target);
            await store.addSubscription(eg.subscription(target));
          });
        connection.takeRequests();
        connection.prepare(json: GetMessageResult(message: eg.streamMessage(id: source.id,
          stream: sourceChannel, topic: source.topic.apiName, sender: eg.selfUser,
          contentMarkdown: '**keep Markdown**')).toJson());
        await tapForward(tester);
        connection.takeRequests();
        connection.prepare(json: GetChannelTopicsResult(topics: [
          eg.getChannelTopicsEntry(name: 'Existing topic'),
        ]).toJson());
        await tester.tap(find.descendant(of: find.byType(ShareSheet), matching: find.text(target.name)));
        await tester.pumpAndSettle();
        check(find.text('Choose topic — #${target.name}')).findsOne();
        final input = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        await tester.tap(find.text('Choose topic'));
        await tester.pumpAndSettle();
        await tester.tap(find.byWidget(checkErrorDialog(tester, expectedTitle: 'Message not sent', allowOtherAlertDialogs: true)));
        await tester.pumpAndSettle();
        await tester.enterText(input, 'Exis');
        await tester.enterText(input, 'Existing');
        await tester.pumpAndSettle();
        check(find.text('Existing topic')).findsOne();
        await tester.tap(find.text('Existing topic'));
        await tester.pumpAndSettle();
        check(sends(connection.takeRequests())).isEmpty();
        connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
        await tester.tap(find.text('Choose topic'));
        await tester.pumpAndSettle();
        check(tester.widget<MessageListPage>(find.byType(MessageListPage)).initNarrow)
          .equals(TopicNarrow(target.streamId, const TopicName('Existing topic')));
        final quote = composer(tester).content.text;
        check(quote).contains('**keep Markdown**');
        check(sends(connection.takeRequests())).isEmpty();
        connection.prepare(json: SendMessageResult(id: 90001).toJson());
        await tester.tap(find.byIcon(ZulipIcons.send));
        await tester.pump(Duration.zero);
        final send = sends(connection.takeRequests()).single;
        check(send.bodyFields['type']).equals('channel');
        check(send.bodyFields['to']).equals(target.streamId.toString());
        check(send.bodyFields['topic']).equals('Existing topic');
        check(send.bodyFields['content']).equals(quote.trim());
        check(composer(tester).content.text).isEmpty();
        await store.handleEvent(eg.messageEvent(eg.streamMessage(id: 90001, stream: target,
          topic: 'Existing topic', sender: eg.selfUser),
          localMessageId: int.parse(send.bodyFields['local_id']!)));
        await tester.pumpAndSettle();
        check(sends(connection.takeRequests())).isEmpty();
        debugNetworkImageHttpClientProvider = null;
      });

      testWidgets('queue replacement while choosing new DM preserves forwarding draft', (tester) async {
        TypingNotifier.debugEnable = false;
        addTearDown(TypingNotifier.debugReset);
        final sender = eg.user(fullName: 'Original Sender');
        final target = eg.user(fullName: 'New recipient');
        final source = eg.dmMessage(from: sender, to: [eg.selfUser]);
        final sourceNarrow = DmNarrow.withUser(sender.userId, selfUserId: eg.selfUser.userId);
        await setupToMessageActionSheet(tester, message: source, narrow: sourceNarrow,
          sender: sender, initialUsers: [sender, target]);
        connection.takeRequests();
        connection.prepare(json: GetMessageResult(message: eg.dmMessage(id: source.id,
          from: sender, to: [eg.selfUser], contentMarkdown: 'forward across refresh')).toJson());
        await tapForward(tester);
        await tester.tap(find.text(l10n.recentDmConversationsPageShortLabel));
        await tester.pumpAndSettle();
        await tester.tap(find.text(l10n.newDmFabButtonLabel));
        await tester.pumpAndSettle();
        check(find.byType(NewDmPicker)).findsOne();

        final updateMachine = store.updateMachine!;
        updateMachine.debugPauseLoop();
        updateMachine.poll();
        updateMachine.debugPrepareLoopError(eg.apiExceptionBadEventQueueId());
        updateMachine.debugAdvanceLoop();
        await tester.idle();
        final refreshed = testBinding.globalStore.perAccountSync(store.accountId)!;
        check(refreshed).not((it) => it.identicalTo(store));
        final newConnection = refreshed.connection as FakeApiConnection;
        newConnection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: [source]).toJson());
        await tester.pumpAndSettle();
        check(find.byType(NewDmPicker)).findsOne();
        await tester.tap(find.ancestor(of: findText(target.fullName, includePlaceholders: false),
          matching: find.byType(InkWell)).first);
        await tester.pumpAndSettle();
        newConnection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
        await tester.tap(find.text(l10n.newDmSheetComposeButtonLabel));
        await tester.pumpAndSettle();
        check(tester.widget<MessageListPage>(find.byType(MessageListPage)).initNarrow)
          .equals(DmNarrow.withUser(target.userId, selfUserId: eg.selfUser.userId));
        check(composer(tester).content.text).contains('forward across refresh');
        check(sends(newConnection.takeRequests())).isEmpty();
      });

      testWidgets('topic autocomplete error keeps forwarding draft available for manual topic', (tester) async {
        TypingNotifier.debugEnable = false;
        addTearDown(TypingNotifier.debugReset);
        final sourceChannel = eg.stream();
        final target = eg.stream(name: 'Manual destination');
        final source = eg.streamMessage(stream: sourceChannel);
        await setupToMessageActionSheet(tester, message: source, narrow: TopicNarrow.ofMessage(source),
          beforeLongPress: () async {
            await store.addStream(target);
            await store.addSubscription(eg.subscription(target));
          });
        connection.takeRequests();
        connection.prepare(json: GetMessageResult(message: eg.streamMessage(id: source.id,
          stream: sourceChannel, topic: source.topic.apiName, contentMarkdown: 'forward despite failed autocomplete')).toJson());
        await tapForward(tester);
        connection.takeRequests();
        connection.prepare(apiException: eg.apiBadRequest(message: 'topics temporarily unavailable'));
        await tester.tap(find.descendant(of: find.byType(ShareSheet), matching: find.text(target.name)));
        await tester.pumpAndSettle();
        final input = find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField));
        await tester.enterText(input, 'Manual topic');
        await tester.pumpAndSettle();
        check(sends(connection.takeRequests())).isEmpty();
        connection.prepare(json: eg.newestGetMessagesResult(foundOldest: true, messages: []).toJson());
        await tester.tap(find.text('Choose topic'));
        await tester.pumpAndSettle();
        check(tester.widget<MessageListPage>(find.byType(MessageListPage)).initNarrow)
          .equals(TopicNarrow(target.streamId, const TopicName('Manual topic')));
        check(composer(tester).content.text).contains('forward despite failed autocomplete');
        check(sends(connection.takeRequests())).isEmpty();
        debugNetworkImageHttpClientProvider = null;
      });

      testWidgets('cancel pending source fetch never opens a destination or changes draft', (tester) async {
        TypingNotifier.debugEnable = false;
        addTearDown(TypingNotifier.debugReset);
        final source = eg.streamMessage();
        await setupToMessageActionSheet(tester, message: source, narrow: TopicNarrow.ofMessage(source),
          beforeLongPress: () async { composer(tester).content.text = 'existing draft'; await tester.pump(); });
        connection.takeRequests();
        connection.prepare(delay: const Duration(seconds: 3), json: GetMessageResult(message:
          eg.streamMessage(id: source.id, contentMarkdown: 'synthetic source')).toJson());
        await tapForward(tester, settle: false);
        await tester.pump(const Duration(milliseconds: 350));
        await tester.pump(const Duration(milliseconds: 350));
        check(find.text('Loading original message…')).findsOne();
        await tester.tap(find.descendant(of: find.byType(ForwardMessageSource),
          matching: find.widgetWithText(TextButton, l10n.dialogCancel)));
        await tester.pump(const Duration(seconds: 4));
        await tester.pumpAndSettle();
        check(find.byType(ShareSheet)).findsNothing();
        check(composer(tester).content.text).equals('existing draft');
        check(sends(connection.takeRequests())).isEmpty();
        debugNetworkImageHttpClientProvider = null;
      });

      testWidgets('unavailable source can retry or cancel, without a destination draft', (tester) async {
        final source = eg.streamMessage();
        await setupToMessageActionSheet(tester, message: source, narrow: TopicNarrow.ofMessage(source));
        connection.takeRequests();
        connection.prepare(apiException: eg.apiBadRequest(message: 'deleted'));
        await tapForward(tester);
        check(find.byType(ShareSheet)).findsNothing();
        await tester.tap(find.byWidget(checkErrorDialog(tester,
          expectedTitle: 'Could not fetch message to forward')));
        await tester.pumpAndSettle();
        check(find.text('Original message unavailable')).findsOne();
        check(find.text('Retry')).findsOne();
        check(sends(connection.takeRequests())).isEmpty();
        connection.prepare(json: GetMessageResult(message: eg.streamMessage(id: source.id,
          contentMarkdown: 'recovered')).toJson());
        await tester.tap(find.text('Retry'));
        await tester.pumpAndSettle();
        check(find.byType(ShareSheet)).findsOne();
        check(sends(connection.takeRequests())).isEmpty();
        debugNetworkImageHttpClientProvider = null;
      });
    });

  });
}
