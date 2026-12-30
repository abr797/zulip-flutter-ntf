import 'package:flutter/services.dart';

enum NtfConnectionState { connected, connecting, offline, notConfigured, failed, unknown }

/// Local display request outcome, not proof of actual delivery.
enum NtfTestResult { submitted, permissionDenied, channelBlocked, unavailable, failed }

/// Launch request outcome, not proof of an OEM settings screen or sound change.
enum NtfSoundSettingsResult { channel, app, unavailable, failed }
enum NtfPersonalSoundSettingsResult { channel, app, limitReached, unavailable, failed }

/// A sanitized, transient snapshot. Null at the API boundary means unmanaged.
/// A null permission or unknown connection is not evidence of success.
typedef NtfStatus = ({NtfConnectionState connection, bool? notificationsAllowed});


enum NtfChannelState { enabled, blocked, notCreated, unknown }
typedef NtfPersonalSound = ({int channelId, String code, NtfChannelState state});
enum NtfErrorCategory { checkpoint, stream, streamEnded, display, permissionDenied, channelBlocked }

NtfConnectionState _connection(Object? value) => switch (value) {
  'connected' => NtfConnectionState.connected,
  'connecting' => NtfConnectionState.connecting,
  'offline' => NtfConnectionState.offline,
  'notConfigured' => NtfConnectionState.notConfigured,
  'failed' => NtfConnectionState.failed,
  _ => NtfConnectionState.unknown,
};

bool? _flag(Object? value) => value is bool ? value : null;

/// Strict allowlist at the IPC boundary: no raw strings, payloads, identifiers
/// or unknown fields can make their way into the report.
class NtfDiagnostics {
  NtfDiagnostics.fromSnapshot(Map<String, Object?> snapshot)
    : connection = _connection(snapshot['connection']),
      configured = _flag(snapshot['configured']),
      notificationsAllowed = _flag(snapshot['notificationsAllowed']),
      channels = List.unmodifiable(List.generate(5, (i) => switch (snapshot['channel${i + 1}']) {
        'enabled' => NtfChannelState.enabled,
        'blocked' => NtfChannelState.blocked,
        'notCreated' => NtfChannelState.notCreated,
        _ => NtfChannelState.unknown,
      })),
      powerSave = _flag(snapshot['powerSave']),
      batteryExempt = _flag(snapshot['batteryExempt']),
      backgroundRestricted = _flag(snapshot['backgroundRestricted']),
      lastConnection = _time(snapshot['lastConnection']),
      lastReceipt = _time(snapshot['lastReceipt']),
      lastError = switch (snapshot['lastError']) {
        'checkpoint' => NtfErrorCategory.checkpoint,
        'stream' => NtfErrorCategory.stream,
        'streamEnded' => NtfErrorCategory.streamEnded,
        'display' => NtfErrorCategory.display,
        'permissionDenied' => NtfErrorCategory.permissionDenied,
        'channelBlocked' => NtfErrorCategory.channelBlocked,
        _ => null,
      },
      version = _version(snapshot['version']);

  final NtfConnectionState connection;
  final bool? configured, notificationsAllowed, powerSave, batteryExempt, backgroundRestricted;
  final List<NtfChannelState> channels;
  final DateTime? lastConnection, lastReceipt;
  final NtfErrorCategory? lastError;
  final String? version;

  static DateTime? _time(Object? value) => value is int && value > 0 && value <= 253402300799999
    ? DateTime.fromMillisecondsSinceEpoch(value, isUtc: true) : null;

  static String? _version(Object? value) => value is String
      && RegExp(r'^[0-9]{1,6}(\.[0-9]{1,6}){1,3}$').hasMatch(value)
      && !value.contains(RegExp(r'[^0-9.]')) ? value : null;
}

/// The one native enrollment API, exposed via ZulipBinding for testing.
abstract interface class NtfNative {
  Future<String?> read(String key);
  Future<void> write(String key, String record);
  Future<void> activate(String key);
  Future<bool> managed(String key);
  Future<NtfStatus?> status(String key);
  Future<NtfDiagnostics?> diagnostics(String key);
  Future<NtfTestResult> testNotification(String key);
  Future<NtfSoundSettingsResult> openSoundSettings(String key, int priority);
  Future<List<NtfPersonalSound>?> personalSounds(String key);
  Future<NtfPersonalSoundSettingsResult> openPersonalSound(String key, String origin, int channelId);
  Future<NtfTestResult> testPersonalSound(String key, int channelId);
  Future<bool> disablePersonalSound(String key, int channelId);
  Future<void> retainPersonalSounds(String key, List<int> channelIds);
  Future<bool> ordinaryAllowed(String key);
  Future<void> restore(String key);
  Future<void> prepareRemove(String key);
  Future<void> invalidate(String key);
  Future<void> remove(String key);
  Future<void> prune(List<String> keys);
}

class MethodChannelNtfNative implements NtfNative {
  const MethodChannelNtfNative();
  static const _channel = MethodChannel('com.zulip.flutter/ntf');

  @override
  Future<String?> read(String key) =>
    _channel.invokeMethod<String>('read', {'key': key});

  @override
  Future<void> write(String key, String record) =>
    _channel.invokeMethod<void>('write', {'key': key, 'record': record});

  @override
  Future<void> activate(String key) =>
    _channel.invokeMethod<void>('activate', {'key': key});

  @override
  Future<bool> managed(String key) async =>
    await _channel.invokeMethod<bool>('managed', {'key': key}) ?? false;

  @override
  Future<NtfStatus?> status(String key) async {
    final snapshot = await _channel.invokeMapMethod<String, Object?>('status', {'key': key});
    if (snapshot == null) return null;
    return (connection: _connection(snapshot['connection']),
      notificationsAllowed: _flag(snapshot['notificationsAllowed']));
  }

  @override
  Future<NtfDiagnostics?> diagnostics(String key) async {
    final snapshot = await _channel.invokeMapMethod<String, Object?>('diagnostics', {'key': key});
    return snapshot == null ? null : NtfDiagnostics.fromSnapshot(snapshot);
  }

  @override
  Future<NtfTestResult> testNotification(String key) async =>
    switch (await _channel.invokeMethod<String>('testNotification', {'key': key})) {
      'submitted' => NtfTestResult.submitted,
      'permissionDenied' => NtfTestResult.permissionDenied,
      'channelBlocked' => NtfTestResult.channelBlocked,
      'unavailable' => NtfTestResult.unavailable,
      _ => NtfTestResult.failed,
    };

  @override
  Future<NtfSoundSettingsResult> openSoundSettings(String key, int priority) async =>
    switch (await _channel.invokeMethod<String>('openSoundSettings', {'key': key, 'priority': priority})) {
      'channel' => NtfSoundSettingsResult.channel,
      'app' => NtfSoundSettingsResult.app,
      'unavailable' => NtfSoundSettingsResult.unavailable,
      _ => NtfSoundSettingsResult.failed,
    };

  @override
  Future<List<NtfPersonalSound>?> personalSounds(String key) async {
    final rows = await _channel.invokeListMethod<Object?>('personalSounds', {'key': key});
    if (rows == null) return null;
    if (rows.length > 20) throw const FormatException('Invalid sound rules');
    final ids = <int>{};
    final result = <NtfPersonalSound>[];
    for (final row in rows) {
      if (row is! Map<Object?, Object?>) throw const FormatException('Invalid sound rule');
      final id = row['channelId'];
      final code = row['code'];
      if (id is! int || id <= 0 || !ids.add(id) || code is! String || code.length != 12
          || !RegExp(r'^[0-9a-f]{12}$').hasMatch(code)) {
        throw const FormatException('Invalid sound rule');
      }
      final state = switch (row['state']) {
        'enabled' => NtfChannelState.enabled,
        'blocked' => NtfChannelState.blocked,
        'notCreated' => NtfChannelState.notCreated,
        _ => NtfChannelState.unknown,
      };
      result.add((channelId: id, code: code, state: state));
    }
    return List.unmodifiable(result);
  }

  @override
  Future<NtfPersonalSoundSettingsResult> openPersonalSound(String key, String origin, int channelId) async =>
    switch (await _channel.invokeMethod<String>('openPersonalSound',
        {'key': key, 'origin': origin, 'channelId': channelId})) {
      'channel' => NtfPersonalSoundSettingsResult.channel,
      'app' => NtfPersonalSoundSettingsResult.app,
      'limitReached' => NtfPersonalSoundSettingsResult.limitReached,
      'unavailable' => NtfPersonalSoundSettingsResult.unavailable,
      _ => NtfPersonalSoundSettingsResult.failed,
    };

  @override
  Future<NtfTestResult> testPersonalSound(String key, int channelId) async =>
    switch (await _channel.invokeMethod<String>('testPersonalSound', {'key': key, 'channelId': channelId})) {
      'submitted' => NtfTestResult.submitted,
      'permissionDenied' => NtfTestResult.permissionDenied,
      'channelBlocked' => NtfTestResult.channelBlocked,
      'unavailable' => NtfTestResult.unavailable,
      _ => NtfTestResult.failed,
    };

  @override
  Future<bool> disablePersonalSound(String key, int channelId) async =>
    await _channel.invokeMethod<bool>('disablePersonalSound', {'key': key, 'channelId': channelId}) ?? false;

  @override
  Future<void> retainPersonalSounds(String key, List<int> channelIds) =>
    _channel.invokeMethod<void>('retainPersonalSounds', {'key': key, 'channelIds': channelIds});

  @override
  Future<bool> ordinaryAllowed(String key) async =>
    await _channel.invokeMethod<bool>('ordinaryAllowed', {'key': key}) ?? false;

  @override
  Future<void> prepareRemove(String key) => _channel.invokeMethod<void>('prepareRemove', {'key': key});

  @override
  Future<void> restore(String key) => _channel.invokeMethod<void>('restore', {'key': key});

  @override
  Future<void> invalidate(String key) =>
    _channel.invokeMethod<void>('invalidate', {'key': key});

  @override
  Future<void> remove(String key) =>
    _channel.invokeMethod<void>('remove', {'key': key});

  @override
  Future<void> prune(List<String> keys) =>
    _channel.invokeMethod<void>('prune', {'keys': keys});
}
