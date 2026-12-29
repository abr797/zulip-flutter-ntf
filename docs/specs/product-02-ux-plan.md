# PRODUCT-02 — девять пользовательских доработок customZ (Android)

Дата: 2026-12-27. Статус: **продуктовый состав и приоритеты зафиксированы по выбору Owner; допуска на реализацию нет**. Это итоговая постановка для планирования, не релиз, не техническая реализация и не автоматический YES. Единственная очередь и актуальный допуск — [roadmap](../outcome-first-roadmap.md). [PRODUCT-01](product-discovery.md), его QA и release gates сохраняются. Новые задачи не блокируют завершение уже согласованного MVP и не расширяют его release scope без отдельного решения.

## Цель и границы

Сделать ежедневную работу в Android-клиенте быстрее (навигация и сообщения) и обеспечить понятное управление уже реализованными ntfy-уведомлениями. Базовое сравнение: оригинальный Zulip Flutter v30.0.275, pinned upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`; для NTF-UX также существующий PRODUCT-01 customZ на main. Только Android. Без новых серверных методов, изменения ntfy4zulip/ntfy/production, стороннего APK-кода, альтернативного UI-фреймворка, плагинов/новых зависимостей без необходимости. Не менять штатные возможности/права, FCM для обычных аккаунтов и соглашения PRODUCT-01. Оригинальный Zulip — источник дизайна и механизмов; повторно проверять upstream перед каждым допуском, native upstream предпочтительнее кастомной дельты. Overlay-first, минимальные интеграционные patches и локальные тесты; никаких копий неизменённого исходника.

### Термины и общие правила

- Канал — Zulip channel (stream); тема — Zulip topic в канале, не секретный ntfy-топик.
- Закреп — персональная локальная навигационная отметка или ссылка на сообщение в конкретном аккаунте на устройстве. Не тождествен звёздочке, подписке на тему, mute/follow, upstream закрепу канала или общему закрепу для собеседников.
- Для NAV-03/NAV-04 рекомендуемый MVP — также локальные закрепы на устройстве, без серверной синхронизации, с учётом уже существующего поведения списков. Для MSG-03 личные закрепы на этом устройстве явно выбраны Owner. Локальные данные изолируются по аккаунту (origin + user ID), устойчивы при обычном перезапуске, удаляются при явном выходе соответствующего аккаунта; не раскрываются другому аккаунту. Без дублирования текста истории; сообщения открываются через штатную навигацию и права. Политика переноса закрепа при rename/move: использовать существующие события/идентификаторы, если однозначно; иначе не показывать устаревшее как доступное, позволять удалить. Не угадывать принадлежность.
- Допущенный объём — только девять выбранных функций. Нет общих/межустройственных закрепов, поиска по содержимому в SEARCH-02, новых медиа-возможностей, архиватора или автоматической отправки чужого контента.
- Оценка — предварительные человеко-дни одного инженера на реализацию + локальные focused tests/review, не обязательство по срокам. Низкая = существующий UI/API с небольшим seam; средняя = новый локальный state или связка нескольких UI/API seams. Не включает внешние ожидания среды, полный Android QA и release.

## 1. SEARCH-02 — Поиск на вкладке «Каналы»

**User story.** Как пользователь, я хочу найти нужный канал или тему по названию прямо на вкладке «Каналы», чтобы быстро открыть обсуждение без перебора каналов.

**Было (upstream):** список каналов, переход в список тем и штатный message search; фильтрация по содержимому сообщений не заменяет навигацию по именам.
**Стало:** строка поиска в стиле поиска на вкладках «Входящие» и «Лента», но с другой семантикой: часть названия канала или темы, без учёта регистра. Например, запрос «релиз» находит канал «Релизы» и тему «Релиз Android» канала «Разработка». Раздельные группы результатов, у темы виден родительский канал; тап по каналу открывает его обычный экран, по теме — конкретную тему. Очистка возвращает обычный список.

**Границы/приёмка:** поиск по всем доступным темам активных каналов, на которые пользователь подписан (рекомендуемый MVP), не только непрочитанным или ранее открытым; нет совпадений по телу/автору сообщения. Незагруженные темы/ошибки/офлайн имеют явное состояние неполноты, а не ложное «ничего не найдено»; загруженные совпадения доступны сразу. Названия одинаковых тем различаются по каналу. Переключение аккаунта, очистка и быстрый ввод не показывают устаревшие результаты. Нет загрузки истории ради поиска.

**Upstream/KISS:** `SubscriptionListPageBody`, `TopicListPage`, существующая модель списка тем и `getChannelTopics()` ([API](https://zulip.com/api/get-stream-topics), [issue #2078](https://github.com/zulip/zulip-flutter/issues/2078) о фильтре каналов). Фильтровать имена локально; при поиске лениво получать недостающие списки по каналу с ограниченной параллельностью, reuse текущего кэша, не повторять запросы при каждом символе и не заводить persistent index. Учитывать нагрузку на большое число каналов, отмену/устаревание поиска и права. Upstream channel-only filter при наличии переиспользовать, не подменять им поиск тем.

**Ценность:** очень высокая. **Сложность:** низкая–средняя; **1–2 дня**. Приоритет P1.

### Реализация и проверки SEARCH-02

2026-12-29, Owner admission: SEARCH-02 only. DEV DONE at source level, not Android runtime acceptance.

- Overlay: `lib/widgets/channel_name_search.dart` (home-only); standard subscription list remains available on clear, share picker unchanged. Case-insensitive substring on channel/topic display names; no message history/search, DB, dependency or server change. Shared `Topics` cache, up to three in-flight search-initiated channel topic fetches, no re-fetch per character; pause scheduling on clear/hidden tab. Native existing channel/topic narrows. Per-store key resets query on account/queue replacement. Loading, incomplete+retry, and reconnecting explicit; cached matches immediate. Small EN/RU overlay strings (English fallback for other locales), reuse existing translations elsewhere to avoid generated upstream localization churn.
- Minimal integration patches: home, Topics and store (invalidate cache/revision on access/visibility changes; suppress superseded responses/errors, current errors preserved), normal TopicList reload by own channel access revision. Autocomplete can receive an empty superseded result until its next interaction, not the superseded data. No extra storage or dependencies.
- Exact upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`; tested derived Git tree `d2198a97c2e556c729f8d888430ae416c70c754d`. Flutter exact source `a29b620b741a1f1a5a0e371c87a59d06f4984865`, engine `8a067c513f791924d6698c5e70c0dab3db3f1c97`, Dart 3.15.0-71.0.dev. Recovered generated local Flutter version metadata 3.50.0-1.0.pre-219 from pinned evidence (shallow checkout lacks version tag); no SDK tracked source or committed lock changes. Verified cached hosted archive lock hashes, pinned Git dependency and native asset; `flutter pub get --offline --enforce-lockfile` PASS (exit 0).
- TDD RED on baseline: new name-search widget test fails as expected (no search field). Initial 93 PASS/2 FAIL exposed account test harness route and duplicate text finder; corrected and added access-change/failure and topic-list regressions. Final command `flutter test --no-pub test/widgets/channel_name_search_test.dart test/model/channel_topic_access_test.dart test/model/topics_test.dart test/widgets/topic_list_test.dart test/widgets/subscription_list_test.dart test/widgets/home_test.dart test/model/store_test.dart test/model/autocomplete_test.dart --reporter expanded`: **557 PASS, 0 FAIL**, exit 0. Full `flutter analyze --no-pub`: no issues, exit 0. Synthetic tests only.
- Independent Spec and Standards reviews (separate read-only agents) identified and then rechecked incomplete offline state, stale membership cache and delayed errors, hidden-tab focus/scheduling, actual account navigation, topic-list invalidation scope and test standards. Both final PASS; runtime evidence from local execution, not agents. Derived `git diff --check` PASS. `fork.py save` and `fork.py verify --source <pinned upstream>` PASS; round-trip exact tree verified. Generated binary-safe patch retains Git context-line whitespace; derived source checked separately.
- No APK build, Actions dispatch, public release, signing/application ID, bridge or production change. Android integration/device and whole PRODUCT-02 QA remain NOT RUN (PARK-UX-02); NAV-03 remains not admitted.

Owner update 2026-12-29: «тестирование на устройстве успешно» following SEARCH-02 delivery. Record as Owner-reported device success, exact device/OS, APK/source SHA and individual scenarios not supplied; no duplicate DEV run and no substitute for exact package PARK-UX-02 or release QA.

## 2. NAV-03 — Закрепление личных чатов

**User story.** Как пользователь, я хочу закрепить часто используемые личные и групповые чаты, чтобы не искать их среди недавних переписок.

**Было:** личные чаты в штатном списке недавних переписок, положение определяется его обычной сортировкой; upstream умеет закреплять каналы, а не заменять этим персональные DM-закрепы.
**Стало:** из контекстного меню личного (1:1 или group DM) чата можно закрепить/открепить; закреплённые чаты показываются отдельной верхней группой списка личных чатов, в том числе без непрочитанных сообщений. Остальные — в штатном порядке.

**Границы/приёмка:** одна запись на разговор, без дубликата в обычной группе, стабильно после перезапуска, доступна команда открепления и штатный переход; счётчики, unread/mute и порядок остальных сохраняются. Групповой разговор определяется каноническими участниками/штатным Narrow; не подменять список «Входящие», не создавать отдельную глобальную вкладку. Рекомендуемый порядок закреплённых — последние закреплённые первыми; без drag-and-drop в MVP.

**Upstream/KISS:** `RecentDmConversationsPageBody`, `RecentDmConversationsItem`, модель `recent_dm_conversations.dart`, штатная идентичность DM; переиспользовать паттерн pinned channels визуально, но не server subscription property для DM. Маленький локальный persistence seam, partition списка.

**Ценность:** высокая. **Сложность:** низкая–средняя; **1–1,5 дня**. P1.

### Реализация и проверки NAV-03

2026-12-29 Owner continued directly after proposed NAV-03 admission; scope only NAV-03. DEV DONE at source level, not Android runtime acceptance.

- Reuse canonical `DmNarrow` (including self-DM, 1:1, group), current recents, unread counters, avatar, context menu and navigation. Home DM tab opts into pins only; share destination picker, Inbox, global navigation and server unaffected. Most recently pinned first; partition once without duplicates, including pins no longer present in server recents. Preserve upstream mute filter: fully muted chats stay hidden until unmuted; original pin retained. Existing pinned/unpinned translations reused, new actions/errors EN/RU + EN fallback, no regenerated upstream l10n.
- Overlay `lib/model/dm_pins.dart` and existing GlobalStoreBackend seam. Per-local-account file in Android private application-support directory with ID lists only (no messages, names or secrets); no DB migration/new dependency/native change. Same-directory flushed temporary file and atomic rename, serial writes, update view only after successful write, load failure and retry preserve data. Logout closes model, awaits pending writes then removes account data. Android backup already disabled; account ID is install-local AUTOINCREMENT, remains stable through normal lifecycle; manually resetting only the Zulip database while keeping unrelated sidecar files is outside supported lifecycle. No cross-device sync.
- Exact upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`; derived baseline SEARCH-02 `d2198a97c2e556c729f8d888430ae416c70c754d`; final tested derived tree `2dfdb446c826f22883daa255c961f6035fde53c0`. Reused previously verified pinned Flutter a29b620b741a1f1a5a0e371c87a59d06f4984865 / Dart 3.15.0-71.0.dev and cached exact locked dependencies (no lock changes; no new pub fetch or APK).
- TDD RED confirmed: pin/unpin widget test failed on baseline with missing «Pin conversation». Intermediate test failures were modal teardown timing and test harness remount of GlobalStore, corrected with actual route transition/finite modal settling and push of account-aware destination route; analyzer warning on type inference fixed. Local focused `flutter test --no-pub test/widgets/recent_dm_conversations_test.dart test/model/dm_pins_test.dart`: 36 PASS, 0 FAIL. Final `flutter test --no-pub test/widgets/recent_dm_conversations_test.dart test/model/dm_pins_test.dart test/model/recent_dm_conversations_test.dart test/model/store_test.dart test/widgets/action_sheet_test.dart test/widgets/home_test.dart test/widgets/inbox_test.dart test/widgets/channel_name_search_test.dart --reporter expanded`: **375 PASS, 0 FAIL**, exit 0. Real temporary-file persistence/reload, account isolation/removal, serial and failed writes, corrupt-read retry, canonical group identity, home pin/unpin, order/mute and picker regressions. Full `flutter analyze --no-pub`: no issues, exit 0.
- Independent read-only Spec and Standards reviews PASS (static, no separate execution); existing mute behavior preserved, local account ID lifecycle and EN/RU fallback noted. Derived Git diff check PASS; fork save/verify PASS, exact tree round-trip. No Android APK/device or external Actions run, no release/signing/application ID/production/bridge changes. PARK-UX-02 NOT RUN.

## 3. NAV-04 — Закрепление тем

**User story.** Как пользователь, я хочу поднять важные темы в начало списка тем каждого канала, чтобы открывать их независимо от активности.

**Было:** штатный список тем, в Zulip есть follow/mute и закреп канала; follow изменяет политику уведомлений, а не является независимым закрепом темы поверх списка.
**Стало:** команда закрепить/открепить тему; в её канале закреплённые темы сверху, прочие в обычной сортировке, без новых сообщений тоже доступны. Например, «Правила проекта» остаётся первой после активности новых тем.

**Границы/приёмка:** закрепы независимы для каждого канала, без дубликатов, живут после перезапуска, не меняют follow/mute/visibility, счётчики и права. Удалённая/недоступная тема не открывается как действительная; переименование/перенос обрабатывается общим правилом выше. Без глобальной панели, drag-and-drop и изменения уведомлений.

**Upstream/KISS:** `TopicListPage`, `TopicList`/его private state, существующие topic action sheet, `TopicNarrow`/идентичность темы (channel ID + штатно нормализованное имя). Использовать общий минимальный local-pin seam NAV-03, не создавать отдельный параллельный topic store. Если upstream добавит независимый pin, оценить reuse без изменения гарантии.

**Ценность:** высокая. **Сложность:** низкая–средняя; **1–1,5 дня**. P1. Зависимость: NAV-03 (общий seam).

### Реализация и проверки NAV-04

2026-12-29 Owner «го» in direct response to NAV-04 admission request; scope only NAV-04. DEV DONE at source level, not Android runtime acceptance.

- Existing `TopicList` and topic action sheet, per-channel local canonical `TopicPin(channelId, TopicName)`; case-insensitive, empty-topic support, newest pin first and no duplicate in ordinary sorted items. No follow/mute/visibility, counters, server API or new navigation change. EN/RU actions and errors, EN fallback for other locales; no generated upstream localization churn.
- Shared NAV-03 `LocalPins`, `AccountPinRegistry` and `FilePinStorage` extracted as overlays; original DM file name and JSON unchanged, tested against actual prior-format bytes. Topic data contains channel ID/name and optional known-stale flag only, separate account-scoped file, durable serial edits/atomic rename, load retry and logout cleanup. No dependencies or database migration; no cross-device sync. Whole-topic move or rename transfers only if destination is known and accessible at event time, merges duplicates preserving order; otherwise persist removable known-stale marker (no automatic reattach when old name is reused). Ambiguous partial move never guesses destination. Deleted channel event prunes its pins; stale/unloaded names in a current channel are removable, non-navigable. A channel missing from the server snapshot after offline deletion is not independently confirmed deleted; its local pins are not surfaced in other channels or a global panel. Local pin retains canonical name identity where there is no authoritative whole-topic move; cache must confirm availability before navigation.
- Shared `Topics` cache invalidates when final/latest message deleted or partially moved, supersedes in-flight move/delete responses, revalidates after content-access transitions from permission, subscription, membership/group and role events; store event notification precedes optional local I/O. Use server event/cache data and standard narrow, do not claim independent server validation during offline use. Existing unpinned sort/counts and mute/follow unchanged. No intermediate APK/Actions/publication/signing/application ID/bridge or production change.
- Exact upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`; derived baseline NAV-03 `2dfdb446c826f22883daa255c961f6035fde53c0`; final tested derived tree `3f478e8d5f701c351d7730442ce7864b1711a42e`. Reused previously verified pinned Flutter `a29b620b741a1f1a5a0e371c87a59d06f4984865` / Dart 3.15.0-71.0.dev and cached exact locked dependencies (no lock/toolchain changes).
- TDD RED confirmed on baseline (missing Pin topic); preliminary focused 45 PASS/1 FAIL (modal animation timing), corrected to 46 PASS. Broader regression 419 then 420 PASS. Independent first Standards review caught a disposed store notification (focused reproduction RED, Bad state after disposal); first Spec review caught known stale source-name reuse and cached topics surviving group/role access transitions. Corrected and added regression tests for delayed cleanup, durable stale pin/explicit repin, inaccessible and accessible whole-topic moves, role/group/channel permission revocation/restoration. Intermediate 107 PASS/1 FAIL from immutable shared test user, corrected with fresh mutable test user. Final command `flutter test --no-pub test/widgets/topic_list_test.dart test/model/topic_pins_test.dart test/model/dm_pins_test.dart test/model/topics_test.dart test/model/channel_topic_access_test.dart test/widgets/recent_dm_conversations_test.dart test/model/recent_dm_conversations_test.dart test/model/store_test.dart test/widgets/action_sheet_test.dart test/widgets/home_test.dart test/widgets/inbox_test.dart test/widgets/channel_name_search_test.dart --reporter expanded`: **424 PASS, 0 FAIL**, exit 0. Full `flutter analyze --no-pub`: no issues, exit 0. Synthetic tests only.
- Independent Spec and Standards re-reviews PASS, static read-only at candidate `3999840279cef737c09533a963844b648e83e059`; no blockers. Small duplicate availability predicates noted as non-blocking maintainability concern. Actual local test execution by DEV, not reviewers. Derived diff check PASS; `fork.py save` / `fork.py verify --source <pinned upstream>` PASS, exact tree round-trip. No Android device runtime or release QA, PARK-UX-02 NOT RUN. MSG-01 not admitted.

## 4. MSG-01 — Пересылка сообщений

**User story.** Как пользователь, я хочу переслать сообщение в другой личный чат или тему, чтобы поделиться контекстом без копирования вручную.

**Было:** в pinned мобильном клиенте есть цитирование и обычная отправка; desktop/web умеет forward, отдельного полноценного действия forward в pinned Android нет.
**Стало:** долгое нажатие → «Переслать» → выбор 1:1/group DM или канала и темы → черновик с цитатой/атрибуцией источника и ссылкой (по возможностям upstream) → обычное явное «Отправить». У пользователя есть возможность проверить/отменить отправку.

**Границы/приёмка:** одно сообщение за раз; получатель и тема явны до отправки, текст/markdown сохраняются через штатный формат, ссылка не расширяет права на исходник; никакого обещания доступности закрытой истории/вложений для получателя. В закрытом источнике не скрывать факт пересылки содержимого, явный выбор адресата и отправка обязательны; обработать недоступность исходника/ошибку API и не потерять черновик. Отмена/ошибка/повтор не создают скрытой или двойной отправки. Нет автоматического forward, массовой пересылки, копирования файлов или отдельной серверной сущности; ссылки/вложения — только штатные существующие возможности.

**Upstream/KISS:** [официальный quote/forward](https://zulip.com/help/quote-or-forward-a-message), [issue #2351](https://github.com/zulip/zulip-flutter/issues/2351). Проверить актуальный mobile-native forward первым; иначе reuse upstream quote builder, существующий compose/destination selector, narrow, обычное send API, минимальный action seam, без переноса web-UI или отдельного протокола. Не изобретать message format.

**Ценность:** высокая. **Сложность:** средняя; **1,5–3 дня**. P1.

### Реализация и проверки MSG-01

- OWNER 2026-12-29: «го» в ответ на отдельный запрос допуска MSG-01. Dependencies PRODUCT-02, PARK-NTF DONE; PARK-GOV DONE. Before source: main `15d2b1f6584a1a93f0e819f3cb716bca1ebc2593`, KISS 6/25, no markers. Pinned upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`; native forward absent, upstream issue #2351 open at check. Reuse existing quote builder, share destination picker, topic controller/autocomplete and ordinary composer/outbox instead of new protocol. One overlay `lib/widgets/forward_message.dart`; small upstream integration seams.
- Long press → Forward message (EN/RU; fallback EN) → cancellable fresh raw message fetch → same-account picker (recent/new 1:1/group DM or channel, explicit topic confirmation incl server topic policies/normalization) → fixed-destination ordinary editable draft. Original composer untouched; warning that private text is copied, link doesn't grant access. Current destination access/posting check. No automatic send, cross-account forwarding, separate message entity, file copy, new API or dependency. User sends explicitly; ordinary outbox handles API rejection and manual restoration. Pending-source cancellation suppresses late response; unavailable source supports explicit retry. Event queue replacement keeps a successfully fetched same-account draft and nested picker alive; pending obsolete results ignored. Autocomplete API failure permits manual topic input.
- Toolchain: pinned Flutter `a29b620b741a1f1a5a0e371c87a59d06f4984865`, Dart 3.15.0-71.0.dev, existing public pub cache, no dependency graph change. Derived baseline `3999840279cef737c09533a963844b648e83e059`; final candidate `2d01125cb930fba26a645ba9a2189eefb76826cc`, exact tree `1721d1ebd78669c91275ca8dd5ab53cc47fdbcd2`.
- TDD: actual RED missing Forward action from combined feed; GREEN; additional actual RED uncaught `ZulipApiException` from topic autocomplete, GREEN after typed exception guard. Independent Standards initially BLOCKED on autocomplete failure and disposed new-DM callback across queue replacement; both fixed with focused regression. Intermediate widget runs exposed test fixture/image/animation/outbox-timer and rich-text finder issues, corrected without weakening acceptance. Broad first regression `flutter test --no-pub`: 1364 PASS, 1 existing SKIP, 1 test-file compile failure (missing existing finder import, corrected); separate action-sheet suite 187/187 PASS after import. Final exact affected rerun `flutter test --no-pub test/widgets/action_sheet_test.dart test/widgets/autocomplete_test.dart test/model/autocomplete_test.dart`: **587 PASS / 0 FAIL / 0 SKIP**, including all eight new forward cases. Prior broad run's unaffected 13 files: 964 PASS / 0 FAIL / 1 existing SKIP (compose/message list, DM/new-DM/subscription/topic/home/inbox/search widgets, compose/message/message-list/store models); not repeated after control-flow-only autocomplete cleanup. Total distinct covered tests: 1551 PASS / 1 existing SKIP. Full exact `flutter analyze --no-pub` PASS, no issues.
- Forward tests cover combined-feed entry, private 1:1 and group DM (second account cannot be selected), nested raw Markdown/sender/link, no POST until explicit Send, rejection/restoration without duplicate automatic send, source draft unchanged, explicit mandatory channel topic validation/existing autocomplete, exact channel/topic POST and normal sent event, same-account queue replacement with new-DM picker open, autocomplete API error/manual topic, pending-fetch cancel and unavailable-source retry/cancel.
- Independent read-only Spec and Standards re-reviews both PASS on final exact candidate; DEV executed runtime tests, not reviewers. Derived diff check PASS, `fork.py save` / `fork.py verify --source <pinned upstream>` PASS, exact tree round-trip. No Android device/runtime QA, APK, Actions job, production or release/signing/build identity change; PARK-UX-02 NOT RUN. MSG-03 not admitted.
- Limitations: quote content can be read by chosen recipients, but private links/attachments retain upstream access restrictions. Draft is normal in-session composer/outbox, not new durable draft storage. Standard outbox provides no automatic resend: after an ambiguous timeout the user can explicitly restore/resend; a delayed original request that actually succeeded could produce a duplicate on manual resend (inherited upstream behavior, not an exactly-once network guarantee). No new forwarding retry/send pipeline.

## 5. MSG-03 — Закрепление сообщений в личных чатах и темах

**User story.** Как пользователь, я хочу держать важные сообщения под рукой в конкретном диалоге или обсуждении, чтобы быстро возвращаться к договорённостям, ссылкам и инструкциям.

**Было:** штатные звёздочки/поиск/ссылки помогают находить сообщения, но не дают персональную компактную панель закрепов непосредственно над конкретным чатом или темой.
**Стало:** долгое нажатие на сообщение → «Закрепить сообщение»; вверху 1:1 DM, group DM или конкретной темы — одна компактная строка с последним закреплённым сообщением (превью и счётчик). Нажатие на строку раскрывает весь список, от нового закрепа к старому; нажатие на элемент открывает исходное сообщение штатным переходом. Открепление из списка/контекстного меню.

**Явное решение Owner:** только личные закрепы видимые мне **на этом устройстве**; отдельный лимит **10 на каждый чат/тему**. При добавлении 11-го автоматически открепить самый ранний по моменту закрепления (не по дате отправки). Например: закрепы A…J, затем K → B…K, строка показывает K. Это не удаляет сообщение. Повторный pin уже закреплённого не создаёт дубликат и не меняет порядок без явного unpin/re-pin.

**Приёмка:** независимые лимиты и data isolation, при 0 закрепов панель скрыта, при 1–10 одна строка до раскрытия, при 11 ровно 10; unpin последнего показывает предыдущий. Список раскрывается полностью (до 10); тап переходит к сообщению, даже если его нужно штатно подгрузить. После перезапуска порядок сохранён. Удалённое сообщение/потеря доступа не раскрывают сохранённый текст; недоступный закреп можно удалить с понятной индикацией. Не менять глобальную ленту, звёздочки, unread или права, не отправлять событие собеседнику/на сервер.

**Upstream/KISS:** существующие action sheet, message list/narrow, получение/переход к message ID; переиспользовать локальный seam NAV-03/04 для account identity/persistence, хранить ссылки/ID и порядок, текст брать из текущей разрешённой модели. Один компактный header в конкретном conversation view; без новой серверной сущности, истории или синхронизации.

**Ценность:** высокая. **Сложность:** средняя; **2–3,5 дня**. P1. Зависимость: NAV-03, NAV-04 (общий локальный seam).

### Реализация и проверки MSG-03

- OWNER 2026-12-29: «го» в ответ на отдельный запрос допуска MSG-03. Dependencies NAV-03, NAV-04 DONE; PARK-GOV DONE. Before source: actual main `cbf9eb4f3cb88c65f888dab44b7138b19c204bef`, tree `4e7353aeaa237f409b5f0aaddfee0fae457ddb97`; KISS 7/25, no markers. Pinned upstream `92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1`: no native personal pin panel found. Reuse NAV-03/04 `AccountPinRegistry`, `LocalPins`, `FilePinStorage`; two new product overlays `lib/model/message_pins.dart` and `lib/widgets/message_pin_header.dart`, minimal upstream seams; no dependency/schema/API changes.
- Long press → Pin/Unpin message (EN/RU, EN fallback), panel only in specific 1:1/group DM/topic with at least one pin, last pinned preview + count; scrollable full list newest-first, normal NumericAnchor or standard MessageListPage route, current compose preserved on same-conversation jump. Max 10 per canonical conversation independent of message send date; explicit repeated pin no-op; remove oldest on 11th. Per-account atomic sidecar `pulse-message-pins-{accountId}.json` holds conversation identity, message ID and pin order, no message content; ordinary restart persists, logout removes only this account. No star/unread/global feed/server mutation, no new protocol or sync.
- Preview reads use ordinary authenticated GET, validate message ID, narrow, exact live store, pin occurrence, message generation and tracked content-access revision; never revive saved text on API denial/deletion/revocation. Shared transient denial invalidates stale header/list even when response arrives after list dismissal; an older response cannot affect a newly pinned occurrence. Explicit expansion retries unavailable previews, no polling. Muted/spoiler content not exposed in preview. Exact partial/full topic moves follow message IDs where destination access is known; otherwise keep removable reference without displaying stale content. Settings removal-only local references list (shown only with pins) makes fully inaccessible/removed conversation cleanup possible without fetching message content or showing inaccessible topic names; not a new message history.
- Toolchain: pinned Flutter `a29b620b741a1f1a5a0e371c87a59d06f4984865`, Dart 3.15.0-71.0.dev, existing public pub cache, unchanged lock/dependency graph. Derived clean baseline `2d01125cb930fba26a645ba9a2189eefb76826cc`, tree `1721d1ebd78669c91275ca8dd5ab53cc47fdbcd2`; final candidate `4def1510e99a0a469b76c8c55cb9512cf89addf4`, exact tree `70ad99fd1d7829720d839c3af836e5cf1438c434`.
- TDD: actual RED missing Pin action, then GREEN. Independent review identified shared header/list denial, coalesced role/access changes and removal of inaccessible conversations; actual RED for stale header after denial and batched revoke/restore, fixed; later RED for denial after closed list and unpin/re-pin, fixed with model-current guard independent of widget lifecycle and exact pin occurrence. Final test-only adjustment flushes fake new GET at +100ms before old delayed 5s rejection (isolated test PASS; no production change). Initial 1139 PASS/1 existing SKIP was an intermediate candidate, not final acceptance. Independent read-only Spec and Standards re-reviews PASS on exact final candidate; reviewers did not execute runtime tests.
- Final `flutter test --no-pub <18 targeted files> --reporter expanded` exit 0: **1171 PASS / 0 FAIL / 1 existing SKIP**. Model files: message_pins, dm_pins, topic_pins, store, message, message_list, topics; widget files: action_sheet, message_list, compose_box, topic_list, recent_dm_conversations, channel_name_search, home, inbox, new_dm_sheet, subscription_list, settings. Includes new persistence/independent cap/order/re-pin/move/access-scope model tests; account logout isolation; widget tests for compact header, list/unloaded anchor, 1:1/group DM, context unpin, no combined-feed action, deletion/revocation/API denial, 11th FIFO, message move, revalidation after access restoration, late denial and re-pin, and removal from Settings. Full exact `flutter analyze --no-pub` exit 0, no issues. Derived base-relative diff check, `fork.py save` / `fork.py verify --source <pinned upstream>` PASS, exact tree round-trip.
- Limitations: previews need currently authorized API data; when unavailable, show unavailable/removal and explicit retry, never persisted text or a new message cache. Preview freshness follows Zulip events and explicit re-fetch (not periodic polling). No Android device/runtime QA, APK, Actions job, production or release/signing/build identity change; PARK-UX-02 NOT RUN. NTF-UX-01 not admitted.

## 6. NTF-UX-01 — Статус подключения

**User story.** Как пользователь, я хочу понимать, работает ли получение уведомлений в моём аккаунте, чтобы не гадать, почему их нет.

**Было:** оригинальный Zulip использует свою push-схему и настройки; текущая NTF-реализация customZ имеет служебное системное уведомление с состоянием фоновой подписки, но нет компактного account-specific статуса внутри настроек приложения.
**Стало:** в разделе настроек уведомлений customZ показано состояние текущего управляемого аккаунта: «Подключено», «Подключение/повтор», «Нет сети», «Не настроено» или «Не удалось подключиться»; отдельно видна проблема разрешения уведомлений (соединение и способность ОС показать уведомление — разные факты). Неуправляемый аккаунт сохраняет штатный Zulip UX.

**Приёмка:** статус обновляется от реального account-specific receiver/service, корректно отражает подтверждённое соединение, отсутствие сети, повтор, отсутствие подписки, отключение разрешения и смену аккаунта; не выдавать сохранённый токен или активный service за подключение; неизвестное состояние явно неизвестно. Никаких секретов и новых фоновых запросов.

**Upstream/KISS:** существующие `NtfSubscriberService`, `NtfReceiver` и `NtfNative/NtfHost` bridge — расширить минимальным read-only sanitized snapshot/callback при необходимости; reuse state/reconnect, без второго сервиса, websocket, timer/polling сетевого endpoint. Android platform permission read-only. 

**Ценность:** высокая. **Сложность:** низкая–средняя; **1–1,5 дня**. P1. Зависимость: принятый PARK-NTF.

## 7. NTF-UX-02 — Тестовое уведомление

**User story.** Как пользователь, я хочу нажать «Тестовое уведомление» и сразу проверить, может ли Android показать уведомление customZ.

**Было:** необходимо дождаться реального события/сообщения; интеграционно работающий PRODUCT-01 ещё не даёт отдельного пользовательского self-test.
**Стало:** кнопка в том же разделе отправляет явно подписанное локальное тестовое уведомление через тот же нативный display helper и одну обычную категорию сообщений (не служебную), с выбранным системным звуком, при разрешении ОС. В интерфейсе показан результат попытки или конкретная подсказка о блокировке.

**Приёмка:** без разрешения/заблокированной категории не заявлять успешную доставку; с разрешённым каналом запрос проходит штатный local display path, уникальный тест не вытесняет реальное уведомление, безопасный тап не открывает чужой чат; никаких DM боту, публикаций в рабочий ntfy, данных сообщения, unsolicited retries. Ясная надпись: тест проверяет локальное отображение/звук, **не подтверждает** доставку по сети, работу bridge или отсутствие потерь. Не нарушать DND и пользовательские ограничения Android.

**Upstream/KISS:** `NtfNotifications` с отдельным безопасным test identity; reuse native bridge и страницу NTF-UX-01. Не добавлять тестовый сервер и не менять production.

**Ценность:** высокая. **Сложность:** низкая; **0,5–1 день**. P1. Зависимость: NTF-UX-01.

## 8. NTF-UX-03 — Диагностика

**User story.** Как пользователь, я хочу увидеть понятную причину проблем с уведомлениями и при необходимости поделиться безопасным диагностическим отчётом, чтобы не искать логи вручную.

**Было:** состояние разрешений/категорий/фоновых ограничений нужно проверять отдельно, логи разработчика не являются пользовательским экраном.
**Стало:** по кнопке «Диагностика» — компактный read-only список: соединение, наличие настроенной подписки без её данных, разрешение уведомлений, состояние message notification channels, доступное Android состояние энергосбережения, последнее успешно отмеченное подключение/приём (если реально наблюдалось) и безопасная категория последней ошибки/версия приложения. Подсказка/переход в штатные Android настройки, где уместно; явная кнопка копирования безопасного отчёта.

**Приёмка:** различать «неизвестно», «нет сети», «нет разрешения», «подключено, но канал выключен» и другие реально доступные признаки; не обещать полную диагностику OEM/DND/сервера. Отчёт не включает URL, ntfy-топики, токены, API keys, адреса/account IDs, тексты сообщений, raw stack traces/исходные ошибки; очищать state при logout, никакой автоотправки/телеметрии. Не требовать отключения системной защиты батареи, не менять её за пользователя.

**Upstream/KISS:** read-only расширение snapshot NTF-UX-01 и локального теста NTF-UX-02; системные API и имеющиеся redacted error categories, ограниченные последние состояния, не отдельная база/логгер, не polling backend и не запись всего трафика.

**Ценность:** высокая, особенно при сбоях. **Сложность:** средняя; **1–1,5 дня**. P1. Зависимости: NTF-UX-01, NTF-UX-02.

## 9. NTF-UX-04 — Настройка звука

**User story.** Как пользователь, я хочу из customZ перейти к настройке звука его уведомлений, чтобы выбрать узнаваемый системный звук или беззвучный режим по доступным категориям.

**Было:** штатное управление звуком Android находится в системных настройках уведомлений; для ntfy message categories нет удобной точки входа из пользовательского NTF-раздела customZ.
**Стало:** пункт «Звук уведомлений» показывает используемые обычные категории/приоритеты сообщений и открывает соответствующие системные настройки категории Android; пользователь выбирает звук/тишину через ОС, возвращается к приложению и при желании проверяет обычную категорию кнопкой теста. Для недоступной/ещё не созданной категории — безопасное создание штатным helper либо переход к общим настройкам приложения с понятным объяснением.

**Приёмка:** изменение звука в Android сохраняется после перезапуска, тест обычного приоритета и реальные уведомления этого приоритета используют тот же channel; существующие пользовательские настройки, DND/разрешения/importance и штатные FCM categories не сбрасываются. Не менять звук служебного уведомления и не смешивать приоритеты. Если ОС не предоставляет прямой экран/выбор звука — понятный системный fallback.

**Upstream/KISS:** `NtfNotifications` уже создаёт `ntf-message-*` channels по приоритету, служебный channel отдельный; использовать штатный Android `ACTION_CHANNEL_NOTIFICATION_SETTINGS` и existing IDs ([Android docs](https://developer.android.com/develop/ui/views/notifications/channels)). После создания категории приложение не может надёжно программно изменить её звук: это власть пользователя/ОС. Не удалять и пересоздавать channels, не добавлять собственный media player, звуковые файлы, новые идентификаторы для обхода ОС или сложную систему per-DM звуков.

**Ценность:** средняя–высокая. **Сложность:** низкая; **0,5–1 день**. P1. Зависимости: NTF-UX-01 и NTF-UX-02.

## План порядка и оценки

Порядок исполнения и admission — только [roadmap](../outcome-first-roadmap.md); здесь rationale, оценка и группировка одного набора, не альтернативная очередь.

| № | ID | Сложность | Чел.-дни | Зачем в этой точке |
| --- | --- | --- | --- | --- |
| 1 | SEARCH-02 | Низкая–средняя | 1–2 | Самостоятельная быстрая польза, reuse channel/topic screens |
| 2 | NAV-03 | Низкая–средняя | 1–1,5 | Минимальный account-scoped локальный seam |
| 3 | NAV-04 | Низкая–средняя | 1–1,5 | Переиспользовать seam в списке тем |
| 4 | MSG-01 | Средняя | 1,5–3 | Самостоятельная работа с compose/destination |
| 5 | MSG-03 | Средняя | 2–3,5 | Переиспользовать local pins и штатную навигацию |
| 6 | NTF-UX-01 | Низкая–средняя | 1–1,5 | Единый snapshot состояния для последующих UX |
| 7 | NTF-UX-02 | Низкая | 0,5–1 | Проверяемый локальный display path |
| 8 | NTF-UX-03 | Средняя | 1–1,5 | Безопасная диагностика на готовых seams |
| 9 | NTF-UX-04 | Низкая | 0,5–1 | Native settings и проверка через тест |
| **Итого** | **9 функций** | — | **9,5–16,5** | Округлённо 10–17 инженерных дней, до пакетной QA |

Ориентир на дополнительную пакетную QA: 1–2 инженерных дня при готовой среде, без внешнего ожидания/исправлений непредсказуемых дефектов. Сначала сохраняется приоритет обязательного PARK-NTF и отдельного решения REL-01 для PRODUCT-01; новые source slices требуют индивидуального или явного пакетного Owner admission. Порядок новой девятки не меняет admission старых задач.

## Проверки и выход

Для каждого будущего slice: focused model/widget/native regressions и self/independent review согласно правилам проекта, minimal integration patch, actual Git KISS gate (25:1), delta save/load/verify; до начала проверить соответствующий upstream feature/issue и не дублировать newly landed native solution. Планить маленькие вертикальные slices, при существенном новом архитектурном/продуктовом решении — STOP по проектному контракту. Никаких промежуточных APK в рамках согласованного batch QA подхода без реальной зависимости. PARK-UX-02 — обязательная отдельная пакетная Android/интеграционная QA девяти функций на exact SHA: локальные закрепы 0/1/10/11, несколько аккаунтов/две организации, reload/logout/недоступные сообщения, channel/topic names vs message bodies, DM/topic routing, forwarding cancellation/permission/compose, receiver states, Android permission/blocked category/sound/test notification, redacted diagnostic report; full analyze/regressions, build/lint, isolated device smoke, стандартный Zulip и ранее принятый NTF regression, delta round-trip/upgrade dry-run. Только реальные результаты PASS; NOT RUN или FAIL не заменять предположениями. Release/distribution — отдельная authority Owner, не входит в эту постановку.

## Опорные источники и проверка перед разработкой

- [Pinned Zulip Flutter](https://github.com/zulip/zulip-flutter/tree/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1): [subscription list](https://github.com/zulip/zulip-flutter/blob/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1/lib/widgets/subscription_list.dart), [topic list](https://github.com/zulip/zulip-flutter/blob/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1/lib/widgets/topic_list.dart), [DM list](https://github.com/zulip/zulip-flutter/blob/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1/lib/widgets/recent_dm_conversations.dart), [channel API](https://github.com/zulip/zulip-flutter/blob/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1/lib/api/route/channels.dart), [action sheet](https://github.com/zulip/zulip-flutter/blob/92ebd6d86b27aaea8e7d1227c3c1f3a2082941c1/lib/widgets/action_sheet.dart). #2078 и #2351 были открыты при проверке 2026-12-27.
- [PRODUCT-01](product-discovery.md) и [исполнительные контракты](implementation-plan.md). Текущий NTF source baseline на main `b719afdc3f17ffe4465f993c38691ae1c3c12ff6`: [Dart native seam](../../delta/overlay/lib/ntf/native.dart), [native service](../../delta/overlay/android/app/src/main/java/com/zulip/flutter/ntf/NtfSubscriberService.java), [notifications helper](../../delta/overlay/android/app/src/main/java/com/zulip/flutter/ntf/NtfNotifications.java), [host](../../delta/overlay/android/app/src/main/java/com/zulip/flutter/ntf/NtfHost.java).
- Официальная документация Zulip и Android указана в relevant stories. Проверка — статический анализ исходников/документации, оценка не подтверждена кодом/бенчмарком; новых source/test/build/Actions/production операций в PRODUCT-02 нет.
