package com.zulip.flutter.ntf;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Per-account AES-GCM records, with a non-exportable Android Keystore key. */
final class NtfSecureStore implements NtfSoundRules.Store {
    private static final int NONCE_LENGTH = 12;
    private final int maxRecord;
    private final String keyPrefix;
    private final File directory;

    NtfSecureStore(Context context) {
        this(context, false);
    }

    /** Separate encrypted cursor-only namespace; never overwrites enrollment. */
    NtfSecureStore(Context context, boolean delivery) {
        this(context, delivery ? "ntf-delivery" : "ntf",
            delivery ? "ntf.delivery." : "ntf.account.", delivery ? 16 * 1024 : 4096);
    }

    static NtfSecureStore sounds(Context context) {
        return new NtfSecureStore(context, "ntf-sounds", "ntf.sounds.", 4096);
    }

    private NtfSecureStore(Context context, String directoryName, String keyPrefix, int maxRecord) {
        directory = new File(context.getNoBackupFilesDir(), directoryName);
        this.keyPrefix = keyPrefix;
        this.maxRecord = maxRecord;
    }

    static boolean validKey(String key) {
        return key != null && key.matches("[0-9a-f]{64}");
    }

    private AtomicFile file(String key) {
        if (!validKey(key)) throw new IllegalArgumentException("Invalid NTF account key");
        return new AtomicFile(new File(directory, key));
    }

    private static KeyStore keys() throws Exception {
        KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
        keys.load(null);
        return keys;
    }

    private SecretKey key(String account, boolean create) throws Exception {
        String alias = keyPrefix + account;
        KeyStore keys = keys();
        if (keys.containsAlias(alias)) {
            return (SecretKey) keys.getKey(alias, null);
        }
        if (!create) throw new IOException("Missing NTF key");
        KeyGenerator generator = KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(alias,
            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build());
        return generator.generateKey();
    }

    @Override public synchronized String read(String account) throws Exception {
        AtomicFile file = file(account);
        byte[] ciphertext;
        try {
            ciphertext = file.readFully();
        } catch (FileNotFoundException e) {
            // An inaccessible existing file is a storage failure, not empty state.
            if (file.getBaseFile().exists()
                || new File(file.getBaseFile().getPath() + ".bak").exists()) throw e;
            return null;
        }
        if (ciphertext.length <= NONCE_LENGTH + 16
            || ciphertext.length > maxRecord + NONCE_LENGTH + 16) {
            throw new IOException("Invalid NTF record");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(account, false),
            new GCMParameterSpec(128, Arrays.copyOf(ciphertext, NONCE_LENGTH)));
        cipher.updateAAD(account.getBytes(StandardCharsets.US_ASCII));
        byte[] plain = cipher.doFinal(ciphertext, NONCE_LENGTH,
            ciphertext.length - NONCE_LENGTH);
        return new String(plain, StandardCharsets.UTF_8);
    }

    @Override public synchronized void write(String account, String record) throws Exception {
        AtomicFile file = file(account);
        byte[] plain = record.getBytes(StandardCharsets.UTF_8);
        if (plain.length == 0 || plain.length > maxRecord) throw new IOException("Invalid NTF record");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key(account, true));
        cipher.updateAAD(account.getBytes(StandardCharsets.US_ASCII));
        byte[] ciphertext = cipher.doFinal(plain);
        byte[] nonce = cipher.getIV();
        if (nonce.length != NONCE_LENGTH) throw new IOException("Invalid NTF nonce");
        if (!directory.exists() && !directory.mkdirs() && !directory.isDirectory()) throw new IOException("NTF storage unavailable");

        FileOutputStream output = file.startWrite();
        try {
            output.write(nonce);
            output.write(ciphertext);
            output.getFD().sync();
            file.finishWrite(output);
        } catch (Exception e) {
            file.failWrite(output);
            throw e;
        }
        // AtomicFile.finishWrite can fail a rename without throwing. Require
        // authenticated readback before the caller sends a DM or activates.
        if (!record.equals(read(account))) throw new IOException("NTF record not saved");
    }

    // The exported Activity must not trust a caller-supplied click. Reuse the
    // existing account key (never create a key here), binding its authenticated
    // ciphertext to this event and a domain distinct from stored records.
    private static byte[] tapAad(String account, String eventId) {
        if (!validKey(account) || !NtfStream.validId(eventId)) {
            throw new IllegalArgumentException("Invalid NTF tap");
        }
        return ("ntf.tap:" + account + ":" + eventId).getBytes(StandardCharsets.US_ASCII);
    }

    synchronized byte[] sealTap(String account, String eventId, String click) throws Exception {
        byte[] plain = click.getBytes(StandardCharsets.UTF_8);
        if (plain.length == 0 || plain.length > NtfStream.MAX_CLICK_LENGTH * 4) {
            throw new IOException("Invalid NTF tap");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key(account, false));
        cipher.updateAAD(tapAad(account, eventId));
        byte[] encrypted = cipher.doFinal(plain);
        byte[] nonce = cipher.getIV();
        if (nonce.length != NONCE_LENGTH) throw new IOException("Invalid NTF nonce");
        byte[] envelope = Arrays.copyOf(nonce, NONCE_LENGTH + encrypted.length);
        System.arraycopy(encrypted, 0, envelope, NONCE_LENGTH, encrypted.length);
        return envelope;
    }

    synchronized String openTap(String account, String eventId, byte[] envelope) throws Exception {
        if (envelope == null || envelope.length <= NONCE_LENGTH + 16
            || envelope.length > NtfStream.MAX_CLICK_LENGTH * 4 + NONCE_LENGTH + 16) {
            throw new IOException("Invalid NTF tap");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key(account, false),
            new GCMParameterSpec(128, Arrays.copyOf(envelope, NONCE_LENGTH)));
        cipher.updateAAD(tapAad(account, eventId));
        return new String(cipher.doFinal(envelope, NONCE_LENGTH,
            envelope.length - NONCE_LENGTH), StandardCharsets.UTF_8);
    }

    @Override public synchronized void remove(String account) throws Exception {
        AtomicFile file = file(account);
        try {
            // Destroy the key even if disk cleanup later fails.
            KeyStore keys = keys();
            keys.deleteEntry(keyPrefix + account);
            if (keys.containsAlias(keyPrefix + account)) throw new IOException("NTF key not removed");
        } finally {
            file.delete();
        }
        if (file.getBaseFile().exists()
            || new File(file.getBaseFile().getPath() + ".bak").exists()
            || new File(file.getBaseFile().getPath() + ".new").exists()) {
            throw new IOException("NTF ciphertext not removed");
        }
    }

    /** Include orphaned files or keys from an interrupted logout/write. */
    @Override public synchronized Set<String> accountKeys() throws Exception {
        Set<String> accounts = new HashSet<>();
        var aliases = keys().aliases();
        while (aliases.hasMoreElements()) {
            String alias = aliases.nextElement();
            if (alias.startsWith(keyPrefix)) {
                String account = alias.substring(keyPrefix.length());
                if (validKey(account)) accounts.add(account);
            }
        }
        File[] files = directory.listFiles();
        if (files == null && directory.exists()) throw new IOException("NTF storage unavailable");
        if (files != null) {
            for (File file : files) {
                String account = file.getName().replaceFirst("\\.(bak|new)$", "");
                if (validKey(account)) accounts.add(account);
            }
        }
        return accounts;
    }
}
