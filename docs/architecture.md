# Архитектурные границы

Public upstream zulip/zulip-flutter → pinned local Git workspace ← private delta abr797/zulip-flutter-ntf → проверенная сборка. Private main хранит только собственные исходники/overlay, патчи оригинальных файлов, конфигурацию и инженерные файлы. Полный upstream не хранится в private main. Workspace производный, пригоден для IDE и Git; load должен давать чистый baseline, save извлекать полную актуальную дельту. Обновление через штатные возможности Git с сохранением старого состояния и проверкой конфликтов/семантики.

Референс Codkit — исключительно идея, реализация с нуля. FORK-01: реализован Python stdlib + Git, без универсального движка и базы данных, точный upstream v30.0.275 и source toolchain записаны в [lock](../upstream.lock.json), формат — overlay + Git binary patch + manifest base/tree. [README](../README.md#рабочий-цикл-форка-fork-01) содержит команды. Android/Flutter build не проверен.

Governance адаптирован из ASU main 044a3245993a4943995c8f09587cb94172a26225. Никаких ASU runtime/production configs, исторических исключений и предметных контрактов.

## PRODUCT-01: граница интеграции

Android-only adapter → прямой ntfy stream → системное уведомление Custom Zulip → штатная Zulip navigation. Автонастройка из трёх DM доверенного бота, secure subscription per account; узкое внешнее изменение click. [PRODUCT](specs/product-discovery.md), [ADR](adr/0001-android-direct-ntfy.md), [план](specs/implementation-plan.md). Foreground-service статус разрешён Owner, штатной платной push-инфраструктуры и приложения ntfy для нашего аккаунта не требуется. Новый код overlay-first; минимальные hooks, лицензии стороннего кода, origin/account validation. Lock зафиксирован в FORK-01; placement hooks определяется в NTF после отдельного admission; build и delivery пока NOT RUN.
