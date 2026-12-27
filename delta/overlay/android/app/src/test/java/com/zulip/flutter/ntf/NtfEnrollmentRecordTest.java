package com.zulip.flutter.ntf;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import org.junit.Test;
import static org.junit.Assert.*;

public class NtfEnrollmentRecordTest {
    private JsonObject validRecord() {
        return JsonParser.parseString("{\"botId\":77,\"managed\":true,\"retryAt\":0,"
            + "\"baseUrl\":\"https://ntfy.invalid/prefix\","
            + "\"topic\":\"zulip_0123456789abcdefghijklmnopqrstuv\"}").getAsJsonObject();
    }

    @Test public void onlyValidActivatedRecordsSuppressFcm() {
        assertTrue(NtfEnrollmentRecord.isManaged(validRecord()));
        JsonObject pending = validRecord();
        pending.addProperty("managed", false);
        assertFalse(NtfEnrollmentRecord.isManaged(pending));
        JsonObject shortTopic = validRecord();
        shortTopic.addProperty("topic", "short");
        assertFalse(NtfEnrollmentRecord.isManaged(shortTopic));
        JsonObject unsafeUrl = validRecord();
        unsafeUrl.addProperty("baseUrl", "https://ntfy.invalid/a/../b");
        assertFalse(NtfEnrollmentRecord.isManaged(unsafeUrl));
        JsonObject missingBot = validRecord();
        missingBot.remove("botId");
        assertFalse(NtfEnrollmentRecord.isManaged(missingBot));
        JsonObject wrongField = validRecord();
        wrongField.addProperty("topic", 123);
        assertFalse(NtfEnrollmentRecord.isManaged(wrongField));
    }
}
