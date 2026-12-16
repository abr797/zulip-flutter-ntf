# Контракт разработки

До source: задача ID, Outcome, scope/non-goals, зависимости, инварианты, observable acceptance, позитивные и негативные регрессии, способ проверки, допустимый остаток QA. Мелкое изменение — раздел существующей spec; существенное — KISS и design review, ADR только если необходимо. Для patch/tooling проверять no-loss, idempotency, exact SHA, binaries/deletes/modes, unsafe paths, collisions и отказ без повреждения данных по применимости. Для Flutter — использовать upstream tools/check и реальную проверку пользовательского сценария, не только mock.

Review: spec vs diff, инженерные стандарты/безопасность, Outcome и upstream maintenance. Фиксировать существенные findings и исправлять blocking gaps. Не выдавать self-review за независимое. No speculative generality. Интеграция main с ID, source/tests и фактическим Dev status. Не считать DONE отсутствующую реализацию/известный дефект.

Ops evidence отдельно: exact SHA + scope + commands/exit codes + PASS/FAIL/BLOCKED/NOT RUN, Flutter/upstream/tree при применимости. Проверки на другом SHA не автоматически покрывают новый код. Release gate final exact SHA + Owner authority. Нет mandatory отдельного receipt, JSON handoff или E2E register на каждый срез.
