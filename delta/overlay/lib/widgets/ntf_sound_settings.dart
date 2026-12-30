import 'package:material_ui/material_ui.dart';

import '../generated/l10n/zulip_localizations.dart';
import '../model/store.dart';
import '../ntf/accounts.dart';
import '../ntf/native.dart';
import 'ntf_personal_sounds.dart';
import 'page.dart';

/// Android owns sound and silence for each app-wide message category.
class NtfSoundSettingsPage extends StatefulWidget {
  const NtfSoundSettingsPage({super.key, required this.account});

  final Account account;

  @override
  State<NtfSoundSettingsPage> createState() => _NtfSoundSettingsPageState();
}

class _NtfSoundSettingsPageState extends State<NtfSoundSettingsPage> {
  bool _opening = false;
  NtfSoundSettingsResult? _result;

  bool _canOpen() {
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    return mounted && ModalRoute.isCurrentOf(context) == true
      && (lifecycle == null || lifecycle == AppLifecycleState.resumed);
  }

  Future<void> _open(int priority) async {
    if (_opening || !_canOpen()) return;
    setState(() {
      _opening = true;
      _result = null;
    });
    NtfSoundSettingsResult result;
    try {
      result = await ntfOpenSoundSettings(widget.account, priority, canOpen: _canOpen);
    } catch (_) {
      result = NtfSoundSettingsResult.failed;
    }
    if (!mounted) return;
    setState(() {
      _opening = false;
      _result = result;
    });
  }

  @override
  Widget build(BuildContext context) {
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    final labels = ru
      ? const ['Минимальный приоритет', 'Низкий приоритет', 'Обычный приоритет',
          'Высокий приоритет', 'Максимальный приоритет']
      : const ['Minimum priority', 'Low priority', 'Default priority',
          'High priority', 'Maximum priority'];
    final descriptions = ru
      ? const [
          'Нет типов сообщений по умолчанию; назначается сервером явно.',
          'Обычные сообщения в каналах.',
          'Упоминания всех (@all / @everyone), групповые личные чаты, тестовые уведомления.',
          'Адресные упоминания (@user / @group) и личные чаты один на один.',
          'Сообщения, которым сервер назначил приоритет 5, например из папки с максимальным приоритетом.',
        ]
      : const [
          'No message types by default; assigned explicitly by the server.',
          'Ordinary channel messages.',
          '@all / @everyone mentions, group direct messages, test notifications.',
          '@user / @group mentions and one-to-one direct messages.',
          'Messages assigned priority 5 by the server, for example from a maximum-priority folder.',
        ];
    final result = switch (_result) {
      NtfSoundSettingsResult.channel => null,
      NtfSoundSettingsResult.app => ru
        ? 'Экран категории недоступен. Запрошены общие настройки уведомлений pulse. '
          'Выберите нужную категорию сообщений ntfy, если она доступна.'
        : 'Category settings unavailable. Requested pulse app notification settings. '
          'Choose the corresponding ntfy messages category if available.',
      NtfSoundSettingsResult.unavailable => ru
        ? 'Управляемый аккаунт недоступен.'
        : 'Managed account unavailable.',
      NtfSoundSettingsResult.failed => ru
        ? 'Не удалось открыть настройки.'
        : 'Could not open settings.',
      null => null,
    };
    return Scaffold(
      appBar: AppBar(title: Text(ru ? 'Звук уведомлений' : 'Notification sound')),
      body: ListView(children: [
        Padding(padding: const EdgeInsets.all(16), child: Text(ru
          ? 'Примеры соответствуют стандартным настройкам ntfy4zulip. '
            'Администратор сервера может изменить приоритеты типов сообщений; '
            'папка канала может повысить приоритет. Звук и важность задаются в Android '
            'для всего приложения. По умолчанию приоритеты 1 и 2 беззвучны.'
          : 'Examples follow the default ntfy4zulip configuration. '
            'The server administrator can change message-type priorities; '
            'a channel folder can raise priority. Android controls sound and importance '
            'for the entire app. Priorities 1 and 2 are silent by default.')),
        if (result != null)
          Padding(padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8), child: Text(result)),
        for (var i = 0; i < labels.length; i++)
          ListTile(
            title: Text(labels[i]),
            subtitle: Text('${i + 1} — ${descriptions[i]}'),
            trailing: const Icon(Icons.chevron_right),
            enabled: !_opening,
            onTap: _opening ? null : () => _open(i + 1)),
        ListTile(
          title: Text(ru ? 'Индивидуальные звуки' : 'Individual sounds'),
          trailing: const Icon(Icons.chevron_right),
          enabled: !_opening,
          onTap: _opening ? null : () {
            if (!_canOpen()) return;
            Navigator.push(context, MaterialAccountWidgetRoute<void>(accountId: widget.account.id,
              page: NtfPersonalSoundsPage(account: widget.account)));
          }),
        Padding(padding: const EdgeInsets.all(16), child: Text(ru
          ? 'Если экран не открылся, перейдите в настройки Android → Приложения → pulse → Уведомления. '
            'Для проверки обычного приоритета вернитесь в настройки pulse и нажмите «Тестовое уведомление».'
          : 'If the screen did not open, go to Android Settings → Apps → pulse → Notifications. '
            'To check the default priority, return to pulse settings and tap Test notification.')),
      ]));
  }
}
