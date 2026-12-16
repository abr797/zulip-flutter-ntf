# Пакетное взаимодействие Developer / Codex Ops

Roadmap + specs + actual main являются inbox. Обычный пакет готов, когда все source rows DONE и соответствующий QA ещё не подтверждён; отдельный request не нужен. Ранняя зависимость — OPS READY с причиной в существующем PARK/строке. Выбор в порядке roadmap, без повторного выполнения known FAIL на том же SHA.

Ops фиксирует exact main SHA, изолированный checkout, безопасный scope, выполняет применимые проверки. Один фактический отчёт в GitHub issue/comment (или один QA <PARK-ID>); Developer читает сам, исправляет source/tests и связывает evidence с PARK. Полные логи локально, секреты не публиковать. При изменении main не перезаписывать, evidence относится к проверенному SHA. Generated-only commit допустим только при реально реализованном delta workflow и актуальной базе; иначе blocker. Не создавать requests/results/ACK JSON, дополнительные refs или checkpoint. Готовность не запускает Codex автоматически.
