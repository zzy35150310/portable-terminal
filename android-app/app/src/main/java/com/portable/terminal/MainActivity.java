package com.portable.terminal;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private static final String PREFS = "portable_terminal";
    private static final String KEY_LAST_URL = "last_url";
    private static final int REQUEST_FILE = 1001;

    private EditText addressInput;
    private WebView webView;
    private View welcomeView;
    private ProgressBar progressBar;
    private TextView statusText;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> filePathCallback;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        addressInput = findViewById(R.id.addressInput);
        webView = findViewById(R.id.webView);
        welcomeView = findViewById(R.id.welcomeView);
        progressBar = findViewById(R.id.progressBar);
        statusText = findViewById(R.id.statusText);
        Button openButton = findViewById(R.id.openButton);

        setupWebView();

        openButton.setOnClickListener(v -> openFromInput());
        addressInput.setOnEditorActionListener((v, actionId, event) -> {
            boolean imeGo = actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_DONE;
            boolean enter = event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                    && event.getAction() == KeyEvent.ACTION_DOWN;
            if (imeGo || enter) {
                openFromInput();
                return true;
            }
            return false;
        });

        String saved = prefs.getString(KEY_LAST_URL, "");
        if (!saved.isEmpty()) {
            addressInput.setText(saved);
            addressInput.setSelection(saved.length());
            addressInput.clearFocus();
            openUrl(saved);
        }
    }

    private void setupWebView() {
        webView.setBackgroundColor(Color.WHITE);
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);
        s.setLoadsImagesAutomatically(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        // 手机搜索页是 https 隧道，但有些页面会请求 http 资源，允许混合内容
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String scheme = uri == null ? "" : uri.getScheme();
                if (scheme == null) return true;
                // 站内链接留在 WebView 里；tel:/mailto: 等交给系统或忽略，避免 WebView 报错
                return !("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)
                        || "about".equalsIgnoreCase(scheme) || "data".equalsIgnoreCase(scheme));
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                statusText.setVisibility(View.GONE);
                progressBar.setVisibility(View.VISIBLE);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progressBar.setVisibility(View.GONE);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    progressBar.setVisibility(View.GONE);
                    showStatus(getString(R.string.load_error));
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                // 网页里的 <input type="file">（上传式导入网站用）：走系统文件选择器 SAF，不用存储权限
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;

                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                if (params != null && params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                try {
                    startActivityForResult(Intent.createChooser(intent, "选择文件"), REQUEST_FILE);
                    return true;
                } catch (ActivityNotFoundException e) {
                    filePathCallback = null;
                    Toast.makeText(MainActivity.this, "没有找到文件选择器", Toast.LENGTH_SHORT).show();
                    return false;
                }
            }
        });
    }

    private void openFromInput() {
        CharSequence text = addressInput.getText();
        String raw = text == null ? "" : text.toString();
        String url = UrlTools.normalizeUrl(raw);
        if (url.isEmpty()) {
            showStatus(getString(R.string.empty_address));
            return;
        }
        if (!UrlTools.isLoadable(url)) {
            showStatus(getString(R.string.bad_address));
            return;
        }
        prefs.edit().putString(KEY_LAST_URL, url).apply();
        addressInput.setText(url);
        addressInput.setSelection(url.length());
        openUrl(url);
    }

    private void openUrl(String url) {
        hideKeyboard();
        welcomeView.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        statusText.setVisibility(View.GONE);
        progressBar.setVisibility(View.VISIBLE);
        webView.loadUrl(url);
    }

    private void showStatus(String message) {
        progressBar.setVisibility(View.GONE);
        statusText.setText(message);
        statusText.setVisibility(View.VISIBLE);
    }

    private void hideKeyboard() {
        InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.hideSoftInputFromWindow(addressInput.getWindowToken(), 0);
        }
        addressInput.clearFocus();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQUEST_FILE) {
            if (filePathCallback == null) return;
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                ClipData clip = data.getClipData();
                if (clip != null && clip.getItemCount() > 0) {
                    results = new Uri[clip.getItemCount()];
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        results[i] = clip.getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        if (webView.getVisibility() == View.VISIBLE && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
            filePathCallback = null;
        }
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
        }
        super.onDestroy();
    }
}
