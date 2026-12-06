/** 认证门禁检查 —— 未登录或令牌过期时自动跳转至 /login */
(function () {
  var THEME_STORAGE_KEY = "app_theme";
  var AUTH_KEYS = ["access_token", "username", "display_name", "role"];

  function applyInitialTheme() {
    var theme = "light";
    try {
      var saved = localStorage.getItem(THEME_STORAGE_KEY);
      if (saved === "dark" || saved === "light") theme = saved;
    } catch (_err) {}
    document.documentElement.dataset.theme = theme;
  }

  applyInitialTheme();

  function clearAuth() {
    for (var i = 0; i < AUTH_KEYS.length; i++) {
      localStorage.removeItem(AUTH_KEYS[i]);
    }
  }

  function decodeJwtPayload(token) {
    var parts = token.split(".");
    if (parts.length < 2) return null;
    var base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    while (base64.length % 4) base64 += "=";
    return JSON.parse(atob(base64));
  }

  function redirectToLogin() {
    var target = window.location.pathname + window.location.search + window.location.hash;
    window.location.replace("/login?redirect=" + encodeURIComponent(target || "/"));
  }

  window.logout = function () {
    clearAuth();
    window.location.href = "/login";
  };

  if (window.location.pathname === "/login") return;

  var token = localStorage.getItem("access_token");
  if (!token) {
    redirectToLogin();
    return;
  }

  try {
    var payload = decodeJwtPayload(token);
    if (!payload || (payload.exp && payload.exp * 1000 < Date.now())) {
      clearAuth();
      redirectToLogin();
      return;
    }
  } catch (_err) {
    clearAuth();
    redirectToLogin();
    return;
  }

  var role = localStorage.getItem("role") || "user";
  window.currentUser = {
    username: localStorage.getItem("username") || "user",
    displayName: localStorage.getItem("display_name") || localStorage.getItem("username") || "用户",
    role: role,
  };

  document.documentElement.setAttribute("data-role", role);
  document.documentElement.setAttribute("data-logged-in", "true");
})();
