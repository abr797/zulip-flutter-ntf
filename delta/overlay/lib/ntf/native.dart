import 'package:flutter/services.dart';

/// The one native enrollment API, exposed via ZulipBinding for testing.
abstract interface class NtfNative {
  Future<String?> read(String key);
  Future<void> write(String key, String record);
  Future<void> activate(String key);
  Future<bool> managed(String key);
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
