/**
 * Central runtime backend URL configuration for Capacitor mobile builds (Android / iOS).
 *
 * How to configure:
 *   1. Set `BACKEND_URL` as a GitHub Actions secret or workflow input (recommended), OR
 *   2. Replace DEFAULT_BACKEND_URL below with your deployed HTTPS backend URL
 *      (example: "https://imposter-game-xxxx.onrender.com").
 *
 * Never use localhost as the production backend URL.
 * When this app is served directly by FastAPI in a normal browser, relative URLs
 * are used automatically and DEFAULT_BACKEND_URL is not required.
 */
(function () {
    const DEFAULT_BACKEND_URL = "https://imposter-game-29qb.onrender.com";
    const STORAGE_KEY = "imposter_backend_url";

    function normalizeUrl(raw) {
        if (!raw || String(raw).indexOf("__IMPOSTER_BACKEND_URL__") !== -1) return "";
        const trimmed = String(raw).trim().replace(/\/+$/, "");
        if (!/^https?:\/\//i.test(trimmed)) return "";
        return trimmed;
    }

    function isNativeCapacitorHost() {
        const cap = window.Capacitor;
        if (cap && typeof cap.isNativePlatform === "function" && cap.isNativePlatform()) {
            return true;
        }
        const proto = window.location.protocol;
        const host = window.location.hostname;
        return (
            proto === "capacitor:" ||
            proto === "ionic:" ||
            proto === "file:" ||
            (host === "localhost" && !window.location.port)
        );
    }

    // Optional override via URL query `?server=https://...` (useful for testing)
    try {
        const qsServer = new URLSearchParams(window.location.search).get("server");
        if (qsServer) {
            const cleanQs = normalizeUrl(qsServer);
            if (cleanQs) {
                localStorage.setItem(STORAGE_KEY, cleanQs);
            }
        }
    } catch (e) {}

    const stored = (() => {
        try {
            return localStorage.getItem(STORAGE_KEY) || "";
        } catch (e) {
            return "";
        }
    })();

    const isNative = isNativeCapacitorHost();
    const configured = normalizeUrl(stored) || normalizeUrl(DEFAULT_BACKEND_URL);

    window.IMPOSTER_IS_NATIVE = isNative;
    window.IMPOSTER_BACKEND_URL = configured;
    window.IMPOSTER_BACKEND_MISSING = isNative && !configured;

    // Allow runtime URL updates (persisted in localStorage) without rebuilding the APK
    window.setImposterBackendUrl = function (rawUrl) {
        const clean = normalizeUrl(rawUrl);
        try {
            if (clean) localStorage.setItem(STORAGE_KEY, clean);
            else localStorage.removeItem(STORAGE_KEY);
        } catch (e) {}
        window.IMPOSTER_BACKEND_URL = clean;
        window.IMPOSTER_BACKEND_MISSING = isNative && !clean;
        return clean;
    };

    if (!configured) {
        if (isNative) {
            console.warn(
                "[ImposterGame] Online backend URL is not configured. " +
                "Single Device Mode still works offline. Set BACKEND_URL when building the APK " +
                "or call window.setImposterBackendUrl('https://your-service.onrender.com')."
            );
        }
        return;
    }

    const baseUrl = configured;
    const wsBase = baseUrl.replace(/^http/i, "ws");

    // Rewrite relative `/api/...` fetch requests to the deployed backend URL
    const nativeFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
        if (typeof input === "string" && input.startsWith("/api/")) {
            return nativeFetch(baseUrl + input, init);
        }
        if (input instanceof Request) {
            try {
                const reqUrl = new URL(input.url);
                if (reqUrl.pathname.startsWith("/api/")) {
                    const target = baseUrl + reqUrl.pathname + reqUrl.search;
                    return nativeFetch(new Request(target, input), init);
                }
            } catch (e) {}
        }
        return nativeFetch(input, init);
    };

    // Rewrite `/ws/rooms/...` WebSocket URLs to the deployed ws:// or wss:// backend URL
    const NativeWebSocket = window.WebSocket;
    window.WebSocket = function (url, protocols) {
        let finalUrl = url;
        try {
            const parsed = new URL(String(url), window.location.href);
            if (parsed.pathname.startsWith("/ws/")) {
                finalUrl = wsBase + parsed.pathname + parsed.search;
            }
        } catch (e) {
            if (typeof url === "string" && url.startsWith("/ws/")) {
                finalUrl = wsBase + url;
            }
        }
        return protocols !== undefined
            ? new NativeWebSocket(finalUrl, protocols)
            : new NativeWebSocket(finalUrl);
    };
    window.WebSocket.prototype = NativeWebSocket.prototype;
    window.WebSocket.CONNECTING = NativeWebSocket.CONNECTING;
    window.WebSocket.OPEN = NativeWebSocket.OPEN;
    window.WebSocket.CLOSING = NativeWebSocket.CLOSING;
    window.WebSocket.CLOSED = NativeWebSocket.CLOSED;
})();
