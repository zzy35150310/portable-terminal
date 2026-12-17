package com.portable.terminal;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class UrlToolsTest {
    @Test
    public void bareDomainGetsSchemeAndSearchPage() {
        assertEquals("http://example.com/_search-app", UrlTools.normalizeUrl("example.com"));
        assertEquals("http://10.0.2.2:8000/_search-app", UrlTools.normalizeUrl("10.0.2.2:8000"));
    }

    @Test
    public void schemeWithoutPathGetsSearchPage() {
        assertEquals("https://abc.trycloudflare.com/_search-app", UrlTools.normalizeUrl("https://abc.trycloudflare.com"));
        assertEquals("http://abc.trycloudflare.com/_search-app", UrlTools.normalizeUrl("http://abc.trycloudflare.com/"));
        assertEquals("http://abc.trycloudflare.com/_search-app", UrlTools.normalizeUrl("HTTP://abc.trycloudflare.com"));
    }

    @Test
    public void searchPageAddressStaysUnchanged() {
        assertEquals("http://10.0.2.2:8000/_search-app",
                UrlTools.normalizeUrl("http://10.0.2.2:8000/_search-app"));
        assertEquals("https://abc.trycloudflare.com/_search-app",
                UrlTools.normalizeUrl("  https://abc.trycloudflare.com/_search-app  "));
    }

    @Test
    public void fullUrlWithCustomPathIsKept() {
        assertEquals("http://10.0.2.2:8000/custom/page?x=1#top",
                UrlTools.normalizeUrl("http://10.0.2.2:8000/custom/page?x=1#top"));
        assertEquals("https://abc.trycloudflare.com/some/page",
                UrlTools.normalizeUrl("https://abc.trycloudflare.com/some/page"));
    }

    @Test
    public void queryAndFragmentOnRootKeepWorking() {
        assertEquals("http://example.com/_search-app?a=1",
                UrlTools.normalizeUrl("http://example.com?a=1"));
        assertEquals("http://example.com/_search-app#sec",
                UrlTools.normalizeUrl("http://example.com/#sec"));
    }

    @Test
    public void pastedLineWithExtraTextExtractsUrl() {
        assertEquals("https://abc.trycloudflare.com/_search-app",
                UrlTools.normalizeUrl("公网，手机用这个 https://abc.trycloudflare.com （公网）"));
        assertEquals("http://10.0.2.2:8000/_search-app",
                UrlTools.normalizeUrl("  手机搜索页：http://10.0.2.2:8000  "));
        assertEquals("https://abc.trycloudflare.com/_search-app",
                UrlTools.normalizeUrl("https://abc.trycloudflare.com\n已复制到剪贴板"));
    }

    @Test
    public void emptyOrBrokenInputIsHandled() {
        assertEquals("", UrlTools.normalizeUrl(null));
        assertEquals("", UrlTools.normalizeUrl("   "));
        assertFalse(UrlTools.isLoadable(""));
        assertFalse(UrlTools.isLoadable("http://"));
        assertFalse(UrlTools.isLoadable("ftp://example.com"));
    }

    @Test
    public void loadableAcceptsHttpAndHttpsHosts() {
        assertTrue(UrlTools.isLoadable("http://10.0.2.2:8000/_search-app"));
        assertTrue(UrlTools.isLoadable("https://abc.trycloudflare.com/_search-app"));
        assertFalse(UrlTools.isLoadable("http:///only-path"));
    }

    @Test
    public void localhostAndLanAddresses() {
        assertEquals("http://127.0.0.1:8000/_search-app", UrlTools.normalizeUrl("127.0.0.1:8000"));
        assertEquals("http://192.168.1.5:8000/_search-app", UrlTools.normalizeUrl("http://192.168.1.5:8000/"));
        assertEquals("http://localhost:8000/myapp", UrlTools.normalizeUrl("localhost:8000/myapp"));
    }
}
