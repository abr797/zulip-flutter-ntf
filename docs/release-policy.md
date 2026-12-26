# Release policy

PRODUCT-01 согласовал Android-only MVP и внутренний APK без Google Play; identifiers/signing/branding ещё требуют release validation. Схема push — наш ntfy, без платного штатного push-сервиса для управляемого аккаунта. Не публиковать, не создавать signing credentials и не менять инфраструктуру без отдельного поручения. До релиза проверить Apache-2.0 и сторонние уведомления/товарные знаки, exact upstream/delta/toolchain, final SHA QA/build/E2E и migration/rollback по scope. Секреты и артефакты вне source Git. DEV DONE не разрешает release/CD.
