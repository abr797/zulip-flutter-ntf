import 'package:material_ui/material_ui.dart';

import '../api/model/model.dart';
import '../generated/l10n/zulip_localizations.dart';
import '../model/compose.dart';
import '../model/narrow.dart';
import '../model/store.dart';
import 'actions.dart';
import 'autocomplete.dart';
import 'compose_box.dart';
import 'dialog.dart';
import 'store.dart';

/// Fetch current source Markdown and attribution; never use rendered HTML or
/// a stale cached message as a fallback. The enclosing sheet can be cancelled.
class ForwardMessageSource extends StatefulWidget {
  const ForwardMessageSource({super.key, required this.messageId, required this.builder});

  final int messageId;
  final Widget Function(String quote) builder;

  @override
  State<ForwardMessageSource> createState() => _ForwardMessageSourceState();
}

class _ForwardMessageSourceState extends State<ForwardMessageSource>
    with PerAccountStoreAwareStateMixin<ForwardMessageSource> {
  Future<String?>? _quote;
  String? _loadedQuote;

  @override
  void onNewStore() {
    // A fetched quote is already a draft for this same account. Keep the
    // destination picker mounted across event-queue replacement, including
    // when it has opened a nested new-DM picker or topic dialog.
    if (_loadedQuote == null) _quote = _loadQuote();
  }

  Future<String?> _loadQuote() async {
    final store = PerAccountStoreWidget.of(context);
    final global = GlobalStoreWidget.of(context);
    final ru = ZulipLocalizations.of(context).localeName.startsWith('ru');
    bool current() => mounted && ModalRoute.of(context)?.isCurrent == true
      && identical(global.perAccountSync(store.accountId), store)
      && identical(store, PerAccountStoreWidget.of(context));
    final message = await ZulipAction.fetchRawMessageWithFeedback(context: context,
      messageId: widget.messageId, errorDialogTitle: ru
        ? 'Не удалось получить сообщение для пересылки' : 'Could not fetch message to forward',
      stillRelevant: current);
    if (!current() || message == null || message.id != widget.messageId) return null;
    return _loadedQuote = quoteAndReply(store, message: message, rawContent: message.content);
  }

  @override
  Widget build(BuildContext context) {
    final l10n = ZulipLocalizations.of(context);
    final ru = l10n.localeName.startsWith('ru');
    return FutureBuilder<String?>(future: _quote, builder: (context, snapshot) {
      if (snapshot.connectionState == ConnectionState.done && snapshot.hasData) {
        return widget.builder(snapshot.data!);
      }
      final loading = snapshot.connectionState != ConnectionState.done;
      return SafeArea(child: Padding(padding: const EdgeInsets.all(16), child: Column(
        mainAxisSize: MainAxisSize.min, children: [
          if (loading) const CircularProgressIndicator(),
          Text(loading
            ? (ru ? 'Загрузка исходного сообщения…' : 'Loading original message…')
            : (ru ? 'Сообщение недоступно' : 'Original message unavailable')),
          if (!loading) TextButton(onPressed: () => setState(() { _quote = _loadQuote(); }),
            child: Text(ru ? 'Повторить' : 'Retry')),
          TextButton(onPressed: () => Navigator.pop(context), child: Text(l10n.dialogCancel)),
        ])));
    });
  }
}

/// The same content/posting checks as the ordinary compose box, rechecked at
/// selection time in case permissions changed while choosing a recipient.
bool canForwardTo(PerAccountStore store, SendableNarrow narrow) {
  switch (narrow) {
    case TopicNarrow(:final channelId, :final topic):
      final channel = store.streams[channelId];
      if (channel == null || channel.isArchived || !store.selfHasContentAccess(channel)
          || !store.selfCanSendMessage(inChannel: channel, byDate: DateTime.now())) {
        return false;
      }
      final policy = store.effectiveTopicsPolicy(channelId);
      return switch (policy) {
        .disableEmptyTopic => topic.apiName.isNotEmpty && topic.apiName != kNoTopicTopic,
        .emptyTopicOnly => topic.apiName.isEmpty || topic.apiName == kNoTopicTopic,
        _ => true,
      };
    case DmNarrow(:final otherRecipientIds):
      return otherRecipientIds.every((id) => store.getUser(id)?.isActive == true);
  }
}

/// Use standard topic validation, autocomplete, and server normalization, but
/// require explicit confirmation before opening the fixed-topic composer.
Future<TopicName?> chooseForwardTopic(BuildContext context, int channelId) {
  final accountId = PerAccountStoreWidget.accountIdOf(context);
  return showDialog<TopicName>(context: context, builder: (_) => PerAccountStoreWidget(
    accountId: accountId, child: _ForwardTopicDialog(channelId: channelId)));
}

class _ForwardTopicDialog extends StatefulWidget {
  const _ForwardTopicDialog({required this.channelId});
  final int channelId;

  @override
  State<_ForwardTopicDialog> createState() => _ForwardTopicDialogState();
}

class _ForwardTopicDialogState extends State<_ForwardTopicDialog>
    with PerAccountStoreAwareStateMixin<_ForwardTopicDialog> {
  ComposeTopicController? _controller;
  final _topicFocus = FocusNode();
  final _confirmFocus = FocusNode();

  @override
  void onNewStore() {
    final store = PerAccountStoreWidget.of(context);
    final controller = _controller;
    if (controller == null) {
      _controller = ComposeTopicController(store: store, channelId: widget.channelId);
    } else {
      controller.store = store;
    }
  }

  @override
  void dispose() {
    _controller?.dispose();
    _topicFocus.dispose();
    _confirmFocus.dispose();
    super.dispose();
  }

  void _confirm() {
    final store = PerAccountStoreWidget.of(context);
    final l10n = ZulipLocalizations.of(context);
    final controller = _controller!;
    // Re-evaluate the live topic policy even if it changed while editing.
    if (controller.emptyTopicOnly) controller.clear();
    final validated = ComposeTopicController(store: store, channelId: widget.channelId,
      text: controller.text);
    final errors = validated.validationErrors;
    final topic = store.processTopicLikeServer(TopicName(validated.textNormalized));
    validated.dispose();
    if (errors.isNotEmpty) {
      showErrorDialog(context: context, title: l10n.errorMessageNotSent,
        message: errors.map((e) => e.message(l10n, maxLength: store.maxTopicLength)).join('\n'));
      return;
    }
    final narrow = TopicNarrow(widget.channelId, topic);
    if (!canForwardTo(store, narrow)) {
      showErrorDialog(context: context, title: l10n.localeName.startsWith('ru')
        ? 'Нельзя отправить в этот чат' : 'Cannot send to this conversation');
      return;
    }
    Navigator.pop(context, topic);
  }

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    final controller = _controller!;
    final l10n = ZulipLocalizations.of(context);
    final ru = l10n.localeName.startsWith('ru');
    final name = store.streams[widget.channelId]?.name ?? l10n.unknownChannelName;
    final emptyName = store.zulipFeatureLevel >= 334 ? store.realmEmptyTopicDisplayName : kNoTopicTopic;
    return AlertDialog(
      title: Text(ru ? 'Выберите тему — #$name' : 'Choose topic — #$name'),
      content: TopicAutocomplete(channelId: widget.channelId, controller: controller,
        focusNode: _topicFocus, contentFocusNode: _confirmFocus,
        fieldViewBuilder: (context) => TextField(controller: controller,
          focusNode: _topicFocus, autofocus: !controller.emptyTopicOnly,
          enabled: !controller.emptyTopicOnly,
          decoration: InputDecoration(hintText: controller.emptyTopicOnly ? emptyName
            : controller.mandatory ? l10n.composeBoxTopicHintText
            : l10n.composeBoxEnterTopicOrSkipHintText(emptyName)))),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(l10n.dialogCancel)),
        TextButton(focusNode: _confirmFocus, onPressed: _confirm,
          child: Text(ru ? 'Выбрать тему' : 'Choose topic')),
      ],
    );
  }
}
