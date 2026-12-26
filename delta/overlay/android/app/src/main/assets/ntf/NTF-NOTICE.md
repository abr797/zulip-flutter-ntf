# ntfy Android attribution

The isolated NTF adapter in Custom Zulip is adapted from [ntfy Android](https://github.com/binwiederhier/ntfy-android/tree/294b76b6e76b7d8ed249cb9e328670186af7fa27),
by Philipp Heckel and ntfy contributors, licensed under Apache License 2.0 (see LICENSE in this directory).

Reference files at the pinned commit:
- app/src/main/java/io/heckel/ntfy/service/JsonConnection.kt (JSON line subscription)
- app/src/main/java/io/heckel/ntfy/msg/ApiService.kt (subscribe, event and since constants)
- app/src/main/java/io/heckel/ntfy/msg/NotificationParser.kt (message event parsing)
- app/src/main/java/io/heckel/ntfy/util/Util.kt (topicUrlJson, toPriority)
- app/src/main/java/io/heckel/ntfy/msg/NotificationService.kt (priority channels)

Modified for Custom Zulip: a single HTTPS stream with no redirect or plaintext
URL/payload logging, strict Gson parsing, only message events for one expected
topic, native Zulip icon and independent message channels, no external click,
no ntfy database, user interface, FCM, attachment/action downloads, DND override
or connection retry in NTF-01. No upstream ntfy Android source file is copied
whole; the license is retained unchanged. The source reference has no NOTICE file.
