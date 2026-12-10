const status = document.querySelector("#status");
async function send(message, success) {
  try {
    const response = await chrome.runtime.sendMessage(message);
    status.textContent = response.ok ? success : response.detail;
  } catch {
    status.textContent = "The browser control is unavailable.";
  }
}
document.querySelector("#grant").addEventListener("click", () => {
  void send({ type: "grant" }, "Current tab authorized for two minutes.");
});
document.querySelector("#scroll").addEventListener("click", () => {
  if (window.confirm("Scroll down by 400 pixels in the authorized tab?")) {
    void send({ type: "scroll", y: 400, confirmed: true }, "Scroll requested.");
  }
});
document.querySelector("#stop").addEventListener("click", () => {
  void send({ type: "stop" }, "TosAI control stopped.");
});
