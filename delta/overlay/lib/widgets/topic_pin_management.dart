import 'package:material_ui/material_ui.dart';

import '../generated/l10n/zulip_localizations.dart';
import '../model/store.dart';
import '../model/topic_pins.dart';
import 'action_sheet.dart';
import 'icons.dart';
import 'store.dart';

bool _ru(BuildContext context) => ZulipLocalizations.of(context).localeName.startsWith('ru');

String _title(BuildContext context) => _ru(context)
  ? 'Недоступные закрепы тем' : 'Unavailable topic pins';

List<TopicPin> _unreachable(PerAccountStore store) => [
  for (final pin in store.topicPins.items)
    if (store.topicPins.isStale(pin) || store.streams[pin.channelId] == null
        || store.streams[pin.channelId]!.isArchived
        || !store.selfHasContentAccess(store.streams[pin.channelId]!)) pin,
];

/// Removal only, for references whose normal channel/topic UI is unreachable.
/// Never fetch topics or display names from inaccessible channels.
class TopicPinManagementTile extends StatelessWidget {
  const TopicPinManagementTile({super.key});

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.topicPins;
    return ListenableBuilder(listenable: pins, builder: (context, _) {
      if (pins.loadFailed || pins.staleWriteFailed) {
        return ListTile(title: Text(pins.loadFailed
          ? (_ru(context) ? 'Не удалось загрузить закрепы тем' : 'Could not load topic pins')
          : (_ru(context) ? 'Не удалось сохранить закрепы тем' : 'Could not save topic pins')),
          trailing: TextButton(onPressed: pins.load,
            child: Text(_ru(context) ? 'Повторить' : 'Retry')));
      }
      final count = _unreachable(store).length;
      if (count == 0) return const SizedBox.shrink();
      return ListTile(title: Text(_title(context)), subtitle: Text('$count'),
        onTap: () => showModalBottomSheet<void>(context: context,
          useSafeArea: true, isScrollControlled: true,
          builder: (_) => PerAccountStoreWidget(accountId: store.accountId, child:
            const FractionallySizedBox(heightFactor: 0.7, child: _UnavailableTopicPins()))));
    });
  }
}

class _UnavailableTopicPins extends StatelessWidget {
  const _UnavailableTopicPins();

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.topicPins;
    return ListenableBuilder(listenable: pins, builder: (context, _) {
      final items = _unreachable(store);
      return SafeArea(top: false, child: Column(children: [
        Padding(padding: const EdgeInsets.all(12),
          child: Text(_title(context), style: Theme.of(context).textTheme.titleMedium)),
        Expanded(child: ListView.builder(itemCount: items.length, itemBuilder: (context, index) {
          final pin = items[index];
          return ListTile(key: ValueKey(pin),
            title: Text(_ru(context) ? 'Тема недоступна' : 'Unavailable topic'),
            trailing: IconButton(icon: const Icon(ZulipIcons.pin_remove),
              tooltip: _ru(context) ? 'Открепить тему' : 'Unpin topic',
              onPressed: () {
                if (!identical(GlobalStoreWidget.of(context).perAccountSync(store.accountId), store)
                    || !_unreachable(store).contains(pin)) {
                  return;
                }
                setTopicPinned(context, pins, pin, false);
              }));
        })),
        TextButton(onPressed: () => Navigator.pop(context),
          child: Text(ZulipLocalizations.of(context).dialogClose)),
      ]));
    });
  }
}
