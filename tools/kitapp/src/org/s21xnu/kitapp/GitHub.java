package org.s21xnu.kitapp;

import android.util.Base64;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Logs go to logs/ and kits come from kits/ of one private repository. */
final class GitHub {
    private final String api, repo, token;

    GitHub(String api, String repo, String token) throws IOException {
        if (!repo.matches("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")) throw new IOException("repositório inválido: use dono/nome");
        if (!token.matches("[A-Za-z0-9_]+")) throw new IOException("chave do GitHub inválida");
        this.api = api;
        this.repo = repo;
        this.token = token;
    }

    /** A log can show Wi-Fi names and addresses: refuse a repository that others can read. */
    void checkPrivate() throws IOException {
        try {
            if (!new JSONObject(text(open("GET", "", null))).getBoolean("private")) {
                throw new IOException(repo + " é público; o log não foi enviado");
            }
        } catch (JSONException e) {
            throw new IOException("resposta inesperada do GitHub");
        }
    }

    void putLog(String name, byte[] data, String message) throws IOException {
        checkPrivate();
        try {
            JSONObject body = new JSONObject();
            body.put("message", message);
            body.put("content", Base64.encodeToString(data, Base64.NO_WRAP));
            text(open("PUT", "/contents/logs/" + name, body.toString().getBytes("UTF-8")));
        } catch (JSONException e) {
            throw new IOException(e);
        }
    }

    /** Names in kits/, newest name first. */
    List<String> kits() throws IOException {
        List<String> out = new ArrayList<>();
        try {
            JSONArray all = new JSONArray(text(open("GET", "/contents/kits", null)));
            for (int i = 0; i < all.length(); i++) {
                String n = all.getJSONObject(i).getString("name");
                if (n.matches("[A-Za-z0-9_.-]+\\.zip")) out.add(n);
            }
        } catch (JSONException e) {
            throw new IOException("resposta inesperada do GitHub");
        }
        Collections.sort(out, Collections.reverseOrder());
        return out;
    }

    void getKit(String name, File out) throws IOException {
        HttpURLConnection c = open("GET", "/contents/kits/" + name, null);
        try (InputStream in = c.getInputStream(); OutputStream file = new FileOutputStream(out)) {
            Kit.copy(in, file, 100L << 20);
        } finally {
            c.disconnect();
        }
    }

    private HttpURLConnection open(String method, String path, byte[] body) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(api + "/repos/" + repo + path).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(20000);
        c.setReadTimeout(120000);
        c.setRequestMethod(method);
        c.setRequestProperty("Authorization", "Bearer " + token);
        c.setRequestProperty("User-Agent", "s21-kits");
        c.setRequestProperty("X-GitHub-Api-Version", "2022-11-28");
        c.setRequestProperty("Accept", path.startsWith("/contents/kits/") ? "application/vnd.github.raw+json" : "application/vnd.github+json");
        if (body != null) {
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(body.length);
            try (OutputStream out = c.getOutputStream()) {
                out.write(body);
            }
        }
        int code = c.getResponseCode();
        if (code == 200 || code == 201) return c;
        c.disconnect();
        if (code == 401) throw new IOException("o GitHub recusou a chave (vencida ou errada)");
        if (code == 403 || code == 404) throw new IOException("a chave não tem acesso a isto em " + repo + " (código " + code + ")");
        if (code == 422 || code == 409) throw new IOException("o GitHub não aceitou o arquivo: nome já usado ou envio ao mesmo tempo (código " + code + ")");
        throw new IOException("o GitHub respondeu " + code);
    }

    private static String text(HttpURLConnection c) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (InputStream in = c.getInputStream()) {
            Kit.copy(in, out, 16L << 20);
        } finally {
            c.disconnect();
        }
        return out.toString("UTF-8");
    }
}
