# FLT-01 — Android baseline (debug, не release)

[Lock](../upstream.lock.json) — источник exact Flutter commit, Dart constraint, JDK major, Gradle/AGP/Kotlin, Android compile/target/min SDK и NDK. [FORK](../README.md#рабочий-цикл-форка-fork-01) восстанавливает exact итоговый Git tree. Baseline не меняет upstream pin, delta, application ID или исходники Zulip: используем только disposable Android emulator/test device без рабочих приложений и аккаунтов. Upstream debug APK с ID `com.zulipmobile` **не предназначен для установки пользователю**, его нельзя устанавливать поверх рабочего Zulip. Отдельная identity/signing для внутреннего release — REL-01.

## Подготовка в изолированной среде

Нужны Git ≥2.31, Python ≥3.9, отдельный Flutter Git checkout, JDK 17, Android SDK command-line tools, platform-tools/ADB и пакеты из lock. Использовать текущий exact lock, а не скачивать latest Flutter SDK. Пример для pin v30.0.275:

```bash
# Все пути принадлежат выделенной среде; не менять существующий SDK.
git clone --filter=blob:none --single-branch -b main https://github.com/flutter/flutter /path/to/isolated/flutter
git -C /path/to/isolated/flutter fetch --filter=blob:none --tags origin
git -C /path/to/isolated/flutter update-ref refs/remotes/origin/master refs/remotes/origin/main
git -C /path/to/isolated/flutter checkout --detach a29b620b741a1f1a5a0e371c87a59d06f4984865
# Установить выделенный Temurin/OpenJDK 17 и официальный Android command-line tools.
export JAVA_HOME=/path/to/isolated/jdk17
export ANDROID_HOME=/path/to/isolated/android-sdk
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH"
# Только после разрешения лицензий, в выделенном SDK:
sdkmanager --sdk_root="$ANDROID_HOME" --licenses
sdkmanager --sdk_root="$ANDROID_HOME" 'platform-tools' 'platforms;android-36' 'build-tools;36.0.0' 'ndk;28.2.13676358'
```

Flutter вычисляет отображаемую версию из Git tags; важна точная `frameworkRevision`, а не имя канала/тега. `pub get --enforce-lockfile` дополнительно проверяет constraints и locked dependencies.

Android SDK licenses и provisioning — только с разрешением, в отдельных каталогах. Для proxy-среды настроить штатную Java/Dart TLS trust с предоставленным trusted CA, не отключать TLS, не использовать случайные зеркала. Runner переносит стандартный unauthenticated `HTTP_PROXY`/`HTTPS_PROXY` только в выделенный Gradle HOME; proxy-credentials не принимает и не печатает. Конфликтующие uppercase/lowercase aliases отклоняются, ALL_PROXY не передаётся дочерним процессам; Gradle proxy применяется к публичным dependency endpoints, локальные правила NO_PROXY не переводятся в Java nonProxyHosts. Не ставить глобальные зависимости и не брать чужие credentials/keystore. Build-tools patch version и ADB фактически записываются в QA evidence; upstream Gradle решает применимую версию build-tools.

## Один build workflow

Из чистого private checkout на exact main SHA:

```bash
python3 scripts/android_baseline.py \
  --run-dir "$PWD/.workspace/baseline-1" \
  --flutter-sdk /path/to/isolated/flutter \
  --java-home /path/to/isolated/jdk17 \
  --android-sdk /path/to/isolated/android-sdk
```

`--source /path/to/trusted/local/git` — такой же optional exact Git mirror, как FORK. Run directory должен быть новым; никакой очистки или перезаписи прежних результатов. SDKs — выделенные, уже подготовленные. Инструмент проверяет committed lock/delta, точный Flutter commit, JDK major, SDK/NDK, создаёт новый FORK checkout и локальные HOME/cache/temp. Использует upstream CLI:

- `flutter --version --machine`, `flutter config --jdk-dir ... --android-sdk ...` (локальный HOME), `flutter pub get --enforce-lockfile`: exact Flutter/Dart, без обновления зависимостей.
- `tools/check --all --no-pub analyze test`: штатные Dart analysis и Flutter tests; без iOS checks.
- `flutter build apk --debug --config-only --no-pub`, `tools/gradle --version` (Gradle + launcher/daemon JDK), `flutter build apk --debug --no-pub`, `tools/gradle -q :app:lintDebug`: только debug APK и debug lint; не upstream `tools/check android`, который дополнительно строит release APK и AAB.
- Отказ при nonzero exit, неверном pin/toolchain, изменении исходников, отсутствующем APK. Сохраняет диагностическое дерево; не вызывает save/push. На успехе печатает exact upstream/tree, private HEAD, APK path и SHA-256. APK, локальные debug keys и кэши остаются в игнорируемом run directory.

Если SDK network access или build блокирован, сохранить конкретный exit/error; для диагностики можно повторить только упавшую команду в сохранённом изолированном checkout с тем же toolchain/HOME после устранения конкретного сбоя, отдельно записать результат; полный новый run использует новый каталог. не менять pin, версии зависимостей, исходники/системную конфигурацию ради фиктивного PASS. Полный лог хранить вне Git без реальных секретов. Runner не устанавливает приложение и не заявляет runtime PASS.

## Отдельный smoke на disposable Android device

Потребуется выделенный эмулятор/устройство (API ≥26), доступный через ADB, и **только синтетическая тестовая организация** или изолированный dev-server, без production и без ntfy4zulip. Не использовать телефон владельца, даже если на нём нет Zulip. Зафиксировать device serial, API, ABI, exact APK SHA-256; сначала убедиться, что `com.zulipmobile` отсутствует (если нет, выбрать новый disposable emulator; ничего не удалять). Из явно выбранного устройства:

```bash
adb devices -l
# Подставить serial только выделенного устройства.
device=emulator-5554
adb -s "$device" shell getprop ro.build.version.sdk
adb -s "$device" shell getprop ro.product.cpu.abi
adb -s "$device" shell pm list packages com.zulipmobile
# Продолжать только если официальный package отсутствует, adb завершился успешно.
adb -s "$device" install .workspace/baseline-1/zulip/build/app/outputs/flutter-apk/app-debug.apk
adb -s "$device" shell am start -n com.zulipmobile/com.zulip.flutter.MainActivity
```

На устройстве: увидеть экран Choose account; войти тестовым аккаунтом из isolated realm; открыть Inbox, тестовый канал/тему и 1:1 DM, убедиться в отображении контрольного сообщения и возврате в список; перезапустить приложение и проверить состояние аккаунта. Дополнительно upstream `patrol_test/login_test.dart` уже реализует синтетический логин до Inbox (см. pinned `docs/patrol.md` для совместимого Patrol CLI); не запускать live push tests, а Patrol — только на disposable device, поскольку он может удалять приложение. Flutter widget tests сами по себе не считаются Android smoke. Дополнительные upstream regeneration suites (build_runner/l10n/drift/pigeon/icons), release build, iOS и authorship checks не входят в этот baseline: upstream source/delta неизменны, exact Flutter pin проверен отдельно; они не считаются выполненными.

Записать в [PARK-FORK / Ops evidence](ops-local-qa-runbook.md) exact private SHA/upstream/tree, Flutter/Dart/JDK/AGP/Kotlin/Gradle/SDK/NDK/build-tools, команды/exit codes, APK hash, device и фактические результаты login/message navigation; PASS/FAIL/BLOCKED/NOT RUN по отдельности. Если нет изолированного устройства/realm — runtime smoke NOT RUN, никакой release authority. Реальные QA отчёты только через установленный Ops flow.
