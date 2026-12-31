import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:zulip/ntf/native.dart';
import 'package:zulip/widgets/ntf_sound_settings.dart';
import 'package:zulip/widgets/settings.dart';
import 'package:zulip/widgets/page.dart';
import 'package:zulip/widgets/store.dart';

import '../example_data.dart' as eg;
import '../model/binding.dart';
import 'test_app.dart';

void main() {
  TestZulipBinding.ensureInitialized();
  const channel = MethodChannel('com.zulip.flutter/ntf');

  Future<void> prepare(WidgetTester tester,
      Future<Object?> Function(MethodCall) handler, {bool secondAccount = false,
        bool allowTest = false, bool allowDiagnostics = false, bool allowSound = false}) async {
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
      // The per-account model reconciles known channel access without reading
      // or creating any personal rule; this is not a sound-settings action.
      if (call.method == 'retainPersonalSounds') return Future.value(null);
      expect(call.method, isIn(['status', if (allowTest) 'testNotification',
        if (allowDiagnostics) 'diagnostics', if (allowSound) 'openSoundSettings']));
      expect((call.arguments as Map).keys, ['key', if (call.method == 'openSoundSettings') 'priority']);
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

  testWidgets('notification sound opens only the selected real message category on tap', (tester) async {
    final opened = <int>[];
    String? statusKey;
    await prepare(tester, (call) async {
      final args = call.arguments as Map;
      if (call.method == 'status') {
        statusKey = args['key'] as String;
        return {'connection': 'offline', 'notificationsAllowed': false};
      }
      expect(args['key'], statusKey);
      opened.add(args['priority'] as int);
      return 'channel';
    }, allowSound: true);
    await showSettings(tester);
    final button = find.text('Notification sound');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(opened, isEmpty);
    for (final (label, priority) in [
      ('Minimum priority', 1), ('Low priority', 2), ('Default priority', 3),
      ('High priority', 4), ('Maximum priority', 5),
    ]) {
      final row = find.text(label);
      await tester.scrollUntilVisible(row, 100);
      await tester.ensureVisible(row);
      await tester.tap(row);
      await tester.pumpAndSettle();
      expect(opened.last, priority);
    }
    expect(opened, [1, 2, 3, 4, 5]);
    final testGuidance = find.textContaining('Test notification');
    await tester.scrollUntilVisible(testGuidance, 100);
    expect(testGuidance, findsOneWidget);
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.text('Test notification'), findsOneWidget);
    await tick(tester);
    expect(opened, [1, 2, 3, 4, 5]);
  });

  for (final (locale, title, labels, examples, caveat) in [
    (const Locale('en'), 'Notification sound',
      ['Minimum priority', 'Low priority', 'Default priority', 'High priority', 'Maximum priority'],
      ['1 — No message types by default; assigned explicitly by the server.',
        '2 — Ordinary channel messages.',
        '3 — @all / @everyone mentions, group direct messages, test notifications.',
        '4 — @user / @group mentions and one-to-one direct messages.',
        '5 — Messages assigned priority 5 by the server, for example from a maximum-priority folder.'],
      'The server administrator can change message-type priorities'),
    (const Locale('ru'), 'Звук уведомлений',
      ['Минимальный приоритет', 'Низкий приоритет', 'Обычный приоритет',
        'Высокий приоритет', 'Максимальный приоритет'],
      ['1 — Нет типов сообщений по умолчанию; назначается сервером явно.',
        '2 — Обычные сообщения в каналах.',
        '3 — Упоминания всех (@all / @everyone), групповые личные чаты, тестовые уведомления.',
        '4 — Адресные упоминания (@user / @group) и личные чаты один на один.',
        '5 — Сообщения, которым сервер назначил приоритет 5, например из папки с максимальным приоритетом.'],
      'Администратор сервера может изменить приоритеты типов сообщений'),
  ]) {
    testWidgets('notification priority examples and server caveat in ${locale.languageCode}', (tester) async {
      addTearDown(testBinding.reset);
      tester.binding.platformDispatcher.localesTestValue = [locale];
      addTearDown(tester.binding.platformDispatcher.clearLocalesTestValue);
      await tester.pumpWidget(TestZulipApp(child: NtfSoundSettingsPage(account: eg.selfAccount)));
      await tester.pumpAndSettle();
      expect(find.text(title), findsOneWidget);
      expect(find.textContaining(caveat), findsOneWidget);
      for (var i = 0; i < examples.length; i++) {
        final row = find.widgetWithText(ListTile, labels[i]);
        await tester.scrollUntilVisible(row, 100);
        expect(find.descendant(of: row, matching: find.text(examples[i])), findsOneWidget);
      }
    });
  }

  testWidgets('sound settings fallback and launch failure give guidance without auto-retry', (tester) async {
    var response = 'app';
    var calls = 0;
    await prepare(tester, (call) async {
      if (call.method == 'status') return {'connection': 'connected'};
      expect((call.arguments as Map)['priority'], 3);
      calls++;
      if (response == 'error') throw PlatformException(code: 'ntf_operation_failed');
      return response;
    }, allowSound: true);
    await showSettings(tester);
    final button = find.text('Notification sound');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    final regular = find.text('Default priority');
    for (final (code, guidance) in [
      ('app', 'Category settings unavailable.'),
      ('unavailable', 'Managed account unavailable.'),
      ('error', 'Could not open settings.'),
      ('unexpectedCode', 'Could not open settings.'),
    ]) {
      response = code;
      await tester.scrollUntilVisible(regular, 100);
      await tester.ensureVisible(regular);
      await tester.tap(regular);
      await tester.pumpAndSettle();
      final message = find.textContaining(guidance);
      await tester.scrollUntilVisible(message, -100);
      expect(message, findsOneWidget);
    }
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(calls, 4);
  });

  testWidgets('sound settings do not overlap requests and logout removes the page', (tester) async {
    final pending = Completer<Object?>();
    var calls = 0;
    await prepare(tester, (call) async {
      if (call.method == 'status') return {'connection': 'connected'};
      calls++;
      return pending.future;
    }, allowSound: true);
    await tester.pumpWidget(const TestZulipApp());
    await tester.pumpAndSettle();
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    unawaited(navigator.push(MaterialAccountWidgetRoute<void>(accountId: eg.selfAccount.id,
      page: const SettingsPage())));
    await tester.pumpAndSettle();
    final button = find.text('Notification sound');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    final regular = find.text('Default priority');
    await tester.scrollUntilVisible(regular, 100);
    await tester.tap(regular);
    await tester.pumpAndSettle();
    expect(calls, 1);
    final other = find.widgetWithText(ListTile, 'High priority');
    await tester.scrollUntilVisible(other, 100);
    expect(tester.widget<ListTile>(other).onTap, isNull);

    testBinding.debugNtfNative = const NoNtfNative();
    final removal = testBinding.globalStore.removeAccount(eg.selfAccount.id);
    await tester.pumpAndSettle();
    await removal;
    await tester.pumpAndSettle();
    expect(navigator.canPop(), isFalse);
    pending.complete('app');
    await tester.pumpAndSettle();
    expect(calls, 1);
    expect(find.text('Notification sound'), findsNothing);
    expect(find.textContaining('Category settings unavailable.'), findsNothing);
  });

  testWidgets('diagnostics reads only on demand and copies an allowlisted report', (tester) async {
    var reads = 0;
    String? copied;
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copied = (call.arguments as Map)['text'] as String;
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await prepare(tester, (call) async {
      if (call.method == 'status') return {'connection': 'connected'};
      reads++;
      return {'connection': 'offline', 'notificationsAllowed': false, 'configured': true,
        'channel3': 'blocked', 'powerSave': true, 'lastConnection': 1760000000000,
        'lastError': 'https://secret.example/topic', 'version': 'token-secret',
        'topic': 'secret-topic', 'account': 'secret-account'};
    }, allowDiagnostics: true);
    await showSettings(tester);
    expect(reads, 0);
    final button = find.text('Diagnostics');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(reads, 1);
    expect(find.textContaining('No network'), findsOneWidget);
    expect(find.textContaining('Default: Blocked'), findsOneWidget);
    expect(find.textContaining('secret'), findsNothing);
    final copy = find.text('Copy report');
    await tester.ensureVisible(copy);
    await tester.tap(copy);
    await tester.pumpAndSettle();
    expect(copied, contains('Default: Blocked'));
    expect(copied, contains('No network'));
    expect(copied, isNot(contains('secret')));
  });

  testWidgets('diagnostics copy revalidates ownership; expired snapshot cannot be copied', (tester) async {
    var available = true;
    var copies = 0;
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copies++;
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await prepare(tester, (call) async {
      if (call.method == 'status') return {'connection': 'connected'};
      return available ? {'connection': 'connected', 'channel3': 'blocked',
        'version': '30.0.275', 'lastError': 'checkpoint', 'lastReceipt': 1760000000000} : null;
    }, allowDiagnostics: true);
    await showSettings(tester);
    final button = find.text('Diagnostics');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.textContaining('pulse 30.0.275'), findsOneWidget);
    expect(find.textContaining('Local checkpoint'), findsOneWidget);
    expect(find.textContaining('Default: Blocked'), findsOneWidget);
    available = false;
    final copy = find.text('Copy report');
    await tester.ensureVisible(copy);
    await tester.tap(copy);
    await tester.pumpAndSettle();
    expect(copies, 0);
    expect(find.text('Diagnostics unavailable'), findsOneWidget);
    expect(find.textContaining('pulse 30.0.275'), findsNothing);
    expect(tester.widget<TextButton>(find.widgetWithText(TextButton, 'Copy report')).onPressed, isNull);
  });

  testWidgets('logout closes diagnostics and discards a pending copy', (tester) async {
    final pending = Completer<Object?>();
    var reads = 0;
    var copies = 0;
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') copies++;
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    await prepare(tester, (call) async {
      if (call.method == 'status') return {'connection': 'connected'};
      if (++reads == 1) return {'connection': 'connected', 'configured': true};
      return pending.future;
    }, allowDiagnostics: true);
    await tester.pumpWidget(const TestZulipApp());
    await tester.pumpAndSettle();
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    unawaited(navigator.push(MaterialAccountWidgetRoute<void>(accountId: eg.selfAccount.id,
      page: const SettingsPage())));
    await tester.pumpAndSettle();
    final button = find.text('Diagnostics');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.textContaining('Subscription configured: Yes'), findsOneWidget);
    await tester.tap(find.text('Copy report'));
    await tester.pump();
    expect(reads, 2);
    // Keep the already-issued IPC pending while the account is removed.
    testBinding.debugNtfNative = const NoNtfNative();
    final removal = testBinding.globalStore.removeAccount(eg.selfAccount.id);
    await tester.pumpAndSettle();
    await removal;
    await tester.pumpAndSettle();
    expect(find.text('Diagnostics'), findsNothing);
    expect(navigator.canPop(), isFalse);
    pending.complete({'connection': 'connected', 'configured': true});
    await tester.pumpAndSettle();
    expect(copies, 0);
    expect(find.textContaining('Subscription configured: Yes'), findsNothing);
  });

  testWidgets('one explicit local notification test, even offline, reports only submitted request', (tester) async {
    var tests = 0;
    String? statusKey;
    await prepare(tester, (call) async {
      final key = (call.arguments as Map)['key'] as String;
      if (call.method == 'status') {
        statusKey = key;
        return {'connection': 'offline', 'notificationsAllowed': true};
      }
      expect(key, statusKey);
      tests++;
      return 'submitted';
    }, allowTest: true);
    await showSettings(tester);
    expect(tests, 0);
    final button = find.text('Test notification');
    expect(button, findsOneWidget);
    expect(find.text('Checks local display and sound, not network or bridge delivery.'), findsOneWidget);
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(tests, 1);
    expect(find.text('Request sent to Android. Check the notification and sound.'), findsOneWidget);
    await tick(tester);
    expect(tests, 1);
  });

  testWidgets('blocked or failed tests provide guidance and never retry automatically', (tester) async {
    var tests = 0;
    var response = 'permissionDenied';
    await prepare(tester, (call) async {
      if (call.method == 'status') {
        return {'connection': 'connected', 'notificationsAllowed': false};
      }
      tests++;
      if (response == 'error') throw PlatformException(code: 'ntf_operation_failed');
      return response;
    }, allowTest: true);
    await showSettings(tester);
    final button = find.text('Test notification');
    for (final (code, guidance) in [
      ('permissionDenied', 'Allow pulse notifications in Android settings.'),
      ('channelBlocked', 'Enable the default pulse message category in Android settings.'),
      ('unavailable', 'Managed account unavailable.'),
      ('error', 'Could not submit the test notification.'),
      ('futureCode', 'Could not submit the test notification.'),
    ]) {
      response = code;
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(find.text(guidance), findsOneWidget);
      expect(find.text('Request sent to Android. Check the notification and sound.'), findsNothing);
    }
    await tick(tester);
    expect(tests, 5);
  });

  testWidgets('pending test cannot overlap or update a different account', (tester) async {
    String? firstKey;
    final pending = Completer<Object?>();
    var firstTests = 0;
    var secondTests = 0;
    await prepare(tester, (call) async {
      final key = (call.arguments as Map)['key'] as String;
      firstKey ??= key;
      if (call.method == 'status') {
        return {'connection': 'offline', 'notificationsAllowed': true};
      }
      if (key == firstKey) {
        firstTests++;
        return pending.future;
      }
      secondTests++;
      return 'channelBlocked';
    }, secondAccount: true, allowTest: true);
    await showSettings(tester);
    final button = find.widgetWithText(TextButton, 'Test notification');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(firstTests, 1);
    expect(tester.widget<TextButton>(button).onPressed, isNull);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(firstTests, 1);

    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    unawaited(navigator.push(MaterialPageRoute<void>(builder: (_) =>
      PerAccountStoreWidget(accountId: eg.otherAccount.id, child: const SettingsPage()))));
    await tester.pumpAndSettle();
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(secondTests, 1);
    expect(find.text('Enable the default pulse message category in Android settings.'), findsOneWidget);
    pending.complete('submitted');
    await tester.pumpAndSettle();
    expect(find.text('Request sent to Android. Check the notification and sound.'), findsNothing);
    expect(find.text('Enable the default pulse message category in Android settings.'), findsOneWidget);
    navigator.pop();
    await tester.pumpAndSettle();
    expect(find.text('Request sent to Android. Check the notification and sound.'), findsNothing);
    expect(tester.widget<TextButton>(button).onPressed, isNotNull);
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
    expect(find.text('Test notification'), findsNothing);
    expect(find.text('Notification sound'), findsNothing);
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
