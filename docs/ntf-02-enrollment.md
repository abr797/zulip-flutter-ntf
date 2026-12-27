# NTF-02 — автоматическое подключение (исторический fixed-deployment контракт)

**2026-12-28:** Owner согласовал универсальное подключение pulse. Ниже зафиксирована реализованная/проверенная fixed-deployment схема, а не целевой release config. [NTF-05](specs/implementation-plan.md#ntf-05--универсальное-автоматическое-подключение-pulse) удаляет три define, автоматически разрешает имя бота в выбранном realm и читает URL + topic из его DM; переиспользует этот secure/lifecycle/history seam. Нельзя выпускать старый configured APK.

Historical slice evidence: NTF-03 now owns the production foreground service,
reconnect, cursor and dedup. See [NTF-03](ntf-03-foreground.md) for the current
runtime contract and deferred checks; the original slice evidence below is retained.

Контракт: [NTF-02](specs/implementation-plan.md#ntf-02--zero-config-enrollment-и-жизненный-цикл-аккаунта), [PRODUCT-01](specs/product-discovery.md). NTF-01 уже предоставляет нативный HTTPS JSON receiver; эта итерация подключает его к существующему аккаунту Zulip. Не переносим приложение/Room/настройки ntfy Android. Foreground service, reconnect/status/dedup — NTF-03; click — NTF-BRIDGE-01/NTF-04.

## Deployment config (Android-only)

Три несекретных, устанавливаемых при сборке Dart defines:

- `NTF_ZULIP_ORIGIN`: точный HTTPS origin доверенной организации (без path).
- `NTF_BOT_USER_ID`: положительный стабильный числовой Zulip user ID доверенного бота, не его имя/email.
- `NTF_PUBLIC_URL`: точный доверенный публичный HTTPS base URL ntfy (допускается path prefix; без credentials/query/fragment/escape/dot segments).

Неполная или невалидная конфигурация оставляет upstream push без изменений. Другие realm и iOS продолжают штатный push. Не включать реальные параметры среды в Git; проверка и утверждение реальных значений — отдельная release authority. В тестах используются только зарезервированные `.invalid` имена и синтетический bot ID.

## Реализация

- Координатор в main UI isolate, независим от Firebase, следит за GlobalStore. Один task на управляемый аккаунт (не на активный экран), использует штатный authenticated API и DmNarrow. Сначала читает защищённую запись. Если её нет/параметры deployment изменились, ищет последнюю полную последовательность трёх **соседних** сообщений из точного 1:1 DM в raw Markdown, с paging и перекрытием в два сообщения. Сверяет отправителя, обоих участников, точную инструкцию (успешный и неуспешный тестовый publish), доверенный URL и алфавит/длину opaque HMAC topic. Контракт pinned `ntfy4zulip@4a4e0ef5b6952bdfc864f25fe29b47e80559b592` (bot.py/topics.py), без доработки bridge.
- При отсутствии валидной тройки — один DM. До отправки подтверждается атомарно сохранённая отметка retry (15 мин); in-flight guard, storage failure fail closed, при утрате ответа повтор не раньше cooldown. Первые шесть проверок каждые 5 с, затем раз в минуту до activation. Даже при перезапуске уже сохранённые валидные параметры не требуют DM.
- Узкий host API через ZulipBinding/MethodChannel, сериализованный background TaskQueue. Android Keystore AES-256-GCM (отдельный non-exportable key на account scope, random IV, scope как AAD), AtomicFile под noBackupFilesDir, authenticated readback перед sending/activation. Scope — SHA-256(origin + self user ID + local AUTOINCREMENT account ID), поэтому relogin не подхватит незачищенную запись от предыдущего локального аккаунта. Plaintext не кладётся в preferences, backup или логи.
- Активация NTF-01 из зашифрованной записи; теги native notifications включают account hash и event ID, не topic. На logout отмена enrollment, остановка posting и удаление уведомлений, ключа и записи только данного аккаунта. Если native cleanup вернул ошибку, после фактического DB removal повторяем с минутной задержкой; на старте prune orphan records. При ошибке DB removal аккаунт может восстановить enrollment. Ошибка очистки не блокирует logout. Защита действует также при logout во время startup/prune. Уничтожение ключа и ciphertext проверяется на устройстве в PARK-NTF.
- Для управляемого аккаунта не регистрируем FCM push token/keys, игнорируем прежние plaintext/E2EE FCM payloads. Не отключаем глобальный Firebase для других организаций. Не логируем содержимое bot DM/event и unstructured server errors доверенного realm; для неизвестного FCM адресата raw data опускаются до проверки личности получателя. Приватный DM остаётся обычным DM согласно контракту bridge; новый клиент не дублирует topic в пользовательских настройках или уведомлениях о собственном enrollment.
- `activate` не значит socket connected. При NTF-01 одно соединение без reconnect, no backlog (`since=none`); приёмка использует новую синтетическую публикацию после подключения, не рассчитывает на старый test push бота. Системное foreground уведомление, status и восстановление соединения будут в NTF-03.

## Focused checks (без APK)

В exact derived workspace с pinned Flutter и lockfile:

```sh
flutter pub get --enforce-lockfile
flutter analyze
flutter test --no-pub \
  --dart-define=NTF_ZULIP_ORIGIN=https://zulip.example.invalid \
  --dart-define=NTF_BOT_USER_ID=77 \
  --dart-define=NTF_PUBLIC_URL=https://ntfy.example.invalid \
  test/ntf test/model/push_device_test.dart \
  test/notifications/receive_test.dart test/notifications/android_display_test.dart
```

Pure enrollment tests также выполняются на Dart VM; FCM и startup/logout hook regressions запускаются с указанными defines (без config они skip). FakeApiConnection использует реальный Zulip API adapter; FakeNative проверяет lifecycle и управление подписками, без реального Keystore. `NtfStreamTest` отдельно проверяет real loopback TLS ntfy stream; `NtfSecureStoreTest` — instrumented real Keystore, ciphertext isolation/tampering/removal, account-scoped notifications; для исполнения последнего нужно disposable Android device и permission. Full Android Gradle/APK/lint/device tests не запускаются на этом этапе.

## PARK-NTF: integrated synthetic QA at final exact SHA

1. Развернуть только изолированные synthetic Zulip/bridge@pinned contract/ntfy с TLS-valid адресами. Создать два тестовых аккаунта в управляемом realm с разными ID, один в независимом realm. Не подключать production. Сборка с их synthetic defines в конце MVP, выдача notification permission. Зафиксировать exact upstream/delta/bridge SHA/OS.
2. У первого аккаунта заранее создать правильную тройку от бота, у второго — пустое DM. Войти в оба без UI настройки ntfy. По счётчику synthetic API первый проходит без отправки DM, второй — один request, три reply, подписка; до полной валидной тройки не активируется. Проверить неполный, перемешанный, spoofed, group DM, неверный URL, no-public-URL; не использовать реальные токены или извлекать topic в отчёт.
3. Синтетически публиковать свежее сообщение после соединения каждого аккаунта. Уведомление от Custom Zulip, не от стороннего ntfy, нет FCM-дубля. Перезапуск, повторные проверки, потеря ответа/timeout и storage failure: ноль новых DM с валидной записью, не чаще одного DM за cooldown без записи, fail closed. Не проверять это через production логи. Проверить исходящую регистрацию FCM и отображение для независимого realm.
4. Переключать аккаунты, отправить события с одинаковым ntfy ID двум аккаунтам, удалить первый, проверить сохранность второго и обычного realm; релогин выдаёт новый local account scope. Перехватить искусственный отказ native remove, проверить повторную очистку после DB удаления/перезапуска. Проверить наличие только ciphertext noBackup/Keystore, отсутствие secrets в debug/backup/export/crash, отсутствие plaintext topic в служебных записях. Не публиковать токены или реальные превью в доказательствах.
5. Вместе с NTF-03/04 проверить full E2E background/locked screen, reconnect, dedup, click, regression smoke. Если отказ найден — вернуть разработчику, не считать runtime PASS.

Факт исполнения focused checks и состояние gate — в [roadmap](outcome-first-roadmap.md). Ни промежуточный APK, ни production change не разрешены.
