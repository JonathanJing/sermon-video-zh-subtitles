// The header greeting: which account this page is signed in as.
// Kept DOM-free so the test suite can check it without a browser.
export function greeting(viewer) {
  const login = String((viewer && viewer.login) || "").trim();
  const name = String((viewer && viewer.name) || "").trim();
  const who = login || name;
  return who ? `欢迎你，${who}` : "";
}
