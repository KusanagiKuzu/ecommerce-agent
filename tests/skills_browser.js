// Offline production-bundle exercise. No account or running API server required.
const report = window.fetch.bind(window);
localStorage.setItem("access_token", "offline-test");
localStorage.setItem("username", "test-user");
const items = window.fixtures;
let sent, created;
const json = value => new Response(JSON.stringify(value), {headers: {"content-type": "application/json"}});
window.fetch = async (url, init = {}) => {
  const body = init.body && JSON.parse(init.body);
  if (url === "/api/skills" && init.method === "POST") {
    created = {...body.definition, id: "personal", revision: 1, enabled: true, origin: body.origin};
    items.unshift(created);
    return json(created);
  }
  if (url === "/api/skills") return json(items);
  if (url === "/api/skills/tools") return json({query_sales:"销售"});
  if (url === "/api/skills/import/preview") return json({draft:{instructions: body.markdown}, warnings:[]});
  if (url === "/api/skills/generate") return json({...items[0], display_name:"品牌策划", name:"brand"});
  if (url.startsWith("/api/skills/")) return json(items.find(s => s.id === decodeURIComponent(url.split("/")[3])) ?? []);
  if (url === "/chat") {
    sent = body;
    const skill = {...items.find(s => s.id === sent.skill_id), selection:"manual"};
    const events = [{type:"meta",conversation_id:"test"}, {type:"skill",skill},
      {type:"token",content:"已收到"}, {type:"done"}];
    return new Response(events.map(e => "data: " + JSON.stringify(e) + "\n\n").join(""), {headers:{"content-type":"text/event-stream"}});
  }
  if (url.startsWith("/chat/history")) return json([{role:"user",content:sent.message,skill:{display_name:"商品利润诊断",selection:"manual"}},{role:"assistant",content:"已收到"}]);
  if (url === "/api/status") return json({model:true,user:{username:"test-user"}});
  return json([]);
};
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(test, name) {
  for (let i=0;i<100;i++) { if (test()) return; await wait(35); }
  throw Error(name + " | " + document.body.innerText.slice(-450));
}
function button(label) {
  const scope = document.querySelector("[role=dialog]") ?? document;
  return [...scope.querySelectorAll("button")].find(b => b.innerText.trim() === label);
}
function input(el, text) {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, text);
  el.dispatchEvent(new Event("input",{bubbles:true}));
}
const check = (val, msg) => {if (!val) throw Error(msg);};
async function run() {
  const composer = () => document.querySelector("textarea[aria-label]");
  await until(composer,"composer");
  const box = composer();
  const key = (key, isComposing=false) => box.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true,cancelable:true,isComposing}));
  input(box,"https://example.test/a");
  await wait(50);
  check(!document.querySelector("[role=option]"),"URL opened role picker");
  input(box,"/利润");
  await until(() => document.getElementById("skill-option-0")?.innerText.includes("利润诊断"),"slash");
  key("Enter",true); await wait(50);
  check(!sent && box.value === "/利润","IME submitted");
  key("Escape"); await wait(50);
  check(!document.getElementById("skill-menu"),"escape");
  input(box,"/利润诊断"); await wait(50);
  key("Enter");
  await until(() => button("仅本轮"),"selection");
  input(box,"帮我检查"); await wait(40);
  key("Enter");
  await until(() => document.body.innerText.includes("已收到"),"stream");
  check(sent.skill_id === "builtin:profit-diagnosis" && sent.skill_mode === "manual","manual payload");
  check(!button("仅本轮"),"one-shot role leaked");
  input(box,"/利润"); await wait(60); key("Enter"); await wait(60);
  button("仅本轮").click(); await wait(60);
  check(button("本会话"),"pin missing");
  button("新建会话").click(); await wait(80);
  check(!button("本会话") && !button("仅本轮"),"pin leaked to new session");
  document.querySelector('button[title^="打开技能中心"]').click();
  await until(() => button("创建技能"),"center");
  button("创建技能").click();
  await until(() => button("生成技能草稿"),"creator");
  input(document.querySelector("[role=dialog] textarea"),"为我设计一个品牌策划师");
  await wait(50); button("生成技能草稿").click();
  await until(() => button("保存技能"),"draft");
  check(!created,"auto saved");
  button("保存技能").click();
  await until(() => created && button("编辑"),"save");
  button("编辑").click();
  await until(() => button("保存技能"),"edit");
  check(document.querySelector("[role=dialog] input[required]").value === "品牌策划","wrong draft");
  button("编辑 SKILL.md").click();
  await until(() => button("应用到表单"),"markdown");
  check(document.querySelector("[role=dialog] textarea").value.includes('name: "brand"'),"wrong markdown");
  button("取消源码修改").click(); await wait(60);
  button("返回").click(); await wait(60);
  const dt = new DataTransfer();
  dt.items.add(new File(["自定义工作方法"],"SKILL.md",{type:"text/markdown"}));
  const file = document.querySelector("input[type=file]");
  file.files=dt.files; file.dispatchEvent(new Event("change",{bubbles:true}));
  await until(() => [...document.querySelectorAll("textarea")].some(t => t.value === "自定义工作方法"),"import");
  check(document.querySelector("[role=dialog] input[type=checkbox]:disabled"),"untrusted auto");
  return "PASS";
}
window.addEventListener("load",() => run().catch(e => String(e.stack || e)).then(body => report("/result",{method:"POST",body})));
