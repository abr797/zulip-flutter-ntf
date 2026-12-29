import 'package:flutter/services.dart';

enum NtfConnectionState { connected, connecting, offline, notConfigured, failed, unknown }

/// Local display request outcome, not proof of actual delivery.
enum NtfTestResult { submitted, permissionDenied, channelBlocked, unavailable, failed }

/// A sanitized, transient snapshot. Null at the API boundary means unmanaged.
/// A null permission or unknown connection is not evidence of success.
typedef NtfStatus = ({NtfConnectionState connection, bool? notificationsAllowed});


/// The one native enrollment API, exposed via ZulipBinding for testing.
abstract interface class NtfNative {
  Future<String?> read(String key);
  Future<void> write(String key, String record);
  Future<void> activate(String key);
  Future<bool> managed(String key);
  Future<NtfStatus?> status(String key);
  Future<NtfTestResult> testNotification(String key);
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
    final connection = switch (snapshot['connection']) {
      'connected' => NtfConnectionState.connected,
      'connecting' => NtfConnectionState.connecting,
      'offline' => NtfConnectionState.offline,
      'notConfigured' => NtfConnectionState.notConfigured,
      'failed' => NtfConnectionState.failed,
      _ => NtfConnectionState.unknown,
    };
    final permission = snapshot['notificationsAllowed'];
    return (connection: connection, notificationsAllowed: permission is bool ? permission : null);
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
