# Исполнение

Developer читает актуальный main, AGENTS, roadmap, evidence из GitHub. KISS markers и 25:1 проверяются прежде любых исходников. При наличии marker применить owner-decision hold либо REVIEW_ONLY. При отсутствии — первая доступная YES, dependencies по контракту. Spec до code; TDD где доступно; source + regressions; компактное precommit review (Spec/Engineering/Outcome/Fork), fresh parent, интеграция main и actual SHA verification. Известный дефект блокирует DONE. Тесты, недоступные локально, передать Ops пакетно; DONE не означает QA. После каждого implementation commit повторить бюджет. Не заводить вторую очередь или дублирующий checkpoint.

Architect: для PRODUCT и существенного design применить grill-with-docs, domain-modeling и KISS planning, исследовать исходники/факты до вопросов Owner. Декомпозировать только минимально достаточный согласованный Outcome, публиковать spec/roadmap. Никакого product source в PRODUCT или REVIEW_ONLY. Admission YES для новых задач только по явной authority Owner.

Ops: по roadmap выбирает первый готовый пакет, фиксирует pinned exact main SHA, читает spec, выполняет применимые проверки. Один отчёт в существующем issue или QA <PARK-ID>; Developer читает и исправляет source. Pending проверки не терять. См. runbook. Не запускать production, Actions/release/CD или менять чужие установки.

Остановки: граница пакета, KISS STOP, durable Owner decision hold, реальный blocker, отсутствие допуска или лимит текущего запуска. Не обещать асинхронное исполнение.
