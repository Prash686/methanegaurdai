/* =====================================================
   METHANEVISION AI - SETTINGS MODULE JAVASCRIPT
===================================================== */

import { onAuthStateChanged, signOut, sendPasswordResetEmail } from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";
import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let currentUser = null;
let currentUserId = null;

document.addEventListener("DOMContentLoaded", () => {
    applyAccentTheme(localStorage.getItem("methanevision-theme-accent") || "blue");
    initAuth();
    initMobileMenu();
    initNavigation();
    initThresholdSlider();
    initForms();
    fetchAlertBadge();
});

function applyAccentTheme(accent) {
    const selectedAccent = ["blue", "green", "purple"].includes(accent) ? accent : "blue";
    document.documentElement.dataset.accent = selectedAccent;
    localStorage.setItem("methanevision-theme-accent", selectedAccent);
}

function initAuth() {
    onAuthStateChanged(auth, (user) => {
        if (!user) {
            window.location.href = "index.html";
            return;
        }
        currentUser = user;

        const userNameElem = document.getElementById("userName");
        if (userNameElem) {
            userNameElem.textContent = user.displayName || user.email?.split("@")[0] || "Researcher";
        }

        const emailInput = document.getElementById("profEmailInput");
        if (emailInput) {
            emailInput.value = user.email || "";
        }

        fetchSettings();
    });

    const logoutBtns = [
        document.getElementById("logoutBtn"),
        document.getElementById("settingsLogoutBtn")
    ];

    logoutBtns.forEach(btn => {
        if (btn) {
            btn.addEventListener("click", async () => {
                try {
                    await signOut(auth);
                    window.location.href = "index.html";
                } catch (err) {
                    console.error("Logout error:", err);
                    window.location.href = "index.html";
                }
            });
        }
    });

    // Password Reset
    const resetBtn = document.getElementById("sendPasswordResetBtn");
    if (resetBtn) {
        resetBtn.addEventListener("click", async () => {
            if (!currentUser || !currentUser.email) {
                alert("No authenticated user email found.");
                return;
            }
            try {
                await sendPasswordResetEmail(auth, currentUser.email);
                alert(`✅ Password reset instructions sent to ${currentUser.email}!`);
            } catch (err) {
                console.error("Password reset error:", err);
                alert("Failed to send reset email: " + err.message);
            }
        });
    }
}

function initMobileMenu() {
    const mobileMenu = document.getElementById("mobileMenu");
    const sidebar = document.querySelector(".sidebar");
    if (mobileMenu && sidebar) {
        mobileMenu.addEventListener("click", () => {
            sidebar.classList.toggle("mobile-open");
        });
    }
}

async function fetchAlertBadge() {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/count`);
        if (res.ok) {
            const data = await res.json();
            const badge = document.getElementById("sidebarAlertBadge");
            const topDot = document.getElementById("topNotificationDot");
            if (badge) badge.textContent = data.unread ?? data.total ?? "0";
            if (topDot) topDot.textContent = data.unread ?? data.total ?? "0";
        }
    } catch (e) {
        console.warn("Could not fetch badge count:", e);
    }
}

function initNavigation() {
    const navItems = document.querySelectorAll(".settings-nav-item");
    navItems.forEach(item => {
        item.addEventListener("click", () => {
            navItems.forEach(n => n.classList.remove("active"));
            document.querySelectorAll(".settings-section-card").forEach(s => s.classList.remove("active"));

            item.classList.add("active");
            const targetSec = document.getElementById(item.dataset.section);
            if (targetSec) targetSec.classList.add("active");
        });
    });
}

function initThresholdSlider() {
    const slider = document.getElementById("thresholdSlider");
    const display = document.getElementById("thresholdDisplay");
    if (slider && display) {
        slider.addEventListener("input", () => {
            display.textContent = `${Math.round(slider.value * 100)}%`;
        });
    }
}

// =====================================================
// FETCH & SAVE SETTINGS
// =====================================================

async function fetchSettings() {
    try {
        const res = await fetch(`${API_BASE}/api/settings`);
        if (!res.ok) return;
        const data = await res.json();

        currentUserId = data.user_id;

        if (data.name) {
            const profNameInput = document.getElementById("profNameInput");
            if (profNameInput) profNameInput.value = data.name;
            const userNameElem = document.getElementById("userName");
            if (userNameElem) userNameElem.textContent = data.name;
        }

        if (data.organization) {
            const orgInput = document.getElementById("profOrgInput");
            if (orgInput) orgInput.value = data.organization;
        }

        if (data.role_title) {
            const roleInput = document.getElementById("profRoleInput");
            if (roleInput) roleInput.value = data.role_title;
            const userRoleElem = document.getElementById("userRole");
            if (userRoleElem) userRoleElem.textContent = data.role_title;
        }

        if (data.detection_threshold !== undefined) {
            const slider = document.getElementById("thresholdSlider");
            const display = document.getElementById("thresholdDisplay");
            if (slider) slider.value = data.detection_threshold;
            if (display) display.textContent = `${Math.round(data.detection_threshold * 100)}%`;
        }

        if (data.default_satellite) {
            const satSelect = document.getElementById("defaultSatSelect");
            if (satSelect) satSelect.value = data.default_satellite;
        }

        if (data.theme_accent) {
            const themeSelect = document.getElementById("themeAccentSelect");
            if (themeSelect) themeSelect.value = data.theme_accent;
            applyAccentTheme(data.theme_accent);
        }

        if (data.email_notifications !== undefined) {
            const emailToggle = document.getElementById("emailNotifToggle");
            if (emailToggle) emailToggle.checked = data.email_notifications;
        }

        if (data.high_severity_only !== undefined) {
            const highToggle = document.getElementById("highSevOnlyToggle");
            if (highToggle) highToggle.checked = data.high_severity_only;
        }
    } catch (e) {
        console.error("Failed to load settings:", e);
    }
}

function initForms() {
    // Profile Form
    const profileForm = document.getElementById("profileForm");
    if (profileForm) {
        profileForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            await saveProfile();
        });
    }

    // Detection Form
    const detectionForm = document.getElementById("detectionForm");
    if (detectionForm) {
        detectionForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            await savePreferences();
        });
    }

    // Notifications Form
    const notifForm = document.getElementById("notificationsForm");
    if (notifForm) {
        notifForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            await savePreferences();
        });
    }

    const themeSelect = document.getElementById("themeAccentSelect");
    if (themeSelect) {
        themeSelect.addEventListener("change", () => applyAccentTheme(themeSelect.value));
    }

    // Save All Button
    const saveAllBtn = document.getElementById("saveAllSettingsBtn");
    if (saveAllBtn) {
        saveAllBtn.addEventListener("click", async () => {
            const profileSaved = await saveProfile(false);
            const preferencesSaved = await savePreferences(false);
            alert(profileSaved && preferencesSaved
                ? "All workspace settings saved successfully."
                : "Some settings could not be saved. Check the backend connection and try again.");
        });
    }
}

async function saveProfile(showAlert = true) {
    try {
        const payload = {
            user_id: currentUserId,
            name: document.getElementById("profNameInput").value.trim(),
            organization: document.getElementById("profOrgInput").value.trim(),
            role_title: document.getElementById("profRoleInput").value.trim()
        };

        const res = await fetch(`${API_BASE}/api/settings/profile`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!res.ok) throw new Error("Failed to save profile");

        // Update UI
        document.getElementById("userName").textContent = payload.name;
        document.getElementById("userRole").textContent = payload.role_title;

        if (showAlert) alert("✅ Profile updated successfully!");
        return true;
    } catch (err) {
        console.error("Profile update error:", err);
        if (showAlert) alert("Error saving profile: " + err.message);
        return false;
    }
}

async function savePreferences(showAlert = true) {
    try {
        const payload = {
            detection_threshold: parseFloat(document.getElementById("thresholdSlider").value),
            default_satellite: document.getElementById("defaultSatSelect").value,
            theme_accent: document.getElementById("themeAccentSelect").value,
            email_notifications: document.getElementById("emailNotifToggle").checked,
            high_severity_only: document.getElementById("highSevOnlyToggle").checked
        };

        applyAccentTheme(payload.theme_accent);

        const res = await fetch(`${API_BASE}/api/settings?user_id=${currentUserId || ''}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!res.ok) throw new Error("Failed to save preferences");
        if (showAlert) alert("✅ Preferences saved successfully!");
        return true;
    } catch (err) {
        console.error("Preferences error:", err);
        if (showAlert) alert("Error saving preferences: " + err.message);
        return false;
    }
}
