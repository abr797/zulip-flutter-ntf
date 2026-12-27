import '../api/model/model.dart';
import '../model/narrow.dart';
import '../model/store.dart';
import 'accounts.dart';

typedef NtfTapDestination = ({Account account, Narrow narrow, int messageId});

final _accountScope = RegExp(r'[0-9a-f]{64}');
final _eventId = RegExp(r'[A-Za-z0-9]{12}');
final _positiveId = RegExp(r'[1-9][0-9]*');
final _origin = RegExp(r'https://[A-Za-z0-9.-]+(?::[0-9]+)?');
final _hashComponent = RegExp(r'(?:[A-Za-z0-9_~-]|\.[0-9A-F]{2})*');

bool _matches(RegExp pattern, String value) =>
  pattern.matchAsPrefix(value)?.end == value.length;

int? _parseId(String value) =>
  _matches(_positiveId, value) ? int.tryParse(value, radix: 10) : null;

/// Decode only the canonical dot-escaped components emitted by ntfy4zulip.
/// No percent escapes, invalid UTF-8 or unescaped delimiters can alter a narrow.
String? _decodeComponent(String value) {
  if (!_matches(_hashComponent, value)) return null;
  try {
    return Uri.decodeComponent(value.replaceAll('.', '%'));
  } on ArgumentError {
    return null;
  } on FormatException {
    return null;
  }
}

/// Parse the NTF-specific internal Android tap envelope and the exact bridge
/// narrow-link shapes. Never resolve a channel by name or infer DM participants.
/// The account and its lifetime are selected from the subscription, not click.
Future<NtfTapDestination?> parseNtfTap(Uri event, GlobalStore store) async {
  if (event.scheme != 'zulip' || event.authority != 'notification'
      || event.hasFragment) {
    return null;
  }
  try {
    if (event.pathSegments case ['ntf', final key, final id]
        when _matches(_accountScope, key) && _matches(_eventId, id)) {
      final account = await NtfAccounts.accountForTap(store, key);
      if (account == null) return null;

      final params = event.queryParametersAll;
      final clicks = params['click'];
      if (params.length != 1 || clicks == null || clicks.length != 1) return null;
      final click = clicks.single;
      if (click.length > 16 * 1024) return null;
      final fragmentIndex = click.indexOf('/#');
      if (fragmentIndex < 0) return null;

      // Restrict the raw origin to the same syntax accepted at enrollment,
      // before Uri can normalize away userinfo, escapes or malformed input.
      final origin = click.substring(0, fragmentIndex);
      if (!_matches(_origin, origin) || Uri.parse(origin).origin != account.realmUrl.origin) {
        return null;
      }
      final segments = click.substring(fragmentIndex + 2).split('/');
      final Narrow narrow;
      final int? messageId;
      switch (segments) {
        case ['narrow', 'channel', final channel, 'topic', final encodedTopic, 'near', final anchor]:
          final separator = channel.indexOf('-');
          if (separator <= 0) return null;
          final channelId = _parseId(channel.substring(0, separator));
          final channelName = _decodeComponent(channel.substring(separator + 1));
          final topic = _decodeComponent(encodedTopic);
          messageId = _parseId(anchor);
          if (channelId == null || channelName == null || topic == null) return null;
          narrow = TopicNarrow(channelId, TopicName(topic));

        case ['narrow', 'dm', final operand, 'near', final anchor]:
          final group = operand.endsWith('-group');
          final rawIds = (group ? operand.substring(0, operand.length - 6) : operand).split(',');
          final ids = <int>[];
          for (final rawId in rawIds) {
            final userId = _parseId(rawId);
            if (userId == null || (ids.isNotEmpty && ids.last >= userId)) return null;
            ids.add(userId);
          }
          if (group != (ids.length >= 3)
              || !ids.contains(account.userId)) {
            return null;
          }
          messageId = _parseId(anchor);
          narrow = DmNarrow(allRecipientIds: ids, selfUserId: account.userId);

        default:
          return null;
      }
      if (messageId == null) return null;
      return (account: account, narrow: narrow, messageId: messageId);
    }
    return null;
  } on FormatException {
    // Invalid links remain non-actionable; no payload or URL in diagnostics.
    return null;
  } on ArgumentError {
    return null;
  }
}
