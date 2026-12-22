const local = window.fetch.bind(window);
localStorage.setItem("access_token", "offline-test");
localStorage.setItem("username", "admin");
window.fetch = async (url, init) => {
  if (url === "/chat" || url.startsWith("/chat/history?")) return local(url, init);
  return Response.json(url === "/api/status" ? {model:true,user:{username:"admin"}} : []);
};
async function waitFor(predicate, stage) {
  for (let i = 0; i < 120; i++) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw Error(stage + " " + document.body.innerText.slice(-400));
}
async function run() {
  const box = () => document.querySelector("textarea[aria-label]");
  const send = () => document.querySelector('button[aria-label="发送"]');
  for (const [i, {prompt, expected}] of window.fixtures.entries()) {
    await waitFor(box, "composer");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box(), prompt);
    box().dispatchEvent(new Event("input", {bubbles:true}));
    await waitFor(() => send() && !send().disabled, "send");
    send().click();
    await waitFor(() => {
      const rows = document.querySelectorAll(".markdown-body");
      const answer = rows[i]?.innerText || "";
      return answer.includes("记录时间（北京时间）") && expected.every(text => answer.includes(text));
    }, prompt);
  }
  return "PASS";
}
window.addEventListener("load", () => run().catch(e => String(e.stack || e)).then(body => local("/result",{method:"POST",body})));
