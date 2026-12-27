import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart' as http_testing;
import 'package:zulip/notifications/receive.dart';
import 'package:zulip/ntf/enrollment.dart';
import 'fake_native.dart';
import 'tap_test.dart' show scope;

import '../example_data.dart' as eg;
import '../fake_async.dart';
import '../model/binding.dart';
import '../notifications/android_display_test.dart' as display;
import '../test_images.dart';

void main() {
  TestZulipBinding.ensureInitialized();

  test('FCM delivery is suppressed only for the managed account, foreground and background',
    () => http.runWithClient(() => awaitFakeAsync((async) async {
      final managed = eg.selfAccount.copyWith(id: 1,
        realmUrl: Uri.parse('https://managed.invalid'));
      final ordinary = eg.selfAccount.copyWith(id: 2,
        realmUrl: Uri.parse('https://unrelated.invalid'));
      addTearDown(testBinding.reset);
      final native = FakeNative();
      testBinding.debugNtfNative = native;
      addTearDown(native.changed.close);
      native.records[scope(managed)] = const NtfRecord(botId: 77,
        baseUrl: 'https://ntfy.invalid', topic: 'zulip_0123456789abcdefghijklmnopqrstuv',
        retryAt: 0, managed: true).encode();
      addTearDown(NotificationService.debugReset);
      for (final account in [managed, ordinary]) {
        await testBinding.globalStore.add(account, eg.initialSnapshot(zulipFeatureLevel: 467));
      }
      testBinding.firebaseMessagingInitialToken = 'synthetic-fcm';
      NotificationService.debugBackgroundIsolateIsLive = false;
      await NotificationService.instance.start();

      for (final messages in [testBinding.firebaseMessaging.onMessage,
          testBinding.firebaseMessaging.onBackgroundMessage]) {
        final message = eg.streamMessage();
        messages.add(await display.encodeFcmMessage(display.legacyMessageFcmMessage(
          message, account: managed, streamName: 'Test')));
        async.flushMicrotasks();
        expect(testBinding.androidNotificationHost.activeNotifications, isEmpty);
        messages.add(await display.encodeFcmMessage(display.legacyMessageFcmMessage(
          message, account: ordinary, streamName: 'Test')));
        async.flushMicrotasks();
        expect(testBinding.androidNotificationHost.activeNotifications, isNotEmpty);
        testBinding.androidNotificationHost.clearActiveNotifications();
      }
      // A confirmed invalidation restores the ordinary foreground FCM path.
      await native.invalidate(scope(managed));
      testBinding.firebaseMessaging.onMessage.add(await display.encodeFcmMessage(
        display.legacyMessageFcmMessage(eg.streamMessage(), account: managed, streamName: 'Test')));
      async.flushMicrotasks();
      expect(testBinding.androidNotificationHost.activeNotifications, isNotEmpty);
    }), () => http_testing.MockClient(
      (_) async => http.Response.bytes(kSolidBlueAvatar, 200))));

  for (final logout in [false, true]) {
  test('FCM awaiting avatar is not displayed after ${logout ? 'native logout' : 'NTF activation'}', () {
    final avatar = Completer<http.Response>();
    var requested = false;
    return http.runWithClient(() => awaitFakeAsync((async) async {
      final account = eg.selfAccount.copyWith(id: 1,
        realmUrl: Uri.parse('https://managed.invalid'));
      addTearDown(testBinding.reset);
      addTearDown(NotificationService.debugReset);
      final native = FakeNative();
      testBinding.debugNtfNative = native;
      addTearDown(native.changed.close);
      await testBinding.globalStore.add(account, eg.initialSnapshot(zulipFeatureLevel: 467));
      testBinding.firebaseMessagingInitialToken = 'synthetic-fcm';
      NotificationService.debugBackgroundIsolateIsLive = false;
      await NotificationService.instance.start();
      testBinding.firebaseMessaging.onMessage.add(await display.encodeFcmMessage(
        display.legacyMessageFcmMessage(eg.streamMessage(), account: account, streamName: 'Test')));
      async.flushMicrotasks();
      expect(requested, isTrue);
      if (logout) {
        await native.remove(scope(account)); // another engine has begun logout
      } else {
        native.records[scope(account)] = const NtfRecord(botId: 77,
          baseUrl: 'https://ntfy.invalid', topic: 'zulip_0123456789abcdefghijklmnopqrstuv',
          retryAt: 0, managed: true).encode();
      }
      avatar.complete(http.Response.bytes(kSolidBlueAvatar, 200));
      async.flushMicrotasks();
      expect(testBinding.androidNotificationHost.activeNotifications, isEmpty);
    }), () => http_testing.MockClient((_) {
      requested = true;
      return avatar.future;
    }));
  });
  }
}
