import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../generated/l10n/zulip_localizations.dart';
import '../model/store.dart';
import '../ntf/accounts.dart';
import '../ntf/native.dart';
import 'store.dart';
import 'ntf_diagnostics.dart';
import 'ntf_sound_settings.dart';
import 'page.dart';

/// Account-specific notification status and explicit local test in Settings.
class NtfStatusTile extends StatelessWidget {
  const NtfStatusTile({super.key});

  @override
  Widget build(BuildContext context) {
    final account = PerAccountStoreWidget.of(context).account;
    if (!ntfEligible(account)
        || GlobalStoreWidget.of(context).getAccount(account.id) == null) {
      return const SizedBox.shrink();
    }
    return _AccountStatus(key: ValueKey(account.id), account: account);
  }
}

class _AccountStatus extends StatefulWidget {
  const _AccountStatus({super.key, required this.account});
  final Account account;

  @override
  State<_AccountStatus> createState() => _AccountStatusState();
}

class _AccountStatusState extends State<_AccountStatus> with WidgetsBindingObserver {
  static const _unknown = (connection: NtfConnectionState.unknown, notificationsAllowed: null);
  NtfStatus? _status;
  Timer? _timer;
  bool _reading = false;
  bool _testing = false;
  NtfTestResult? _testResult;
  bool _currentRoute = false;
  bool _foreground = true;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    final binding = WidgetsBinding.instance;
    _foreground = binding.lifecycleState == null || binding.lifecycleState == AppLifecycleState.resumed;
    binding.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _currentRoute = ModalRoute.isCurrentOf(context) ?? true;
    _updateRefresh();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _updateRefresh();
    setState(() {});
  }

  void _updateRefresh() {
    if (!_foreground || !_currentRoute) {
      if (_timer != null) {
        _generation++;
        _timer!.cancel();
        _timer = null;
        if (_status != null) _status = _unknown;
        _testResult = null;
      }
      return;
    }
    if (_timer != null) return;
    // Local IPC only, while Settings is visible in the foreground. This
    // observes existing worker state; it never probes the network.
    _timer = Timer.periodic(const Duration(seconds: 3), (_) => unawaited(_refresh()));
    unawaited(_refresh());
  }

  Future<void> _refresh() async {
    if (_timer == null) return;
    if (_reading) {
      // The preceding sample is overdue. Do not retain a stale success
      // or queue another IPC call behind an outstanding one.
      if (_status != null && _status != _unknown) setState(() => _status = _unknown);
      return;
    }
    _reading = true;
    final generation = _generation;
    NtfStatus? next;
    try {
      next = await ntfStatus(widget.account);
    } catch (_) {
      // Do not display a custom row for an account whose managed status
      // is unknown; a previously observed managed row must cease claiming success.
      next = _status == null ? null : _unknown;
    } finally {
      _reading = false;
    }
    if (!mounted || _timer == null) return;
    if (generation != _generation) {
      unawaited(_refresh());
      return;
    }
    if (next != _status) {
      setState(() {
        _status = next;
        if (next == null) {
          // A re-enrollment must not inherit an older test result.
          _generation++;
          _testResult = null;
        }
      });
    }
  }

  Future<void> _testNotification() async {
    if (_testing || _timer == null || _status == null) return;
    final generation = _generation;
    setState(() {
      _testing = true;
      _testResult = null;
    });
    NtfTestResult result;
    try {
      result = await ntfTestNotification(widget.account, canPost: () =>
        mounted && _foreground && _timer != null && generation == _generation
          && _status != null && (ModalRoute.isCurrentOf(context) ?? true));
    } catch (_) {
      result = NtfTestResult.failed;
    }
    if (!mounted) return;
    setState(() {
      _testing = false;
      if (_timer != null && generation == _generation && _status != null) {
        _testResult = result;
      }
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _timer = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    if (status == null) return const SizedBox.shrink();
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    final connectionLabel = switch (status.connection) {
      NtfConnectionState.connected => ru ? 'Подключено' : 'Connected',
      NtfConnectionState.connecting => ru ? 'Подключение / повтор' : 'Connecting / retrying',
      NtfConnectionState.offline => ru ? 'Нет сети' : 'No network',
      NtfConnectionState.notConfigured => ru ? 'Не настроено' : 'Not configured',
      NtfConnectionState.failed => ru ? 'Не удалось подключиться' : 'Connection failed',
      NtfConnectionState.unknown => ru ? 'Состояние неизвестно' : 'Status unknown',
    };
    final permissionLabel = switch (status.notificationsAllowed) {
      true => null,
      false => ru ? 'Уведомления Android отключены' : 'Android notifications disabled',
      null => ru ? 'Разрешение Android неизвестно' : 'Android notification permission unknown',
    };
    final testLabel = switch (_testResult) {
      NtfTestResult.submitted => ru
        ? 'Запрос передан Android. Проверьте уведомление и звук.'
        : 'Request sent to Android. Check the notification and sound.',
      NtfTestResult.permissionDenied => ru
        ? 'Разрешите уведомления pulse в настройках Android.'
        : 'Allow pulse notifications in Android settings.',
      NtfTestResult.channelBlocked => ru
        ? 'Включите обычную категорию сообщений pulse в настройках Android.'
        : 'Enable the default pulse message category in Android settings.',
      NtfTestResult.unavailable => ru
        ? 'Управляемый аккаунт недоступен.'
        : 'Managed account unavailable.',
      NtfTestResult.failed => ru
        ? 'Не удалось отправить тестовое уведомление.'
        : 'Could not submit the test notification.',
      null => null,
    };
    return ListTile(
      title: Text(ru ? 'Подключение уведомлений' : 'Notification connection'),
      subtitle: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(connectionLabel),
        if (permissionLabel != null) Text(permissionLabel),
        Align(alignment: AlignmentDirectional.centerStart, child: TextButton(
          onPressed: _testing || _timer == null ? null : _testNotification,
          child: Text(ru ? 'Тестовое уведомление' : 'Test notification'))),
        Text(ru
          ? 'Проверяет локальное отображение и звук, не доставку по сети или через bridge.'
          : 'Checks local display and sound, not network or bridge delivery.'),
        if (_testing) Text(ru ? 'Отправка запроса…' : 'Submitting request…'),
        if (testLabel != null) Text(testLabel),
        Align(alignment: AlignmentDirectional.centerStart, child: TextButton(
          onPressed: _timer == null ? null : () {
            final test = _testResult;
            unawaited(Navigator.of(context).push(MaterialAccountWidgetRoute<void>(context: context,
              page: NtfDiagnosticsPage(account: widget.account, testResult: test))));
          },
          child: Text(ru ? 'Диагностика' : 'Diagnostics'))),
        Align(alignment: AlignmentDirectional.centerStart, child: TextButton(
          onPressed: _timer == null ? null : () {
            unawaited(Navigator.of(context).push(MaterialAccountWidgetRoute<void>(context: context,
              page: NtfSoundSettingsPage(account: widget.account))));
          },
          child: Text(ru ? 'Звук уведомлений' : 'Notification sound'))),
      ]));
  }
}
