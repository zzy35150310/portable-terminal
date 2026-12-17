package com.portable.terminal;

import java.net.URI;
import java.net.URISyntaxException;

/** 地址整理：把用户粘贴/手输的内容变成可以交给 WebView 的完整网址。纯 Java，方便单元测试。 */
public final class UrlTools {
    private UrlTools() {}

    /**
     * 规则：
     * 1. 粘贴内容里夹着说明文字时，从第一个 http:// 或 https:// 开始截取；
     * 2. 没写 http:// / https:// 时自动补 http://（内网穿透常见 http 明文地址）；
     * 3. 只填了域名 / IP:端口（没有路径或只有 /）时，自动打开 /_search-app；
     * 4. 填了完整路径的网址保持原样，不强行改路径。
     */
    public static String normalizeUrl(String raw) {
        if (raw == null) return "";
        String s = raw.trim();
        if (s.isEmpty()) return "";

        int http = indexOfIgnoreCase(s, "http://");
        int https = indexOfIgnoreCase(s, "https://");
        int start;
        if (http < 0) start = https;
        else if (https < 0) start = http;
        else start = Math.min(http, https);
        if (start > 0) s = s.substring(start);

        int ws = firstWhitespace(s);
        if (ws > 0) s = s.substring(0, ws);
        if (s.isEmpty()) return "";

        if (!hasHttpScheme(s)) s = "http://" + s;

        try {
            URI uri = new URI(s);
            String scheme = uri.getScheme();
            String authority = uri.getRawAuthority();
            if (scheme == null || authority == null || authority.isEmpty()) return s;
            scheme = scheme.toLowerCase(java.util.Locale.ROOT);
            String path = uri.getRawPath();
            if (path == null || path.isEmpty() || "/".equals(path)) {
                StringBuilder b = new StringBuilder();
                b.append(scheme).append("://").append(authority).append("/_search-app");
                if (uri.getRawQuery() != null) b.append('?').append(uri.getRawQuery());
                if (uri.getRawFragment() != null) b.append('#').append(uri.getRawFragment());
                return b.toString();
            }
            return s;
        } catch (URISyntaxException e) {
            return s;
        }
    }

    /** 是否是 WebView 能加载的 http/https 地址（主机名非空）。 */
    public static boolean isLoadable(String url) {
        if (url == null || url.isEmpty()) return false;
        try {
            URI uri = new URI(url);
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (scheme == null || host == null || host.isEmpty()) return false;
            return "http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme);
        } catch (URISyntaxException e) {
            return false;
        }
    }

    private static boolean hasHttpScheme(String s) {
        return startsWithIgnoreCase(s, "http://") || startsWithIgnoreCase(s, "https://");
    }

    private static boolean startsWithIgnoreCase(String s, String prefix) {
        return s.regionMatches(true, 0, prefix, 0, prefix.length());
    }

    private static int indexOfIgnoreCase(String s, String needle) {
        int max = s.length() - needle.length();
        for (int i = 0; i <= max; i++) {
            if (s.regionMatches(true, i, needle, 0, needle.length())) return i;
        }
        return -1;
    }

    private static int firstWhitespace(String s) {
        for (int i = 0; i < s.length(); i++) {
            if (Character.isWhitespace(s.charAt(i))) return i;
        }
        return -1;
    }
}
