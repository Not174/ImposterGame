/**
 * Runtime backend URL bridge for Capacitor mobile builds (Android / iOS).
 *
 * - Set DEFAULT_BACKEND_URL to your deployed FastAPI backend URL
 *   (e.g. "https://imposter-game-xxxx.onrender.com"), OR pass it via
 *   the GitHub Actions secret / workflow input `BACKEND_URL`.
 * - When the HTML is served directly from the backend itself (browser / LAN),
 *   same-origin relative URLs are used automatically.
 * - Does NOT modify the original root `imposter_game.html`.
 */
(function () {
    const DEFAULT_BACKEND_URL = "__IMPOSTER_BACKEND_URL__";

    function normalizeUrl(raw) {
        if (!raw || raw.indexOf("__IMPOSTER_BACKEND_URL__") !== -1) return "";
        return String(raw).trim().replace(/\/+$/, "");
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

    const stored = (() => {
        try {
            return localStorage.getItem("imposter_backend_url") || "";
        } catch (e) {
            return "";
        }
    })();

    const configured = normalizeUrl(stored) || normalizeUrl(DEFAULT_BACKEND_URL);
    window.IMPOSTER_BACKEND_URL = configured;

    // Allow users/testers to override the backend URL from DevTools or URL query `?server=...`
    try {
        const qsServer = new URLSearchParams(window.location.search).get("server");
        if (qsServer) {
            const clean = normalizeUrl(qsServer);
            if (clean) {
                localStorage.setItem("imposter_backend_url", clean);
                window.IMPOSTER_BACKEND_URL = clean;
            }
        }
    } catch (e) {}

    const baseUrl = window.IMPOSTER_BACKEND_URL;
    if (!baseUrl && !isNativeCapacitorHost()) {
        // Running directly on FastAPI backend / local dev server — relative URLs already work.
        return;
    }

    if (baseUrl) {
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

        // Rewrite `/ws/rooms/...` WebSocket URLs to the deployed backend ws:// or wss:// URL
        const NativeWebSocket = window.WebSocket;
        const wsBase = baseUrl.replace(/^http/i, "ws");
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
    }
})();
