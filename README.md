# NTF — custom Zulip Flutter

Приватный репозиторий дельты и инженерной инфраструктуры собственного Android-клиента Zulip Flutter. Upstream: https://github.com/zulip/zulip-flutter.

Первый согласованный Outcome: системные уведомления собственного ntfy прямо в Custom Zulip, автоматическое подключение через ntfy4zulip, переход в нужный чат/сообщение, без отдельного ntfy-приложения или платного push-сервиса Zulip для нашей организации. Android-only, внутренний APK. Цель сопровождаемости — минимальная delta и регулярные upstream updates. Код и инструменты Codkit не используются; только идея отделения upstream и дельты.

[Продуктовая постановка](docs/specs/product-discovery.md), [план реализации](docs/specs/implementation-plan.md). PRODUCT-01 согласован; FORK-01 допущен и реализован; дальнейшие slices и release не допущены автоматически. Вся очередь и admission — [roadmap](docs/outcome-first-roadmap.md).

Правила команды: [AGENTS.md](AGENTS.md). Входы: [Developer](docs/prompts/continue-development.md), [Codex Ops](docs/prompts/ops-inbox.md).

## Рабочий цикл форка (FORK-01)

Требуются Python ≥3.9 и Git ≥2.31 в POSIX-среде с сохранением Git executable bits и symlink. Единственный источник истины о версии — [upstream.lock.json](upstream.lock.json): Zulip v30.0.275, точный commit/tree и проверенные по upstream исходным файлам требования к toolchain. Flutter/Android build выполняется отдельно в FLT-01; SDK этим инструментом не устанавливается.

Из корня приватного NTF:

```bash
# 1. Создать новый обычный Git checkout pinned upstream + текущая дельта
python3 scripts/fork.py load

# 2. Работать в .workspace/zulip-flutter (IDE/Git), не в delta/
git -C .workspace/zulip-flutter status --short

# 3. Сохранить итоговое рабочее дерево; новые файлы явно выбрать
#    через git add внутри workspace или отдельный --include для каждого
python3 scripts/fork.py save --include lib/example_new_file.dart

# 4. Независимо восстановить сохранённое дерево из локального Git-источника
python3 scripts/fork.py verify --source .workspace/zulip-flutter

# 5. Проверить и зафиксировать полученную дельту в приватном Git
git status --short
git add delta/
git diff --cached --stat
git diff --cached
# После ревью: git commit -m "NTF-ID: ..."
```

Команда с `--include lib/example_new_file.dart` — пример для действительно созданного нового файла; без новых незатреканных файлов используйте просто `save`. Никаких glob или неявного добавления всех untracked. Все staged, committed и unstaged изменения отслеживаемых путей попадают в snapshot **финального рабочего дерева**, без изменения HEAD, индекса или файлов workspace. Игнорируемые Git build/secret files не сохраняются; CLI сообщает число исключённых путей/каталогов. Просмотрите `git status --ignored`; известные secret/generated paths и форматы APK/AAB запрещены даже если были принудительно staged. Автоматический запрет известных имён не заменяет ревью на случайно добавленные секреты.

Дельта: `delta/overlay/` — новые собственные файлы (директория отсутствует при пустой дельте); `delta/upstream.patch` — штатный Git binary/full-index patch для модификаций, удалений и смены modes исходных файлов; `delta/manifest.json` — pinned base и ожидаемый итоговый Git tree. Перед заменой `save` самостоятельно реконструирует кандидат и сравнивает tree SHA. Если сохранённое дерево то же, save — no-op; иначе запрещено заменять изменённую, staged или untracked private delta до её ревью/коммита. Не редактируйте одновременно delta/workspace во время команды. Не копируйте весь upstream в private main.

- `load` всегда требует новый путь: не сбрасывает существующий checkout. Для второго workspace задайте `--workspace PATH` (внутри приватного репо только под .workspace/, либо отдельный внешний каталог). Если load прервался, частичный каталог оставлен для диагностики; для повторной попытки выберите новый путь, не удаляйте несохранённые данные.
- `load` и `verify` по умолчанию получают exact commit с публичного URL (bounded shallow fetch); опциональный `--source /path/to/trusted/local/git` использует локальный checkout/mirror, всё равно сверяя commit и tree. Не отключайте TLS verification. В workspace нет push remote; tooling не выполняет push.
- `verify` реконструирует сохранённую рабочую delta в изолированном Git-репозитории, выводит tree SHA или nonzero error. После коммита дельты повторите verify из clean private checkout для проверки переносимости. Процесс обновления pin — следующий эпик UPD-01, пока не реализован.
- Конфликты, неподдерживаемые modes (например добавление gitlink), небезопасные/не-UTF-8 paths, внешние/висячие или циклические symlinks (включая traversal цепочек), sparse/assume-unchanged/skip-worktree index в workspace и private delta, внешние Git filters/config includes и новые nested overlay .gitattributes блокируются явно: никаких скрытых потерь/обходов. Обычные relative symlink, Unicode, binary, executable bit и file↔directory/type changes проверены. Формат ориентирован на POSIX case-sensitive checkout; проверка других файловых систем не выполнялась.
- Тесты: `python3 -m unittest discover -s tests -v`; governance gate: `make kiss-cycle`. Не использовать реальную production учётную запись/сборочный signing. PARK-FORK остаётся обязательной пакетной QA.
