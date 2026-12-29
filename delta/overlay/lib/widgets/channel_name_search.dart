import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api/exception.dart';
import '../api/model/model.dart';
import '../generated/l10n/zulip_localizations.dart';
import '../model/channel.dart';
import '../model/narrow.dart';
import '../model/store.dart';
import 'button.dart';
import 'icons.dart';
import 'input.dart';
import 'message_list.dart';
import 'store.dart';
import 'subscription_list.dart';
import 'theme.dart';

/// The home Channels tab, with navigation by channel and topic name.
/// The ordinary subscription list (also used by share-to-Zulip) is unchanged.
class ChannelNameSearchPageBody extends StatelessWidget {
  const ChannelNameSearchPageBody({super.key, required this.active});

  final bool active;

  @override
  Widget build(BuildContext context) {
    final store = PerAccountStoreWidget.of(context);
    // Reset search state on account/store replacement, including queue expiry.
    return ExcludeFocus(excluding: !active,
      child: _ChannelNameSearch(key: ObjectKey(store), store: store, active: active));
  }
}

class _ChannelNameSearch extends StatefulWidget {
  const _ChannelNameSearch({super.key, required this.store, required this.active});

  final PerAccountStore store;
  final bool active;

  @override
  State<_ChannelNameSearch> createState() => _ChannelNameSearchState();
}

class _ChannelNameSearchState extends State<_ChannelNameSearch> {
  // At most this many search-initiated channel topic fetches are outstanding.
  static const _maxConcurrentFetches = 3;
  final _controller = TextEditingController();
  final _fetching = <int>{};
  final _failed = <int, int>{};
  bool _loadScheduled = false;

  PerAccountStore get _store => widget.store;
  String get _query => _controller.text.trim().toLowerCase();
  Iterable<Subscription> get _activeChannels =>
    _store.subscriptions.values.where((channel) => !channel.isArchived);

  @override
  void initState() {
    super.initState();
    _store.topics.addListener(_topicsChanged);
  }

  @override
  void dispose() {
    _store.topics.removeListener(_topicsChanged);
    _controller.dispose();
    super.dispose();
  }

  bool _hasFailed(int channelId) =>
    _failed[channelId] == _store.topics.accessRevision(channelId);

  void _topicsChanged() => setState(() {});

  void _queryChanged() {
    setState(() {
      if (_query.isEmpty) _failed.clear();
    });
  }

  void _clear() {
    _controller.clear();
    _queryChanged();
  }

  // Run after build and re-read the current query/subscriptions. Fast input
  // doesn't start a new round of requests for the same missing channels.
  void _scheduleLoads() {
    if (!widget.active || _query.isEmpty || _loadScheduled) return;
    _loadScheduled = true;
    scheduleMicrotask(() {
      _loadScheduled = false;
      if (!mounted || !widget.active || _query.isEmpty) return;
      for (final channel in _activeChannels) {
        final id = channel.streamId;
        if (_fetching.length >= _maxConcurrentFetches) break;
        if (_fetching.contains(id) || _hasFailed(id)
            || _store.topics.channelTopics(id) != null) {
          continue;
        }
        _fetching.add(id);
        unawaited(_fetch(id));
      }
    });
  }

  Future<void> _fetch(int channelId) async {
    final revision = _store.topics.accessRevision(channelId);
    try {
      // Topics owns the shared per-account cache, event updates and coalescing.
      await _store.topics.getChannelTopics(channelId);
    } on ApiRequestException {
      if (mounted && revision == _store.topics.accessRevision(channelId)) {
        _failed[channelId] = revision;
      }
    } finally {
      if (mounted) {
        setState(() => _fetching.remove(channelId));
      }
    }
  }

  void _retry() => setState(_failed.clear);

  void _open(Narrow narrow, int channelId) {
    // A channel might be archived/unsubscribed between render and tap.
    if (!mounted || !widget.active || !(ModalRoute.isCurrentOf(context) ?? true)
        || !identical(GlobalStoreWidget.of(context).perAccountSync(_store.accountId), _store)
        || _store.subscriptions[channelId]?.isArchived != false) {
      return;
    }
    if (narrow case TopicNarrow(:final topic)) {
      final channel = _store.streams[channelId];
      if (channel == null || !_store.selfHasContentAccess(channel)
          || !(_store.topics.channelTopics(channelId)?.any(
              (entry) => entry.name.isSameAs(topic)) ?? false)) {
        return;
      }
    }
    FocusScope.of(context).unfocus();
    Navigator.push(context,
      MessageListPage.buildRoute(context: context, narrow: narrow));
  }

  @override
  Widget build(BuildContext context) {
    final design = DesignVariables.of(context);
    final l10n = ZulipLocalizations.of(context);
    final strings = _SearchStrings(Localizations.localeOf(context).languageCode);
    _scheduleLoads();
    return Column(children: [
      SafeArea(bottom: false, child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        child: TextField(
          controller: _controller,
          autocorrect: false,
          onChanged: (_) => _queryChanged(),
          style: filledInputTextStyle(design),
          textInputAction: TextInputAction.search,
          decoration: baseFilledInputDecoration(design).copyWith(
            hintText: strings.hint,
            prefixIcon: Padding(
              padding: const EdgeInsetsDirectional.fromSTEB(8, 8, 0, 8),
              child: Icon(size: 24, ZulipIcons.search)),
            prefixIconColor: design.labelSearchPrompt,
            prefixIconConstraints: const BoxConstraints(),
            suffixIconConstraints: BoxConstraints.tight(ZulipIconButtonSize.medium.surface),
            suffixIcon: ZulipIconButton(
              icon: ZulipIcons.remove,
              tooltip: l10n.searchMessagesClearButtonTooltip,
              onPressed: _clear,
              size: .medium,
              backgroundWhenPressed: false,
              intent: .neutral))))),
      Expanded(child: _query.isEmpty
        ? const SubscriptionListPageBody()
        : _buildResults(l10n, strings)),
    ]);
  }

  String _topicLabel(TopicName name) =>
    name.unresolve().displayName ?? _store.realmEmptyTopicDisplayName;

  Widget _buildResults(ZulipLocalizations l10n, _SearchStrings strings) {
    final query = _query;
    final channels = _activeChannels.toList()..sort(ChannelStore.compareChannelsByName);
    final channelMatches = <Subscription>[];
    final topicMatches = <(Subscription, TopicName)>[];
    bool loading = false;
    bool incomplete = false;
    final recovering = _store.isRecoveringEventStream;
    for (final channel in channels) {
      if (channel.name.toLowerCase().contains(query)) channelMatches.add(channel);
      final topics = _store.topics.channelTopics(channel.streamId);
      if (topics == null) {
        if (_hasFailed(channel.streamId)) {
          incomplete = true;
        } else {
          loading = true;
        }
        continue;
      }
      for (final entry in topics) {
        if (_topicLabel(entry.name).toLowerCase().contains(query)) {
          topicMatches.add((channel, entry.name));
        }
      }
    }
    return SafeArea(child: CustomScrollView(slivers: [
      if (loading)
        SliverToBoxAdapter(child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(strings.loading),
            const SizedBox(height: 8),
            const LinearProgressIndicator(),
          ]))),
      if (incomplete)
        SliverToBoxAdapter(child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(strings.incomplete),
            TextButton(onPressed: _retry, child: Text(strings.retry)),
          ]))),
      if (recovering)
        SliverToBoxAdapter(child: Padding(
          padding: const EdgeInsets.all(12), child: Text(strings.recovering))),
      if (!loading && !incomplete && !recovering && channelMatches.isEmpty && topicMatches.isEmpty)
        SliverToBoxAdapter(child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(strings.noMatches, textAlign: TextAlign.center))),
      if (channelMatches.isNotEmpty) ...[
        _header(l10n.channelsPageTitle),
        SliverList.builder(itemCount: channelMatches.length,
          itemBuilder: (context, index) {
            final channel = channelMatches[index];
            return ListTile(leading: const Icon(ZulipIcons.hash_italic),
              title: Text(channel.name),
              onTap: () => _open(ChannelNarrow(channel.streamId), channel.streamId));
          }),
      ],
      if (topicMatches.isNotEmpty) ...[
        _header(l10n.topicsButtonTooltip),
        SliverList.builder(itemCount: topicMatches.length,
          itemBuilder: (context, index) {
            final (channel, topic) = topicMatches[index];
            return ListTile(leading: Icon(topic.isResolved ? ZulipIcons.check : ZulipIcons.topics),
              title: Text(_topicLabel(topic)),
              subtitle: Text(channel.name),
              onTap: () => _open(TopicNarrow(channel.streamId, topic), channel.streamId));
          }),
      ],
    ]));
  }

  Widget _header(String title) => SliverToBoxAdapter(child: Padding(
    padding: const EdgeInsetsDirectional.fromSTEB(16, 8, 16, 4),
    child: Semantics(header: true, child: Text(title,
      style: const TextStyle(fontWeight: FontWeight.w600)))));
}

/// Keep pulse-specific strings in the overlay instead of regenerating the
/// upstream localization tree. Reuse upstream translations where available.
class _SearchStrings {
  const _SearchStrings(this.languageCode);
  final String languageCode;
  bool get _ru => languageCode == 'ru';

  String get hint => _ru ? 'Поиск каналов и тем' : 'Find channels and topics';
  String get loading => _ru
    ? 'Загрузка тем… Результаты пока неполные.'
    : 'Loading topics… Results are incomplete.';
  String get incomplete => _ru
    ? 'Не удалось загрузить некоторые темы. Результаты неполные.'
    : 'Could not load some topics. Results are incomplete.';
  String get recovering => _ru
    ? 'Восстановление соединения. Результаты могут быть неполными.'
    : 'Reconnecting… Results may be incomplete.';
  String get retry => _ru ? 'Повторить' : 'Retry';
  String get noMatches => _ru ? 'Ничего не найдено' : 'No matching channels or topics.';
}
