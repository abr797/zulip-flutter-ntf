# План реализации MVP Custom Zulip — исполнительные контракты

Основание: [согласованный PRODUCT-01](product-discovery.md). Порядок, dependencies, progress и admission — **только** [roadmap](../outcome-first-roadmap.md). Здесь критерии и границы slices, не параллельная очередь. FORK-01, UPD-01, FLT-01 и функциональные срезы NTF-01, NTF-02, NTF-03 и NTF-BRIDGE-01 получили YES 2026-12-26; остальные slices PLANNED, без YES до решения Owner. По решению Owner от 2026-12-26 оставшиеся Android build/lint/device smoke и интеграционные проверки выполняются пакетно после NTF-04: сначала exact baseline FLT-01/PARK-FORK, затем final delta PARK-NTF. До этого NTF source и доступные focused tests не блокируются незавершённой Android baseline; runtime acceptance остаётся обязательной, release по-прежнему закрыт до PASS и отдельного допуска. Каждая интеграция: минимальный логический slice, тесты в том же commit, actual base review и глобальный KISS gate.

## FORK-01 — воспроизводимая дельта

Цель: один простой рабочий процесс load → edit → save → verify без полного upstream в private main.

- Stable tag v30.0.275 подтверждён: commit 92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1, tree 19fe80ac5611bce5d62cf4cf499c81128d1a0e3a. [Lock](../../upstream.lock.json) фиксирует commit/tree и параметры toolchain из pinned upstream/Flutter source, фактическое исполнение SDK — FLT-01. Public upstream read-only.
- Реализован Python stdlib + Git: scripts/fork.py load/save/verify; delta/overlay для новых файлов, binary/full-index Git patch для существующих, manifest base/tree SHA. [README](../../README.md#рабочий-цикл-форка-fork-01) задаёт CLI и безопасное использование. Не использовать Codkit code.
- Load в производный обычный Git checkout, чистый pinned baseline до дельты; save принимает целенаправленно выбранные изменения (committed и uncommitted), не теряет неизвестные файлы и не включает credentials/artifacts. Не перезаписывать или очищать грязное дерево; коллизии/неизвестные файлы/опасные paths явно блокируют операцию или требуют явного отбора. Verify строит/сравнивает итоговый отслеживаемый tree. Без force push/изменения upstream.
- Acceptance: round-trip равенство Git tree включая новый файл, модификацию, удаление, binary, executable mode; repeated load/save идемпотентен по tree, нечистый workspace и collision fail closed без потерь; реальный pinned Zulip workspace восстанавливается. Тесты синтетическими Git fixtures и реальный Ops smoke.

## UPD-01 — обновление pinned upstream

- Извлечь сохранённую дельту на новый upstream обычными Git средствами, сохранить старую pin/delta до успешной проверки; конфликт виден, не пропускается. Решение конфликтов осознанное, verify и тесты до promotion.
- Implemented: `scripts/fork.py update --new-lock PATH --candidate PATH` создаёт isolated private checkout от committed source HEAD, сохраняет старый pin/delta, переносит один синтетический Git commit на exact target штатным cherry-pick. При конфликте рабочее дерево и index остаются на месте; `update-finish` принимает только завершённый transfer, верифицирует новый tree через FORK round-trip и экспортирует один private candidate commit. [README](../../README.md#обновление-upstream-upd-01). Explicit reviewed lock/toolchain; без автоматического выбора latest, promotion или push.
- Acceptance: fixture двух upstream версий с clean переносом и конфликтом, no data loss; dry-run перехода на более новый реальный upstream в изолированном checkout, без изменения production pin. Перед фактическим promotion — review, verify, toolchain/build/tests, отдельный Owner admission и ordinary Git fast-forward от актуального private HEAD. Обновление pin не заявлять состоявшимся без фактической проверки.

## FLT-01 — baseline Android build

- В pinned workspace подтвердить exact Flutter/Dart, JDK, Android SDK/Gradle (upstream toolchain), получить зависимости, выполнить применимые upstream checks; собрать Android test/debug APK и запустить smoke в изолированной среде. Не вводить iOS toolchain и не подписывать/публиковать release.
- Минимальный внутренний build identity вне official app-store namespace при необходимости, без копирования proprietary credentials. Для upstream baseline, который устанавливается только на disposable device без рабочего Zulip, application ID не патчится; debug APK не является внутренним release. Реальный релизный application ID/signing scheme проверяются в REL-01. [FLT runner и device runbook](../android-baseline.md): exact pin/toolchain, fresh FORK workspace, upstream analyze/test, debug APK/lint, no release/signing/deploy; отдельный обязательный test-device smoke.
- Acceptance: exact SHA/tree/toolchain/команды/exit codes и APK установлен в синтетической тестовой среде, стандартный login/message navigation smoke. Artifact хранится вне Git. Если окружение недоступно — NOT RUN/BLOCKED, не PASS. Оставшиеся проверки отложены по решению Owner, без снятия критериев приёмки.

## NTF-01 — tracer bullet: прямая подписка и уведомление

- Реализовать узкий Android-only ntfy adapter на основе [reference commit](https://github.com/binwiederhier/ntfy-android/tree/294b76b6e76b7d8ed249cb9e328670186af7fa27). Изолировать lifecycle/native code и transport; минимальная интеграция с приложением через действующие Dart/host seams. Для первого slice только synthetic test provisioning, не пользовательская ручная конфигурация.
- Выбрать минимальный streaming JSON (официальный ntfy /{topic}/json с cursor) либо эквивалентный один транспорт после сравнения; не писать одновременно WS и JSON без потребности. Переиспользовать JsonConnection/ApiService/NotificationParser паттерны, не копировать plaintext logs/полный repository/settings/UI. Сохранять copyright/Apache-2.0/NOTICE если применимо, пометить модификации и источник. У Zulip также Apache-2.0.
- Системное уведомление от Custom Zulip: отображение title/body/priority, legacy test без click; штатная OS notification permission, native notification display/host где это минимальнее. Не форжировать штатный Zulip cryptographic push payload ради реюза.
- Implemented design and focused/device test seam: [NTF-01 tracer runbook](../ntf-01-tracer.md). One native HTTPS JSON stream, strict reference Gson, NTF notification channel namespace; instrumentation-only synthetic activation.
- Acceptance: локальный fake ntfy или изолированный ntfy публикует тестовое JSON-сообщение, Custom Zulip получает и показывает уведомление под собственной app identity; malformed/keepalive не создают уведомление; не нужен сторонний ntfy/платный Zulip push. Обычный Zulip работает. TDD external behavior, fixture payload. До пакетного Android QA Dev DONE требует интегрированных source/regressions и доступных focused checks; реальный device acceptance переносится в PARK-NTF, со статусом NOT RUN до выполнения.

## NTF-02 — zero-config enrollment и жизненный цикл аккаунта

Решение и focused/deferred QA: [NTF-02 enrollment](../ntf-02-enrollment.md).

- Доверенный origin и bot identity как deployment/build config (не секрет), без пользовательских настроек. Сначала secure storage per account; при отсутствии — поиск полной валидной тройки в истории 1:1 DM от точного бота, иначе один DM с in-flight guard и контролируемым retry. Использовать текущие Zulip account API/model, не читать чужие организации. Не выводить/логировать topic.
- Бот посылает test push до ответов: тест приёмки может использовать уже кешированное актуальное тестовое уведомление, если оно доступно, или новую синтетическую публикацию после подключения. Не считать отсутствие старого test push ошибкой подключения, не переигрывать произвольный старый backlog.
- После получения URL/topic: валидация HTTPS, trusted deployment configuration, opaque token, сохранение в Keystore-backed защищённом хранилище, активация в NTF-01. Данные не должны смешиваться при переключении аккаунтов; при logout/remove остановка/удаление, обычные аккаунты не меняются. Scoped native push handling: без зависимости от платного Zulip push и без дублирования ntfy для нашего аккаунта, не отключать глобально нужный FCM других организаций.
- Acceptance: pre-existing valid reply → zero outgoing DM + subscription; no history → one DM → three valid replies → subscription; repeated launch → same settings, no new DM; incomplete/invalid/spoofed reply/no public URL → not connected, no unsafe request or flooding. Отдельные аккаунты, logout/relogin, failed storage, no secrets logs/backup, unrelated realm untouched. Сквозной тест synthetic Zulip API + ntfy.

## NTF-03 — Android foreground и устойчивость delivery

Решение и focused/deferred QA: [NTF-03 foreground](../ntf-03-foreground.md).

- Минимально адаптировать ntfy SubscriberService/Manager, требуемые manifest/lifecycle hooks и OS permission. Постоянное тихое служебное foreground уведомление (отдельно от сообщений), system constraints соблюдены; без скрытых обходов, навязчивых battery settings или обязательной FCM зависимости.
- Свёрнутое приложение/экран заблокирован, сеть меняется, reconnect с bounded backoff; ntfy event ID/cursor и ограниченная дедупликация для availability cache. Не удваивать сообщения после reconnect/restart; не создавать отдельную persistent message queue и не обещать catch-up за пределами ntfy. Проверить работу при обычном перезапуске приложения, процесс lifecycle в пределах разрешений ОС.
- Acceptance: foreground service виден, реальный Android в типичных состояниях получает публикации; offline→online восстанавливает подписку, повтор одного ntfy ID не создаёт дубликат, malformed event/security failure безопасны. При отказе разрешения, force-stop/ограничении ОС и истёкшем cache гарантии честно ограничены; после возврата в приложение восстановление. Test on representative Android versions and actual device, no production data.

## NTF-BRIDGE-01 — единственная внешняя доработка click

- В отдельном репозитории [ntfy4zulip](https://github.com/abr797/ntfy4zulip) свежий main, использовать имеющийся candidate_message_url, добавить click в обычную публикацию. Проверить repo instructions перед изменением. Не менять bot response, ACL, SQL, приоритеты, задержку, endpoint или deployment. Не реконструировать ссылку из текста уведомления.
- Acceptance: synthetic channel/topic, direct DM, group DM payload содержит корректный click с near/message ID; utf-8, символы темы корректно кодируются; тестовое уведомление без click остаётся валидным; прежний title/body/priority и read recheck не меняются. Если построение ссылки не удалось — корректная обработка без публикации неверного click; не терять уведомление из-за невалидной ссылки без обоснованного дефекта/диагностики. Проверка regressed tests в bridge.
- Отдельный source commit в bridge только после admission; exact SHA и evidence в строке NTF roadmap, не копировать bridge code в NTF и не считать деплоем. Допущенный click означает, что отдельный legacy ntfy app может снова открыть браузер; rollout отдельно Owner. Для client tests использовать synthetic pinned payload, не ждать production deploy.

## NTF-04 — тап открывает правильный чат и сообщение

- Принимать click только с ожидаемым HTTPS origin соответствующего Zulip аккаунта из доверенной подписки; корректно parse narrow data, IDs и near anchor. Не запускать внешний Intent/browser по произвольному URL. Сопоставлять realm + userId с тем аккаунтом, в чей топик пришло уведомление. Использовать штатный notification navigation (NotificationOpenPayload/NotificationOpenService или минимальный существующий seam); действующий Android tap event и cold-start handling upstream вместо второго навигатора.
- Acceptance: 1:1, group DM, канал/тема (включая Unicode) открываются с позиции message ID, при свёрнутом приложении и cold start, верный аккаунт при нескольких. Без click (test), malformed/чужой origin/неверные IDs, удалённое/недоступное сообщение, logout → безопасное поведение: доступный чат или штатное объяснение, без браузера, неверного аккаунта и непредвиденного внешнего перехода. Проверить обычные Zulip notifications других аккаунтов. Сквозной synthetic bridge → ntfy → app → click. Итоговый review всех hooks: минимальные upstream patches, overlay, лицензии, regressions, updateability.

## PARK-FORK / PARK-NTF — фактические доказательства Ops

- PARK-FORK: exact pin/delta, toolchain, load/save/verify + UPD fixture/real isolated dry-run + FLT baseline build. Никакого изменения production pin/working installations.
- PARK-NTF: на exact integrated SHA с pinned bridge contract: Android APK build, permission, auto-enrollment (с историей и без неё, без повторных DM), system notification as Zulip, background locked screen, network recovery and dedup, channel/1:1/group tap, cold start, account isolation/logout, wrong/absent click fallback, priority, отсутствие утечки URL/topic. Тестировать отказ сети/разрешений, no-cache/force-stop в рамках ограничения ОС. Проверить standard app smoke, лицензии и реальный delta round-trip, конфликты/обновление на новой upstream в изолированной среде; проверить, что нет другого приложения ntfy. Пакеты — [runbook](../ops-local-qa-runbook.md). Каждый отчёт actual commands/exit, PASS/FAIL/BLOCKED/NOT RUN, SHA upstream/delta/bridge, device/OS/toolchain; известный блокер возвращается Developer.

## REL-01 — внутренний APK (отдельная authority)

Только после успешного QA и явного Owner release admission: подтвердить application ID/branding/license notices, signing & reproducible build на финальном SHA, migration/rollback, integrity hash и безопасную передачу APK. Не публиковать в Google Play, не создавать signing credentials, не развёртывать bridge и не менять production без отдельного разрешения. Финальный runtime status не предполагается из DEV DONE.

## Тестовые seams и KISS

Наиболее высокий доступный seam: fake Zulip account API/DM history + fake ntfy event stream → notification/tap/account routing, реальный Android harness для lifecycle, существующие upstream notification tests для navigation/display. Не добавлять вторую систему навигации, универсальный SDK, отдельное хранилище сообщений или собственный сервер. Сначала удалить лишние integration points, затем только необходимые hooks с регрессиями. Validate origin/account and redact logs обязательно. Точное выбранное место hooks определяется после pinned checkout; если минимальный adapter не достигает accepted guarantees, применить KISS STOP, не срезать продуктовые гарантии.
