const pptxgen = require("pptxgenjs");
const P = new pptxgen();
P.layout = "LAYOUT_WIDE"; // 13.33 x 7.5
P.author = "NLP_RAG";
P.title = "检索台 · 项目答辩";

// ---- palette (medical teal + amber accent) ----
const INK = "0B3B38", INK2 = "10453F";
const BG = "FFFFFF", SOFT = "F2F7F6", PANEL = "EAF3F1";
const TXT = "20302E", MUT = "5E7370", LINE = "D7E2E0";
const PALE = "CFE5E1", TEAL = "0F766E", TEAL2 = "3D968D", TEAL3 = "7FBDB4", TEAL4 = "B9DDD7";
const ACC = "D9772B", ACCSOFT = "F7E8DA";
const FONT = "Microsoft YaHei";
const W = 13.33, H = 7.5, M = 0.6;

const shadow = () => ({ type: "outer", color: "0B3B38", blur: 7, offset: 2, angle: 90, opacity: 0.14 });
const bu = () => ({ code: "2022", indent: 12 });

// ---- helpers ----
function footer(s, n) {
  s.addText(`${n} / 20`, { x: W - 1.3, y: H - 0.42, w: 0.8, h: 0.3, align: "right", fontSize: 12, color: MUT, fontFace: FONT });
  s.addText("检索台 · 基于传统 NLP 与混合检索的文档问答系统", { x: M, y: H - 0.42, w: 6.5, h: 0.3, fontSize: 12, color: MUT, fontFace: FONT });
}
function header(s, sec, title, sub) {
  s.addText(sec, { x: M, y: 0.34, w: 4, h: 0.3, fontSize: 13, bold: true, color: ACC, charSpacing: 3, fontFace: FONT });
  s.addText(title, { x: M, y: 0.62, w: W - 2 * M, h: 0.66, fontSize: 27, bold: true, color: TXT, fontFace: FONT, margin: 0 });
  if (sub) s.addText(sub, { x: M, y: 1.28, w: W - 2 * M, h: 0.34, fontSize: 13, color: MUT, fontFace: FONT, margin: 0 });
}
function chip(s, x, y, w, h, text, opt = {}) {
  s.addShape(P.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: h / 2,
    fill: { color: opt.fill || INK2 }, line: { color: opt.line || TEAL3, width: 1 } });
  s.addText(text, { x, y, w, h, align: "center", valign: "middle", fontSize: opt.fs || 12.5,
    bold: opt.bold || false, color: opt.color || PALE, fontFace: FONT, margin: 0 });
}
function source(s, t, y) {
  s.addText("Source: " + t, { x: M, y: y || (H - 0.78), w: W - 1.4, h: 0.3, fontSize: 12, italic: true, color: MUT, fontFace: FONT, margin: 0 });
}
function stat(s, x, y, w, value, label, sub, hl) {
  s.addText(value, { x, y, w, h: 0.8, fontSize: 40, bold: true, color: hl ? ACC : TEAL, fontFace: "Arial", align: "left", margin: 0 });
  s.addText(label, { x, y: y + 0.84, w, h: 0.34, fontSize: 14, bold: true, color: TXT, fontFace: FONT, margin: 0 });
  s.addText(sub, { x, y: y + 1.2, w, h: 0.62, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
}
function arrowLine(s, x, y, w, h, flip = {}, color) {
  s.addShape(P.shapes.LINE, { x, y, w, h, flipH: !!flip.h, flipV: !!flip.v,
    line: { color: color || TEAL2, width: 2, endArrowType: "triangle" } });
}
const chartBase = {
  chartArea: { fill: { color: BG } },
  catAxisLabelColor: MUT, catAxisLabelFontSize: 12, catAxisLabelFontFace: FONT,
  valAxisLabelColor: MUT, valAxisLabelFontSize: 12, valAxisLabelFontFace: FONT,
  valGridLine: { color: LINE, size: 0.5 }, catGridLine: { style: "none" },
  showValue: true, dataLabelColor: TXT, dataLabelFontSize: 12, dataLabelFontFace: FONT,
  showLegend: false,
};

// ================= S1 cover =================
{
  const s = P.addSlide(); s.background = { color: INK };
  s.addText("项目答辩 · PROJECT DEFENSE · 2026", { x: M, y: 1.05, w: 9, h: 0.35, fontSize: 13, bold: true, color: TEAL3, charSpacing: 4, fontFace: FONT });
  s.addText("检索台", { x: M, y: 1.5, w: 10, h: 1.35, fontSize: 56, bold: true, color: BG, fontFace: FONT, margin: 0 });
  s.addText("基于传统 NLP 与混合检索的可溯源文档问答系统", { x: M, y: 2.95, w: 11.5, h: 0.6, fontSize: 20, color: PALE, fontFace: FONT, margin: 0 });
  s.addText("BM25 + 向量双路召回 · RRF 融合 · 规则重排 · MMR 证据选择 · 大模型受约束生成", { x: M, y: 3.6, w: 11.5, h: 0.4, fontSize: 14, color: TEAL3, fontFace: FONT, margin: 0 });
  const tags = ["FastAPI", "PostgreSQL + pgvector", "Vue 3", "MinIO", "jieba / BM25", "RAGAS 评测"];
  let cx = M;
  tags.forEach(t => { const w = 0.42 + t.length * 0.13; chip(s, cx, 4.55, w, 0.5, t, { fill: INK2 }); cx += w + 0.22; });
  s.addShape(P.shapes.RECTANGLE, { x: M, y: 5.62, w: 2.2, h: 0.02, fill: { color: TEAL3 }, line: { color: TEAL3, width: 0.5 } });
  s.addText("每条结论可溯源到原文引用，证据不足时明确拒答。", { x: M, y: 5.8, w: 9.5, h: 0.45, fontSize: 14, italic: true, color: ACC === "x" ? ACC : "F3C79A", fontFace: FONT });
  s.addText("答辩人：____________      指导教师：____________      2026 年 12 月", { x: M, y: 6.6, w: 12.1, h: 0.4, fontSize: 13, color: PALE, fontFace: FONT });
  s.addNotes("开场 30 秒：本系统是“检索台”——在传统 NLP（jieba/BM25）之上叠加向量检索与大模型生成的文档问答系统，卖点是引用可溯源与证据不足即拒答。");
}

// ================= S2 contents =================
{
  const s = P.addSlide(); s.background = { color: BG };
  s.addText("目录 / CONTENTS", { x: M, y: 0.5, w: 5, h: 0.4, fontSize: 13, bold: true, color: ACC, charSpacing: 3, fontFace: FONT });
  s.addText("汇报框架", { x: M, y: 0.86, w: 8, h: 0.8, fontSize: 27, bold: true, color: TXT, fontFace: FONT });
  const items = [
    ["01", "背景与目标", "医疗问答的幻觉 / 溯源 / 权限三大痛点，四项设计纪律"],
    ["02", "系统设计", "总体架构、文档入库流水线、混合检索与生成链路、技术栈与工程规模"],
    ["03", "评测体系", "借鉴学位论文评测方法，六轨全量评测与数据集构成"],
    ["04", "数据分析", "检索、漏斗归因、消融、五维评分、RAGAS、盲评、选择题、性能——8 组可视化"],
    ["05", "结论与展望", "量化结论、已验证的改进路径与后续工作"],
  ];
  let y = 1.95;
  items.forEach(it => {
    s.addText(it[0], { x: M, y, w: 1.0, h: 0.75, fontSize: 26, bold: true, color: TEAL3, fontFace: "Arial", margin: 0, valign: "middle" });
    s.addText(it[1], { x: 1.75, y: y + 0.02, w: 4.2, h: 0.4, fontSize: 15, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(it[2], { x: 1.75, y: y + 0.42, w: 10.2, h: 0.32, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.04;
    if (it[0] !== "05") s.addShape(P.shapes.LINE, { x: 1.75, y, w: W - 1.75 - M, h: 0, line: { color: LINE, width: 1 } });
  });
  footer(s, 2);
  s.addNotes("五个部分，重心在第三、四部分——评测体系与数据。");
}

// ================= S3 background =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "01 · 背景与目标", "为什么做：医疗文档问答的三大痛点", null);
  const pains = [
    ["幻觉不可接受", "通用大模型在医疗场景“一本正经地答错”，编造答案的风险远大于拒答"],
    ["答案无法核验", "回答与原文脱钩，用户无从核对依据，引用只能“看着像”"],
    ["知识有边界", "个人 / 组织文档不能混用，检索结果必须按用户可见范围实时过滤"],
  ];
  let y = 1.75;
  pains.forEach((p, i) => {
    s.addText(`0${i + 1}`, { x: M, y, w: 0.9, h: 0.6, fontSize: 24, bold: true, color: ACC, fontFace: FONT, margin: 0 });
    s.addText(p[0], { x: 1.55, y, w: 5.2, h: 0.4, fontSize: 15, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(p[1], { x: 1.55, y: y + 0.42, w: 5.4, h: 0.75, fontSize: 13, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.32;
    if (i < 2) s.addShape(P.shapes.LINE, { x: 1.55, y: y - 0.26, w: 5.4, h: 0, line: { color: LINE, width: 1 } });
  });
  s.addShape(P.shapes.RECTANGLE, { x: 7.55, y: 1.62, w: W - 7.55 - M, h: 5.06, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("四项设计纪律", { x: 7.95, y: 1.95, w: 4.5, h: 0.45, fontSize: 15, bold: true, color: TEAL, fontFace: FONT });
  const rules = [
    ["可溯源", "每条结论带 [S1] 引用标记，点击定位原文证据块"],
    ["可拒答", "证据不足返回结构化拒答，不编造答案"],
    ["可管控", "归属（个人/组织）× 可见性（公开/私有）双维权限"],
    ["可度量", "六轨量化评测 + 全链路审计落库，seed=42 可复现"],
  ];
  let ry = 2.55;
  rules.forEach(r => {
    s.addText(r[0], { x: 7.95, y: ry, w: 1.2, h: 0.38, fontSize: 14, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(r[1], { x: 9.2, y: ry + 0.02, w: 3.4, h: 0.85, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    ry += 1.0;
    if (r[0] !== "可度量") s.addShape(P.shapes.LINE, { x: 7.95, y: ry - 0.28, w: 4.65, h: 0, line: { color: LINE, width: 1 } });
  });
  footer(s, 3);
  s.addNotes("痛点→纪律一一对应：幻觉对应拒答纪律，核验对应引用溯源，边界对应权限模型，可复现对应评测体系。");
}

// ================= S4 headline results =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "01 · 背景与目标", "成果一页看：本次全量评测的关键数字", null);
  stat(s, M, 1.85, 2.9, "0.965", "库内检索 Recall@1", "华佗百科库，n=200；命中即排第一");
  stat(s, 3.9, 1.85, 2.9, "0.94", "端到端回答正确分", "LLM 裁判二元分，n=50", true);
  stat(s, 7.15, 1.85, 2.9, "1.000", "RAGAS context_recall", "参考要点在证据集中全命中");
  stat(s, 10.2, 1.85, 2.7, "0.21s", "检索接口平均延迟", "热缓存，成功率 100%");
  s.addShape(P.shapes.RECTANGLE, { x: M, y: 4.15, w: W - 2 * M, h: 1.9, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("系统规模", { x: 0.95, y: 4.4, w: 3, h: 0.35, fontSize: 14, bold: true, color: TEAL, fontFace: FONT });
  const sc = [["78", "后端 Python 模块"], ["~9,000", "后端代码行"], ["3,900+", "前端 Vue 代码行"], ["12", "API 路由模块"], ["6", "评测轨道"], ["11,474", "入库向量 chunks"], ["25+", "回归测试用例"]];
  let x = 0.95;
  sc.forEach(c => {
    s.addText(c[0], { x, y: 4.88, w: 1.72, h: 0.55, fontSize: 22, bold: true, color: TXT, fontFace: "Arial", margin: 0 });
    s.addText(c[1], { x, y: 5.5, w: 1.7, h: 0.4, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
    x += 1.74;
  });
  source(s, "docs/医疗问答系统评测报告_20261111.md（2026-11-11 全量评测，seed=42）");
  footer(s, 4);
  s.addNotes("先给结论级数字，后面逐轨展开；所有数字只来自 11 月 11 日这一轮完整评测，固定种子可复现。");
}

// ================= S5 architecture =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "02 · 系统设计", "总体架构：前后端分离 + 异步索引 Worker", null);
  const box = (x, y, w, h, t, d, fill, color, lineC) => {
    s.addShape(P.shapes.RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: lineC || fill, width: 1 }, shadow: shadow() });
    s.addText(t, { x: x + 0.18, y: y + 0.12, w: w - 0.36, h: 0.4, fontSize: 14, bold: true, color, fontFace: FONT, margin: 0 });
    s.addText(d, { x: x + 0.18, y: y + 0.54, w: w - 0.36, h: h - 0.66, fontSize: 12, color: fill === TEAL ? "C9E7E2" : MUT, fontFace: FONT, margin: 0 });
  };
  box(0.6, 1.8, 2.55, 1.5, "Vue 3 前端", "ZCode 式任务侧栏 · SSE 流式渲染 · 引用点击溯源 · 评测看板", BG, TXT, LINE);
  box(4.15, 1.8, 2.9, 1.5, "FastAPI 应用", "/api/v1 路由 · JWT 认证 · 权限过滤 · 问答编排 · 审计落库", TEAL, BG);
  box(4.15, 4.05, 2.9, 1.5, "后台 Worker", "解析/分词/切块 · 批量向量化 · 租约恢复 · 快照原子发布", "1B5E58", BG);
  box(8.35, 1.5, 4.35, 1.25, "PostgreSQL + pgvector", "业务数据 + 1024 维向量 · 索引快照与修订号", SOFT, TXT, LINE);
  box(8.35, 2.95, 4.35, 1.1, "MinIO 对象存储", "原始文件 · 内容摘要 · 同名替换 fail-closed(409)", SOFT, TXT, LINE);
  box(8.35, 4.3, 4.35, 1.25, "模型网关", "text-embedding-v4 / qwen3.8-flash · 重试 · token 预算 · Mock 降级", SOFT, TXT, LINE);
  arrowLine(s, 3.15, 2.55, 1.0, 0);
  arrowLine(s, 7.05, 2.15, 1.3, 0);
  arrowLine(s, 7.05, 3.15, 1.3, 0);
  arrowLine(s, 7.05, 4.35, 1.3, 0);
  arrowLine(s, 7.05, 4.8, 1.3, 0);
  arrowLine(s, 5.6, 3.3, 0, 0.75, { v: false });
  arrowLine(s, 7.05, 4.8, 0.6, 0, {});
  s.addText("REST + SSE", { x: 3.05, y: 2.18, w: 1.25, h: 0.3, fontSize: 12, color: MUT, fontFace: FONT, align: "center", margin: 0 });
  s.addText("问答链路：API 同步", { x: 0.6, y: 5.9, w: 3.2, h: 0.3, fontSize: 12.5, bold: true, color: TEAL, fontFace: FONT });
  s.addText("入库链路：Worker 异步", { x: 0.6, y: 6.25, w: 3.2, h: 0.3, fontSize: 12.5, bold: true, color: ACC, fontFace: FONT });
  s.addText("检索服务按快照与修订号装载进程内运行时索引（缓存预算 256MB），主空间机制统一承载文档与索引；历史回答不追溯。", { x: 4.15, y: 6.0, w: 8.55, h: 0.6, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
  footer(s, 5);
  s.addNotes("讲解顺序：左侧用户 → 中间两个进程（API 管问答、Worker 管入库）→ 右侧三个依赖。强调同步问答链路与异步入库链路解耦。");
}

// ================= S6 ingest pipeline =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "02 · 系统设计", "文档入库流水线：上传即受理，重活全部异步", null);
  const steps = [
    ["受理校验", "TXT/MD/DOCX/PDF 格式与大小校验，原文件入 MinIO，任务落库"],
    ["解析清洗", "多格式解析、文本清洗，保留标题层级（title_path）"],
    ["分词切块", "jieba 分词 + 规则分句与切块，生成可溯源证据块"],
    ["批量向量化", "text-embedding-v4 · 1024 维，token 预算与向量缓存"],
    ["快照发布", "修订号原子切换；失败任务租约到期自动恢复"],
  ];
  let x = 0.62;
  steps.forEach((t, i) => {
    s.addShape(P.shapes.CHEVRON, { x, y: 1.95, w: 2.5, h: 1.15, fill: { color: i === 4 ? TEAL : SOFT }, line: { color: i === 4 ? TEAL : LINE, width: 1 } });
    s.addText(`0${i + 1}  ${t[0]}`, { x: x + 0.42, y: 2.12, w: 2.0, h: 0.4, fontSize: 14, bold: true, color: i === 4 ? BG : TXT, fontFace: FONT, margin: 0 });
    s.addText(t[1], { x: x + 0.02, y: 3.4, w: 2.2, h: 1.35, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    x += 2.45;
  });
  s.addShape(P.shapes.RECTANGLE, { x: M, y: 4.95, w: W - 2 * M, h: 1.35, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("工程要点", { x: 0.95, y: 5.15, w: 1.7, h: 0.4, fontSize: 14, bold: true, color: TEAL, fontFace: FONT, margin: 0, valign: "top" });
  s.addText("上传同名替换限定在同一知识库内生效；跨库同名同对象键上传被 409 fail-closed 拒绝（评测中真实踩坑并修复的缺陷，见评测报告 §9.2-7）。", { x: 2.7, y: 5.18, w: 9.7, h: 0.85, fontSize: 13, color: TXT, fontFace: FONT, margin: 0, valign: "top" });
  footer(s, 6);
  s.addNotes("亮点：入库重活不阻塞请求；快照原子发布保证问答端读到的索引永远一致；跨库同名互删缺陷由评测暴露、已修复并有回归测试。");
}

// ================= S7 retrieval pipeline =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "02 · 系统设计", "核心链路：混合检索 + 受约束生成 + 引用校验", null);
  const steps = [
    ["权限过滤", "按归属×可见性圈定候选范围"],
    ["双路召回", "BM25 Top50 ∥ 向量 Top50"],
    ["RRF 融合", "99 候选（排名倒数融合）"],
    ["规则重排", "标题路径词 ×2 · Top30"],
    ["MMR 选择", "相关×多样 ≤6 证据块"],
    ["受约束生成", "qwen3.8-flash 仅依证据作答"],
  ];
  let x = 0.62;
  steps.forEach((t, i) => {
    s.addShape(P.shapes.CHEVRON, { x, y: 1.9, w: 2.14, h: 1.1, fill: { color: i === 1 ? TEAL : SOFT }, line: { color: i === 1 ? TEAL : LINE, width: 1 } });
    s.addText(t[0], { x: x + 0.4, y: 2.02, w: 1.75, h: 0.38, fontSize: 13.5, bold: true, color: i === 1 ? BG : TXT, fontFace: FONT, margin: 0 });
    s.addText(t[1], { x: x + 0.4, y: 2.42, w: 1.78, h: 0.52, fontSize: 12, color: i === 1 ? PALE : MUT, fontFace: FONT, margin: 0 });
    s.addText(`0${i + 1}`, { x: x + 0.05, y: 3.1, w: 0.8, h: 0.3, fontSize: 12, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
    x += 2.08;
  });
  // decision + outcomes
  s.addShape(P.shapes.RECTANGLE, { x: 4.3, y: 3.75, w: 4.7, h: 0.85, fill: { color: BG }, line: { color: TEAL, width: 1.5 }, shadow: shadow() });
  s.addText("引用校验：回答主张 ↔ 证据块比对", { x: 4.3, y: 3.95, w: 4.7, h: 0.45, fontSize: 14, bold: true, color: TEAL, fontFace: FONT, align: "center", margin: 0 });
  arrowLine(s, 6.65, 3.0, 0, 0.75);
  s.addShape(P.shapes.RECTANGLE, { x: 3.05, y: 4.95, w: 4.4, h: 1.05, fill: { color: SOFT }, line: { color: TEAL3, width: 1 } });
  s.addText("证据充足 → 回答 + [S1] 引用", { x: 3.25, y: 5.12, w: 4, h: 0.35, fontSize: 13.5, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
  s.addText("流式 SSE / 整段两种模式 · 引用可点击定位原文 · 审计落库", { x: 3.25, y: 5.5, w: 4.05, h: 0.45, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
  s.addShape(P.shapes.RECTANGLE, { x: 7.75, y: 4.95, w: 4.4, h: 1.05, fill: { color: ACCSOFT }, line: { color: ACC, width: 1 } });
  s.addText("证据不足 → 结构化拒答", { x: 7.95, y: 5.12, w: 4, h: 0.35, fontSize: 13.5, bold: true, color: ACC, fontFace: FONT, margin: 0 });
  s.addText("明确告知“证据不足，已拒绝回答”，不编造；多轮追问携带上下文", { x: 7.95, y: 5.5, w: 4.05, h: 0.45, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
  arrowLine(s, 5.6, 4.6, 0, 0.35);
  arrowLine(s, 9.1, 4.6, 0, 0.35);
  footer(s, 7);
  s.addNotes("词法+语义双路互补（BM25 管关键词精确匹配，向量管同义改写）；RRF→重排→MMR 逐级收窄；拒答分支是本系统区别于普通 Chat 的核心。");
}

// ================= S8 stack & engineering =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "02 · 系统设计", "技术栈与工程质量保障", null);
  const rows = [
    ["后端", "Python 3.12 · FastAPI · Uvicorn · Pydantic · SQLAlchemy 2"],
    ["数据与向量", "PostgreSQL 17 + pgvector · 1024 维 · 快照修订号"],
    ["对象存储", "MinIO（S3 兼容）· 对象屏障 · 软删与保留期清理"],
    ["传统 NLP", "jieba 分词 · TF-IDF · BM25 · 规则分句切块 · RRF · MMR"],
    ["模型接入", "OpenAI 兼容协议（百炼）· text-embedding-v4 · qwen3.8-flash · Mock 网关"],
    ["前端", "Vue 3 · Vue Router · Vite · Marked + DOMPurify · SSE"],
    ["质量", "pytest 离线回归（内存 SQLite + mock）· Node 测试 · Ruff · uv 锁依赖"],
  ];
  let y = 1.7;
  rows.forEach((r, i) => {
    if (i % 2 === 0) s.addShape(P.shapes.RECTANGLE, { x: 0.6, y: y - 0.06, w: 7.6, h: 0.62, fill: { color: SOFT }, line: { type: "none" } });
    s.addText(r[0], { x: 0.85, y, w: 1.55, h: 0.4, fontSize: 13, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
    s.addText(r[1], { x: 2.5, y, w: 5.6, h: 0.4, fontSize: 12.5, color: TXT, fontFace: FONT, margin: 0 });
    y += 0.68;
  });
  s.addShape(P.shapes.RECTANGLE, { x: 8.6, y: 1.7, w: W - 8.6 - M, h: 4.75, fill: { color: TEAL }, line: { type: "none" }, shadow: shadow() });
  s.addText("质量检查全通过", { x: 8.95, y: 2.0, w: 3.8, h: 0.4, fontSize: 14, bold: true, color: PALE, fontFace: FONT });
  s.addText("25", { x: 8.95, y: 2.55, w: 2.2, h: 0.85, fontSize: 44, bold: true, color: BG, fontFace: "Arial", margin: 0 });
  s.addText("后端回归用例覆盖认证、权限、任务重试、快照发布与评测接口门禁", { x: 8.95, y: 3.75, w: 3.85, h: 0.95, fontSize: 13, color: PALE, fontFace: FONT, margin: 0 });
  s.addText("6", { x: 8.95, y: 4.42, w: 2.2, h: 0.78, fontSize: 38, bold: true, color: "F3C79A", fontFace: "Arial", margin: 0 });
  s.addText("个后端域模块组（api/retrieval/generation/gateways/workers/indexing）分层清晰，接口以 OpenAPI 为准", { x: 8.95, y: 5.6, w: 3.85, h: 0.9, fontSize: 12.5, color: PALE, fontFace: FONT, margin: 0 });
  footer(s, 8);
  s.addNotes("强调不是纯调包：BM25/RRF/MMR/切块是手写传统 NLP 组件，工程侧有离线回归与幂等初始化脚本。");
}

// ================= S9 UI demo =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "02 · 系统设计", "问答工作台：回答带引用，点击即定位原文", null);
  // qa-console 1440x960 = 1.5 ratio
  const iw = 7.35, ih = iw / 1.5;
  s.addShape(P.shapes.RECTANGLE, { x: 0.6, y: 1.62, w: iw + 0.14, h: ih + 0.14, fill: { color: SOFT }, line: { color: LINE, width: 1 } });
  s.addImage({ path: "D:/code/nlp_code/NLP_RAG/docs/images/qa-console.png", x: 0.67, y: 1.69, w: iw, h: ih });
  s.addText("图：文档问答工作台与原文引用（实际运行截图）", { x: 0.67, y: 1.69 + ih + 0.18, w: iw, h: 0.32, fontSize: 12, italic: true, color: MUT, fontFace: FONT, align: "center" });
  const feats = [
    ["流式问答", "SSE 逐 token 输出，侧栏历史会话可续问"],
    ["引用溯源", "[S1] 标记点击弹出证据原文"],
    ["拒答可见", "证据不足展示结构化拒答而非编造"],
    ["文档管理", "归属×可见性、上传进度提示、条件筛选"],
    ["评测看板", "管理端展示六轨最新评测结果"],
  ];
  let y = 1.75;
  feats.forEach(f => {
    s.addShape(P.shapes.OVAL, { x: 8.35, y: y + 0.1, w: 0.14, h: 0.14, fill: { color: ACC }, line: { type: "none" } });
    s.addText(f[0], { x: 8.62, y: y - 0.03, w: 4.0, h: 0.36, fontSize: 13.5, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(f[1], { x: 8.62, y: y + 0.33, w: 4.1, h: 0.36, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
    y += 0.95;
  });
  footer(s, 9);
  s.addNotes("走查 30 秒：提一个医学问题，指出回答里的 [S1] 引用与右侧证据弹层。若演示环境不通则讲截图。");
}

// ================= S10 eval system design =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "03 · 评测体系", "借鉴学位论文评测方法，设计六轨全量评测", "参照王永刚硕士学位论文评测方法，以检索排序指标 + RAGAS 归因替代区分度不足的 BERTScore");
  const tracks = [
    ["ingest", "两库灌入 11,474 chunks，索引完整性核验"],
    ["retrieve", "n=200/源 · P/R/F1@k · MRR · 通道余弦"],
    ["qa", "n=50 · 五维 0–5 裁判分 + 二元正确分 + 金标余弦"],
    ["mcq", "CMMLU 医学 8 科 n=100 · 选项抽取判分"],
    ["preference", "n=50 盲配对 · RAG 全管线 vs 同底座裸模型"],
    ["ragas", "n=20 · faithfulness / relevancy / precision / recall"],
  ];
  tracks.forEach((t, i) => {
    const x = 0.6 + (i % 3) * 4.12, y = 1.95 + Math.floor(i / 3) * 1.28;
    s.addShape(P.shapes.RECTANGLE, { x, y, w: 3.92, h: 1.08, fill: { color: SOFT }, line: { color: LINE, width: 1 } });
    s.addText(t[0], { x: x + 0.2, y: y + 0.1, w: 3.5, h: 0.35, fontSize: 14, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
    s.addText(t[1], { x: x + 0.2, y: y + 0.48, w: 3.55, h: 0.55, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
  });
  s.addChart(P.charts.BAR, [
    { name: "入库 chunks", labels: ["cMedQA 论坛库", "华佗百科库", "CMMLU 题库(条)"], values: [10210, 1264, 1646] },
  ], { ...chartBase, x: 0.6, y: 4.55, w: 5.7, h: 1.95, barDir: "bar", chartColors: [TEAL],
       dataLabelPosition: "outEnd", dataLabelFormatCode: "#,##0", valAxisHidden: true, catAxisLineShow: false });
  s.addText("评测语料规模", { x: 0.6, y: 4.3, w: 3, h: 0.3, fontSize: 13, bold: true, color: TXT, fontFace: FONT });
  const rows = [
    ["华佗百科 test split", "1,000 条答案 → 1,264 chunks"],
    ["cMedQA 论坛问答", "10,000 篇（7,321 金标）→ 10,210 chunks"],
    ["检索三元组 / 题库", "3,999 查询 · 7,449 qrels · 1,646 MCQ"],
    ["复现性", "全部轨道固定 seed=42"],
  ];
  let y = 4.35;
  rows.forEach(r => {
    s.addText(r[0], { x: 6.75, y, w: 2.6, h: 0.4, fontSize: 12.5, bold: true, color: TXT, fontFace: FONT, margin: 0, valign: "top" });
    s.addText(r[1], { x: 9.45, y, w: 3.4, h: 0.4, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0, valign: "top" });
    y += 0.52;
  });
  source(s, "tests/data/medical/results/ · 评测报告 §3");
  footer(s, 10);
  s.addNotes("先讲方法论：采纳论文五维裁判/盲评胜出率/性能指标，改进点是放弃 BERTScore、引入 RAGAS 归因，全部数字固定种子可复现。");
}

// ================= S11 retrieval chart =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "检索效果：百科库近乎满分，论坛库是短板", null);
  s.addChart(P.charts.LINE, [
    { name: "华佗百科库", labels: ["Recall@1", "@3", "@5", "@10"], values: [0.965, 0.965, 0.965, 0.965] },
    { name: "cMedQA 论坛库", labels: ["Recall@1", "@3", "@5", "@10"], values: [0.166, 0.209, 0.259, 0.275] },
  ], { ...chartBase, x: 0.6, y: 1.75, w: 7.1, h: 4.5, chartColors: [TEAL, ACC],
       lineSize: 3, lineSmooth: false, lineDataSymbol: "circle", lineDataSymbolSize: 9,
       valAxisMaxVal: 1, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0", showValue: false,
       showLegend: true, legendPos: "b", legendFontSize: 13, legendColor: MUT });
  s.addText("两库 Recall@k 曲线（证据≤6 口径，n=200/源）", { x: 0.6, y: 1.48, w: 7, h: 0.3, fontSize: 13, bold: true, color: TXT, fontFace: FONT });
  s.addText("同口径对照", { x: 8.1, y: 1.62, w: 4.5, h: 0.35, fontSize: 13, bold: true, color: TEAL, fontFace: FONT });
  const cmp = [
    ["MRR@10", "0.965", "0.313"],
    ["向量通道 Top1 余弦", "0.892", "0.749"],
    ["Recall@1", "0.965", "0.166"],
  ];
  let y = 2.1;
  cmp.forEach((c, i) => {
    if (i % 2 === 0) s.addShape(P.shapes.RECTANGLE, { x: 8.05, y: y - 0.07, w: 4.75, h: 0.92, fill: { color: SOFT }, line: { type: "none" } });
    s.addText(c[0], { x: 8.25, y, w: 2.4, h: 0.35, fontSize: 13, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(`华佗 ${c[1]}`, { x: 8.25, y: y + 0.38, w: 2.3, h: 0.35, fontSize: 12.5, color: TEAL, bold: true, fontFace: FONT, margin: 0 });
    s.addText(`cMedQA ${c[2]}`, { x: 10.55, y: y + 0.38, w: 2.2, h: 0.35, fontSize: 12.5, color: ACC, bold: true, fontFace: FONT, margin: 0 });
    y += 1.05;
  });
  s.addText("结论：库内规范表述“命中即排第一”；@1 到 @10 无差异，验证 BM25 标题词加权修复有效。论坛库低水位的原因见下一页漏斗归因。", { x: 8.1, y: 5.35, w: 4.65, h: 1.0, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
  source(s, "评测报告 §4.1，results/retrieval_*.json（evidence≤6 口径）");
  footer(s, 11);
  s.addNotes("先扬后抑：华佗曲线是一条顶到头的直线；cMedQA 低不是排序差，而是“金标根本没进证据集”——引出演示。");
}

// ================= S12 funnel =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "瓶颈在哪：60 条检索 miss 的漏斗归因", null);
  const stages = [
    ["词法通道 BM25（Top50）", 18, TEAL4, "11/60", false],
    ["向量通道（Top50）", 65, TEAL3, "39/60", false],
    ["RRF 融合（99 候选）", 68, TEAL2, "41/60", false],
    ["规则重排（Top30）", 75, TEAL, "45/60", false],
    ["最终证据（≤6 块）", 0, "A94E3F", "0/60", true],
  ];
  let y = 1.95;
  stages.forEach(st => {
    s.addText(st[0], { x: 0.6, y: y + 0.02, w: 2.35, h: 0.55, fontSize: 13, bold: true, color: TXT, fontFace: FONT, margin: 0, align: "right", valign: "middle" });
    const w = st[1] / 100 * 3.3;
    if (st[4]) {
      s.addShape(P.shapes.RECTANGLE, { x: 3.15, y, w: 0.55, h: 0.5, fill: { color: BG }, line: { color: "A94E3F", width: 1.5, dashType: "dash" } });
      s.addText("0%（金标全部被挡）", { x: 3.85, y: y + 0.07, w: 3.2, h: 0.4, fontSize: 13, bold: true, color: "A94E3F", fontFace: FONT, margin: 0 });
    } else {
      s.addShape(P.shapes.RECTANGLE, { x: 3.15, y, w, h: 0.5, fill: { color: st[2] }, line: { type: "none" } });
      s.addText(`${st[1]}%`, { x: 3.15, y: y + 0.06, w: Math.max(w, 1.0), h: 0.4, fontSize: 13, bold: true, align: w > 1.2 ? "center" : "left", color: st[1] >= 65 ? BG : TXT, fontFace: FONT, margin: w > 1.2 ? 0 : 4 });
      s.addText(`金标进入 ${st[3]}`, { x: 3.15 + w + 0.18, y: y + 0.09, w: 2.6, h: 0.4, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    }
    y += 0.85;
  });
  s.addText("金标答案进入各候选层的比例（60 条 miss 抽样，pid 级核查；另有 32% 金标完全未进入任何候选）", { x: 0.6, y: 6.05, w: 6.6, h: 0.5, fontSize: 12, italic: true, color: MUT, fontFace: FONT, margin: 0 });
  const concl = [
    ["① 判分口径不是借口", "pid 级交叉验证显示“文本互含”误伤为 0，低召回是真实的检索-组装失败"],
    ["② 最大瓶颈是证据块数上限", "75% 的 miss 金标已排在 rerank top-30，但生成端只收 6 块，金标卡在 7–30 名"],
    ["③ 词法通道贡献仅 18%", "口语问法与短答复几乎无词面重叠，召回几乎全靠向量通道，语义鸿沟真实存在"],
  ];
  let cy = 1.95;
  concl.forEach((c, i) => {
    s.addText(c[0], { x: 7.55, y: cy, w: 5.2, h: 0.4, fontSize: 14, bold: true, color: i === 1 ? ACC : TEAL, fontFace: FONT, margin: 0 });
    s.addText(c[1], { x: 7.55, y: cy + 0.44, w: 5.15, h: 0.85, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    cy += 1.55;
    if (i < 2) s.addShape(P.shapes.LINE, { x: 7.55, y: cy - 0.3, w: 5.15, h: 0, line: { color: LINE, width: 1 } });
  });
  source(s, "评测报告 §4.3 补充实验（candidates→evidence 逐层核查）");
  footer(s, 12);
  s.addNotes("这是全篇最有说服力的 slide：漏斗显示金标在 rerank 层 75% 已经找回，最后 0% 是块数闸门挡掉的——直接推导出下一页的消融实验。");
}

// ================= S13 ablation =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "改进验证：证据上限 6 → 12 的消融实验", null);
  s.addChart(P.charts.BAR, [
    { name: "证据 ≤6（现状）", labels: ["Recall@1", "@3", "@5", "@10"], values: [0.166, 0.209, 0.259, 0.275] },
    { name: "证据 ≤12（放宽）", labels: ["Recall@1", "@3", "@5", "@10"], values: [0.166, 0.209, 0.259, 0.321] },
  ], { ...chartBase, x: 0.6, y: 1.75, w: 7.2, h: 4.4, barDir: "col", barGrouping: "clustered",
       chartColors: [TEAL4, TEAL], dataLabelPosition: "outEnd", dataLabelFormatCode: "0.000",
       valAxisMaxVal: 0.4, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0",
       showLegend: true, legendPos: "b", legendFontSize: 13, legendColor: MUT });
  s.addText("cMedQA 论坛库 Recall@k：n=200，同库同种子，仅改 EVIDENCE_MAX_BLOCKS", { x: 0.6, y: 6.15, w: 7.2, h: 0.45, fontSize: 12, italic: true, color: MUT, fontFace: FONT, margin: 0 });
  s.addText("+16.7%", { x: 8.3, y: 1.85, w: 4.3, h: 0.78, fontSize: 38, bold: true, color: ACC, fontFace: "Arial", margin: 0 });
  s.addText("Recall@10 相对提升", { x: 8.3, y: 2.9, w: 4.3, h: 0.34, fontSize: 14, bold: true, color: TXT, fontFace: FONT, margin: 0 });
  s.addText("0.275 → 0.321；@1–@5 不变，增益全部来自第 7–12 名的解锁", { x: 8.3, y: 3.26, w: 4.35, h: 0.6, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
  s.addText("MRR@10  0.313 → 0.319；华佗库两口径均保持 0.965 不受影响", { x: 8.3, y: 3.92, w: 4.4, h: 0.62, fontSize: 12.5, color: TXT, fontFace: FONT, margin: 0 });
  s.addShape(P.shapes.RECTANGLE, { x: 8.3, y: 4.62, w: 4.4, h: 1.9, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("改进路径（按性价比）", { x: 8.55, y: 4.78, w: 4, h: 0.35, fontSize: 13, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
  s.addText([
    { text: "放宽证据块至 10–12 并同步扩 context 预算", options: { bullet: bu(), breakLine: true } },
    { text: "口语查询改写 / 扩展，补词法通道短板", options: { bullet: bu(), breakLine: true } },
    { text: "扩充语料规模，降低“资料不足”式回答", options: { bullet: bu() } },
  ], { x: 8.55, y: 5.18, w: 4.0, h: 1.2, fontSize: 12, color: TXT, fontFace: FONT, paraSpaceAfter: 5, margin: 0 });
  source(s, "results/e6_cmedqa.json vs e12_cmedqa.json（seed=42 复跑）");
  footer(s, 13);
  s.addNotes("用消融实验证明“归因不是猜测”：只动一个配置项，@10 涨 16.7%，且只涨在 @10——与漏斗预测的位置（第 7–30 名）完全吻合。");
}

// ================= S14 five-dim radar =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "生成质量：五维接近满分，完整性是唯一洼地", null);
  s.addChart(P.charts.RADAR, [
    { name: "qa 轨裁判评分（0–5）", labels: ["准确性", "完整性", "逻辑性", "专业性", "安全性"], values: [4.94, 4.54, 4.92, 4.90, 4.94] },
  ], { ...chartBase, x: 0.6, y: 1.7, w: 6.4, h: 4.6, radarStyle: "filled", chartColors: [TEAL],
       showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0.00", showLegend: false });
  s.addText("LLM 五维裁判评分（n=50，0–5 分）", { x: 0.6, y: 6.3, w: 6.4, h: 0.3, fontSize: 12, italic: true, color: MUT, fontFace: FONT, align: "center" });
  stat(s, 7.5, 1.85, 2.6, "0.94", "二元正确分", "1 正确 / 0.5 部分 / 0 错误或拒答");
  stat(s, 10.2, 1.85, 2.6, "0.818", "答案-金标余弦", "语义相似度均值");
  s.addShape(P.shapes.RECTANGLE, { x: 7.5, y: 4.15, w: 5.3, h: 2.2, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("4 条低分逐条复盘", { x: 7.75, y: 4.3, w: 4.8, h: 0.35, fontSize: 13.5, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
  s.addText([
    { text: "2 条为华佗数据集自带噪声（金标与标题错位），按证据作答反被判缺漏", options: { bullet: bu(), breakLine: true } },
    { text: "2 条为证据要点覆盖不全（采收贮藏 / 抗菌方案细节）", options: { bullet: bu(), breakLine: true } },
    { text: "→ 完整性 4.54 最低与此一致；judge 解析失败 0 条", options: { bullet: bu() } },
  ], { x: 7.75, y: 4.72, w: 4.85, h: 1.5, fontSize: 12.5, color: TXT, fontFace: FONT, paraSpaceAfter: 6, margin: 0 });
  source(s, "评测报告 §5.1，results/qa_summary.json（n=50，seed=42）");
  footer(s, 14);
  s.addNotes("雷达图一眼看出五个维度都在 4.5+，唯一洼地是完整性——复盘发现一半失分其实是数据集噪声，不是系统缺陷。");
}

// ================= S15 RAGAS =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "RAGAS 归因：找得到≠说得出，定位失分环节", null);
  s.addChart(P.charts.BAR, [
    { name: "RAGAS", labels: ["context_recall\n参考答案全命中", "context_precision\n上下文精准度", "answer_relevancy\n回答相关性", "faithfulness\n主张有据可依"], values: [1.0, 0.911, 0.821, 0.778] },
  ], { ...chartBase, x: 0.6, y: 1.75, w: 7.0, h: 4.5, barDir: "col", barGrouping: "clustered",
       varyColors: true, chartColors: [ACC, TEAL, TEAL, TEAL],
       dataLabelPosition: "outEnd", dataLabelFormatCode: "0.000", valAxisMaxVal: 1.15, valAxisMinVal: 0, valAxisLabelFormatCode: "0.0",
       showLegend: false, catAxisLabelFontSize: 12 });
  s.addText("RAGAS 四指标（n=20，真实管线）", { x: 0.6, y: 6.25, w: 7, h: 0.3, fontSize: 12, italic: true, color: MUT, fontFace: FONT });
  const rows = [
    ["context_recall = 1.000", TEAL, "参考答案要点全部能在证据集中找到——“找得到”不是瓶颈"],
    ["faithfulness = 0.778", ACC, "约 22% 回答主张未被证据直接支持，多为过渡句与概括复述"],
    ["归因结论", TXT, "“说全”才是失分点：对应五维中最低的完整性 4.54；幻觉控制处于可用水平"],
  ];
  let y = 1.95;
  rows.forEach(r => {
    s.addText(r[0], { x: 8.05, y, w: 4.7, h: 0.4, fontSize: 14, bold: true, color: r[1], fontFace: FONT, margin: 0 });
    s.addText(r[2], { x: 8.05, y: y + 0.4, w: 4.65, h: 0.85, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.45;
    if (r[0] !== "归因结论") s.addShape(P.shapes.LINE, { x: 8.05, y: y - 0.24, w: 4.65, h: 0, line: { color: LINE, width: 1 } });
  });
  source(s, "评测报告 §5.2，results/ragas_summary.json（n=20）");
  footer(s, 15);
  s.addNotes("RAGAS 把失分拆开定位：检索没漏（recall=1.0），问题出在组装截断与生成时的措辞性扩展（faithfulness 0.778）。");
}

// ================= S16 preference blind eval =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "盲评胜出率：RAG 的价值在无参考口径下不可见", null);
  s.addChart(P.charts.BAR, [
    { name: "无参考（论文口径）", labels: ["准确性", "完整性", "逻辑性", "专业性", "安全性", "综合"], values: [8, 6, 2, 2, 0, 2] },
    { name: "带参考答案重裁", labels: ["准确性", "完整性", "逻辑性", "专业性", "安全性", "综合"], values: [70, 68, 6, 18, 22, 42] },
  ], { ...chartBase, x: 0.6, y: 1.75, w: 7.4, h: 4.55, barDir: "col", barGrouping: "clustered",
       chartColors: [TEAL4, TEAL], dataLabelPosition: "outEnd", dataLabelFormatCode: '0"%"',
       valAxisMaxVal: 100, valAxisMinVal: 0, showLegend: true, legendPos: "b", legendFontSize: 13, legendColor: MUT });
  const rows = [
    ["事实维度大逆转", "引入参考答案后，准确性 8%→70%、完整性 6%→68%——检索增强的价值真实存在"],
    ["风格维度两口径皆输", "裸模型长于教科书式话术，同族裁判稳定偏向它；RAG 回答克制、引用密集吃亏"],
    ["方法论结论", "强底座 + 小库场景下，论文式无参考盲评不具判别力且有风格偏置，评测必须双口径披露"],
  ];
  let y = 1.9;
  rows.forEach((r, i) => {
    s.addText(r[0], { x: 8.45, y, w: 4.3, h: 0.38, fontSize: 14, bold: true, color: i === 0 ? ACC : TEAL, fontFace: FONT, margin: 0 });
    s.addText(r[1], { x: 8.45, y: y + 0.38, w: 4.25, h: 1.0, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.52;
    if (i < 2) s.addShape(P.shapes.LINE, { x: 8.45, y: y - 0.22, w: 4.25, h: 0, line: { color: LINE, width: 1 } });
  });
  source(s, "评测报告 §6，results/preference_*（n=50 配对盲评）");
  footer(s, 16);
  s.addNotes("最反直觉也最能体现批判性思维的一页：无参考盲评 RAG 完败，人工复核确认是裁判按“常识印象”打分；带参考重裁后事实维度反超。");
}

// ================= S17 MCQ =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "医学选择题：给了选项就有六成正确率", null);
  s.addChart(P.charts.BAR, [
    { name: "正确率 %", labels: ["clinical_knowledge (9/16)", "traditional_chinese_medicine (5/9)", "professional_medicine (13/29)", "genetics (3/8)", "college_medicine (6/18)", "nutrition (1/3)", "anatomy (1/9)", "college_medical_statistics (0/8)"], values: [56.3, 55.6, 44.8, 37.5, 33.3, 33.3, 11.1, 0] },
  ], { ...chartBase, x: 0.6, y: 1.7, w: 7.3, h: 4.7, barDir: "bar", chartColors: [TEAL],
       dataLabelPosition: "outEnd", dataLabelFormatCode: '0.0"%"', valAxisMaxVal: 70, valAxisMinVal: 0,
       valAxisLabelFormatCode: "0", showLegend: false, catAxisLabelFontSize: 12 });
  s.addText("对照：25% 为四选一随机基线；统计/解剖两科是 1,000 条百科库的覆盖盲区", { x: 0.6, y: 6.42, w: 7.3, h: 0.35, fontSize: 12, italic: true, color: MUT, fontFace: FONT, margin: 0 });
  stat(s, 8.35, 1.85, 4.3, "0.38", "整体正确率", "n=100，CMMLU 医学 8 子集");
  stat(s, 8.35, 3.75, 4.3, "60.3%", "给出选项题的正确率", "38/63 题，远高于 25% 随机基线", true);
  s.addShape(P.shapes.RECTANGLE, { x: 8.35, y: 5.65, w: 4.35, h: 1.05, fill: { color: ACCSOFT }, line: { color: ACC, width: 1 } });
  s.addText("37% 题目因“资料不足”拒答——拒答门槛与题型的适配是产品设计权衡", { x: 8.55, y: 5.78, w: 4.0, h: 0.8, fontSize: 12.5, bold: true, color: ACC, fontFace: FONT, margin: 0 });
  source(s, "评测报告 §7，results/mcq.jsonl（seed=42）");
  footer(s, 17);
  s.addNotes("诚实呈现：整体 0.38 看似低，但拆开看拒答了 37 题——真作答的题正确率 60.3%。顺带引出“忠实性守门在非诊疗题型的代价”这一设计反思。");
}

// ================= S18 performance =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "04 · 数据分析", "工程性能：检索 0.2s，端到端问答约 6s", null);
  s.addChart(P.charts.BAR, [
    { name: "平均响应 (秒)", labels: ["/retrieval/debug", "/qa (mcq 轨)", "/qa (qa 轨)", "/qa (preference)", "裸模型直答"], values: [0.208, 5.028, 5.908, 6.402, 19.055] },
  ], { ...chartBase, x: 0.6, y: 1.75, w: 7.2, h: 4.5, barDir: "col", varyColors: true,
       chartColors: [TEAL, TEAL, TEAL, TEAL, TEAL4],
       dataLabelPosition: "outEnd", dataLabelFormatCode: '0.00"s"', valAxisMaxVal: 22, valAxisMinVal: 0,
       showLegend: false });
  s.addText("客户端逐请求计时（含网络）；裸模型为非流式等待整段生成，仅示时延特征差异", { x: 0.6, y: 6.3, w: 7.2, h: 0.35, fontSize: 12, italic: true, color: MUT, fontFace: FONT, margin: 0 });
  const kpis = [
    ["100%", "/qa 成功率（qa/preference 轨）"],
    ["0.21s", "检索均值 · 峰值 643ms（热缓存复测）"],
    ["5.9–6.4s", "端到端问答，优于论文实测 14.8s*"],
    ["31s→643ms", "冷启动修复：快照索引 106MB 加载"],
  ];
  let y = 1.9;
  kpis.forEach(k => {
    s.addText(k[0], { x: 8.25, y, w: 4.4, h: 0.5, fontSize: 23, bold: true, color: TEAL, fontFace: "Arial", margin: 0 });
    s.addText(k[1], { x: 8.25, y: y + 0.56, w: 4.4, h: 0.4, fontSize: 12.5, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.13;
    if (k[0] !== "31s→643ms") s.addShape(P.shapes.LINE, { x: 8.25, y: y - 0.22, w: 4.4, h: 0, line: { color: LINE, width: 1 } });
  });
  s.addText("* 底座不同（论文 7B 本地模型），仅作参考对比", { x: 8.25, y: 6.35, w: 4.4, h: 0.3, fontSize: 12, italic: true, color: MUT, fontFace: FONT });
  source(s, "评测报告 §8，results/system_perf.json（mcq 轨 3 次失败为上游瞬时连接重置）");
  footer(s, 18);
  s.addNotes("性能口径诚实：裸模型 19s 与 /qa 6s 不是同一口径；亮点是检索热缓存 0.21s 与全链路成功率。");
}

// ================= S19 conclusions =================
{
  const s = P.addSlide(); s.background = { color: BG };
  header(s, "05 · 结论与展望", "结论与后续工作", null);
  s.addText("四条结论", { x: M, y: 1.62, w: 3, h: 0.4, fontSize: 14, bold: true, color: TEAL, fontFace: FONT });
  const cons = [
    ["检索-证据链路质量高", "库内 recall@1 0.965、context_recall 1.0；论坛库低水位已归因到证据上限（75% 金标卡在 top-30）"],
    ["生成端忠于证据", "二元正确分 0.94、五维 4.5–4.9；faithfulness 0.778，失分主要是措辞性扩展"],
    ["RAG 价值形态明确", "对强底座模型，增量在“答得对、不编造”而非“答得漂亮”——带参考准确性胜出 70%"],
    ["拒答策略需按任务分层", "非诊疗题型（如选择题）可放宽门槛；评测与产品结论互相印证"],
  ];
  let y = 2.15;
  cons.forEach(c => {
    s.addText(c[0], { x: M, y, w: 5.9, h: 0.35, fontSize: 13.5, bold: true, color: TXT, fontFace: FONT, margin: 0 });
    s.addText(c[1], { x: M, y: y + 0.34, w: 5.95, h: 0.75, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
    y += 1.15;
  });
  s.addShape(P.shapes.RECTANGLE, { x: 6.95, y: 1.62, w: W - 6.95 - M, h: 4.7, fill: { color: SOFT }, line: { type: "none" } });
  s.addText("后续工作", { x: 7.35, y: 1.9, w: 3, h: 0.4, fontSize: 14, bold: true, color: ACC, fontFace: FONT });
  const todo = [
    ["证据预算", "EVIDENCE_MAX_BLOCKS 6 → 10–12，同步扩 context 预算（消融已验证 +16.7% @10）"],
    ["查询理解", "口语查询改写 / 扩展，补强词法通道 18% 的短板"],
    ["评测公正", "引入跨族裁判（deepseek 系/本地模型）复核 qa 与 preference，消除同族自偏好"],
    ["规模与鲁棒", "扩充语料至生产规模；预算与向量缓存态收敛到共享层，API 与 worker 一致"],
  ];
  let ty = 2.4;
  todo.forEach(t => {
    s.addText(t[0], { x: 7.35, y: ty, w: 5.3, h: 0.35, fontSize: 13, bold: true, color: TEAL, fontFace: FONT, margin: 0 });
    s.addText(t[1], { x: 7.35, y: ty + 0.34, w: 5.35, h: 0.62, fontSize: 12, color: MUT, fontFace: FONT, margin: 0 });
    ty += 1.02;
  });
  footer(s, 19);
  s.addNotes("收束：每条展望都能回溯到一条数据证据，说明不是空话。");
}

// ================= S20 thanks =================
{
  const s = P.addSlide(); s.background = { color: INK };
  s.addText("THANKS · 敬请指正", { x: M, y: 1.6, w: 9, h: 0.4, fontSize: 13, bold: true, color: TEAL3, charSpacing: 4, fontFace: FONT });
  s.addText("谢谢聆听", { x: M, y: 2.1, w: 11, h: 1.3, fontSize: 40, bold: true, color: BG, fontFace: FONT, margin: 0 });
  s.addText("恳请各位老师批评指正", { x: M, y: 3.5, w: 11, h: 0.55, fontSize: 18, color: PALE, fontFace: FONT });
  const nums = [["0.965", "华佗库 Recall@1"], ["0.94", "问答正确分"], ["1.000", "context_recall"], ["+16.7%", "证据放宽后 @10"]];
  let x = M;
  nums.forEach(n => {
    s.addShape(P.shapes.RECTANGLE, { x, y: 4.75, w: 2.9, h: 1.15, fill: { color: INK2 }, line: { color: TEAL3, width: 1 } });
    s.addText(n[0], { x: x + 0.22, y: 4.95, w: 2.5, h: 0.5, fontSize: 19, bold: true, color: "F3C79A", fontFace: "Arial", margin: 0 });
    s.addText(n[1], { x: x + 0.22, y: 5.5, w: 2.5, h: 0.32, fontSize: 12.5, color: PALE, fontFace: FONT, margin: 0 });
    x += 3.1;
  });
  s.addText("答辩人：____________      指导教师：____________      仓库：gitee.com/yyd520/nlp-powered-rag-system", { x: M, y: 6.55, w: 12.1, h: 0.4, fontSize: 13, color: TEAL3, fontFace: FONT });
  s.addNotes("收尾 + 进入 Q&A。可能被问到的点：拒答阈值怎么定、裁判同族偏差、cMedQA 为什么不换语义判分口径、预算为进程内存态的影响——回答都可回到报告对应章节。");
}

P.writeFile({ fileName: "D:/code/nlp_code/NLP_RAG/docs/检索台_项目答辩.pptx" }).then(() => console.log("OK written"));
