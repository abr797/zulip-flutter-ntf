import 'package:html/parser.dart' as html;
import 'package:material_ui/material_ui.dart';

import '../api/exception.dart';
import '../api/model/model.dart';
import '../api/route/messages.dart';
import '../generated/l10n/zulip_localizations.dart';
import '../model/message_pins.dart';
import '../model/narrow.dart';
import '../model/store.dart';
import 'dialog.dart';
import 'icons.dart';
import 'message_list.dart';
import 'store.dart';

bool _ru(BuildContext context) => ZulipLocalizations.of(context).localeName.startsWith('ru');

String _unpinLabel(BuildContext context) => _ru(context) ? 'Открепить сообщение' : 'Unpin message';

String _headerLabel(BuildContext context, int count) =>
  _ru(context) ? 'Закреплённые сообщения ($count)' : 'Pinned messages ($count)';

bool messagePinHasAccess(PerAccountStore store, MessagePin pin) {
  if (pin.narrow case TopicNarrow(:final channelId)) {
    final channel = store.streams[channelId];
    return channel != null && store.selfHasContentAccess(channel);
  }
  return true;
}

Future<void> setMessagePinned(BuildContext context, MessagePin pin, bool pinned) async {
  try {
    final store = PerAccountStoreWidget.of(context);
    if (!identical(GlobalStoreWidget.of(context).perAccountSync(store.accountId), store)) return;
    final pins = store.messagePins;
    await pins.load();
    if (!context.mounted
        || !identical(GlobalStoreWidget.of(context).perAccountSync(store.accountId), store)) {
      return;
    }
    final message = store.messages[pin.messageId];
    if (pinned && (!messagePinHasAccess(store, pin)
        || message == null || pin.narrow.containsMessage(message) != true)) {
      throw StateError('Message is not available');
    }
    await pins.setPinned(pin, pinned);
  } catch (_) {
    if (!context.mounted) return;
    showErrorDialog(context: context, title: _ru(context)
      ? 'Не удалось изменить закреп сообщения' : 'Could not change message pin');
  }
}

/// One compact row, only in a concrete conversation with local pins.
class MessagePinHeader extends StatelessWidget {
  const MessagePinHeader({super.key, required this.narrow});

  final SendableNarrow narrow;

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.messagePins;
    return ListenableBuilder(listenable: pins, builder: (context, _) {
      final items = pins.forNarrow(narrow);
      if (items.isEmpty) return const SizedBox.shrink();
      final pin = items.first;
      return SafeArea(top: false, bottom: false, child: Tooltip(
        message: _headerLabel(context, items.length),
        child: InkWell(
          onTap: () => _showPins(context, narrow),
          child: Padding(padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(spacing: 8, children: [
              const Icon(ZulipIcons.pin, size: 20),
              Expanded(child: _PinPreview.buildFor(store, pin,
                builder: (context, text, _, _) => Text(text, maxLines: 1, overflow: TextOverflow.ellipsis))),
              Text(items.length.toString()),
              const Icon(Icons.expand_more, size: 20),
            ])))));
    });
  }
}

void _showPins(BuildContext context, SendableNarrow narrow) {
  final store = PerAccountStoreWidget.of(context);
  final accountId = store.accountId;
  final pins = store.messagePins;
  pins.retryUnavailableMessages(pins.forNarrow(narrow).map((pin) => pin.messageId));
  final page = MessageListPage.ancestorOf(context);
  showModalBottomSheet<void>(context: context, useSafeArea: true, isScrollControlled: true,
    builder: (_) => PerAccountStoreWidget(accountId: accountId, child:
      FractionallySizedBox(heightFactor: 0.7,
        child: _MessagePinList(narrow: narrow, page: page))));
}

class _MessagePinList extends StatelessWidget {
  const _MessagePinList({required this.narrow, required this.page});
  final SendableNarrow narrow;
  final MessageListPageState page;

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.messagePins;
    return ListenableBuilder(listenable: pins, builder: (context, _) {
      final items = pins.forNarrow(narrow);
      return SafeArea(top: false, child: Column(children: [
        Padding(padding: const EdgeInsets.all(12),
          child: Text(_headerLabel(context, items.length), style: Theme.of(context).textTheme.titleMedium)),
        Expanded(child: ListView.builder(itemCount: items.length, itemBuilder: (context, index) {
          final pin = items[index];
          return _PinPreview.buildFor(store, pin, builder: (context, text, message, isCurrent) => ListTile(
            key: ValueKey(pin),
            title: Text(text, maxLines: 2, overflow: TextOverflow.ellipsis),
            onTap: message == null ? null : () {
              // This button must not act on a superseded preview, e.g. if
              // a move, delete, account refresh or access change just arrived.
              if (!isCurrent()) return;
              final destination = SendableNarrow.ofMessage(message, selfUserId: store.selfUserId);
              if (page.mounted && page.narrow is SendableNarrow
                  && messagePinNarrow(page.narrow as SendableNarrow) == pin.narrow) {
                Navigator.pop(context);
                page.refresh(NumericAnchor(pin.messageId));
              } else {
                Navigator.pushReplacement(context, MessageListPage.buildRoute(
                  context: context, narrow: destination, initAnchorMessageId: pin.messageId));
              }
            },
            trailing: IconButton(tooltip: _unpinLabel(context),
              icon: const Icon(ZulipIcons.pin_remove),
              onPressed: () => setMessagePinned(context, pin, false)),
          ));
        })),
        TextButton(onPressed: () => Navigator.pop(context),
          child: Text(ZulipLocalizations.of(context).dialogClose)),
      ]));
    });
  }
}

/// Removal-only fallback for pins whose conversation no longer exists or
/// can't be opened. No new history view or message requests in Settings.
class MessagePinManagementTile extends StatelessWidget {
  const MessagePinManagementTile({super.key});

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.messagePins;
    return ListenableBuilder(listenable: pins, builder: (context, _) {
      if (pins.loadFailed) {
        return ListTile(title: Text(_ru(context)
          ? 'Не удалось загрузить закрепы сообщений' : 'Could not load message pins'),
          trailing: TextButton(onPressed: pins.load,
            child: Text(_ru(context) ? 'Повторить' : 'Retry')));
      }
      if (pins.items.isEmpty) return const SizedBox.shrink();
      return ListTile(
        title: Text(_ru(context) ? 'Локальные закрепы сообщений' : 'Local message pins'),
        subtitle: Text(pins.items.length.toString()),
        onTap: () => showModalBottomSheet<void>(context: context,
          useSafeArea: true, isScrollControlled: true,
          builder: (_) => PerAccountStoreWidget(accountId: store.accountId, child:
            const FractionallySizedBox(heightFactor: 0.7, child: _MessagePinManagementList()))),
      );
    });
  }
}

class _MessagePinManagementList extends StatelessWidget {
  const _MessagePinManagementList();

  String _conversationLabel(BuildContext context, PerAccountStore store, MessagePin pin) {
    switch (pin.narrow) {
      case TopicNarrow(:final channelId, :final topic):
        if (messagePinHasAccess(store, pin)) {
          return '#${store.streams[channelId]!.name} · ${topic.displayName}';
        }
        return _ru(context) ? 'Разговор недоступен' : 'Unavailable conversation';
      case DmNarrow(:final otherRecipientIds):
        final ids = otherRecipientIds.isEmpty ? [store.selfUserId] : otherRecipientIds;
        return ids.map(store.userDisplayName).join(', ');
    }
  }

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final pins = store.messagePins;
    return ListenableBuilder(listenable: pins, builder: (context, _) => SafeArea(top: false,
      child: Column(children: [
        Padding(padding: const EdgeInsets.all(12),
          child: Text(_ru(context) ? 'Локальные закрепы сообщений' : 'Local message pins',
            style: Theme.of(context).textTheme.titleMedium)),
        Expanded(child: ListView.builder(itemCount: pins.items.length, itemBuilder: (context, index) {
          final pin = pins.items[index];
          return ListTile(key: ValueKey(pin),
            title: Text(_conversationLabel(context, store, pin), maxLines: 1, overflow: TextOverflow.ellipsis),
            subtitle: Text(_ru(context) ? 'Сообщение #${pin.messageId}' : 'Message #${pin.messageId}'),
            trailing: IconButton(tooltip: _unpinLabel(context),
              icon: const Icon(ZulipIcons.pin_remove),
              onPressed: () => setMessagePinned(context, pin, false)));
        })),
        TextButton(onPressed: () => Navigator.pop(context),
          child: Text(ZulipLocalizations.of(context).dialogClose)),
      ])));
  }
}

typedef _PinPreviewBuilder = Widget Function(BuildContext, String, Message?, bool Function());

/// Fetch only currently visible previews using the ordinary authenticated API;
/// never fall back to old local content if the server says it is unavailable.
/// The future's identity includes the store, pin, relevant events and access.
class _PinPreview extends StatefulWidget {
  const _PinPreview({super.key, required this.store, required this.pin, required this.builder,
    required this.revision, required this.accessRevision, required this.allowed});

  final PerAccountStore store;
  final MessagePin pin;
  final _PinPreviewBuilder builder;
  final int revision;
  final int accessRevision;
  final bool allowed;

  static int _accessRevision(PerAccountStore store, MessagePin pin) => switch (pin.narrow) {
    TopicNarrow(:final channelId) => store.topics.accessRevision(channelId),
    DmNarrow() => 0,
  };

  static Widget buildFor(PerAccountStore store, MessagePin pin,
      {required _PinPreviewBuilder builder}) {
    final pins = store.messagePins;
    final revision = pins.revisionFor(pin.messageId);
    final accessRevision = _accessRevision(store, pin);
    final allowed = messagePinHasAccess(store, pin) && !pins.isKnownDeleted(pin.messageId)
      && !pins.previewUnavailable(pin.messageId, store.messagePinPreviewEpoch, accessRevision);
    return _PinPreview(key: ValueKey((store, ObjectKey(pin), revision, accessRevision, allowed)),
      store: store, pin: pin, builder: builder, revision: revision,
      accessRevision: accessRevision, allowed: allowed);
  }

  @override
  State<_PinPreview> createState() => _PinPreviewState();
}

class _PinPreviewState extends State<_PinPreview> {
  late final Future<Message?> _message = _fetch();

  static bool _isModelCurrent(GlobalStore global, MessagePins pins, PerAccountStore store,
      MessagePin pin, int revision, int accessRevision) {
    return identical(global.perAccountSync(store.accountId), store)
      && pins.isPreviewCurrent(pin, revision, store.messagePinPreviewEpoch, accessRevision)
      && accessRevision == _PinPreview._accessRevision(store, pin)
      && messagePinHasAccess(store, pin);
  }

  bool _isCurrent() {
    if (!mounted) return false;
    final store = widget.store;
    final global = GlobalStoreWidget.of(context);
    if (!identical(global.perAccountSync(store.accountId), store)) return false;
    return _isModelCurrent(global, store.messagePins, store, widget.pin,
      widget.revision, widget.accessRevision);
  }

  Future<Message?> _fetch() async {
    if (!widget.allowed) return null;
    final store = widget.store;
    final pin = widget.pin;
    final global = GlobalStoreWidget.of(context);
    final pins = store.messagePins;
    final revision = widget.revision;
    final accessRevision = widget.accessRevision;
    try {
      final result = await getMessage(store.connection, messageId: pin.messageId,
        applyMarkdown: true, allowEmptyTopicName: true);
      final message = result.message;
      if (message.id == pin.messageId && pin.narrow.containsMessage(message) == true) return message;
    } on ApiRequestException {
      // A server error must also invalidate any previously successful header
      // or list preview. Never let a superseded request publish this result.
    }
    // Even if the list has since closed, a denial of its still-current pin
    // must hide the header's earlier preview. No widget context across await.
    if (_isModelCurrent(global, pins, store, pin, revision, accessRevision)) {
      pins.markPreviewUnavailable(pin.messageId, store.messagePinPreviewEpoch, accessRevision);
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<Message?>(future: _message, builder: (context, snapshot) {
      final current = _isCurrent();
      final message = current ? snapshot.data : null;
      final String text;
      if (!current || (snapshot.connectionState == ConnectionState.done && message == null)) {
        text = _ru(context) ? 'Сообщение недоступно' : 'Message unavailable';
      } else if (snapshot.connectionState != ConnectionState.done) {
        text = _ru(context) ? 'Загрузка…' : 'Loading…';
      } else if (widget.store.isUserMuted(message!.senderId)) {
        text = ZulipLocalizations.of(context).mutedUser;
      } else {
        final fragment = html.parseFragment(message.content);
        for (final hidden in fragment.querySelectorAll('.spoiler-content')) {
          hidden.remove();
        }
        final preview = fragment.text?.replaceAll(RegExp(r'\s+'), ' ').trim() ?? '';
        text = preview.isNotEmpty ? preview : (_ru(context) ? 'Сообщение' : 'Message');
      }
      return widget.builder(context, text, message, _isCurrent);
    });
  }
}
