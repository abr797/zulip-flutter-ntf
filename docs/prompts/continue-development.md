# Продолжить разработку NTF

Выполни, не пересказывай. Репозиторий abr797/zulip-flutter-ntf, актуальный main.
1. Прочитай AGENTS.md, активную очередь docs/outcome-first-roadmap.md, связанные Ops evidence и профиль среды. Проверь KISS_REVIEW_REQUIRED по всей очереди включая DONE кроме DEFERRED; если есть нерешённый PRODUCT DECISION REQUIRED — сообщи вопрос со ссылкой, остановись без изменений. Иначе только REVIEW_ONLY по skill, docs-only commit и конец запуска. Без marker проверь actual Git 25:1, при исчерпании запиши STOP и закончи.
2. Выбери первую незавершённую YES с реальными зависимостями. PRODUCT — docs-only Architect discovery; исследуй upstream, сравни alternatives, запроси только реальные продуктовые решения, опубликуй spec/roadmap. Не кодируй FORK или features до их допуска. Не назначай YES самостоятельно.
3. Для source: spec, минимальные применимые skills, TDD/regressions, review spec/engineering/outcome/fork, fresh parent, commit main и фактический статус в roadmap. После каждого integration пересчитай budget, проверь досрочные STOP. При незавершённости сохраняй IN_PROGRESS/BLOCKED и остаток.
4. Продолжай допущенный пакет; QA пакетно через Ops. Ранняя проверка только если реальная зависимость. Учитывай прошлые результаты, не заявляй PASS без выполнения. При no eligible work, STOP, blocker, границе пакета или лимите запуска остановись.
5. Верни Owner ID, результат, exact commit, actual checks/NOT RUN и только необходимые решения/следующий шаг.
