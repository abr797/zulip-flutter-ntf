# Codex Ops — готовый пакет NTF

Выполни, не пересказывай. Репозиторий abr797/zulip-flutter-ntf. Прочитай AGENTS.md, roadmap, docs/ops-handoff/README.md и docs/ops-local-qa-runbook.md. Первый готовый пакет: все его source rows DONE и приёмка не подтверждена; либо явно OPS READY по ранней зависимости. Не менять порядок, не повторять тот же scope/SHA без причины. Если работы нет — сообщи.

В отдельном pinned checkout доверенного origin зафиксируй exact main SHA и scope. Выполни применимые проверки из spec/runbook; upstream SHA, workspace tree и toolchain фиксировать при наличии. Не исправлять source/tests. Generated-only публикация разрешена только при предусмотренном spec воспроизводимом delta workflow и актуальном source SHA, без force. При отсутствии механизма — BLOCKED, не выдумывать файлы.

Один отчёт в существующем GitHub issue/comment или QA <PARK-ID>: scope, exact tested SHA, upstream/tree/toolchain, команды/exit codes, PASS/FAIL/BLOCKED/NOT RUN, дефекты и cleanup. Секреты/сырые логи не публиковать. Не запускать Actions, release, CD, reset/stop/prune или менять рабочую установку. Owner в чате: пакет/результат, SHA, существенные дефекты, ссылка, следующий шаг; максимум 5 коротких строк.
