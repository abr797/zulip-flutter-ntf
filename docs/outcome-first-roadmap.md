# NTF — единая outcome-first дорожная карта

OWNER: GOV утверждён к исполнению. Следующий эпик — PRODUCT (зачем форк, какие изменения и для чего). До утверждённой постановки не реализуем ForkKit, Flutter customization или release. PRODUCT discovery допущен только как docs-only работа Architect; конкретные функции и их реализация пока без допуска.

## Активная очередь исполнения

| ID | Работа | Dev | Зависимости | Контракт | Решение / evidence | KISS_READY |
| --- | --- | --- | --- | --- | --- | --- |
| GOV-01 | Инициализация и нормативные правила | DONE | — | [GOV](specs/governance.md) | OWNER: выполнить GOV; 504fe407, 21e08452 | YES |
| GOV-02 | Skills и NTF adapters | DONE | GOV-01 | [GOV](specs/governance.md) | 716a1f6b, 81f802af, f2776df8, 21e08452; license retained | YES |
| GOV-03 | Developer prompts, Ops Inbox, contracts | DONE | GOV-01 | [GOV](specs/governance.md) | 21e08452; source/docs integrated | YES |
| GOV-04 | KISS Git gate and regression sources | DONE | GOV-01 | [GOV](specs/governance.md) | Gate and fixtures integrated; execution pending PARK-GOV | YES |
| PARK-GOV | Пакетное QA governance | PLANNED | GOV-01…04 | [QA](ops-local-qa-runbook.md) | NOT RUN; Ops chooses exact SHA, independent of docs-only PRODUCT | — |
| PRODUCT-01 | Продуктовая постановка: цель, пользователи, проблемы, изменения, MVP | PLANNED | GOV-01…04 | [PRODUCT](specs/product-discovery.md) | OWNER: следующий эпик; docs-only discovery, no product source | YES |
| FORK-01 | Минимальная инфраструктура delta load/save/verify | PLANNED | PRODUCT-01 | TBD after PRODUCT | Предварительная граница, не executable spec | — |
| UPD-01 | Перенос дельты на новый upstream | PLANNED | FORK-01 | TBD after PRODUCT | Предварительная граница | — |
| FLT-01 | Проверяемая сборка | PLANNED | FORK-01 | TBD after PRODUCT | Платформы и окружение не согласованы | — |
| NTF-01 | Реализация утверждённых продуктовых отличий | PLANNED | PRODUCT-01, FORK-01 | TBD after PRODUCT | Функции не определены | — |
| REL-01 | Подготовка выпуска | PLANNED | NTF-01, FLT-01 | TBD after PRODUCT | Отдельная authority на release | — |

PARK — обязательство QA, не source task и не admission. Только Owner определяет первичный YES и новый продуктовый scope; DONE означает интеграцию исходников/документов, не runtime PASS. KISS markers и бюджет глобальны; инструкции в AGENTS.md. Не менять порядок без решения Owner. Допуск будущих эпиков после утверждения PRODUCT и executable specs.
