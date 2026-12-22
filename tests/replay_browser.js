// Only the result goes over HTTP. All chat responses come from the isolated test case.
const report = window.fetch.bind(window);
localStorage.setItem("access_token", "offline-test");
localStorage.setItem("username", "test-user");
let sent = 0, loaded = 0;
window.fetch = async (url, init = {}) => {
  if (url === "/chat") {
    const {message, conversation_id} = JSON.parse(init.body);
    const turn = window.fixtures[sent];
    if (message !== turn.prompt || (sent && conversation_id !== turn.cid)) throw Error("wrong turn");
    sent++;
    return new Response(turn.stream, {headers: {"content-type": "text/event-stream"}});
  }
  if (url.startsWith("/chat/history?") && sent) {
    const turn = window.fixtures[sent - 1];
    if (new URL(url, location.href).searchParams.get("conversation_id") !== turn.cid) throw Error("wrong session");
    loaded = sent;
    return Response.json(turn.rows);
  }
  return Response.json(url === "/api/status" ? {model:true,user:{username:"test-user"}} : []);
};
async function until(predicate, name) {
  for (let i = 0; i < 120; i++) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 40));
  }
  throw Error(name + " sent=" + sent + " loaded=" + loaded + " " + document.body.innerText.slice(-400));
}
async function run() {
  const box = () => document.querySelector("textarea[aria-label]");
  const send = () => document.querySelector('button[aria-label="发送"]');
  for (const [index, turn] of window.fixtures.entries()) {
    await until(box, "composer");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box(), turn.prompt);
    box().dispatchEvent(new Event("input", {bubbles:true}));
    await until(() => send() && !send().disabled, "send");
    send().click();
    await until(() => {
      const rows = [...document.querySelectorAll(".markdown-body")].filter(el => el.getClientRects().length);
      return loaded === index + 1 && rows.length === loaded && rows.every(({innerText}, i) =>
        innerText.includes("记录时间（北京时间）") && innerText.includes(i === 2 ? "10.00%" : "5.00%") &&
        innerText.includes("未重新查询") === (i === 1));
    }, "history " + index);
  }
  return "PASS";
}
window.addEventListener("load", () => run().catch(e => String(e.stack || e)).then(body => report("/result",{method:"POST",body})));
