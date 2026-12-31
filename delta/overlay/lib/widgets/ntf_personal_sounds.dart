import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../generated/l10n/zulip_localizations.dart';
import '../model/channel.dart';
import '../model/store.dart';
import '../ntf/accounts.dart';
import '../ntf/native.dart';
import 'page.dart';
import 'store.dart';

/// Individual rules are local to the current account and Android installation.
class NtfPersonalSoundsPage extends StatefulWidget {
  const NtfPersonalSoundsPage({super.key, required this.account});
  final Account account;

  @override
  State<NtfPersonalSoundsPage> createState() => _NtfPersonalSoundsPageState();
}

class _NtfPersonalSoundsPageState extends State<NtfPersonalSoundsPage>
    with WidgetsBindingObserver {
  PerAccountStore? _store;
  Set<int> _accessible = {};
  List<NtfPersonalSound>? _rules;
  bool _loading = false, _busy = false, _current = false;
  int _revision = 0;
  String? _message;
  bool get _ru => ZulipLocalizations.of(context).localeName.startsWith('ru');

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final store = PerAccountStoreWidget.of(context);
    final current = ModalRoute.isCurrentOf(context) == true;
    final accessible = {
      for (final channel in store.streams.values)
        if (store.selfHasContentAccess(channel)) channel.streamId,
    };
    final changed = !identical(store, _store)
      || accessible.length != _accessible.length || !accessible.containsAll(_accessible);
    if (changed) {
      // Discard a read started under an earlier access snapshot, even if a
      // channel's access is restored before that read completes.
      _revision++;
      _rules = null;
    }
    if (current && !_current) _revision++;
    _store = store;
    _accessible = accessible;
    if (current && (changed || !_current)) scheduleMicrotask(() => unawaited(_refresh()));
    _current = current;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _current) {
      // An older read may predate a change in Android's settings.
      _revision++;
      unawaited(_refresh());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  bool _canAct([int? channelId]) {
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    final store = _store;
    if (!mounted || store == null || ModalRoute.isCurrentOf(context) != true
        || (lifecycle != null && lifecycle != AppLifecycleState.resumed)
        || store.accountId != widget.account.id
        || !identical(GlobalStoreWidget.of(context).perAccountSync(store.accountId), store)) {
      return false;
    }
    if (channelId == null) return true;
    final channel = store.streams[channelId];
    return channel != null && store.selfHasContentAccess(channel);
  }

  Future<void> _refresh() async {
    if (!mounted || _loading || _busy || !_canAct()) return;
    final store = _store!;
    final revision = _revision;
    setState(() => _loading = true);
    List<NtfPersonalSound>? rules;
    var failed = false;
    try {
      rules = await ntfPersonalSounds(widget.account);
    } catch (_) {
      failed = true;
    }
    if (!mounted) return;
    setState(() {
      _loading = false;
      if (identical(store, _store) && revision == _revision && _canAct()) {
        _rules = rules;
        if (failed) _message = _ru ? 'Не удалось прочитать правила.' : 'Could not read rules.';
      }
    });
    if (!identical(store, _store) || revision != _revision) unawaited(_refresh());
  }

  Future<bool> _confirm(String title, String body, String button) async {
    final ru = _ru;
    // Account-bound route, just like the picker and settings page: logout
    // removes the confirmation as well, including private channel names.
    return await Navigator.push<bool>(context, MaterialAccountWidgetRoute<bool>(
      accountId: widget.account.id, fullscreenDialog: true,
      page: Builder(builder: (context) => Scaffold(
        appBar: AppBar(title: Text(title)),
        body: ListView(padding: const EdgeInsets.all(16), children: [
          Text(body),
          TextButton(onPressed: () => Navigator.pop(context, false),
            child: Text(ru ? 'Отмена' : 'Cancel')),
          TextButton(onPressed: () => Navigator.pop(context, true), child: Text(button)),
        ]),
      )))) ?? false;
  }

  Future<void> _add() async {
    if (_busy || _loading || !_canAct() || _rules == null) return;
    final selected = await Navigator.push<int>(context, MaterialAccountWidgetRoute<int>(
      accountId: widget.account.id,
      page: _NtfChannelPicker(excluded: _rules!.map((rule) => rule.channelId).toSet())));
    if (!mounted || selected == null || !_canAct(selected)) return;
    final channel = _store!.streams[selected]!;
    if (channel.isArchived) return;
    final yes = await _confirm(channel.name,
      _ru ? 'Создать отдельную категорию Android со своим звуком и важностью для этого канала? '
          'Она действует только на этом устройстве.'
        : 'Create a separate Android category with its own sound and importance for this channel? '
          'It applies only on this device.',
      _ru ? 'Настроить в Android' : 'Configure in Android');
    if (yes) await _open(selected, adding: true);
  }

  Future<void> _open(int id, {bool adding = false}) async {
    if (!mounted || _busy || !_canAct(id)) return;
    if (adding && _store!.streams[id]!.isArchived) return;
    setState(() { _busy = true; _message = null; _revision++; });
    NtfPersonalSoundSettingsResult result;
    try {
      result = await ntfOpenPersonalSound(widget.account, id,
        canOpen: () => _canAct(id) && (!adding || !_store!.streams[id]!.isArchived));
    } catch (_) {
      result = NtfPersonalSoundSettingsResult.failed;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _message = switch (result) {
        NtfPersonalSoundSettingsResult.channel => _ru
          ? 'Запрошены настройки Android. Выбор звука не проверен.'
          : 'Requested Android settings. Sound selection has not been verified.',
        NtfPersonalSoundSettingsResult.app => _ru
          ? 'Откройте нужную категорию по её коду в общих настройках Android.'
          : 'Find the category by its code in Android app notification settings.',
        NtfPersonalSoundSettingsResult.limitReached => _ru
          ? 'Лимит: 20 правил на установку. Снимите одно из старых правил в любом аккаунте.'
          : 'Limit: 20 rules per installation. Remove an existing rule in any account.',
        NtfPersonalSoundSettingsResult.unavailable => _ru
          ? 'Управляемый аккаунт недоступен.' : 'Managed account unavailable.',
        NtfPersonalSoundSettingsResult.failed => _ru
          ? 'Не удалось настроить категорию.' : 'Could not configure category.',
      };
    });
    unawaited(_refresh());
  }

  Future<void> _test(int id) async {
    if (_busy || _loading || !_canAct(id)) return;
    setState(() { _busy = true; _message = null; _revision++; });
    NtfTestResult result;
    try {
      result = await ntfTestPersonalSound(widget.account, id, canPost: () => _canAct(id));
    } catch (_) {
      result = NtfTestResult.failed;
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _message = switch (result) {
        NtfTestResult.submitted => _ru
          ? 'Запрос передан Android. Проверьте уведомление и звук; это не проверка доставки.'
          : 'Request sent to Android. Check notification and sound; this is not a delivery test.',
        NtfTestResult.permissionDenied => _ru
          ? 'Уведомления Android отключены.' : 'Android notifications disabled.',
        NtfTestResult.channelBlocked => _ru
          ? 'Категория заблокирована в Android.' : 'Category blocked in Android.',
        NtfTestResult.unavailable => _ru ? 'Правило недоступно.' : 'Rule unavailable.',
        NtfTestResult.failed => _ru
          ? 'Не удалось отправить тест. Проверьте настройки категории.'
          : 'Could not submit test. Check category settings.',
      };
    });
    unawaited(_refresh());
  }

  Future<void> _remove(int id) async {
    if (_busy || _loading || !_canAct(id)) return;
    final yes = await _confirm(_ru ? 'Использовать обычный звук?' : 'Use ordinary sound?',
      _ru ? 'Индивидуальное правило будет снято. Настройки его категории в Android сохранятся.'
        : 'The individual rule will be removed. Its Android category settings will be retained.',
      _ru ? 'Снять правило' : 'Remove rule');
    if (!mounted || !yes || _busy || !_canAct(id)) return;
    setState(() { _busy = true; _message = null; _revision++; });
    var ok = false;
    try {
      ok = await ntfDisablePersonalSound(widget.account, id, canDisable: () => _canAct(id));
    } catch (_) {}
    if (!mounted) return;
    setState(() {
      _busy = false;
      _message = ok ? null : (_ru ? 'Не удалось снять правило.' : 'Could not remove rule.');
    });
    unawaited(_refresh());
  }

  String _status(NtfChannelState state) => switch (state) {
    NtfChannelState.enabled => _ru ? 'Категория доступна' : 'Category available',
    NtfChannelState.blocked => _ru ? 'Категория заблокирована' : 'Category blocked',
    NtfChannelState.notCreated => _ru ? 'Требуется настройка категории' : 'Category needs setup',
    NtfChannelState.unknown => _ru ? 'Состояние неизвестно' : 'Status unknown',
  };

  @override
  Widget build(BuildContext context) {
    final store = _store!;
    final rules = _rules;
    final enabled = !_busy && !_loading && rules != null;
    final shown = rules?.where((r) => _accessible.contains(r.channelId)).toList()
      ?? const <NtfPersonalSound>[];
    return Scaffold(
      appBar: AppBar(title: Text(_ru ? 'Индивидуальные звуки' : 'Individual sounds')),
      body: ListView(children: [
        Padding(padding: const EdgeInsets.all(16), child: Text(_ru
          ? 'Отдельная категория Android для всех доставленных ntfy-сообщений выбранного канала. '
            'У неё свой звук и важность; она действует только на этом устройстве. '
            'Системные запреты и блокировка исходного приоритета сохраняются.'
          : 'A separate Android category for all delivered ntfy messages in a selected channel. '
            'It has its own sound and importance, on this device only. '
            'System restrictions and blocks on the original priority still apply.')),
        if (_loading || _busy) const LinearProgressIndicator(),
        if (_message != null)
          Padding(padding: const EdgeInsets.all(16), child: Text(_message!)),
        if (rules == null && !_loading)
          ListTile(title: Text(_ru ? 'Правила недоступны' : 'Rules unavailable'),
            trailing: TextButton(onPressed: _busy ? null : _refresh,
              child: Text(_ru ? 'Повторить' : 'Retry'))),
        if (rules != null && shown.isEmpty)
          ListTile(title: Text(_ru ? 'Индивидуальные правила не настроены' : 'No individual rules configured')),
        for (final rule in shown)
          if (store.streams[rule.channelId] case final channel?)
            Padding(padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(channel.name, style: Theme.of(context).textTheme.titleMedium),
                Text('${_status(rule.state)} · ${rule.code}'),
                Wrap(spacing: 8, children: [
                  TextButton(onPressed: enabled ? () => _open(rule.channelId) : null,
                    child: Text(_ru ? 'Настроить в Android' : 'Configure in Android')),
                  TextButton(onPressed: enabled ? () => _test(rule.channelId) : null,
                    child: Text(_ru ? 'Проверить' : 'Test')),
                  TextButton(onPressed: enabled ? () => _remove(rule.channelId) : null,
                    child: Text(_ru ? 'Использовать обычный звук' : 'Use ordinary sound')),
                ]),
                const Divider(),
              ])),
        Padding(padding: const EdgeInsets.all(16), child: FilledButton(
          onPressed: enabled ? _add : null, child: Text(_ru ? 'Добавить' : 'Add'))),
      ]),
    );
  }
}

/// Search existing accessible channel names only, never topics or messages.
class _NtfChannelPicker extends StatefulWidget {
  const _NtfChannelPicker({required this.excluded});
  final Set<int> excluded;

  @override
  State<_NtfChannelPicker> createState() => _NtfChannelPickerState();
}

class _NtfChannelPickerState extends State<_NtfChannelPicker> {
  String _query = '';

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    final channels = store.streams.values.where((channel) =>
      !channel.isArchived && !widget.excluded.contains(channel.streamId)
        && store.selfHasContentAccess(channel)
        && channel.name.toLowerCase().contains(_query)).toList()
      ..sort(ChannelStore.compareChannelsByName);
    return Scaffold(
      appBar: AppBar(title: Text(ru ? 'Выберите канал' : 'Choose channel')),
      body: Column(children: [
        Padding(padding: const EdgeInsets.all(16), child: TextField(
          autocorrect: false,
          decoration: InputDecoration(labelText: ru ? 'Поиск по названию' : 'Search by name'),
          onChanged: (value) => setState(() => _query = value.trim().toLowerCase()))),
        if (channels.isEmpty)
          Padding(padding: const EdgeInsets.all(16),
            child: Text(ru ? 'Нет доступных каналов' : 'No available channels')),
        Expanded(child: ListView.builder(itemCount: channels.length,
          itemBuilder: (context, index) {
            final channel = channels[index];
            return ListTile(title: Text(channel.name),
              onTap: () => Navigator.pop(context, channel.streamId));
          })),
      ]),
    );
  }
}
