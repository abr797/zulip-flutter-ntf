import 'dart:convert';

/// A validated public HTTPS base URL. Match the native transport's path
/// restrictions; never accept credentials, query, fragments or dot segments.
String? ntfHttpsBase(String text) {
  if (RegExp(r'^https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[-A-Za-z0-9_~.]+)*/?$')
        .matchAsPrefix(text)?.end != text.length
      || text.split('/').any((s) => s == '.' || s == '..')) {
    return null;
  }
  final uri = Uri.tryParse(text);
  if (uri == null || uri.host.isEmpty || uri.port <= 0 || uri.port > 65535) return null;
  return uri.origin + uri.path.replaceFirst(RegExp(r'/$'), '');
}

/// The bridge's opaque HMAC topic, not a Zulip API key.
bool ntfValidTopic(String? topic) => topic != null
  && RegExp(r'^[A-Za-z0-9_-]{1,31}_[A-Za-z0-9_-]{32}$')
    .matchAsPrefix(topic)?.end == topic.length;

typedef NtfSubscription = ({String baseUrl, String topic});

// Exact raw Markdown contract of ntfy4zulip bot.py at
// 4a4e0ef5b6952bdfc864f25fe29b47e80559b592.
// Accept both outcomes of its test publish, not the "no public URL" response.
const _instructionStart = 'Привет! Push-уведомления для вашего аккаунта Zulip готовы.\n\n'
  'Чтобы подключить их в приложении ntfy:\n'
  '1. Добавьте новую подписку.\n'
  '2. В поле «Тема» (Topic) вставьте секретный токен из третьего сообщения.\n'
  '3. Включите «Использовать другой сервер».\n'
  '4. В поле сервера вставьте адрес из второго сообщения.\n'
  '5. Сохраните подписку.\n\n'
  'Секретный токен никому не пересылайте: он даёт доступ к вашей подписке.\n\n';
const _instructionEnd = '\n\nПосле подключения вы будете получать уведомления о сообщениях Zulip, '
  'которые остаются непрочитанными примерно через 3 минуты.';
const ntfInstructionSent = '$_instructionStartТестовое уведомление уже отправлено.$_instructionEnd';
const ntfInstructionFailed = '$_instructionStartТестовое уведомление отправить не удалось. '
  'Напишите мне ещё раз позже.$_instructionEnd';

/// Message from one page of the exact 1:1 conversation; non-DM or wrong
/// recipient/sender messages are preserved as separators, not filtered out.
class NtfBotMessage {
  final int id;
  final int senderId;
  final List<int> recipientIds;
  final String content;

  const NtfBotMessage({required this.id, required this.senderId,
    required this.recipientIds, required this.content});
}

/// Most recent consecutive complete valid reply in this chronological window.
/// Caller retains the two-message overlap when paging back.
NtfSubscription? findNtfSubscription(int botId, int selfId, List<NtfBotMessage> history) {
  bool trusted(NtfBotMessage message) =>
    message.senderId == botId && message.recipientIds.length == 2
      && message.recipientIds.contains(selfId)
      && message.recipientIds.contains(botId);

  for (int i = history.length - 1; i >= 2; i--) {
    final a = history[i - 2], b = history[i - 1], c = history[i];
    final url = ntfHttpsBase(b.content);
    if (a.id < b.id && b.id < c.id && trusted(a) && trusted(b) && trusted(c)
        && (a.content == ntfInstructionSent || a.content == ntfInstructionFailed)
        && url != null && ntfValidTopic(c.content)) {
      return (baseUrl: url, topic: c.content);
    }
  }
  return null;
}

/// Serialized only into the native Keystore-encrypted store. Never log this.
/// The bot ID is pinned even while credentials are absent or invalidated.
class NtfRecord {
  final int botId;
  final String? baseUrl;
  final int retryAt;
  final String? topic;
  final bool managed;

  const NtfRecord({required this.botId, this.baseUrl,
    required this.retryAt, this.topic, this.managed = false});

  factory NtfRecord.decode(String encoded) {
    final map = jsonDecode(encoded) as Map<String, dynamic>;
    return NtfRecord(botId: map['botId'] as int, baseUrl: map['baseUrl'] as String?,
      retryAt: map['retryAt'] as int, topic: map['topic'] as String?,
      managed: map['managed'] == true);
  }

  String encode() => jsonEncode({
    'botId': botId, 'baseUrl': baseUrl, 'retryAt': retryAt, 'topic': topic,
    'managed': managed,
  });

  bool get valid => botId > 0 && baseUrl != null
    && ntfHttpsBase(baseUrl!) == baseUrl && ntfValidTopic(topic);
}

/// Account-specific external effects. Discovery returning null means a
/// confirmed no/ambiguous match; a failed catalog lookup must throw instead.
abstract interface class NtfEnrollmentPort {
  Future<NtfRecord?> read();
  Future<void> write(NtfRecord record);
  Future<int?> discoverBot();
  Future<NtfSubscription?> findSubscription(int botId);
  Future<void> request(int botId);
  Future<void> activate();
  Future<void> invalidate();
}

/// One serial attempt. Persist the pin and DM cooldown before sending; never
/// accept a different numeric identity in the same local account lifetime.
class NtfEnrollment {
  static const retrySeconds = 15 * 60;
  final NtfEnrollmentPort port;
  final int Function() nowSeconds;

  NtfEnrollment(this.port, {required this.nowSeconds});

  bool _cancelled = false;
  Future<bool>? _inFlight;

  void cancel() { _cancelled = true; }

  Future<bool> tryOnce() => _inFlight ??= _attempt().whenComplete(() {
    _inFlight = null;
  });

  Future<bool> _attempt() async {
    if (_cancelled) return false;
    try {
      var current = await port.read();
      if (_cancelled) return false;
      final int? botId;
      try {
        botId = await port.discoverBot();
      } catch (_) {
        // Preserve the durable enrollment and any running receiver; do not
        // re-activate a receiver from a stale or unverified catalog.
        return false;
      }
      if (_cancelled) return false;
      if (botId == null || (current != null && current.botId != botId)) {
        if (current != null) {
          await port.invalidate();
        }
        return false;
      }
      if (current == null) {
        current = NtfRecord(botId: botId, retryAt: 0);
        await port.write(current);
      }
      if (_cancelled) return false;
      if (!current.valid) {
        final subscription = await port.findSubscription(botId);
        if (_cancelled) return false;
        if (subscription == null || ntfHttpsBase(subscription.baseUrl) != subscription.baseUrl
            || !ntfValidTopic(subscription.topic)) {
          final now = nowSeconds();
          if (now < current.retryAt) {
            if (current.retryAt > now + retrySeconds) {
              await port.write(NtfRecord(botId: botId, retryAt: now + retrySeconds));
            }
            return false;
          }
          await port.write(NtfRecord(botId: botId, retryAt: now + retrySeconds));
          if (_cancelled) return false;
          await port.request(botId);
          return false;
        }
        await port.write(NtfRecord(botId: botId, baseUrl: subscription.baseUrl,
          retryAt: 0, topic: subscription.topic));
      }
      if (_cancelled) return false;
      await port.activate();
      return !_cancelled;
    } catch (_) {
      // Do not log errors containing the DM or capability. Transient errors
      // leave an already active enrollment intact, and no new identity is pinned.
      return false;
    }
  }
}
