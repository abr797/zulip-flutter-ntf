import 'dart:convert';

/// Build-only deployment configuration. No secrets and no end-user settings.
/// An absent or invalid configuration leaves upstream notifications untouched.
class NtfDeployment {
  final String realmOrigin;
  final int botId;
  final String baseUrl;

  const NtfDeployment._(this.realmOrigin, this.botId, this.baseUrl);

  static final configured = parse(
    const String.fromEnvironment('NTF_ZULIP_ORIGIN'),
    const String.fromEnvironment('NTF_BOT_USER_ID'),
    const String.fromEnvironment('NTF_PUBLIC_URL'));

  static NtfDeployment? parse(String realm, String bot, String endpoint) {
    final origin = _httpsBase(realm);
    final url = _httpsBase(endpoint);
    final botId = RegExp(r'^[1-9][0-9]*$').matchAsPrefix(bot)?.end == bot.length ? int.tryParse(bot) : null;
    if (origin == null || origin != Uri.parse(origin).origin
        || url == null || botId == null || botId <= 0) {
      return null;
    }
    return NtfDeployment._(origin, botId, url);
  }

  /// Canonicalize only safe HTTPS base URLs, preserving an optional path prefix.
  /// Match the native transport's path restrictions; no credentials, query,
  /// fragments, redirects, escapes, or dot segments.
  static String? _httpsBase(String text) {
    if (RegExp(r'^https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[-A-Za-z0-9_~.]+)*/?$')
          .matchAsPrefix(text)?.end != text.length
        || text.split('/').any((s) => s == '.' || s == '..')) {
      return null;
    }
    final uri = Uri.tryParse(text);
    if (uri == null || uri.host.isEmpty || uri.port <= 0 || uri.port > 65535) return null;
    return uri.origin + uri.path.replaceFirst(RegExp(r'/$'), '');
  }

  bool manages(Uri realm, int selfId) =>
    realm.scheme == 'https' && realm.origin == realmOrigin
      && selfId > 0 && selfId != botId;

  bool acceptsUrl(String value) => _httpsBase(value) == baseUrl;

  /// ntfy4zulip topics: configured prefix + underscore + 32 base64url HMAC chars,
  /// constrained to ntfy's 64-character topic limit.
  static bool validTopic(String? topic) => topic != null
    && RegExp(r'^[A-Za-z0-9_-]{1,31}_[A-Za-z0-9_-]{32}$')
      .matchAsPrefix(topic)?.end == topic.length;
}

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
String? findNtfTopic(NtfDeployment deployment, int selfId, List<NtfBotMessage> history) {
  bool trusted(NtfBotMessage message) =>
    message.senderId == deployment.botId && message.recipientIds.length == 2
      && message.recipientIds.contains(selfId)
      && message.recipientIds.contains(deployment.botId);

  for (int i = history.length - 1; i >= 2; i--) {
    final a = history[i - 2], b = history[i - 1], c = history[i];
    if (a.id < b.id && b.id < c.id && trusted(a) && trusted(b) && trusted(c)
        && (a.content == ntfInstructionSent || a.content == ntfInstructionFailed)
        && deployment.acceptsUrl(b.content)
        && NtfDeployment.validTopic(c.content)) {
      return c.content;
    }
  }
  return null;
}

/// Serialized only into the native Keystore-encrypted store. Never log this.
class NtfRecord {
  final int botId;
  final String baseUrl;
  final int retryAt;
  final String? topic;

  const NtfRecord({required this.botId, required this.baseUrl,
    required this.retryAt, this.topic});

  factory NtfRecord.decode(String encoded) {
    final map = jsonDecode(encoded) as Map<String, dynamic>;
    return NtfRecord(botId: map['botId'] as int, baseUrl: map['baseUrl'] as String,
      retryAt: map['retryAt'] as int, topic: map['topic'] as String?);
  }

  String encode() => jsonEncode({
    'botId': botId, 'baseUrl': baseUrl, 'retryAt': retryAt, 'topic': topic,
  });

  bool matches(NtfDeployment deployment) =>
    botId == deployment.botId && baseUrl == deployment.baseUrl;
}

/// The external effects for one authenticated account; the production adapter
/// uses Zulip API history, Android secure storage and the native receiver.
abstract interface class NtfEnrollmentPort {
  Future<NtfRecord?> read();
  Future<void> write(NtfRecord record);
  Future<String?> findTopic();
  Future<void> request();
  Future<void> activate();
}

/// One serial enrollment attempt at a time. The persistent cooldown is saved
/// *before* a DM, so loss of the response or process restart cannot flood the bot.
/// true means activation was requested, not proof the ntfy socket is connected.
class NtfEnrollment {
  static const retrySeconds = 15 * 60;
  final NtfDeployment deployment;
  final NtfEnrollmentPort port;
  final int Function() nowSeconds;

  NtfEnrollment(this.deployment, this.port, {required this.nowSeconds});

  bool _cancelled = false;
  Future<bool>? _inFlight;

  void cancel() { _cancelled = true; }

  Future<bool> tryOnce() => _inFlight ??= _attempt().whenComplete(() {
    _inFlight = null;
  });

  Future<bool> _attempt() async {
    if (_cancelled) return false;
    try {
      final stored = await port.read();
      if (_cancelled) return false;
      final current = stored != null && stored.matches(deployment) ? stored : null;
      String? topic = current?.topic;
      if (!NtfDeployment.validTopic(topic)) {
        topic = await port.findTopic();
        if (_cancelled) return false;
        if (!NtfDeployment.validTopic(topic)) {
          final now = nowSeconds();
          if (current != null && now < current.retryAt) {
            // Recover from a device clock changed backwards by more than one cooldown.
            if (current.retryAt > now + retrySeconds) {
              await port.write(NtfRecord(botId: deployment.botId,
                baseUrl: deployment.baseUrl, retryAt: now + retrySeconds));
            }
            return false;
          }
          await port.write(NtfRecord(botId: deployment.botId,
            baseUrl: deployment.baseUrl, retryAt: now + retrySeconds));
          if (_cancelled) return false;
          await port.request();
          return false;
        }
        await port.write(NtfRecord(botId: deployment.botId,
          baseUrl: deployment.baseUrl, retryAt: 0, topic: topic));
      }
      if (_cancelled) return false;
      await port.activate();
      return !_cancelled;
    } catch (_) {
      // A server or platform exception can contain the topic or DM response.
      // Do not log, rethrow, or bypass a failed secure read/write.
      return false;
    }
  }
}
