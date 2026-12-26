# NTF — единая outcome-first дорожная карта

OWNER: GOV утверждён к исполнению. PRODUCT-01: 2026-12-26 согласованы Android-only MVP, автоматическое подключение через доверенного бота, прямые ntfy-уведомления и переход в чат/сообщение, минимальный click patch ntfy4zulip, разрешение foreground-service уведомления и внутренний APK без Google Play. Продуктовая постановка опубликована. OWNER 2026-12-26: FORK-01 допущен и интегрирован. OWNER 2026-12-26: UPD-01 допущен к реализации. Остальные последующие slices без admission; решения о scope не означают YES на реализацию или release. [Контракты плана](specs/implementation-plan.md).

## Активная очередь исполнения

| ID | Работа | Dev | Зависимости | Контракт | Решение / evidence | KISS_READY |
| --- | --- | --- | --- | --- | --- | --- |
| GOV-01 | Инициализация и нормативные правила | DONE | — | [GOV](specs/governance.md) | OWNER: выполнить GOV; 504fe407, 21e08452 | YES |
| GOV-02 | Skills и NTF adapters | DONE | GOV-01 | [GOV](specs/governance.md) | 716a1f6b, 81f802af, f2776df8, 21e08452; license retained | YES |
| GOV-03 | Developer prompts, Ops Inbox, contracts | DONE | GOV-01 | [GOV](specs/governance.md) | 21e08452; source/docs integrated | YES |
| GOV-04 | KISS Git gate and regression sources | DONE | GOV-01 | [GOV](specs/governance.md) | Gate and fixtures integrated; execution pending PARK-GOV | YES |
| PARK-GOV | Пакетное QA governance | PLANNED | GOV-01…04 | [QA](ops-local-qa-runbook.md) | NOT RUN; Ops chooses exact SHA, independent of docs-only PRODUCT | — |
| PRODUCT-01 | Продуктовая постановка: цель, пользователи, проблемы, изменения, MVP | DONE | GOV-01…04 | [PRODUCT](specs/product-discovery.md) | OWNER: scope accepted 2026-12-26; docs-only, no product source; static self-review | YES |
| FORK-01 | Минимальная инфраструктура delta load/save/verify, exact pin | DONE | PRODUCT-01 | [FORK-01](specs/implementation-plan.md#fork-01--воспроизводимая-дельта) | OWNER: допуск 2026-12-26; pin v30.0.275 92ebd6d…; DEV 22 tests PASS (16 FORK + 6 GOV), real pinned round-trip expected=actual e9a5d528a9dc9681ae609277c8d1cbbccfd939a9, independent Standards/Spec findings fixed; PARK-FORK pending, Android build NOT RUN | YES |
| UPD-01 | Lossless перенос дельты на новый upstream | IN_PROGRESS | FORK-01 | [UPD-01](specs/implementation-plan.md#upd-01--обновление-pinned-upstream) | OWNER: явный допуск 2026-12-26; isolated fixtures/real dry-run, no production update | YES |
| FLT-01 | Проверяемая Android baseline-сборка | PLANNED | FORK-01 | [FLT-01](specs/implementation-plan.md#flt-01--baseline-android-build) | Android only; toolchain/build NOT RUN | — |
| PARK-FORK | Пакетная QA delta/update/Android baseline | PLANNED | FORK-01, UPD-01, FLT-01 | [QA](specs/implementation-plan.md#park-fork--park-ntf--фактические-доказательства-ops) | NOT RUN; pinned workspace/toolchain evidence | — |
| NTF-01 | Прямая подписка и локальное уведомление (tracer bullet) | PLANNED | PRODUCT-01, FORK-01, FLT-01 | [NTF-01](specs/implementation-plan.md#ntf-01--tracer-bullet-прямая-подписка-и-уведомление) | Reference ntfy-android; synthetic provisioning only; pending admission | — |
| NTF-02 | Автонастройка через бота и защищённая подписка аккаунта | PLANNED | NTF-01 | [NTF-02](specs/implementation-plan.md#ntf-02--zero-config-enrollment-и-жизненный-цикл-аккаунта) | No manual ntfy configuration, other realms unchanged; pending admission | — |
| NTF-03 | Фоновая работа Android, reconnect и dedup | PLANNED | NTF-02 | [NTF-03](specs/implementation-plan.md#ntf-03--android-foreground-и-устойчивость-delivery) | Owner accepts persistent service notification; pending admission | — |
| NTF-BRIDGE-01 | Минимальная внешняя доработка ntfy4zulip click | PLANNED | PRODUCT-01 | [BRIDGE](specs/implementation-plan.md#ntf-bridge-01--единственная-внешняя-доработка-click) | Owner scope: link only; separate repo commit/evidence; no deployment; pending admission | — |
| NTF-04 | Нажатие открывает нужный аккаунт, чат и сообщение | PLANNED | NTF-03, NTF-BRIDGE-01 | [NTF-04](specs/implementation-plan.md#ntf-04--тап-открывает-правильный-чат-и-сообщение) | Reuse upstream navigation; pending admission | — |
| PARK-NTF | Пакетный QA Android MVP, isolation/security/regression | PLANNED | NTF-04, PARK-FORK | [QA](specs/implementation-plan.md#park-fork--park-ntf--фактические-доказательства-ops) | NOT RUN; synthetic bridge/ntfy/account, exact SHA; no production | — |
| REL-01 | Подготовка внутреннего Android APK | PLANNED | NTF-04, FLT-01, PARK-NTF | [REL-01](specs/implementation-plan.md#rel-01--внутренний-apk-отдельная-authority) | Separate release authority; no Google Play, no signing/deployment yet | — |

PARK — обязательство QA, не source task и не admission. Только Owner определяет первичный YES и новый продуктовый scope; DONE означает интеграцию исходников/документов, не runtime PASS. KISS markers и бюджет глобальны; инструкции в AGENTS.md. Не менять порядок без решения Owner. Не начинать реализацию, пока строка не получила отдельный YES и реальными результатами не выполнены dependencies. PARK-NTF проверяет NTF и integration со staging/synthetic bridge, не разрешает release или production rollout.
