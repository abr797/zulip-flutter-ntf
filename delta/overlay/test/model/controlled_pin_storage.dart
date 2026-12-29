import 'package:zulip/model/local_pins.dart';

/// Synthetic persistence seam for failure and in-flight I/O regressions.
class ControlledPinStorage implements PinStorage {
  final data = <int, String>{};
  bool failRead = false;
  bool failWrite = false;
  Future<void> Function()? beforeDelete;

  @override
  Future<String?> read(int accountId) async {
    if (failRead) throw StateError('synthetic read failure');
    return data[accountId];
  }

  @override
  Future<void> write(int accountId, String value) async {
    if (failWrite) throw StateError('synthetic write failure');
    data[accountId] = value;
  }

  @override
  Future<void> delete(int accountId) async {
    await beforeDelete?.call();
    data.remove(accountId);
  }
}
