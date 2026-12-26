# NTF — custom Zulip Flutter

Приватный репозиторий дельты и инженерной инфраструктуры собственного Android-клиента Zulip Flutter. Upstream: https://github.com/zulip/zulip-flutter.

Первый согласованный Outcome: системные уведомления собственного ntfy прямо в Custom Zulip, автоматическое подключение через ntfy4zulip, переход в нужный чат/сообщение, без отдельного ntfy-приложения или платного push-сервиса Zulip для нашей организации. Android-only, внутренний APK. Цель сопровождаемости — минимальная delta и регулярные upstream updates. Код и инструменты Codkit не используются; только идея отделения upstream и дельты.

[Продуктовая постановка](docs/specs/product-discovery.md), [план реализации](docs/specs/implementation-plan.md). PRODUCT-01 согласован; source/инфраструктура и release ещё не допущены автоматически. Вся очередь и admission — [roadmap](docs/outcome-first-roadmap.md).

Правила команды: [AGENTS.md](AGENTS.md). Входы: [Developer](docs/prompts/continue-development.md), [Codex Ops](docs/prompts/ops-inbox.md).
