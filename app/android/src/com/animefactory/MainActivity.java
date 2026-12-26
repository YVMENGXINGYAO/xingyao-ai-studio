package com.animefactory;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import java.util.zip.ZipOutputStream;

public class MainActivity extends Activity {
    private static final int REQ_FILE = 1001;
    private static final int REQ_IMPORT = 1002;
    private static final String AUTHORITY = "com.animefactory.files";
    private WebView web;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> uploadMessage;

    private File localRoot() {
        return new File(getFilesDir(), "local");
    }

    private File dataDir() {
        return new File(localRoot(), "data");
    }

    private File filesDir() {
        return new File(localRoot(), "files");
    }

    private static String safeName(String name) {
        if (name == null) return "";
        String s = name.trim();
        if (!s.matches("[A-Za-z0-9._\\-]+") || s.equals(".") || s.equals("..")) return "";
        return s;
    }

    private String readAll(InputStream in) throws Exception {
        java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
        in.close();
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    static class UiCallback implements Runnable {
        private final WebView web;
        private final String js;
        UiCallback(WebView w, String script) { this.web = w; this.js = script; }
        @Override public void run() {
            try { web.evaluateJavascript(js, null); } catch (Exception ignored) {}
        }
    }

    static class ExportTask implements Runnable {
        private final MainActivity act;
        ExportTask(MainActivity a) { this.act = a; }

        @Override public void run() {
            try {
                String stamp = new SimpleDateFormat("yyyyMMdd_HHmm", Locale.US).format(new Date());
                final String name = "xingyao_backup_" + stamp + ".zip";
                File zipFile = new File(act.filesDir(), name);
                ZipOutputStream zos = new ZipOutputStream(new FileOutputStream(zipFile));
                addDirToZip(act.dataDir(), "data/", zos, "");
                addDirToZip(act.filesDir(), "files/", zos, name);
                zos.close();

                // Also keep a copy in Downloads for easy transfer between devices.
                try {
                    File pub = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                            "星瑤AI工坊-备份-" + stamp + ".zip");
                    copy(zipFile, pub);
                } catch (Exception ignored) {
                    try {
                        File ext = new File(act.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS),
                                "星瑤AI工坊-备份-" + stamp + ".zip");
                        copy(zipFile, ext);
                    } catch (Exception ignored2) {}
                }

                act.runOnUiThread(new UiCallback(act.web,
                        "typeof onBackupExported==='function' && onBackupExported('" + name + "')"));
                try {
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType("application/zip");
                    send.putExtra(Intent.EXTRA_SUBJECT, "星瑤AI工坊数据备份 " + name);
                    send.putExtra(Intent.EXTRA_STREAM, Uri.parse("content://" + AUTHORITY + "/" + name));
                    send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    act.startActivity(Intent.createChooser(send, "导出/分享数据备份"));
                } catch (Exception ignored) {}
            } catch (Exception e) {
                act.runOnUiThread(new UiCallback(act.web,
                        "typeof onBackupError==='function' && onBackupError('" + e.getMessage() + "')"));
            }
        }
    }

    static class ImportTask implements Runnable {
        private final MainActivity act;
        private final Uri uri;
        ImportTask(MainActivity a, Uri u) { this.act = a; this.uri = u; }

        @Override public void run() {
            try {
                File data = act.dataDir();
                File files = act.filesDir();
                if (!data.exists()) data.mkdirs();
                if (!files.exists()) files.mkdirs();
                InputStream raw = act.getContentResolver().openInputStream(uri);
                if (raw == null) throw new Exception("无法读取备份文件");
                ZipInputStream zis = new ZipInputStream(raw);
                ZipEntry e;
                int count = 0;
                while ((e = zis.getNextEntry()) != null) {
                    if (e.isDirectory()) continue;
                    String name = e.getName();
                    File target;
                    if (name.startsWith("data/")) {
                        String fn = safeName(name.substring(5));
                        if (fn.isEmpty()) continue;
                        target = new File(data, fn + ".json");
                    } else if (name.startsWith("files/")) {
                        String fn = safeName(name.substring(6));
                        if (fn.isEmpty() || fn.endsWith(".part")) continue;
                        target = new File(files, fn);
                    } else {
                        continue;
                    }
                    OutputStream out = new FileOutputStream(target, false);
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = zis.read(buf)) > 0) out.write(buf, 0, n);
                    out.close();
                    zis.closeEntry();
                    count++;
                }
                zis.close();
                act.runOnUiThread(new UiCallback(act.web,
                        "typeof onBackupImported==='function' && onBackupImported(" + count + ")"));
            } catch (Exception err) {
                act.runOnUiThread(new UiCallback(act.web,
                        "typeof onBackupError==='function' && onBackupError('" + err.getMessage() + "')"));
            }
        }
    }

    private static void copy(File src, File dst) throws Exception {
        FileInputStream in = new FileInputStream(src);
        FileOutputStream out = new FileOutputStream(dst);
        byte[] buf = new byte[16384];
        int n;
        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        in.close();
        out.close();
    }

    private static void addDirToZip(File dir, String prefix, ZipOutputStream zos, String exclude) throws Exception {
        File[] fs = dir.listFiles();
        if (fs == null) return;
        for (File f : fs) {
            if (!f.isFile() || f.getName().endsWith(".part") || f.getName().equals(exclude)) continue;
            zos.putNextEntry(new ZipEntry(prefix + f.getName()));
            FileInputStream in = new FileInputStream(f);
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) zos.write(buf, 0, n);
            in.close();
            zos.closeEntry();
        }
    }

    public static class Bridge {
        private final MainActivity act;
        public Bridge(MainActivity a) { this.act = a; }

        @JavascriptInterface
        public String getBackendUrl() {
            return act.prefs.getString("backend", "http://10.0.2.2:8000");
        }

        @JavascriptInterface
        public void setBackendUrl(String url) {
            act.prefs.edit().putString("backend", url).apply();
        }

        @JavascriptInterface
        public void exitApp() {
            act.finish();
        }

        @JavascriptInterface
        public String saveLocalVideo(String name, String outName) {
            String n = safeName(name);
            String o = safeName(outName);
            if (n.isEmpty() || o.isEmpty()) return "";
            try {
                File src = new File(act.filesDir(), n);
                File dst = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MOVIES), o);
                copy(src, dst);
                return dst.getAbsolutePath();
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public void downloadVideo(String url, String name) {
            try {
                DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                req.setTitle(name);
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_MOVIES, name);
                DownloadManager dm = (DownloadManager) act.getSystemService(Context.DOWNLOAD_SERVICE);
                dm.enqueue(req);
            } catch (Exception ignored) {}
        }

        /* ---------- phone-local app data (never written to the PC backend) ---------- */

        @JavascriptInterface
        public String dataPut(String key, String value) {
            String k = safeName(key);
            if (k.isEmpty()) return "invalid key";
            try {
                File dir = act.dataDir();
                if (!dir.exists() && !dir.mkdirs()) return "mkdir failed";
                File f = new File(dir, k + ".json");
                FileOutputStream out = new FileOutputStream(f, false);
                out.write((value == null ? "" : value).getBytes(StandardCharsets.UTF_8));
                out.close();
                return "ok";
            } catch (Exception e) {
                return String.valueOf(e.getMessage());
            }
        }

        @JavascriptInterface
        public String dataGet(String key) {
            String k = safeName(key);
            if (k.isEmpty()) return "";
            try {
                File f = new File(act.dataDir(), k + ".json");
                if (!f.isFile()) return "";
                return act.readAll(new FileInputStream(f));
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public String dataDel(String key) {
            String k = safeName(key);
            if (k.isEmpty()) return "invalid key";
            File f = new File(act.dataDir(), k + ".json");
            if (f.isFile()) f.delete();
            return "ok";
        }

        @JavascriptInterface
        public String fileUri(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "";
            return "file://" + new File(act.filesDir(), n).getAbsolutePath();
        }

        @JavascriptInterface
        public String fileShareUri(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "";
            return "content://" + AUTHORITY + "/" + n;
        }

        @JavascriptInterface
        public String fileList() {
            JSONArray arr = new JSONArray();
            File[] fs = act.filesDir().listFiles();
            if (fs != null) {
                for (File f : fs) {
                    if (f.isFile() && !f.getName().endsWith(".part")) arr.put(f.getName());
                }
            }
            return arr.toString();
        }

        @JavascriptInterface
        public String fileSize(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "0";
            File f = new File(act.filesDir(), n);
            return f.isFile() ? String.valueOf(f.length()) : "0";
        }

        @JavascriptInterface
        public String fileBegin(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "invalid name";
            try {
                File dir = act.filesDir();
                if (!dir.exists() && !dir.mkdirs()) return "mkdir failed";
                File part = new File(dir, n + ".part");
                if (part.exists()) part.delete();
                new FileOutputStream(part, false).close();
                return "ok";
            } catch (Exception e) {
                return String.valueOf(e.getMessage());
            }
        }

        @JavascriptInterface
        public String fileAppend(String name, String base64) {
            String n = safeName(name);
            if (n.isEmpty() || base64 == null) return "invalid";
            try {
                byte[] bytes = android.util.Base64.decode(base64, android.util.Base64.DEFAULT);
                File part = new File(act.filesDir(), n + ".part");
                FileOutputStream out = new FileOutputStream(part, true);
                out.write(bytes);
                out.close();
                return "ok";
            } catch (Exception e) {
                return String.valueOf(e.getMessage());
            }
        }

        @JavascriptInterface
        public String fileEnd(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "";
            File part = new File(act.filesDir(), n + ".part");
            File dst = new File(act.filesDir(), n);
            try {
                if (dst.exists()) dst.delete();
                if (!part.exists() || !part.renameTo(dst)) return "";
                return fileUri(n);
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public String fileSaveBase64(String name, String base64) {
            String r = fileBegin(name);
            if (!"ok".equals(r)) return r;
            try {
                int step = 160000;
                for (int i = 0; i < base64.length(); i += step) {
                    String r2 = fileAppend(name, base64.substring(i, Math.min(base64.length(), i + step)));
                    if (!"ok".equals(r2)) return r2;
                }
                return fileEnd(name);
            } catch (Exception e) {
                return String.valueOf(e.getMessage());
            }
        }

        @JavascriptInterface
        public String fileChunk(String name, int offset, int length) {
            String n = safeName(name);
            if (n.isEmpty()) return "";
            File f = new File(act.filesDir(), n);
            if (!f.isFile()) return "";
            try {
                int len = Math.min(Math.max(0, length), 262144);
                FileInputStream in = new FileInputStream(f);
                if (offset > 0) in.skip(offset);
                byte[] buf = new byte[len];
                int got = 0;
                while (got < len) {
                    int r = in.read(buf, got, len - got);
                    if (r <= 0) break;
                    got += r;
                }
                in.close();
                byte[] out = got == len ? buf : java.util.Arrays.copyOf(buf, got);
                return android.util.Base64.encodeToString(out, android.util.Base64.NO_WRAP);
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public String fileDelete(String name) {
            String n = safeName(name);
            if (n.isEmpty()) return "invalid";
            File f = new File(act.filesDir(), n);
            File p = new File(act.filesDir(), n + ".part");
            if (f.isFile()) f.delete();
            if (p.isFile()) p.delete();
            return "ok";
        }

        @JavascriptInterface
        public String storageInfo() {
            long total = 0;
            File[] fs = act.filesDir().listFiles();
            if (fs != null) for (File f : fs) if (f.isFile()) total += f.length();
            File[] ds = act.dataDir().listFiles();
            if (ds != null) for (File f : ds) if (f.isFile()) total += f.length();
            return "{\"bytes\":" + total + ",\"dir\":\"" + act.localRoot().getAbsolutePath() + "\"}";
        }

        /* ---------- ZIP backup export / import for device migration ---------- */

        @JavascriptInterface
        public void exportBackup() {
            new Thread(new ExportTask(act)).start();
        }

        @JavascriptInterface
        public void importBackup() {
            act.pickBackup();
        }
    }

    static class PickBackupTask implements Runnable {
        private final MainActivity act;
        PickBackupTask(MainActivity a) { this.act = a; }
        @Override public void run() {
            try {
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.setType("application/zip");
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                act.startActivityForResult(Intent.createChooser(intent, "选择备份数据包"), REQ_IMPORT);
            } catch (Exception ignored) {}
        }
    }

    private void pickBackup() {
        runOnUiThread(new PickBackupTask(this));
    }

    static class FileClient extends WebChromeClient {
        private final MainActivity act;
        FileClient(MainActivity a) { this.act = a; }

        @Override
        public boolean onShowFileChooser(WebView wv, ValueCallback<Uri[]> cb,
                                         FileChooserParams params) {
            if (act.uploadMessage != null) act.uploadMessage.onReceiveValue(null);
            act.uploadMessage = cb;
            try {
                Intent intent = null;
                if (params.isCaptureEnabled()) {
                    String[] accept = params.getAcceptTypes();
                    if (accept != null && accept.length > 0 && accept[0].startsWith("audio")) {
                        intent = new Intent(MediaStore.Audio.Media.RECORD_SOUND_ACTION);
                        if (intent.resolveActivity(act.getPackageManager()) == null) {
                            intent = null;
                        }
                    }
                }
                if (intent == null) {
                    intent = params.createIntent();
                }
                if (intent == null) {
                    intent = new Intent(Intent.ACTION_GET_CONTENT);
                    intent.setType("*/*");
                }
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                act.startActivityForResult(Intent.createChooser(intent, "选择文件"), REQ_FILE);
                return true;
            } catch (Exception e) {
                act.uploadMessage = null;
                return false;
            }
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("cfg", MODE_PRIVATE);
        web = new WebView(this);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(true);
        s.setAllowFileAccessFromFileURLs(true);
        s.setAllowUniversalAccessFromFileURLs(true);
        s.setAllowContentAccess(true);

        web.addJavascriptInterface(new Bridge(this), "Bridge");
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new FileClient(this));
        web.loadUrl("file:///android_asset/app.html");
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_IMPORT) {
            if (resultCode == RESULT_OK && data != null && data.getData() != null) {
                new Thread(new ImportTask(this, data.getData())).start();
            } else {
                web.evaluateJavascript("typeof onBackupError==='function' && onBackupError('已取消导入')", null);
            }
            return;
        }
        if (requestCode == REQ_FILE && uploadMessage != null) {
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                data.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                String s = data.getDataString();
                if (s != null) results = new Uri[]{Uri.parse(s)};
                else if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    results = new Uri[n];
                    for (int i = 0; i < n; i++) {
                        results[i] = data.getClipData().getItemAt(i).getUri();
                    }
                }
            }
            uploadMessage.onReceiveValue(results);
            uploadMessage = null;
        }
    }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("typeof appBack==='function' && appBack()", null);
    }
}
