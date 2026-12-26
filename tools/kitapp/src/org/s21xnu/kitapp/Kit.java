package org.s21xnu.kitapp;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.List;
import java.util.zip.GZIPInputStream;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** One BOOT image of a kit package: a zip with a kit.json that names its images (docs/kit-app.md). */
final class Kit {
    static final long BOOT_SIZE = 64L << 20;

    final String name, image, sha, bases, note;

    Kit(String name, String image, String sha, String bases, String note) {
        this.name = name;
        this.image = image;
        this.sha = sha;
        this.bases = bases;
        this.note = note;
    }

    static List<Kit> list(File zip) throws IOException {
        try (ZipFile z = new ZipFile(zip)) {
            ZipEntry e = find(z, "kit.json");
            if (e == null) throw new IOException("este zip não tem kit.json; o app só instala kits feitos para ele");
            ByteArrayOutputStream text = new ByteArrayOutputStream();
            try (InputStream in = z.getInputStream(e)) {
                copy(in, text, 1 << 20);
            }
            JSONArray all = new JSONObject(text.toString("UTF-8")).getJSONArray("kits");
            List<Kit> out = new ArrayList<>();
            for (int i = 0; i < all.length(); i++) {
                JSONObject k = all.getJSONObject(i);
                StringBuilder bases = new StringBuilder();
                JSONArray b = k.optJSONArray("bases");
                for (int j = 0; b != null && j < b.length(); j++) {
                    bases.append(j == 0 ? "" : ",").append(hash(b.getString(j)));
                }
                out.add(new Kit(k.getString("nome"), k.getString("imagem"), hash(k.getString("sha256")),
                        bases.length() == 0 ? "-" : bases.toString(), k.optString("aviso")));
            }
            if (out.isEmpty()) throw new IOException("o kit.json não lista nenhum kit");
            return out;
        } catch (JSONException e) {
            throw new IOException("kit.json inválido: " + e.getMessage());
        }
    }

    /** Unpacks the image and checks its size, header and SHA-256. */
    void extract(File zip, File out) throws IOException {
        MessageDigest md;
        try {
            md = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IOException(e);
        }
        boolean good = false;
        try (ZipFile z = new ZipFile(zip)) {
            ZipEntry e = find(z, image);
            if (e == null) throw new IOException("falta " + image + " no zip");
            long size;
            try (InputStream raw = z.getInputStream(e);
                 InputStream in = image.endsWith(".gz") ? new GZIPInputStream(raw, 1 << 16) : raw;
                 OutputStream file = new FileOutputStream(out);
                 OutputStream hashed = new java.security.DigestOutputStream(file, md)) {
                size = copy(in, hashed, BOOT_SIZE);
            }
            if (size != BOOT_SIZE) throw new IOException(image + " tem " + size + " bytes; a BOOT tem " + BOOT_SIZE);
            if (!hex(md.digest()).equals(sha)) throw new IOException(image + " não confere com o SHA-256 do kit.json");
            good = true;
        } finally {
            if (!good) out.delete();
        }
    }

    /** The entry with this file name, in the top folder or one below it. */
    private static ZipEntry find(ZipFile z, String name) throws IOException {
        ZipEntry found = null;
        for (Enumeration<? extends ZipEntry> all = z.entries(); all.hasMoreElements(); ) {
            ZipEntry e = all.nextElement();
            String n = e.getName();
            if (n.equals(name) || (n.endsWith("/" + name) && n.indexOf('/') == n.length() - name.length() - 1)) {
                if (found != null) throw new IOException("há mais de um " + name + " no zip");
                found = e;
            }
        }
        return found;
    }

    static long copy(InputStream in, OutputStream out, long most) throws IOException {
        byte[] buf = new byte[1 << 16];
        long total = 0;
        for (int n; (n = in.read(buf)) > 0; ) {
            total += n;
            if (total > most) throw new IOException("arquivo maior que o esperado (" + most + " bytes)");
            out.write(buf, 0, n);
        }
        return total;
    }

    private static String hash(String s) throws IOException {
        if (!s.matches("[0-9a-f]{64}")) throw new IOException("SHA-256 inválido no kit.json: " + s);
        return s;
    }

    private static String hex(byte[] b) {
        StringBuilder s = new StringBuilder();
        for (byte x : b) s.append(String.format("%02x", x & 0xff));
        return s.toString();
    }
}
