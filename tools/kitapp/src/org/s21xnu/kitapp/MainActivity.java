package org.s21xnu.kitapp;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** One screen: pick a kit, install it and restart into iOS, then send the log that came back. */
public final class MainActivity extends Activity {
    private static final int PICK = 1;
    private static final int LOW_BATTERY = 30;
    /**
     * Tenths of a degree, a warning only. Tests that started with 38 to 41 C here ran to the end; log 132 started with 50 C and iOS's own
     * protection reset it at 105 C. On the owner's phone the battery thermistor reads open, so this number is a rough guide.
     */
    private static final int HOT_BATTERY = 420;

    /** A step that runs off the UI thread; what it returns is shown. */
    private interface Job {
        String run() throws IOException;
    }

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private SharedPreferences prefs;
    private Root root;
    private File zip, image;
    private TextView status, output;
    private CheckBox auto;
    private Button pick, download, install, send, share, setup;
    private boolean busy, picking;

    // last answer of "estado"
    private String prepared = "";
    private int lastLog;
    private long lastSize, lastTime;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("kit", MODE_PRIVATE);
        zip = new File(getFilesDir(), "kit.zip");
        image = new File(getFilesDir(), "boot.img");
        root = new Root(new File(getFilesDir(), "s21kit.sh"));
        build();
        work("Lendo o estado…", new Job() {
            public String run() throws IOException {
                try (InputStream in = getAssets().open("s21kit.sh");
                     OutputStream out = new FileOutputStream(new File(getFilesDir(), "s21kit.sh"))) {
                    Kit.copy(in, out, 1 << 20);
                }
                readState();
                return hasGitHub() && lastLog > 0 && !logId().equals(prefs.getString("enviado", "")) ? sendLog() : "Pronto.";
            }
        });
    }

    /** Coming back from KernelSU, where root was just allowed. */
    @Override
    protected void onRestart() {
        super.onRestart();
        if (prepared.isEmpty() && !picking) {
            work("Lendo o estado…", new Job() {
                public String run() throws IOException {
                    readState();
                    return "Pronto.";
                }
            });
        }
    }

    @Override
    protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }

    // ---- screen

    private void build() {
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(16);
        page.setPadding(pad, pad, pad, pad);
        page.setKeepScreenOn(true);

        status = label(page, "", 16);
        title(page, "1. Kit");
        pick = button(page, "Escolher kit (.zip)", new View.OnClickListener() {
            public void onClick(View v) {
                Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
                picking = true;
                startActivityForResult(i, PICK);
            }
        });
        download = button(page, "Baixar kit do GitHub", new View.OnClickListener() {
            public void onClick(View v) {
                listKits();
            }
        });
        title(page, "2. Instalar");
        auto = new CheckBox(this);
        auto.setText("Na volta, a Fox guarda o log e devolve o Android sozinha (não testado)");
        auto.setChecked(prefs.getBoolean("auto", true));
        page.addView(auto);
        install = button(page, "Instalar e reiniciar no iOS", new View.OnClickListener() {
            public void onClick(View v) {
                confirmInstall();
            }
        });
        title(page, "3. Log do último teste");
        send = button(page, "Enviar para o GitHub", new View.OnClickListener() {
            public void onClick(View v) {
                work("Enviando o log…", new Job() {
                    public String run() throws IOException {
                        readState();
                        return sendLog();
                    }
                });
            }
        });
        share = button(page, "Compartilhar", new View.OnClickListener() {
            public void onClick(View v) {
                shareLog();
            }
        });
        setup = button(page, "Configurar o GitHub", new View.OnClickListener() {
            public void onClick(View v) {
                configure();
            }
        });
        output = label(page, "", 13);
        output.setTypeface(Typeface.MONOSPACE);
        output.setTextIsSelectable(true);
        output.setPadding(0, dp(12), 0, dp(24));

        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.addView(page);
        setContentView(scroll);
        refresh();
    }

    private void refresh() {
        String kit = prefs.getString("nome", "");
        String now = prepared.isEmpty() ? "nenhum" : prefs.getString("nome-" + prepared, prepared.substring(0, 12) + "…");
        String log = lastLog == 0 ? "nenhum" : lastLog + ", de " + date("dd/MM HH:mm") + ", " + lastSize / 1024 + " KiB"
                + (logId().equals(prefs.getString("enviado", "")) ? " (enviado)" : "");
        status.setText("Kit escolhido: " + (kit.isEmpty() ? "nenhum" : kit)
                + "\nPreparado no aparelho: " + now + "\nÚltimo log: " + log);
        pick.setEnabled(!busy);
        setup.setEnabled(!busy);
        download.setEnabled(!busy && hasGitHub());
        install.setEnabled(!busy && !kit.isEmpty() && image.exists());
        send.setEnabled(!busy && hasGitHub() && lastLog > 0);
        share.setEnabled(!busy && lastLog > 0);
    }

    private void work(String doing, final Job job) {
        if (busy) return;
        busy = true;
        output.setText(doing);
        refresh();
        worker.execute(new Runnable() {
            public void run() {
                String said;
                try {
                    said = job.run();
                } catch (IOException | RuntimeException e) {
                    said = "Não deu certo: " + (e.getMessage() == null ? e.toString() : e.getMessage());
                }
                final String text = said;
                runOnUiThread(new Runnable() {
                    public void run() {
                        busy = false;
                        output.setText(text);
                        refresh();
                    }
                });
            }
        });
    }

    // ---- kit

    @Override
    protected void onActivityResult(int request, int result, final Intent data) {
        picking = false;
        if (request != PICK || result != RESULT_OK || data == null || data.getData() == null) return;
        final Uri from = data.getData();
        work("Lendo o kit…", new Job() {
            public String run() throws IOException {
                try (InputStream in = getContentResolver().openInputStream(from); OutputStream out = new FileOutputStream(zip)) {
                    if (in == null) throw new IOException("não consegui abrir o arquivo");
                    Kit.copy(in, out, 200L << 20);
                }
                return opened();
            }
        });
    }

    private void listKits() {
        work("Procurando kits…", new Job() {
            public String run() throws IOException {
                final List<String> names = gitHub().kits();
                if (names.isEmpty()) return "Não há kits na pasta kits/ do repositório.";
                choose("Qual kit?", names, new Choice() {
                    public void chosen(final int n) {
                        work("Baixando " + names.get(n) + "…", new Job() {
                            public String run() throws IOException {
                                gitHub().getKit(names.get(n), zip);
                                return opened();
                            }
                        });
                    }
                });
                return "Escolha o kit.";
            }
        });
    }

    /** Reads kit.zip; asks which image when it has more than one. */
    private String opened() throws IOException {
        final List<Kit> kits = Kit.list(zip);
        if (kits.size() == 1) return take(kits.get(0));
        final java.util.ArrayList<String> names = new java.util.ArrayList<>();
        for (Kit k : kits) names.add(k.name);
        choose("Qual imagem?", names, new Choice() {
            public void chosen(final int n) {
                work("Conferindo a imagem…", new Job() {
                    public String run() throws IOException {
                        return take(kits.get(n));
                    }
                });
            }
        });
        return "Escolha a imagem.";
    }

    private String take(Kit k) throws IOException {
        prefs.edit().remove("nome").commit();
        k.extract(zip, image);
        prefs.edit().putString("nome", k.name).putString("sha", k.sha).putString("bases", k.bases)
                .putString("aviso", k.note).putString("nome-" + k.sha, k.name).commit();
        return k.name + " conferido. " + k.note;
    }

    private interface Choice {
        void chosen(int n);
    }

    private void choose(final String title, final List<String> names, final Choice then) {
        runOnUiThread(new Runnable() {
            public void run() {
                new AlertDialog.Builder(MainActivity.this).setTitle(title)
                        .setItems(names.toArray(new String[0]), new DialogInterface.OnClickListener() {
                            public void onClick(DialogInterface d, int n) {
                                then.chosen(n);
                            }
                        }).show();
            }
        });
    }

    /** What is out of the advised range, to show before installing; empty when all is well. It never stops the install. */
    private String batteryWarning() {
        Intent b = registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
        if (b == null) return "";
        String text = "";
        int level = b.getIntExtra(BatteryManager.EXTRA_LEVEL, 100);
        if (level < LOW_BATTERY) {
            text += "Bateria em " + level + "%, abaixo dos " + LOW_BATTERY + "% recomendados. Se ela acabar no meio da gravação, a BOOT "
                    + "fica incompleta e o Android só volta pela Fox.\n\n";
        }
        int heat = b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0);
        if (heat >= HOT_BATTERY) {
            text += "Bateria em " + heat / 10 + " °C; o recomendado é abaixo de " + HOT_BATTERY / 10 + " °C. O iOS esquenta mais que o "
                    + "Android e reinicia na Fox se o processador chegar a 105 °C, o que interrompe o teste.\n\n";
        }
        return text;
    }

    private void confirmInstall() {
        String warning = batteryWarning();
        final boolean alone = auto.isChecked();
        prefs.edit().putBoolean("auto", alone).commit();
        String back = "Para voltar: no iOS, segure Volume + e Volume − por 3 segundos até entrar na Fox. "
                + (alone ? "Desbloqueie a Fox e espere: ela guarda o log e volta ao Android. Se não fizer isso em 1 minuto, abra"
                : "Abra") + " o Terminal da Fox e rode:\n\nmount /cache\nsh /cache/s21xnu/s21-log.sh volta";
        String note = prefs.getString("aviso", "");
        new AlertDialog.Builder(this).setTitle("Instalar " + prefs.getString("nome", "") + "?")
                .setMessage(warning + "Isto grava a partição BOOT e reinicia o aparelho no iOS.\n\n"
                        + (note.isEmpty() ? "" : note + "\n\n") + back)
                .setNegativeButton("Cancelar", null)
                .setPositiveButton(warning.isEmpty() ? "Gravar e reiniciar" : "Pular aviso e gravar", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int which) {
                        install(alone);
                    }
                }).show();
    }

    private void install(final boolean alone) {
        final String sha = prefs.getString("sha", ""), bases = prefs.getString("bases", "-");
        work("Preparando e gravando. Não desligue o aparelho…", new Job() {
            public String run() throws IOException {
                String a = root.text("prepara", image.getPath(), sha, bases);
                String b = root.text("grava", sha, alone ? "1" : "0");
                readState();
                return a + "\n" + b;
            }
        });
    }

    // ---- log

    private void readState() throws IOException {
        String text = root.text("estado");
        String sha = "";
        int n = 0;
        long size = 0, time = 0;
        boolean ready = false;
        for (String line : text.split("\n")) {
            if (line.equals("troca=1")) ready = true;
            if (line.startsWith("preparado=")) sha = line.substring(10);
            if (line.startsWith("log=")) {
                String[] f = line.substring(4).split(" ");
                if (f.length == 3 && Integer.parseInt(f[0]) > n) {
                    n = Integer.parseInt(f[0]);
                    size = Long.parseLong(f[1]);
                    time = Long.parseLong(f[2]);
                }
            }
        }
        prepared = sha;
        lastLog = n;
        lastSize = size;
        lastTime = time;
        if (!ready) throw new IOException("não achei /cache/s21xnu/s21-troca.sh neste aparelho.\n" + text);
    }

    private String logId() {
        return lastLog + "/" + lastSize + "/" + lastTime;
    }

    private String logName() {
        return "xnu-log-" + lastLog + "-" + date("yyyyMMdd-HHmm") + ".txt";
    }

    private String date(String format) {
        return new SimpleDateFormat(format, Locale.ROOT).format(new Date(lastTime * 1000));
    }

    private String sendLog() throws IOException {
        if (lastLog == 0) return "Não há log guardado.";
        String kit = prefs.getString("nome-" + prepared, prepared);
        gitHub().putLog(logName(), root.run("log", String.valueOf(lastLog)), "Log " + lastLog + " (" + kit + ")");
        prefs.edit().putString("enviado", logId()).commit();
        return "Log " + lastLog + " enviado: logs/" + logName();
    }

    /** Puts the log in Downloads, which also gives the address that another app needs to read it. */
    private void shareLog() {
        work("Copiando o log…", new Job() {
            public String run() throws IOException {
                readState();
                byte[] data = root.run("log", String.valueOf(lastLog));
                ContentValues v = new ContentValues();
                v.put("_display_name", logName());
                v.put("mime_type", "text/plain");
                v.put("relative_path", "Download/");
                final Uri to = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
                if (to == null) throw new IOException("não consegui gravar em Downloads");
                try (OutputStream out = getContentResolver().openOutputStream(to)) {
                    if (out == null) throw new IOException("não consegui gravar em Downloads");
                    out.write(data);
                }
                runOnUiThread(new Runnable() {
                    public void run() {
                        Intent i = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_STREAM, to)
                                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        i.setClipData(android.content.ClipData.newRawUri("log", to));
                        startActivity(Intent.createChooser(i, "Enviar o log"));
                    }
                });
                return "Copiado para Downloads: " + logName();
            }
        });
    }

    // ---- GitHub

    private boolean hasGitHub() {
        return !prefs.getString("repo", "").isEmpty() && !prefs.getString("chave", "").isEmpty();
    }

    private GitHub gitHub() throws IOException {
        return new GitHub("https://api.github.com", prefs.getString("repo", ""), prefs.getString("chave", ""));
    }

    private void configure() {
        final EditText repo = new EditText(this), key = new EditText(this);
        repo.setHint("dono/repositório privado");
        repo.setSingleLine();
        repo.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        repo.setText(prefs.getString("repo", ""));
        key.setHint(hasGitHub() ? "chave guardada; deixe vazio para manter" : "chave do GitHub (github_pat_…)");
        key.setSingleLine();
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(20), dp(8), dp(20), 0);
        box.addView(repo);
        box.addView(key);
        AlertDialog d = new AlertDialog.Builder(this).setTitle("GitHub").setView(box)
                .setNegativeButton("Cancelar", null)
                .setPositiveButton("Salvar", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface dialog, int which) {
                        SharedPreferences.Editor e = prefs.edit().putString("repo", repo.getText().toString().trim());
                        String k = key.getText().toString().trim();
                        if (!k.isEmpty()) e.putString("chave", k);
                        e.commit();
                        work("Conferindo o acesso…", new Job() {
                            public String run() throws IOException {
                                gitHub().checkPrivate();
                                return "Acesso ao GitHub conferido.";
                            }
                        });
                    }
                }).create();
        if (d.getWindow() != null) d.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        d.show();
    }

    // ---- small views

    private void title(LinearLayout page, String text) {
        TextView t = label(page, text, 18);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(20), 0, dp(4));
    }

    private TextView label(LinearLayout page, String text, int sp) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(sp);
        page.addView(t);
        return t;
    }

    private Button button(LinearLayout page, String text, View.OnClickListener then) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(then);
        page.addView(b);
        return b;
    }

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }
}
