package com.ytdlp.webui;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;

/**
 * Runs the shared web UI (webui/server.py) in an embedded Python runtime and
 * displays it in a WebView.
 */
public class MainActivity extends Activity {
    private WebView webView;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(this));
        }

        File home = getExternalFilesDir(null);
        if (home == null) {
            home = getFilesDir();
        }

        PyObject bridge = Python.getInstance().getModule("android_bridge");
        int port = bridge.callAttr("start_server", home.getAbsolutePath()).toInt();

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        webView.addJavascriptInterface(new HostBridge(), "AndroidHost");
        webView.loadUrl("http://127.0.0.1:" + port + "/");
        setContentView(webView);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        try {
            Python.getInstance().getModule("android_bridge").callAttr("stop_server");
        } catch (Exception ignored) {
        }
        if (webView != null) {
            webView.destroy();
        }
        super.onDestroy();
    }

    private class HostBridge {
        @JavascriptInterface
        public void openFile(String path) {
            runOnUiThread(() -> {
                try {
                    Uri uri = fileUri(path);
                    String type = getContentResolver().getType(uri);
                    Intent intent = new Intent(Intent.ACTION_VIEW);
                    intent.setDataAndType(uri, type != null ? type : "*/*");
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivity(Intent.createChooser(intent, "Open with"));
                } catch (Exception error) {
                    Toast.makeText(MainActivity.this,
                            "Open failed: " + error.getMessage(), Toast.LENGTH_LONG).show();
                }
            });
        }

        @JavascriptInterface
        public void shareFile(String path) {
            runOnUiThread(() -> {
                try {
                    Uri uri = fileUri(path);
                    String type = getContentResolver().getType(uri);
                    Intent intent = new Intent(Intent.ACTION_SEND);
                    intent.setType(type != null ? type : "*/*");
                    intent.putExtra(Intent.EXTRA_STREAM, uri);
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivity(Intent.createChooser(intent, "Share"));
                } catch (Exception error) {
                    Toast.makeText(MainActivity.this,
                            "Share failed: " + error.getMessage(), Toast.LENGTH_LONG).show();
                }
            });
        }

        @JavascriptInterface
        public void toast(String message) {
            runOnUiThread(() -> Toast.makeText(
                    MainActivity.this, message, Toast.LENGTH_SHORT).show());
        }

        private Uri fileUri(String path) {
            return FileProvider.getUriForFile(
                    MainActivity.this, getPackageName() + ".files", new File(path));
        }
    }
}
