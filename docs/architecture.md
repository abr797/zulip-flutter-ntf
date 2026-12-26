# Архитектурные границы (согласованная концепция, не реализация)

Public upstream zulip/zulip-flutter → pinned local Git workspace ← private delta abr797/zulip-flutter-ntf → проверенная сборка. Private main хранит только собственные исходники/overlay, патчи оригинальных файлов, конфигурацию и инженерные файлы. Полный upstream не хранится в private main. Workspace производный, пригоден для IDE и Git; load должен давать чистый baseline, save извлекать полную актуальную дельту. Обновление через штатные возможности Git с сохранением старого состояния и проверкой конфликтов/семантики.

Референс Codkit — исключительно идея, реализация с нуля. Минимальный кандидат: Python stdlib + Git, небольшая CLI, без универсального движка и базы данных. Формат patch/overlay, набор команд, версия upstream и toolchain окончательно специфицируются в FORK-01 после отдельного admission. Никаких утверждений о проверенной сборке. Предварительный кандидат из предыдущей проверки — v30.0.275, не lock и не обещание latest.

Governance адаптирован из ASU main 044a3245993a4943995c8f09587cb94172a26225. Никаких ASU runtime/production configs, исторических исключений и предметных контрактов.

## PRODUCT-01: граница интеграции

Android-only adapter → прямой ntfy stream → системное уведомление Custom Zulip → штатная Zulip navigation. Автонастройка из трёх DM доверенного бота, secure subscription per account; узкое внешнее изменение click. [PRODUCT](specs/product-discovery.md), [ADR](adr/0001-android-direct-ntfy.md), [план](specs/implementation-plan.md). Foreground-service статус разрешён Owner, штатной платной push-инфраструктуры и приложения ntfy для нашего аккаунта не требуется. Новый код overlay-first; минимальные hooks, лицензии стороннего кода, origin/account validation. Точный lock и placement определяются в FORK/NTF после отдельного admission; build и delivery пока NOT RUN.
