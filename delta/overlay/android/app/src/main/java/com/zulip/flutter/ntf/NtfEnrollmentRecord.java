package com.zulip.flutter.ntf;

import com.google.gson.JsonObject;

/** Validate the same credential shape for activation and durable FCM routing. */
final class NtfEnrollmentRecord {
    private NtfEnrollmentRecord() {}

    static boolean isManaged(JsonObject record) {
        return record.has("managed") && record.get("managed").isJsonPrimitive()
            && record.get("managed").getAsJsonPrimitive().isBoolean()
            && record.get("managed").getAsBoolean() && validEnrollment(record);
    }

    static boolean validEnrollment(JsonObject record) {
        try {
            if (!record.get("botId").getAsJsonPrimitive().isNumber()
                    || !record.get("botId").getAsString().matches("[1-9][0-9]*")
                    || Long.parseLong(record.get("botId").getAsString()) <= 0
                    || !record.get("retryAt").getAsJsonPrimitive().isNumber()
                    || !record.get("retryAt").getAsString().matches("-?[0-9]+")
                    || !record.get("baseUrl").getAsJsonPrimitive().isString()
                    || !record.get("topic").getAsJsonPrimitive().isString()) return false;
            Long.parseLong(record.get("retryAt").getAsString());
            String base = record.get("baseUrl").getAsString();
            String topic = record.get("topic").getAsString();
            if (!base.matches("https://[A-Za-z0-9.-]+(:[0-9]+)?(/[-A-Za-z0-9_~.]+)*")
                    || !topic.matches("[A-Za-z0-9_-]{1,31}_[A-Za-z0-9_-]{32}")) return false;
            try (NtfStream ignored = new NtfStream(base, topic)) {
                return true; // same strict URI validation, no network I/O
            }
        } catch (Exception ignored) {
            return false;
        }
    }

}
