/**
 * app.js - Frontend interactivity for Multi-Campus Complaint & Maintenance System
 * Handles:
 *  1. Dark / Light theme toggle & persistence (with Chart.js theme syncing)
 *  2. Responsive mobile sidebar drawer
 *  3. Toast notifications seeded from Flask flash messages
 *  4. Accessible custom confirmation modal (replaces native browser confirm())
 *  5. Form submit loading states to prevent duplicate submissions
 *  6. Live 30-second notification bell polling & mark-as-read API calls
 */

(function () {
  "use strict";

  // Registry of active Chart.js instances so we can update colors on theme switch
  window.__campusCharts = window.__campusCharts || [];

  function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function isDarkMode() {
    return document.documentElement.getAttribute("data-theme") === "dark";
  }

  function getChartColors() {
    var dark = isDarkMode();
    return {
      text: dark ? "#CBD5E1" : "#475569",
      grid: dark ? "rgba(148, 163, 184, 0.14)" : "rgba(15, 23, 42, 0.08)",
      surface: dark ? "#111827" : "#FFFFFF",
      primary: dark ? "#3B82F6" : "#2563EB",
      amber: dark ? "#FBBF24" : "#D97706",
      green: dark ? "#4ADE80" : "#16A34A",
      red: dark ? "#F87171" : "#DC2626",
      slate: dark ? "#94A3B8" : "#64748B",
    };
  }

  window.getCampusChartColors = getChartColors;

  window.registerCampusChart = function (chartInstance) {
    if (chartInstance) {
      window.__campusCharts.push(chartInstance);
    }
  };

  function refreshChartsTheme() {
    var colors = getChartColors();
    window.__campusCharts.forEach(function (chart) {
      if (!chart || !chart.options) return;
      if (chart.options.plugins && chart.options.plugins.legend && chart.options.plugins.legend.labels) {
        chart.options.plugins.legend.labels.color = colors.text;
      }
      if (chart.options.scales) {
        Object.keys(chart.options.scales).forEach(function (axisKey) {
          var axis = chart.options.scales[axisKey];
          if (axis.ticks) axis.ticks.color = colors.text;
          if (axis.grid) axis.grid.color = colors.grid;
        });
      }
      chart.update("none");
    });
  }

  // ------------------------------------------------------------------
  // 1. Theme Toggle (Light / Dark)
  // ------------------------------------------------------------------
  function updateThemeButtonUI() {
    var btn = document.getElementById("themeToggleBtn");
    if (!btn) return;
    var sunIcon = btn.querySelector("[data-icon-sun]");
    var moonIcon = btn.querySelector("[data-icon-moon]");
    var dark = isDarkMode();
    btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    btn.setAttribute("title", dark ? "Switch to light mode" : "Switch to dark mode");
    if (sunIcon && moonIcon) {
      sunIcon.style.display = dark ? "inline-flex" : "none";
      moonIcon.style.display = dark ? "none" : "inline-flex";
    }
  }

  function initThemeToggle() {
    updateThemeButtonUI();
    var btn = document.getElementById("themeToggleBtn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      var nextTheme = isDarkMode() ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", nextTheme);
      try {
        localStorage.setItem("campus_theme", nextTheme);
      } catch (e) {
        // Ignore storage restrictions
      }
      updateThemeButtonUI();
      refreshChartsTheme();
    });
  }

  // ------------------------------------------------------------------
  // 2. Responsive Mobile Sidebar Drawer
  // ------------------------------------------------------------------
  function initSidebarDrawer() {
    var sidebar = document.getElementById("appSidebar");
    var backdrop = document.getElementById("sidebarBackdrop");
    var openBtn = document.getElementById("mobileMenuBtn");
    var closeBtn = document.getElementById("sidebarCloseBtn");

    if (!sidebar) return;

    function openDrawer() {
      sidebar.classList.add("is-open");
      if (backdrop) backdrop.classList.add("is-open");
    }

    function closeDrawer() {
      sidebar.classList.remove("is-open");
      if (backdrop) backdrop.classList.remove("is-open");
    }

    if (openBtn) openBtn.addEventListener("click", openDrawer);
    if (closeBtn) closeBtn.addEventListener("click", closeDrawer);
    if (backdrop) backdrop.addEventListener("click", closeDrawer);

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeDrawer();
    });
  }

  // ------------------------------------------------------------------
  // 3. Toast Notifications (replaces static flash banners)
  // ------------------------------------------------------------------
  window.showToast = function (message, category) {
    var container = document.getElementById("toastContainer");
    if (!container || !message) return;

    var type = category === "error" ? "error" : "success";
    var toast = document.createElement("div");
    toast.className = "toast is-" + type;
    toast.setAttribute("role", "status");

    var content = document.createElement("div");
    content.className = "toast-content";

    var indicator = document.createElement("span");
    indicator.className = "toast-indicator";
    indicator.textContent = type === "error" ? "!" : "✓";

    var textSpan = document.createElement("span");
    textSpan.textContent = message;

    content.appendChild(indicator);
    content.appendChild(textSpan);

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.textContent = "×";

    function removeToast() {
      if (toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }

    closeBtn.addEventListener("click", removeToast);
    toast.appendChild(content);
    toast.appendChild(closeBtn);
    container.appendChild(toast);

    setTimeout(removeToast, 5000);
  };

  function initFlashToasts() {
    var seed = document.getElementById("toastSeed");
    if (!seed) return;
    try {
      var messages = JSON.parse(seed.textContent || "[]");
      messages.forEach(function (item) {
        if (Array.isArray(item) && item.length >= 2) {
          window.showToast(item[1], item[0]);
        }
      });
    } catch (e) {
      // Ignore malformed seed JSON
    }
  }

  // ------------------------------------------------------------------
  // 4. Custom Accessible Confirmation Modal
  // ------------------------------------------------------------------
  function initConfirmModal() {
    var backdrop = document.getElementById("confirmModalBackdrop");
    var titleEl = document.getElementById("confirmModalTitle");
    var msgEl = document.getElementById("confirmModalMessage");
    var confirmBtn = document.getElementById("confirmModalConfirm");
    var cancelBtn = document.getElementById("confirmModalCancel");

    if (!backdrop || !confirmBtn || !cancelBtn) return;

    var pendingForm = null;

    function closeModal() {
      backdrop.classList.remove("is-open");
      pendingForm = null;
    }

    document.addEventListener("submit", function (e) {
      var form = e.target;
      if (!form || !form.getAttribute) return;
      var message = form.getAttribute("data-confirm");
      if (!message || form.dataset.confirmed === "true") return;

      e.preventDefault();
      pendingForm = form;
      if (titleEl) {
        titleEl.textContent = form.getAttribute("data-confirm-title") || "Confirm Action";
      }
      if (msgEl) {
        msgEl.textContent = message;
      }
      var variant = form.getAttribute("data-confirm-variant") || "danger";
      confirmBtn.className = "btn " + (variant === "primary" ? "btn-primary" : variant === "success" ? "btn-success" : "btn-danger");
      confirmBtn.textContent = form.getAttribute("data-confirm-label") || "Confirm";

      backdrop.classList.add("is-open");
      confirmBtn.focus();
    });

    confirmBtn.addEventListener("click", function () {
      if (!pendingForm) {
        closeModal();
        return;
      }
      var targetForm = pendingForm;
      targetForm.dataset.confirmed = "true";
      closeModal();
      setFormLoading(targetForm);
      targetForm.submit();
    });

    cancelBtn.addEventListener("click", closeModal);
    backdrop.addEventListener("click", function (e) {
      if (e.target === backdrop) closeModal();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && backdrop.classList.contains("is-open")) {
        closeModal();
      }
    });
  }

  // ------------------------------------------------------------------
  // 5. Form Loading States
  // ------------------------------------------------------------------
  function setFormLoading(form) {
    var submitBtn = form.querySelector('button[type="submit"], input[type="submit"]');
    if (!submitBtn || submitBtn.classList.contains("is-loading")) return;
    submitBtn.classList.add("is-loading");
    submitBtn.disabled = true;
    var spinner = document.createElement("span");
    spinner.className = "btn-spinner";
    spinner.setAttribute("aria-hidden", "true");
    submitBtn.prepend(spinner);
  }

  function initFormLoadingStates() {
    document.addEventListener("submit", function (e) {
      var form = e.target;
      if (!form || form.method.toLowerCase() !== "post") return;
      // Wait for confirmation modal if data-confirm is present and not yet confirmed
      if (form.getAttribute("data-confirm") && form.dataset.confirmed !== "true") return;
      setFormLoading(form);
    });
  }

  // ------------------------------------------------------------------
  // 6. Live Notifications Bell (30s Polling + Dropdown + Mark Read)
  // ------------------------------------------------------------------
  function initNotifications() {
    var bellBtn = document.getElementById("notifBellBtn");
    var dropdown = document.getElementById("notifDropdown");
    var badge = document.getElementById("notifBadge");
    var listEl = document.getElementById("notifList");
    var markAllBtn = document.getElementById("notifMarkAllBtn");

    if (!bellBtn || !dropdown || !listEl || !badge) return;

    function renderNotifications(data) {
      var count = Number(data.unread_count || 0);
      if (count > 0) {
        badge.textContent = count > 99 ? "99+" : String(count);
        badge.classList.remove("is-hidden");
      } else {
        badge.textContent = "0";
        badge.classList.add("is-hidden");
      }

      listEl.innerHTML = "";
      var items = Array.isArray(data.notifications) ? data.notifications : [];

      if (items.length === 0) {
        var empty = document.createElement("div");
        empty.className = "notif-empty";
        empty.textContent = "You are all caught up. No notifications yet.";
        listEl.appendChild(empty);
        return;
      }

      items.forEach(function (item) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "notif-item" + (item.is_read ? "" : " is-unread");

        var top = document.createElement("div");
        top.className = "notif-item-top";

        var title = document.createElement("span");
        title.className = "notif-item-title";
        title.textContent = item.title || "Notification";

        var time = document.createElement("span");
        time.className = "notif-item-time";
        time.textContent = item.created_at || "";

        top.appendChild(title);
        top.appendChild(time);

        var msg = document.createElement("div");
        msg.className = "notif-item-msg";
        msg.textContent = item.message || "";

        btn.appendChild(top);
        btn.appendChild(msg);

        btn.addEventListener("click", function () {
          if (!item.is_read) {
            fetch("/api/notifications/" + encodeURIComponent(item.notification_id) + "/read", {
              method: "POST",
              headers: {
                "X-CSRFToken": getCsrfToken(),
              },
            }).finally(function () {
              window.location.href = item.url || "/dashboard";
            });
          } else {
            window.location.href = item.url || "/dashboard";
          }
        });

        listEl.appendChild(btn);
      });
    }

    function fetchNotifications() {
      fetch("/api/notifications", {
        headers: { Accept: "application/json" },
      })
        .then(function (res) {
          if (!res.ok) return null;
          return res.json();
        })
        .then(function (data) {
          if (data) renderNotifications(data);
        })
        .catch(function () {
          // Silent fallback if offline
        });
    }

    bellBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = dropdown.classList.toggle("is-open");
      bellBtn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) {
        fetchNotifications();
      }
    });

    if (markAllBtn) {
      markAllBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        fetch("/api/notifications/read-all", {
          method: "POST",
          headers: {
            "X-CSRFToken": getCsrfToken(),
          },
        })
          .then(function () {
            fetchNotifications();
          })
          .catch(function () {});
      });
    }

    document.addEventListener("click", function (e) {
      if (!dropdown.contains(e.target) && e.target !== bellBtn) {
        dropdown.classList.remove("is-open");
        bellBtn.setAttribute("aria-expanded", "false");
      }
    });

    // Initial load + 30-second live polling
    fetchNotifications();
    setInterval(fetchNotifications, 30000);
  }

  // ------------------------------------------------------------------
  // Initialize Everything on DOM Ready
  // ------------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", function () {
    initThemeToggle();
    initSidebarDrawer();
    initFlashToasts();
    initConfirmModal();
    initFormLoadingStates();
    initNotifications();
  });
})();
