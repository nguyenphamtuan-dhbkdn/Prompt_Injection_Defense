export const accountMode = document.documentElement.dataset.authMode === "accounts";

export async function request(path, credential, timeout, body = null) {
  const headers = {};
  if (credential) headers.Authorization = `Bearer ${credential}`;
  const options = {
    headers, signal: AbortSignal.timeout(timeout), cache: "no-store", redirect: "error",
    credentials: "same-origin",
  };
  if (body !== null) {
    headers["Content-Type"] = "application/json";
    headers["X-PI-Defense-Request"] = "web";
    options.method = "POST";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = (response.headers.get("content-type") || "").includes("application/json")
    ? await response.json() : null;
  return { status: response.status, ok: response.ok, data };
}

function authError(message) {
  const error = new Error(message);
  error.publicMessage = message;
  return error;
}

export async function submitCredentials(form, register = false) {
  const { username, password } = form.elements;
  const body = { username: username.value, password: password.value };
  password.value = "";
  const result = await request(register ? "/v1/auth/register" : "/v1/auth/login", "", 8000, body);
  if (result.ok) return;
  const messages = {
    invalid_credentials: register
      ? "Dùng tên đăng nhập 3–32 ký tự gồm chữ ASCII, số, dấu chấm, gạch dưới hoặc gạch ngang. Mật khẩu cần ít nhất 15 ký tự."
      : "Tên đăng nhập hoặc mật khẩu không đúng.",
    username_taken: "Tên đăng nhập đã được sử dụng. Hãy chọn tên khác.",
    rate_limited: "Có quá nhiều lần thử. Hãy chờ một phút rồi thử lại.",
  };
  throw authError(messages[result.data?.error] || "Không xác thực được tài khoản. Hãy thử lại.");
}

export async function logoutBrowser() {
  const result = await request("/v1/auth/logout", "", 8000, {});
  if (!result.ok) throw authError("Chưa đăng xuất được. Hãy thử lại.");
}
