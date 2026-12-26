import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart' as http_testing;
import 'package:zulip/notifications/receive.dart';
import 'package:zulip/ntf/accounts.dart';
import 'package:zulip/ntf/enrollment.dart';

import '../example_data.dart' as eg;
import '../fake_async.dart';
import '../model/binding.dart';
import '../notifications/android_display_test.dart' as display;
import '../test_images.dart';

void main() {
  TestZulipBinding.ensureInitialized();

  // Run additionally with synthetic --dart-define values (see NTF-02 runbook).
  test('FCM delivery is suppressed only for the managed account, foreground and background',
    skip: !ntfConfigured,
    () => http.runWithClient(() => awaitFakeAsync((async) async {
      final deployment = NtfDeployment.configured!;
      final managed = eg.selfAccount.copyWith(id: 1,
        realmUrl: Uri.parse(deployment.realmOrigin));
      final ordinary = eg.selfAccount.copyWith(id: 2,
        realmUrl: Uri.parse('https://unrelated.invalid'));
      addTearDown(testBinding.reset);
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
    }), () => http_testing.MockClient(
      (_) async => http.Response.bytes(kSolidBlueAvatar, 200))));
}
