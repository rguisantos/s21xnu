package org.s21xnu.kitapp;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;

/** Runs assets/s21kit.sh through su. */
final class Root {
    private static final long MOST = 64L << 20;
    private final File script;

    Root(File script) {
        this.script = script;
    }

    /** Output (stdout and stderr) of the command; an IOException carries it when the command fails. */
    byte[] run(String... args) throws IOException {
        StringBuilder line = new StringBuilder("sh ").append(quote(script.getPath()));
        for (String a : args) line.append(' ').append(quote(a));
        Process p;
        try {
            p = new ProcessBuilder("su", "-c", line.toString()).redirectErrorStream(true).start();
        } catch (IOException e) {
            throw new IOException("sem root: abra o KernelSU e libere o acesso para o S21 Kits (" + e.getMessage() + ")");
        }
        p.getOutputStream().close();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (InputStream in = p.getInputStream()) {
            Kit.copy(in, out, MOST);
        }
        int code;
        try {
            code = p.waitFor();
        } catch (InterruptedException e) {
            throw new IOException("interrompido");
        }
        if (code != 0) {
            String text = out.toString("UTF-8").trim();
            throw new IOException(text.isEmpty() ? "o su recusou (código " + code + ")" : text);
        }
        return out.toByteArray();
    }

    String text(String... args) throws IOException {
        return new String(run(args), "UTF-8").trim();
    }

    static String quote(String s) {
        return "'" + s.replace("'", "'\\''") + "'";
    }
}
