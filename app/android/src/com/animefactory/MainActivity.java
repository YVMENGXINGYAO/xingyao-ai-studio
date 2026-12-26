package com.animefactory;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.os.Environment;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

public class MainActivity extends Activity {
    private static final int REQ_FILE = 1001;
    private WebView web;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> uploadMessage;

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

        web.addJavascriptInterface(new Bridge(this), "Bridge");
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new FileClient(this));
        web.loadUrl("file:///android_asset/app.html");
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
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
