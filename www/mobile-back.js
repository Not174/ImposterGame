/**
 * Android hardware / gesture Back button handler for Capacitor.
 * Runs inside the mobile wrapper without modifying the root `imposter_game.html`.
 */
(function () {
    let lastHomeBackTime = 0;

    function isVisible(id) {
        const el = document.getElementById(id);
        return !!(el && !el.classList.contains("hidden"));
    }

    function handleBackAction() {
        // 1. Close any open modal or floating popover first
        if (isVisible("exit-modal")) {
            if (typeof window.closeExitModal === "function") window.closeExitModal();
            return true;
        }
        if (isVisible("password-modal")) {
            if (typeof window.closePasswordModal === "function") window.closePasswordModal();
            return true;
        }
        if (isVisible("kick-modal")) {
            if (typeof window.closeKickModal === "function") window.closeKickModal();
            return true;
        }
        if (isVisible("leaderboard-modal")) {
            if (typeof window.closeLeaderboardModal === "function") window.closeLeaderboardModal();
            return true;
        }
        if (isVisible("reconnect-info-popover")) {
            const pop = document.getElementById("reconnect-info-popover");
            if (pop) pop.classList.add("hidden");
            return true;
        }

        // 2. Setup / Join screens -> return to Home
        if (isVisible("create-card") || isVisible("single-card")) {
            if (typeof window.openView === "function") window.openView("home");
            return true;
        }
        if (isVisible("join-card")) {
            if (isVisible("reconnect-room-form") && typeof window.setJoinMode === "function") {
                window.setJoinMode("join");
            } else if (typeof window.openView === "function") {
                window.openView("home");
            }
            return true;
        }

        // 3. Leaderboard -> Back to Room / Setup
        if (isVisible("leaderboard-card")) {
            if (typeof window.backToRoom === "function") window.backToRoom();
            else if (typeof window.openView === "function") window.openView("home");
            return true;
        }

        // 4. Active room / game screens -> confirm before leaving
        const activeScreens = [
            "lobby-card",
            "start-countdown-card",
            "game-card",
            "voting-card",
            "vote-wait-card",
            "countdown-card",
            "result-card",
        ];
        if (activeScreens.some(isVisible)) {
            if (typeof window.openExitModal === "function") window.openExitModal();
            return true;
        }

        // 5. Home screen -> double-press Back within 2s to exit the app
        const now = Date.now();
        if (now - lastHomeBackTime < 2000) {
            return false; // Signal caller to exit app
        }
        lastHomeBackTime = now;
        if (typeof window.showToast === "function") {
            window.showToast("Press back again to exit", "info");
        }
        return true;
    }

    // Expose for debugging or native bridge fallback
    window.__imposterHandleBack = handleBackAction;

    function attachCapacitorBackListener() {
        const cap = window.Capacitor;
        const appPlugin = cap && cap.Plugins && cap.Plugins.App;
        if (!appPlugin || typeof appPlugin.addListener !== "function") {
            return false;
        }
        if (window.__imposterBackListenerAttached) return true;
        window.__imposterBackListenerAttached = true;

        appPlugin.addListener("backButton", () => {
            const handled = handleBackAction();
            if (!handled && typeof appPlugin.exitApp === "function") {
                appPlugin.exitApp();
            }
        });
        return true;
    }

    // Attach immediately if available, or retry briefly after Capacitor injects plugins
    if (!attachCapacitorBackListener()) {
        let tries = 0;
        const retryTimer = setInterval(() => {
            tries++;
            if (attachCapacitorBackListener() || tries >= 25) {
                clearInterval(retryTimer);
            }
        }, 200);
    }

    document.addEventListener("DOMContentLoaded", attachCapacitorBackListener);
    window.addEventListener("load", attachCapacitorBackListener);
})();
