import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:zulip/ntf/native.dart';
import 'package:zulip/widgets/settings.dart';
import 'package:zulip/widgets/store.dart';

import '../example_data.dart' as eg;
import '../model/binding.dart';
import 'test_app.dart';

void main() {
  TestZulipBinding.ensureInitialized();
  const channel = MethodChannel('com.zulip.flutter/ntf');

  Future<void> prepare(WidgetTester tester,
      Future<Object?> Function(MethodCall) handler, {bool secondAccount = false}) async {
    final messenger = tester.binding.defaultBinaryMessenger;
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    addTearDown(testBinding.reset);
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
    testBinding.debugNtfNative = const MethodChannelNtfNative();
    await testBinding.globalStore.add(eg.selfAccount, eg.initialSnapshot());
    if (secondAccount) {
      await testBinding.globalStore.add(eg.otherAccount, eg.initialSnapshot(
        realmUsers: [eg.otherUser]));
    }
    messenger.setMockMethodCallHandler(channel, (call) {
      expect(call.method, 'status');
      expect((call.arguments as Map).keys, ['key']);
      return handler(call);
    });
  }

  Future<void> showSettings(WidgetTester tester) async {
    await tester.pumpWidget(TestZulipApp(accountId: eg.selfAccount.id,
      child: const SettingsPage()));
    await tester.pumpAndSettle();
  }

  Future<void> tick(WidgetTester tester) async {
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
  }

  testWidgets('managed account settings show connection independently of permission', (tester) async {
    await prepare(tester, (_) async =>
      {'connection': 'connected', 'notificationsAllowed': false});
    await showSettings(tester);
    expect(find.text('Notification connection'), findsOneWidget);
    expect(find.text('Connected'), findsOneWidget);
    expect(find.text('Android notifications disabled'), findsOneWidget);
  });

  testWidgets('status follows local snapshots, including failure, recovery and unknown', (tester) async {
    Object? snapshot = {'connection': 'connecting', 'notificationsAllowed': true};
    var error = false;
    await prepare(tester, (_) async {
      if (error) throw PlatformException(code: 'ntf_operation_failed');
      return snapshot;
    });
    await showSettings(tester);
    expect(find.text('Connecting / retrying'), findsOneWidget);

    for (final (code, label) in [
      ('offline', 'No network'),
      ('failed', 'Connection failed'),
      ('notConfigured', 'Not configured'),
      ('connected', 'Connected'),
      ('futureState', 'Status unknown'),
    ]) {
      snapshot = {'connection': code, 'notificationsAllowed': true};
      await tick(tester);
      expect(find.text(label), findsOneWidget);
    }
    snapshot = {'connection': 'connected'};
    await tick(tester);
    expect(find.text('Connected'), findsOneWidget);
    expect(find.text('Android notification permission unknown'), findsOneWidget);

    error = true;
    await tick(tester);
    expect(find.text('Connected'), findsNothing);
    expect(find.text('Status unknown'), findsOneWidget);
    error = false;
    snapshot = null;
    await tick(tester);
    expect(find.text('Notification connection'), findsNothing);
  });

  testWidgets('ordinary account has no custom row, including when native ownership is unknown', (tester) async {
    var error = true;
    await prepare(tester, (_) async {
      if (error) throw PlatformException(code: 'ntf_operation_failed');
      return null;
    });
    await showSettings(tester);
    expect(find.text('Notification connection'), findsNothing);
    expect(find.text('System'), findsOneWidget);
    error = false;
    await tick(tester);
    expect(find.text('Notification connection'), findsNothing);
  });

  testWidgets('an outstanding status request does not indefinitely retain success or overlap', (tester) async {
    var reads = 0;
    final pending = Completer<Object?>();
    await prepare(tester, (_) async {
      if (++reads == 1) return {'connection': 'connected', 'notificationsAllowed': true};
      return pending.future;
    });
    await showSettings(tester);
    await tick(tester);
    expect(reads, 2);
    await tick(tester);
    expect(reads, 2);
    expect(find.text('Connected'), findsNothing);
    expect(find.text('Status unknown'), findsOneWidget);
    pending.complete({'connection': 'offline', 'notificationsAllowed': true});
    await tester.pumpAndSettle();
    expect(find.text('No network'), findsOneWidget);
  });

  testWidgets('late snapshot for one account cannot change another account', (tester) async {
    String? firstKey;
    final late = Completer<Object?>();
    var firstReads = 0;
    await prepare(tester, (call) async {
      final key = (call.arguments as Map)['key'] as String;
      firstKey ??= key;
      if (key == firstKey) {
        if (++firstReads == 1) return {'connection': 'connected', 'notificationsAllowed': true};
        return late.future;
      }
      return {'connection': 'offline', 'notificationsAllowed': false};
    }, secondAccount: true);
    await showSettings(tester);
    expect(find.text('Connected'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
    expect(firstReads, 2);
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    unawaited(navigator.push(MaterialPageRoute<void>(builder: (_) =>
      PerAccountStoreWidget(accountId: eg.otherAccount.id, child: const SettingsPage()))));
    await tester.pumpAndSettle();
    expect(find.text('No network'), findsOneWidget);
    late.complete({'connection': 'failed', 'notificationsAllowed': true});
    await tester.pumpAndSettle();
    expect(find.text('Connection failed'), findsNothing);
    expect(find.text('No network'), findsOneWidget);
    expect(find.text('Android notifications disabled'), findsOneWidget);
  });

  testWidgets('local sampling pauses offstage and in background, and resumes fresh', (tester) async {
    var reads = 0;
    var snapshot = 'connected';
    await prepare(tester, (_) async {
      reads++;
      return {'connection': snapshot, 'notificationsAllowed': true};
    });
    await showSettings(tester);
    expect(reads, 1);
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    unawaited(navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold())));
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 9));
    expect(reads, 1);
    snapshot = 'offline';
    navigator.pop();
    await tester.pumpAndSettle();
    expect(reads, 2);
    expect(find.text('No network'), findsOneWidget);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    await tester.pump(const Duration(seconds: 9));
    expect(reads, 2);
    snapshot = 'failed';
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(reads, 3);
    expect(find.text('Connection failed'), findsOneWidget);
  });
}
