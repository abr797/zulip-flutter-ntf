// QA-only, actual production Dart routing and registration seams with fake
// native durable state, API and Firebase adapters. No live Firebase claim.
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart' as http_testing;
import 'package:zulip/api/notifications.dart';
import 'package:zulip/notifications/receive.dart';
import 'package:zulip/ntf/enrollment.dart';

import 'api/fake_api.dart';
import 'example_data.dart' as eg;
import 'fake_async.dart';
import 'model/binding.dart';
import 'model/store_checks.dart';
import 'notifications/android_display_test.dart' as display;
import 'ntf/fake_native.dart';
import 'ntf/tap_test.dart' show scope;
import 'test_images.dart';

const pending = NtfRecord(botId: 77, baseUrl: 'https://ntfy.invalid',
  topic: 'zulip_0123456789abcdefghijklmnopqrstuv', retryAt: 0);

void main() {
  TestZulipBinding.ensureInitialized();

  for (final encrypted in [false, true]) {
    final protocol = encrypted ? 'E2EE' : 'legacy';
    test('$protocol FCM before activation, managed and after revocation', () =>
      http.runWithClient(() => awaitFakeAsync((async) async {
        final managed = eg.selfAccount.copyWith(id: 1,
          realmUrl: Uri.parse('https://managed.invalid'));
        final ordinary = eg.selfAccount.copyWith(id: 2,
          realmUrl: Uri.parse('https://ordinary.invalid'));
        addTearDown(testBinding.reset);
        addTearDown(NotificationService.debugReset);
        final native = FakeNative();
        testBinding.debugNtfNative = native;
        addTearDown(native.changed.close);
        for (final account in [managed, ordinary]) {
          await testBinding.globalStore.add(account, eg.initialSnapshot(
            zulipFeatureLevel: encrypted ? 468 : 467));
          if (encrypted) {
            await testBinding.globalStore.pushKeys.perAccount(account.id).insertPushKey(
              eg.pushKey(account: account, pushKeyId: 100 + account.id).toCompanion(false));
          }
        }
        testBinding.firebaseMessagingInitialToken = 'synthetic-fcm';
        NotificationService.debugBackgroundIsolateIsLive = false;
        await NotificationService.instance.start();

        for (final phase in [0, 1, 2]) {
          if (phase == 1) {
            await native.write(scope(managed), pending.encode());
            await native.activate(scope(managed));
          } else if (phase == 2) {
            await native.invalidate(scope(managed));
          }
          for (final messages in [testBinding.firebaseMessaging.onMessage,
              testBinding.firebaseMessaging.onBackgroundMessage]) {
            for (final account in [managed, ordinary]) {
              final message = eg.streamMessage();
              final NotifPayloadWithIdentity payload = encrypted
                ? display.notifPayloadNewMessage(message, account: account, streamName: 'Test')
                : display.legacyMessageFcmMessage(message, account: account, streamName: 'Test');
              messages.add(await display.encodeFcmMessage(payload));
              async.flushMicrotasks();
              final notices = testBinding.androidNotificationHost.activeNotifications;
              if (phase == 1 && account.id == managed.id) {
                expect(notices, isEmpty);
              } else {
                expect(notices, isNotEmpty);
              }
              testBinding.androidNotificationHost.clearActiveNotifications();
            }
          }
        }
      }), () => http_testing.MockClient(
        (_) async => http.Response.bytes(kSolidBlueAvatar, 200))));

    test('$protocol token registration transitions without deleting Zulip account/device',
      () => awaitFakeAsync((async) async {
        addTearDown(testBinding.reset);
        addTearDown(NotificationService.debugReset);
        final native = FakeNative();
        testBinding.debugNtfNative = native;
        addTearDown(native.changed.close);
        final feature = encrypted ? 468 : 467;
        final account = eg.selfAccount.copyWith(
          realmUrl: Uri.parse('https://managed.invalid'), zulipFeatureLevel: feature);
        testBinding.firebaseMessagingInitialToken = 'synthetic-initial-fcm';
        testBinding.packageInfoResult = eg.packageInfo(packageName: 'io.github.abr797.pulse');
        await NotificationService.instance.start();
        testBinding.globalStore.useCachedApiConnections = true;
        await testBinding.globalStore.add(account, eg.initialSnapshot(zulipFeatureLevel: feature));
        final connection = testBinding.globalStore.apiConnectionFromAccount(account) as FakeApiConnection;
        connection.prepare(json: {});
        final store = await testBinding.globalStore.perAccount(account.id);
        final model = store.pushDevices;
        await model.refreshNtfPolicy();
        async.flushMicrotasks();
        final path = encrypted ? '/api/v1/mobile_push/register'
          : '/api/v1/users/me/android_gcm_reg_id';
        void registered(String token) {
          final request = connection.takeRequests().single as http.Request;
          expect(request.method, 'POST');
          expect(request.url.path, path);
          if (encrypted) {
            expect(request.bodyFields['token_kind'], 'fcm');
            expect(request.bodyFields['token_id'], NotificationService.computeTokenId(token));
            expect(request.bodyFields['device_id'], '${account.deviceId}');
            expect(request.bodyFields['encrypted_push_registration'], isNotEmpty);
          } else {
            expect(request.bodyFields['token'], token);
          }
        }
        registered('synthetic-initial-fcm');
        await native.write(scope(account), pending.encode());
        await native.activate(scope(account));
        if (!encrypted) connection.prepare(json: {});
        await model.refreshNtfPolicy();
        async.flushMicrotasks();
        if (encrypted) {
          expect(connection.takeRequests(), isEmpty);
        } else {
          final request = connection.takeRequests().single;
          expect(request.method, 'DELETE');
          expect(request.url.path, path);
          expect(store.account.possibleLegacyPushToken, isFalse);
        }
        expect(store.account.deviceId, account.deviceId);
        testBinding.firebaseMessaging.setToken('synthetic-rotated-fcm');
        async.flushMicrotasks();
        expect(connection.takeRequests(), isEmpty);
        await native.invalidate(scope(account));
        connection.prepare(json: {});
        await model.refreshNtfPolicy();
        async.flushMicrotasks();
        registered('synthetic-rotated-fcm');
        expect(store.account.deviceId, account.deviceId);
        expect(testBinding.globalStore.getAccount(account.id), isNotNull);
      }));
  }
}
