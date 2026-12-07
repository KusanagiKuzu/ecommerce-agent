import { $, $$, api, busy, button, download, el, empty, fields, fmt, jsonObject, options, output, pct, platform, status, submit, table, timestamp } from "./ui.js";

const labels = {
  categories: "类目候选", monthly: "月销量趋势", ranking: "销量排行",
  social: "讨论样本", detail: "商品属性", reviews: "买家评价",
};
const platforms = {
  categories: ["tmall", "douyin"], monthly: ["tmall", "douyin"],
  ranking: ["tmall", "douyin"], social: ["xhs", "douyin"],
  detail: ["tmall", "jd", "douyin"], reviews: ["tmall"],
};
const phase = {
  queued: "等待取数", running: "取数中", finished: "任务完成", cancelled: "已取消",
  awaiting_approval: "待确认查询", paused: "任务暂停",
};

const queryGuides = {
  social: "采集小红书或抖音的真实种草笔记与用户讨论，适合看卖点与痛点。",
  categories: "先查出平台准确的类目名称，后续查「月度销量趋势」或「热销排行」更精准。",
  monthly: "查看该类目近几个月的销量、销售额与环比趋势（月份留空默认近 2 个完整月）。",
  ranking: "拉取类目下近 1 个完整月的热销 Top 5 榜单与价格带，结果中可直接点击查看单品详情。",
  detail: "根据商品编号查询单个商品的价格、规格属性与主卖点。",
  reviews: "根据商品编号采集买家真实评价，用于分析产品口碑与差评痛点。",
};

const TOOL_LABELS = {
  run: ["执行市场数据查询", "发起一次具体的平台数据查询（如销量、排行、社媒讨论、商品详情等）"],
  discover: ["查看支持的数据目录", "查看该数据源开放了哪些平台、指标和可查操作"],
  task: ["查询任务进度与结果", "按任务编号查看异步采集任务的实时进度，或读取已完成的结果"],
  export: ["导出查询结果文件", "将已完成的查询任务结果导出为文件"],
  cancel: ["取消运行中的任务", "按任务编号中止正在排队或采集中的外部任务"],
  get_pricing: ["查看数据计费标准", "查看不同数据查询接口的积分/额度消耗规则"],
  get_usage: ["查看账户剩余额度", "查询当前账号的接口用量与剩余可用额度"],
  connection_status: ["检查数据源连接状态", "核对当前外部数据源服务是否在线正常"],
  docs: ["查看数据源接口文档", "读取该数据源提供的官方能力说明与参数文档"],
  list_operations: ["查看支持的数据能力", "查看当前数据源开放的查询操作目录"],
  get_operation_schema: ["查看操作说明", "查看某个查询操作支持的参数说明"],
  search_values: ["查找类目 / 品牌原值", "按关键词搜索平台准确的类目名或品牌名"],
  query_metrics: ["查询月度销量与大盘指标", "按类目、品牌或平台查询月度销量/销售额趋势"],
  search_products: ["搜索平台商品", "按关键词在电商平台检索商品列表与编号"],
  get_product_detail: ["获取商品详情", "按商品 ID 查询标题、价格、主图与卖点属性"],
  get_product_reviews: ["获取买家评价", "按商品 ID 拉取买家评论与评分样本"],
  search_social: ["检索社媒种草与讨论", "在小红书或抖音检索热门笔记、互动数与评论"],
  get_task_status: ["查询异步任务进度", "按任务编号读取正在采集中的查询结果"],
  approve_task: ["确认并执行估价任务", "确认外部计费任务继续执行"],
  keyword_research: ["关键词拓展与热度查询", "查询核心词的搜索热度与相关长尾词"],
};

const FIELD_LABELS = {
  keyword: "关键词",
  keywords: "关键词",
  query: "搜索词",
  q: "搜索词",
  platform: "目标平台",
  site: "站点",
  marketplace: "站点",
  operation: "查询操作",
  field: "查询字段",
  category: "类目名称",
  category_l1: "一级类目",
  category_l2: "二级类目",
  category_l3: "三级类目",
  brand: "品牌名称",
  product_id: "商品编号（ID）",
  item_id: "商品编号（ID）",
  sku: "商品编码",
  asin: "ASIN 编号",
  url: "商品链接",
  start: "起始月份",
  end: "结束月份",
  start_date: "开始日期",
  end_date: "结束日期",
  start_month: "起始月份",
  end_month: "结束月份",
  days: "查询天数",
  page: "页码",
  page_num: "页码",
  page_size: "每页条数",
  limit: "返回条数",
  top_k: "返回条数",
  sort: "排序方式",
  order_by: "排序字段",
  include_details: "同时获取详情与评论",
  include_comments: "同时获取评论",
  task_id: "任务编号",
  task_ref: "任务编号",
  filters: "筛选条件",
  metrics: "统计指标",
  group_by: "分组维度",
  input: "查询参数对象",
};

const ENUM_LABELS = {
  tmall: "天猫",
  taobao: "淘宝",
  jd: "京东",
  douyin: "抖音",
  xhs: "小红书",
  pdd: "拼多多",
  amazon: "亚马逊",
  shopee: "Shopee",
  category_l1: "一级类目",
  category_l2: "二级类目",
  category_l3: "三级类目",
  brand: "品牌",
};

function friendlyToolName(name, description = "") {
  const exact = TOOL_LABELS[name];
  if (exact) return exact[0];
  const lower = String(name || "").toLowerCase();
  if (lower.includes("review") || lower.includes("comment")) return "买家评价查询";
  if (lower.includes("detail") || lower.includes("item") || lower.includes("asin")) return "商品详情查询";
  if (lower.includes("social") || lower.includes("note") || lower.includes("post")) return "社媒讨论查询";
  if (lower.includes("rank") || lower.includes("top")) return "热销榜单查询";
  if (lower.includes("metric") || lower.includes("sales") || lower.includes("trend")) return "销量趋势查询";
  if (lower.includes("search") || lower.includes("find")) return "关键词 / 商品搜索";
  if (lower.includes("task") || lower.includes("status")) return "任务进度 / 状态查询";
  if (lower.includes("keyword")) return "关键词热度分析";
  if (description && /[\u4e00-\u9fff]/.test(description)) {
    const first = description.split(/[。！？\n]/)[0].trim();
    if (first.length >= 3 && first.length <= 22) return first;
  }
  return name;
}

function friendlyToolDescription(tool) {
  const exact = TOOL_LABELS[tool.name];
  if (tool.description && /[\u4e00-\u9fff]/.test(tool.description)) return tool.description;
  if (exact) return exact[1];
  return tool.description || `调用「${friendlyToolName(tool.name)}」获取外部数据并加入当前研究项目。`;
}

function friendlyFieldLabel(key, schema = {}) {
  if (FIELD_LABELS[key]) return FIELD_LABELS[key];
  if (schema.title && /[\u4e00-\u9fff]/.test(schema.title)) return schema.title;
  return key.replace(/_/g, " ");
}

function configure(form) {
  const type = form.elements.kind.value;
  options(form.elements.platform, platforms[type].map(key => [key, platform(key)]));
  const guide = $("[data-query-guide]", form);
  if (guide) guide.textContent = queryGuides[type] || "";
  $$("[data-query]", form).forEach(node => {
    node.hidden = !node.dataset.query.split(" ").includes(type);
  });
  for (const field of ["field", "scope", "start", "end", "product_id", "page"]) {
    const input = form.elements[field];
    if (input) input.disabled = Boolean(input.closest("[data-query][hidden]"));
  }
}

function showData(container, source, task, form) {
  const data = source.data;
  if (source.kind === "mcp" && (Array.isArray(data) ? data.length : Object.keys(data).length)) {
    container.append(output(Array.isArray(data) ? data.join("\n\n") : JSON.stringify(data, null, 2)));
    return true;
  }
  if (source.kind === "monthly" && data.points.length) {
    container.append(table(["月份", "销量", "销售额", "销量环比", "销售额环比"],
      data.points.map(row => [row.month, fmt(row.units), fmt(row.gmv), pct(row.units_mom), pct(row.gmv_mom)])));
    if (data.peak && data.low) container.append(empty(`样本销量最高月 ${data.peak.month}，最低月 ${data.low.month}`));
    return true;
  }
  if (source.kind === "social" && data.sample_posts) {
    container.append(empty(`搜索样本 ${fmt(data.sample_posts)} 条，其中 ${fmt(data.undated_posts)} 条无发布日期。`));
    if (data.months.length) {
      container.append(table(["发布月份", "样本帖子", "样本量环比", "评论量", "有评论数据的帖子"],
        data.months.map(row => [row.month, fmt(row.posts), pct(row.posts_mom), fmt(row.comment_total),
          fmt(row.posts_with_comments_metric)])));
    }
    if (data.terms.length) {
      container.append(table(["月份", "话题词", "提及帖子", "环比"],
        data.terms.map(row => [row.month, row.term, fmt(row.count), pct(row.mom)])));
    }
    const postDetails = el("details");
    const hasAnyCommentText = data.posts.some(post => post.comment_items?.length);
    postDetails.append(
      el("summary", hasAnyCommentText ? "查看帖子与对应评论样本" : "查看帖子样本（列表全部为帖子，右侧为点赞数与评论数）"),
      table(
        ["帖子内容与对应评论", "发布月份", "点赞数", "评论数"],
        data.posts.map(post => {
          const cell = el("div", null, { class: "social-post-cell" });
          const head = el("div", null, { class: "social-post-head" });
          head.append(
            el("span", "帖子", { class: "badge-pill info" }),
            el("strong", post.title || post.text || "（无标题帖子）"),
          );
          cell.append(head);
          if (post.title && post.text && post.text !== post.title) {
            cell.append(el("p", post.text.slice(0, 180) + (post.text.length > 180 ? "…" : ""), { class: "social-post-body" }));
          }
          if (post.comment_items?.length) {
            const list = el("div", null, { class: "social-comment-list" });
            for (const c of post.comment_items) {
              const row = el("div", null, { class: "social-comment-item" });
              row.append(
                el("span", "评论", { class: "badge-pill warn" }),
                el("span", `${c.author ? c.author + "：" : ""}${c.text}`),
              );
              list.append(row);
            }
            cell.append(list);
          }
          return [cell, post.month || "—", fmt(post.likes), fmt(post.comments)];
        }),
      ),
    );
    container.append(postDetails);
    return true;
  }
  if (source.kind === "categories" && Array.isArray(data) && data.length) {
    const rows = [];
    for (const row of data) {
      const value = row.value ?? row.raw_value ?? row.name ?? row.label ?? row[task.request.input.field];
      if (typeof value !== "string") continue;
      rows.push([value, button("选用此类目", () => {
        const box = form.closest("details");
        if (box) box.open = true;
        if (!["monthly", "ranking"].includes(form.elements.kind.value)) {
          form.elements.kind.value = "monthly";
        }
        configure(form);
        form.elements.platform.value = source.platform;
        form.elements.field.value = task.request.input.field;
        form.elements.scope.value = value;
        form.elements.scope.focus();
        status(form, `已填入类目「${value}」，现在点击「开始查询数据」即可。`);
      })]);
    }
    if (rows.length) container.append(table(["平台类目名称（点右侧按钮自动填入上方）", ""], rows));
    return rows.length > 0;
  }
  if (source.kind === "ranking" && data.items.length) {
    container.append(table(["商品 ID", "销量", "销售额", "平均成交价", ""], data.items.map(row => {
      const avgPrice = Number(row.units) > 0 && row.gmv != null
        ? `¥${fmt(Number(row.gmv) / Number(row.units))}` : "—";
      return [
        row.product_id, fmt(row.units), fmt(row.gmv), avgPrice, button("查商品属性", () => {
          const box = form.closest("details");
          if (box) box.open = true;
          form.elements.kind.value = "detail";
          configure(form);
          form.elements.platform.value = source.platform;
          form.elements.product_id.value = row.product_id || "";
          form.elements.product_id.focus();
        }),
      ];
    })));
    if (data.price_bands.length) {
      container.append(empty("价格带按榜单商品的销售额除以销量划分。"),
        table(["平均成交价区间", "商品数", "榜单样本占比"],
          data.price_bands.map(row => [row.band, fmt(row.products), pct(row.share)])));
    }
    return true;
  }
  if (source.kind === "detail" && Object.keys(data).length) {
    container.append(output(JSON.stringify(data, null, 2)));
    return true;
  }
  if (source.kind === "reviews" && data.length) {
    container.append(table(["评价内容", "评分"], data.map(row => [row.text, row.rating])));
    return true;
  }
  return false;
}

export function mountResearch(panel) {
  panel.append($("#research-template").content.cloneNode(true));
  const kind = panel.dataset.kind;
  const projectList = $(".selection-project-list", panel);
  const projectForm = $(".research-create", panel);
  const newProject = $("[data-new-project]", panel);
  const sourceList = $(".research-sources", panel);
  const mcpForm = $(".research-mcp", panel);
  const mcpControls = mcpForm.elements;
  const readTools = $("[data-read-tools]", mcpForm);
  const callMcp = $("button[type=submit]", mcpForm);
  const toolConfig = $("[data-tool-config]", mcpForm);
  const query = $(".research-query", panel);
  const workspace = $(".selection-project-workspace", panel);
  const projectHeading = $("[data-current-project]", workspace);
  const welcome = $(".selection-empty", panel);
  const notice = $(".selection-notice", panel);
  const reportOut = $(".report-output", panel);
  const stageButtons = $$("[data-stage-target]", panel);
  const stages = $$("[data-stage]", panel);
  let projects = [];
  let current = null;
  let sequence = 0;
  let toolSequence = 0;
  let tools = [];
  if (kind === "consumer") query.elements.kind.value = "categories";
  configure(query);
  query.elements.kind.addEventListener("change", () => configure(query));

  const dynamicFieldsBox = $("[data-dynamic-fields]", mcpForm);
  let manualJsonDirty = false;
  let dynamicFieldBindings = [];

  mcpControls.arguments.addEventListener("input", () => { manualJsonDirty = true; });

  function syncDynamicArgsToJson() {
    const obj = {};
    for (const binding of dynamicFieldBindings) {
      const val = binding.read();
      if (val !== undefined) obj[binding.key] = val;
    }
    mcpControls.arguments.value = JSON.stringify(obj, null, 2);
    manualJsonDirty = false;
  }

  function renderDynamicForm(tool) {
    dynamicFieldsBox.replaceChildren();
    dynamicFieldBindings = [];
    manualJsonDirty = false;
    const schema = tool?.inputSchema || {};
    const props = schema.properties && typeof schema.properties === "object" ? schema.properties : {};
    const requiredSet = new Set(Array.isArray(schema.required) ? schema.required : []);
    const entries = Object.entries(props);

    if (!entries.length) {
      dynamicFieldsBox.append(el("p", "该功能无需填写额外条件，直接点击下方按钮即可查询。", { class: "hint field-full" }));
      mcpControls.arguments.value = "{}";
      return;
    }

    for (const [key, prop] of entries) {
      const propSchema = prop || {};
      const isReq = requiredSet.has(key);
      const labelText = friendlyFieldLabel(key, propSchema) + (isReq ? " *" : "");
      const types = Array.isArray(propSchema.type) ? propSchema.type : [propSchema.type || "string"];
      const primaryType = types.find(t => t !== "null") || "string";
      const wrap = el("label", null, { class: `field${["object", "array"].includes(primaryType) ? " field-full" : ""}` });
      wrap.append(el("span", labelText));

      let reader;
      if (Array.isArray(propSchema.enum) && propSchema.enum.length) {
        const sel = el("select");
        if (!isReq) sel.append(new Option("不指定", ""));
        for (const v of propSchema.enum) {
          sel.append(new Option(ENUM_LABELS[String(v)] || String(v), String(v)));
        }
        if (propSchema.default != null) sel.value = String(propSchema.default);
        sel.addEventListener("change", syncDynamicArgsToJson);
        wrap.append(sel);
        reader = () => {
          if (!sel.value) return undefined;
          return primaryType === "integer" || primaryType === "number" ? Number(sel.value) : sel.value;
        };
      } else if (primaryType === "boolean") {
        const checkWrap = el("label", null, { class: "check field-full" });
        const box = el("input", null, { type: "checkbox" });
        if (propSchema.default === true) box.checked = true;
        box.addEventListener("change", syncDynamicArgsToJson);
        checkWrap.append(box, document.createTextNode(` ${labelText}`));
        dynamicFieldsBox.append(checkWrap);
        dynamicFieldBindings.push({ key, read: () => box.checked });
        continue;
      } else if (primaryType === "integer" || primaryType === "number") {
        const input = el("input", null, {
          type: "number",
          step: primaryType === "integer" ? "1" : "any",
          placeholder: propSchema.description || "请输入数字",
        });
        if (propSchema.default != null) input.value = String(propSchema.default);
        input.addEventListener("input", syncDynamicArgsToJson);
        wrap.append(input);
        reader = () => (input.value.trim() === "" ? undefined : Number(input.value));
      } else if (primaryType === "array" || primaryType === "object") {
        const area = el("textarea", null, {
          rows: "2",
          placeholder: primaryType === "array"
            ? "多个值可用逗号分隔（或填写 JSON 数组）"
            : "可选：填写 JSON 对象，留空则不传",
        });
        if (propSchema.default != null) area.value = JSON.stringify(propSchema.default);
        area.addEventListener("input", syncDynamicArgsToJson);
        wrap.append(area);
        reader = () => {
          const raw = area.value.trim();
          if (!raw) return undefined;
          try {
            return JSON.parse(raw);
          } catch {
            return primaryType === "array"
              ? raw.split(/[,，\n]+/).map(s => s.trim()).filter(Boolean)
              : raw;
          }
        };
      } else {
        const input = el("input", null, {
          type: "text",
          placeholder: propSchema.description || `请输入${friendlyFieldLabel(key, propSchema)}`,
        });
        if (propSchema.default != null) {
          input.value = String(propSchema.default);
        } else if (current?.topic && ["keyword", "keywords", "query", "q"].includes(key.toLowerCase())) {
          input.value = current.topic;
        }
        input.addEventListener("input", syncDynamicArgsToJson);
        wrap.append(input);
        reader = () => (input.value.trim() === "" ? undefined : input.value.trim());
      }

      if (propSchema.description && /[\u4e00-\u9fff]/.test(propSchema.description)) {
        wrap.append(el("small", propSchema.description, { class: "field-help" }));
      }
      dynamicFieldsBox.append(wrap);
      dynamicFieldBindings.push({ key, read: reader });
    }
    syncDynamicArgsToJson();
  }

  function showToolParameters() {
    const tool = tools.find(item => item.name === mcpControls.tool.value);
    const description = $("[data-tool-description]", mcpForm);
    description.textContent = tool ? friendlyToolDescription(tool) : "";
    description.hidden = !description.textContent;
    toolConfig.hidden = !tool;
    $("[data-tool-schema]", toolConfig).textContent = tool ? JSON.stringify(tool.inputSchema, null, 2) : "";
    mcpControls.arguments.disabled = !tool;
    callMcp.disabled = !tool;
    if (tool) renderDynamicForm(tool);
    else {
      dynamicFieldsBox.replaceChildren();
      mcpControls.arguments.value = "{}";
    }
  }

  function setTools(items) {
    tools = items;
    options(
      mcpControls.tool,
      items.map(item => {
        const cn = friendlyToolName(item.name, item.description);
        const label = cn === item.name ? item.name : `${cn}（${item.name}）`;
        return [item.name, label];
      }),
      items.length ? "请选择要使用的查询功能" : "请先选择数据源连接",
    );
    mcpControls.tool.value = "";
    mcpControls.tool.disabled = !items.length;
    showToolParameters();
  }

  async function fetchToolsForSelectedConnection() {
    const id = mcpControls.connection_id.value;
    if (!id) throw new Error("请先选择已启用的数据源连接");
    const request = ++toolSequence;
    setTools([]);
    const result = await api(`/api/settings/mcp/${id}/test`, "POST");
    if (request !== toolSequence) return;
    setTools(result.tools);
    return result.tools.length ? `已加载 ${result.tools.length} 项可用功能` : "该连接暂无可用功能";
  }

  mcpControls.tool.addEventListener("change", showToolParameters);
  mcpControls.connection_id.addEventListener("change", () => {
    ++toolSequence;
    readTools.disabled = !mcpControls.connection_id.value;
    setTools([]);
    status(mcpForm);
    if (mcpControls.connection_id.value) {
      void busy(mcpForm, readTools, fetchToolsForSelectedConnection);
    }
  });
  readTools.addEventListener("click", () => void busy(mcpForm, readTools, fetchToolsForSelectedConnection));

  function selectStage(key) {
    stages.forEach(node => { node.hidden = node.dataset.stage !== key; });
    stageButtons.forEach(node => {
      const active = node.dataset.stageTarget === key;
      node.classList.toggle("is-active", active);
      node.setAttribute("aria-pressed", String(active));
    });
  }
  stageButtons.forEach(node => node.addEventListener("click", () => selectStage(node.dataset.stageTarget)));

  function setProjectForm(open) {
    projectForm.hidden = !open;
    newProject.setAttribute("aria-expanded", String(open));
    status(projectForm);
    if (open) projectForm.elements.topic.focus();
  }
  newProject.addEventListener("click", () => setProjectForm(projectForm.hidden));
  $("[data-cancel-project]", panel).addEventListener("click", () => {
    setProjectForm(false);
    newProject.focus();
  });

  function renderProjects() {
    projectList.replaceChildren(...projects.map(item => {
      const active = current?.id === item.id;
      const node = button("", () => {
        void show(item.id, true).catch(error => {
          notice.textContent = error.message;
          notice.hidden = false;
        });
      }, active ? "selection-project-item is-active" : "selection-project-item");
      node.setAttribute("aria-pressed", String(active));
      node.title = item.topic;
      const metaText = item.has_report
        ? `${timestamp(item.created_at)} · 已有报告`
        : timestamp(item.created_at);
      node.append(el("strong", item.topic), el("span", metaText));
      return node;
    }));
    if (!projects.length) projectList.append(empty("暂无研究项目"));
  }

  async function loadList() {
    const [rows, connections] = await Promise.all([api(`/api/research?kind=${kind}`), api("/api/settings/mcp")]);
    projects = rows;
    const id = mcpControls.connection_id.value;
    const active = connections.filter(connection => connection.enabled);
    options(mcpControls.connection_id, active.map(connection => [connection.id, connection.name]),
      active.length ? "请选择连接" : "暂无已启用的连接");
    readTools.disabled = !mcpControls.connection_id.value;
    if (mcpControls.connection_id.value !== id) {
      ++toolSequence;
      setTools([]);
    }
    renderProjects();
  }

  async function waitForTask(researchId, ack, statusRegion) {
    let latest = ack;
    const isPending = res => res?.has_task && !res?.can_approve && !res?.error
      && !["finished", "cancelled"].includes(res?.state);
    for (let attempt = 1; isPending(latest) && attempt <= 25; attempt++) {
      status(statusRegion, `正在采集数据，请稍候（已等待 ${attempt * 3} 秒）…`);
      await new Promise(resolve => setTimeout(resolve, 3000));
      latest = await api(`/api/research/${researchId}/sources/${latest.id}/refresh`, "POST");
    }
    const failed = latest?.error && latest.error.code !== "cap_exceeded";
    const taskFailed = latest?.completion?.kind === "failed" || latest?.state === "cancelled";
    if (failed || taskFailed) {
      if (latest?.id) {
        await api(`/api/research/${researchId}/sources/${latest.id}`, "DELETE").catch(() => {});
      }
      if (current?.id === researchId) await show(researchId);
      const reason = latest?.error?.message
        || latest?.error?.code
        || "上游平台采集节点临时波动（未产生费用），可直接重试一次；如勾选了「详情与评论」，建议先取消勾选只查列表，或改选抖音";
      throw new Error(`查询失败：${reason}`);
    }
    if (current?.id === researchId) await show(researchId);
    if (latest?.can_approve) {
      return "当前查询数据量较大，请在下方卡片中点击「继续查询」确认后开始采集。";
    }
    if (isPending(latest)) {
      return "采集耗时较长，仍在后台进行中，稍后可点击下方「查看进度和结果」刷新。";
    }
    return latest?.cached
      ? "相同条件的查询结果已在下方（如需重查可先点该卡片右上角「移除」）。"
      : "查询完成，数据已展示在下方。";
  }
  function renderSavedReport(result, topic) {
    if (!result?.report) {
      reportOut.replaceChildren();
      generate.textContent = "生成报告";
      return;
    }
    generate.textContent = "重新生成报告";
    const distribution = result.distribution || [];
    const rows = distribution.map(row => [row.group, row.label, `${row.count}/${row.sample}`, pct(row.share), row.refs.join("、")]);
    const exportText = result.report + (rows.length
      ? "\n\n## 样本主题统计\n" + rows.map(row => `- ${row.join(" · ")}`).join("\n") : "");
    const nodes = [];
    if (result.updated_at) {
      nodes.push(el("p", `已保存报告 · 生成时间 ${timestamp(result.updated_at)}`, { class: "meta" }));
    }
    nodes.push(output(result.report), button("导出报告", () => download(`${topic}.md`, exportText)));
    if (rows.length) nodes.push(table(["维度", "主题", "覆盖样本", "占样本比", "依据"], rows));
    reportOut.replaceChildren(...nodes);
  }

  async function show(id, focusHeading = false) {
    const turn = ++sequence;
    const research = await api(`/api/research/${id}`);
    if (turn !== sequence) return;
    if (current?.id !== research.id) {
      selectStage("data");
    }
    current = research;
    renderSavedReport(research.report, research.topic);
    notice.hidden = true;
    workspace.hidden = false;
    welcome.hidden = true;
    projectHeading.textContent = current.topic;
    renderProjects();
    if (focusHeading) {
      projectHeading.focus({ preventScroll: true });
      projectHeading.scrollIntoView({ block: "nearest" });
    }
    sourceList.replaceChildren();
    if (!research.tasks.length) sourceList.append(empty("尚未添加数据来源。"));
    if (kind === "market") {
      const hasMonthly = research.sources.some(s => s.kind === "monthly" && s.data?.points?.length);
      const comparePlatforms = new Set(
        research.sources
          .filter(s => (s.kind === "monthly" && s.data?.points?.length) || (s.kind === "social" && s.data?.months?.length))
          .map(s => s.platform),
      );
      if (hasMonthly || comparePlatforms.size >= 2) {
        const compare = research.sources.flatMap(source => {
          const scope = source.input.filters?.[0]?.value || source.input.query || "";
          if (source.kind === "monthly") return source.data.points.map(row =>
            [row.month, platform(source.platform), scope, fmt(row.units), pct(row.units_mom), "—", "—", source.ref]);
          if (source.kind === "social") return source.data.months.map(row =>
            [row.month, platform(source.platform), scope, "—", "—", fmt(row.posts), pct(row.posts_mom), source.ref]);
          return [];
        }).sort((a, b) => b[0].localeCompare(a[0]));
        if (compare.length) {
          const card = el("article", null, { class: "selection-table-card" });
          const head = el("div", null, { class: "selection-table-toolbar" });
          head.append(el("h3", comparePlatforms.size >= 2 ? "跨平台月度对比" : "月度销量对比"));
          const hideBtn = button("隐藏", () => card.remove(), "ghost-button");
          head.append(hideBtn);
          card.append(head, table(
            ["月份", "平台", "范围", "销量", "销量环比", "样本帖子", "样本环比", "来源"], compare,
          ));
          sourceList.append(card);
        }
      }
    }
    for (const [index, task] of research.tasks.entries()) {
      const source = research.sources[index];
      const card = el("article", null, { class: "selection-table-card" });
      const heading = el("div", null, { class: "selection-table-toolbar" });
      const title = source.kind === "mcp"
        ? `${source.source.name} · ${friendlyToolName(source.source.tool)}`
        : `${platform(task.platform)} · ${labels[task.kind]}`;
      heading.append(el("h3", `${title} · ${source.ref}`));
      const removeSource = button("移除", () => {
        if (!window.confirm(`确定从当前研究项目移除「${title}」吗？`)) return;
        void busy(actions, removeSource, async () => {
          await api(`/api/research/${research.id}/sources/${task.id}`, "DELETE");
          await show(research.id);
        });
      }, "ghost-button mcp-delete-button");
      heading.append(removeSource);
      card.append(heading);
      const meta = [phase[task.state], source.meta?.data_through && `数据截至 ${source.meta.data_through}`,
        task.task_ref && `任务 ${task.task_ref}`, source.completion?.kind && `结果 ${source.completion.kind}`,
        source.result_truncated && "结果分页未全部读取"];
      const visibleMeta = meta.filter(Boolean);
      if (visibleMeta.length) card.append(el("p", visibleMeta.join(" · "), { class: "meta" }));
      if (source.error) {
        if (source.error.code === "cap_exceeded") {
          card.append(el("p", "当前查询数据量较大，采集耗时可能较长，是否继续查询？", { class: "hint" }));
        } else {
          const errMsg = source.error.message || source.error.code || "取数失败";
          card.append(el("p", errMsg, { class: "error-text" }));
        }
      }
      const hasData = showData(card, source, task, query);
      if (!hasData && !source.error && !["queued", "running", "awaiting_approval"].includes(task.state)) {
        if (source.kind === "mcp") card.append(empty("工具未返回可展示的文本或结构化数据。"));
        else card.append(empty(task.has_result ? "这个范围暂无可展示数据。" : "提交结果待确认，可复用原查询。"));
      }
      const actions = el("div", null, { class: "form-actions" });
      const note = el("span", null, { class: "status" });
      const base = `/api/research/${research.id}/sources/${task.id}`;
      if (task.can_approve) {
        if (!source.error) {
          card.append(el("p", "当前查询数据量较大，采集耗时可能较长，是否继续查询？", { class: "hint" }));
        }
        const approve = button("继续查询", () => void busy(actions, approve, async () => {
          const ack = await api(`${base}/approve`, "POST");
          return await waitForTask(research.id, ack, actions);
        }), "primary-button");
        actions.append(approve);
      } else if (task.has_task && (!hasData || !["finished", "cancelled"].includes(task.state))) {
        const refresh = button("查看进度和结果", () => void busy(actions, refresh, async () => {
          await api(`${base}/refresh`, "POST");
          await show(research.id);
        }));
        actions.append(refresh);
      }
      if (task.has_result) {
        actions.append(el("a", "原始数据", { href: `${base}/raw`, target: "_blank", rel: "noopener" }));
      }
      actions.append(note);
      card.append(actions);
      sourceList.append(card);
    }
  }

  submit(projectForm, async form => {
    const item = await api("/api/research", "POST", { kind, topic: fields(form).topic });
    await loadList();
    form.reset();
    setProjectForm(false);
    await show(item.id, true);
  });
  const lookupCategoryBtn = $("[data-lookup-category]", query);
  lookupCategoryBtn?.addEventListener("click", () => {
    if (!current) return;
    const id = current.id;
    const values = fields(query);
    void busy(query, lookupCategoryBtn, async () => {
      const ack = await api(`/api/research/${id}/sources`, "POST", {
        kind: "categories",
        platform: values.platform,
        keyword: current.topic,
        field: values.field || "category_l3",
      });
      await waitForTask(id, ack, query);
      return "已查出候选类目，请在下方表格中点击「选用此类目」自动填入。";
    });
  });
  submit(query, async form => {
    if (!current) return;
    const id = current.id;
    const values = fields(form);
    const data = { kind: values.kind, platform: values.platform, keyword: current.topic };
    for (const field of ["field", "scope", "start", "end", "product_id", "page"]) {
      if (form.elements[field] && !form.elements[field].closest("[hidden]") && values[field]) {
        data[field] = field === "page" ? Number(values[field]) : values[field];
      }
    }
    const ack = await api(`/api/research/${id}/sources`, "POST", data);
    return await waitForTask(id, ack, form);
  });
  submit(mcpForm, async form => {
    if (!current) return;
    const id = current.id;
    const values = fields(form);
    if (!manualJsonDirty) syncDynamicArgsToJson();
    await api(`/api/research/${id}/sources/mcp`, "POST", {
      connection_id: Number(values.connection_id), tool: values.tool,
      arguments: jsonObject(mcpControls.arguments.value.trim(), "查询参数"),
    });
    if (current?.id === id) await show(id);
    return "已添加为研究资料";
  });
  const generate = $(".generate-research", panel);
  generate.addEventListener("click", () => void busy(generate.parentElement, generate, async () => {
    if (!current) return;
    const item = current;
    const result = await api(`/api/research/${item.id}/report`, "POST");
    if (current?.id !== item.id) return;
    current.report = result;
    renderSavedReport(result, item.topic);
    await loadList();
    return "报告已生成并自动保存";
  }));
  return loadList;
}
