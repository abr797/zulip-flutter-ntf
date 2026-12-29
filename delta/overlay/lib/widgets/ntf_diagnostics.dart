import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../generated/l10n/zulip_localizations.dart';
import '../model/store.dart';
import '../ntf/accounts.dart';
import '../ntf/native.dart';
import 'store.dart';

/// On-demand, local only. No raw native data is displayed or copied.
class NtfDiagnosticsPage extends StatefulWidget {
  const NtfDiagnosticsPage({super.key, required this.account, this.testResult});
  final Account account;
  final NtfTestResult? testResult;

  @override
  State<NtfDiagnosticsPage> createState() => _NtfDiagnosticsPageState();
}

class _NtfDiagnosticsPageState extends State<NtfDiagnosticsPage> with WidgetsBindingObserver {
  NtfDiagnostics? _snapshot;
  NtfTestResult? _testResult;
  bool _busy = false;
  bool _foreground = true;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _testResult = widget.testResult;
    final binding = WidgetsBinding.instance;
    _foreground = binding.lifecycleState == null || binding.lifecycleState == AppLifecycleState.resumed;
    binding.addObserver(this);
    if (_foreground) unawaited(_read());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    if (!_foreground) {
      _generation++;
      setState(() {
        _snapshot = null;
        _testResult = null;
        _busy = false;
      });
    } else {
      unawaited(_read());
    }
  }

  Future<void> _read({bool copy = false}) async {
    if (_busy || !_foreground) return;
    final generation = ++_generation;
    setState(() => _busy = true);
    NtfDiagnostics? next;
    try {
      next = await ntfDiagnostics(widget.account);
    } catch (_) {
      // Unavailable; never present the raw exception.
    }
    if (!mounted || generation != _generation) return;
    final live = GlobalStoreWidget.of(context).getAccount(widget.account.id) != null;
    setState(() {
      _busy = false;
      _snapshot = live ? next : null;
      if (_snapshot == null) _testResult = null;
    });
    if (!copy || _snapshot == null || ModalRoute.isCurrentOf(context) != true) return;
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    try {
      await Clipboard.setData(ClipboardData(text: _report(_snapshot!, _testResult, ru)));
      if (mounted && generation == _generation && ModalRoute.isCurrentOf(context) == true) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
          ru ? 'Отчёт скопирован' : 'Report copied')));
      }
    } catch (_) {
      if (mounted && generation == _generation && ModalRoute.isCurrentOf(context) == true) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
          ru ? 'Не удалось скопировать отчёт' : 'Could not copy report')));
      }
    }
  }

  @override
  void dispose() {
    _generation++;
    _snapshot = null;
    _testResult = null;
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    final live = GlobalStoreWidget.of(context).getAccount(widget.account.id) != null;
    final snapshot = live ? _snapshot : null;
    return Scaffold(
      appBar: AppBar(title: Text(ru ? 'Диагностика' : 'Diagnostics')),
      body: Column(children: [
        Expanded(child: ListView(padding: const EdgeInsets.all(16), children: [
          if (snapshot != null) Text(_report(snapshot, _testResult, ru))
          else Text(_busy ? (ru ? 'Чтение…' : 'Reading…')
            : (ru ? 'Диагностика недоступна' : 'Diagnostics unavailable')),
          const SizedBox(height: 16),
          Text(ru
            ? 'Проверьте уведомления и ограничения фоновой работы pulse в настройках Android. '
              'Отчёт не проверяет сервер, режим «Не беспокоить» или дополнительные ограничения производителя.'
            : 'Check pulse notifications and background restrictions in Android settings. '
              'This report does not check the server, DND or additional manufacturer restrictions.'),
        ])),
        SafeArea(top: false, child: Wrap(alignment: WrapAlignment.center, children: [
          TextButton(onPressed: _busy || !live ? null : () => unawaited(_read()),
            child: Text(ru ? 'Обновить' : 'Refresh')),
          TextButton(onPressed: _busy || snapshot == null ? null : () => unawaited(_read(copy: true)),
            child: Text(ru ? 'Копировать отчёт' : 'Copy report')),
        ])),
      ]));
  }
}

String _report(NtfDiagnostics s, NtfTestResult? test, bool ru) {
  String t(String en, String local) => ru ? local : en;
  final unknown = t('Unknown', 'Неизвестно');
  String flag(bool? value) => switch (value) {
    true => t('Yes', 'Да'), false => t('No', 'Нет'), null => unknown,
  };
  String channel(NtfChannelState value) => switch (value) {
    NtfChannelState.enabled => t('Enabled', 'Включена'),
    NtfChannelState.blocked => t('Blocked', 'Отключена'),
    NtfChannelState.notCreated => t('Not yet created', 'Ещё не создана'),
    NtfChannelState.unknown => unknown,
  };
  final connection = switch (s.connection) {
    NtfConnectionState.connected => t('Connected', 'Подключено'),
    NtfConnectionState.connecting => t('Connecting / retrying', 'Подключение / повтор'),
    NtfConnectionState.offline => t('No network', 'Нет сети'),
    NtfConnectionState.notConfigured => t('No active subscription worker', 'Нет активного процесса подписки'),
    NtfConnectionState.failed => t('Connection failed', 'Не удалось подключиться'),
    NtfConnectionState.unknown => unknown,
  };
  final error = switch (s.lastError) {
    NtfErrorCategory.checkpoint => t('Local checkpoint', 'Локальное состояние доставки'),
    NtfErrorCategory.stream => t('Stream / transport', 'Поток / транспорт'),
    NtfErrorCategory.streamEnded => t('Stream ended', 'Поток завершён'),
    NtfErrorCategory.display => t('Display request failed', 'Ошибка запроса отображения'),
    NtfErrorCategory.permissionDenied => t('Notification permission denied', 'Нет разрешения уведомлений'),
    NtfErrorCategory.channelBlocked => t('Notification category blocked', 'Категория уведомлений отключена'),
    null => unknown,
  };
  final localTest = switch (test) {
    NtfTestResult.submitted => t('Submitted to Android', 'Передано Android'),
    NtfTestResult.permissionDenied => t('Permission denied', 'Нет разрешения'),
    NtfTestResult.channelBlocked => t('Channel blocked', 'Категория отключена'),
    NtfTestResult.unavailable => t('Unavailable', 'Недоступно'),
    NtfTestResult.failed => t('Failed', 'Ошибка'),
    null => unknown,
  };
  final priorities = [t('Minimum', 'Минимальная'), t('Low', 'Низкая'),
    t('Default', 'Обычная'), t('High', 'Высокая'), t('Maximum', 'Максимальная')];
  return [
    'pulse ${s.version ?? unknown}',
    '${t('Connection', 'Соединение')}: $connection',
    '${t('Subscription configured', 'Подписка настроена')}: ${flag(s.configured)}',
    '${t('Android notification permission', 'Разрешение уведомлений Android')}: ${flag(s.notificationsAllowed)}',
    t('Message notification categories (app-wide):', 'Категории сообщений (для приложения):'),
    for (var i = 0; i < priorities.length; i++) '${priorities[i]}: ${channel(s.channels[i])}',
    '${t('Power saver', 'Энергосбережение')}: ${flag(s.powerSave)}',
    '${t('Exempt from battery optimizations', 'Исключение из оптимизации батареи')}: ${flag(s.batteryExempt)}',
    '${t('Background restricted', 'Фоновая работа ограничена')}: ${flag(s.backgroundRestricted)}',
    t('Observations in current worker (UTC):', 'Наблюдения текущего процесса подписки (UTC):'),
    '${t('Last connection', 'Последнее подключение')}: ${s.lastConnection?.toIso8601String() ?? unknown}',
    '${t('Last accepted event (not display)', 'Последнее принятое событие (не отображение)')}: ${s.lastReceipt?.toIso8601String() ?? unknown}',
    '${t('Last error category', 'Категория последней ошибки')}: $error',
    '${t('Local test (current session)', 'Локальный тест (текущая сессия)')}: $localTest',
  ].join('\n');
}
