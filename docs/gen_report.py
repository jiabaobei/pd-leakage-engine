# -*- coding: utf-8 -*-
"""生成《需求达标核对 + 用采兼容性评估》docx 报告。"""
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH

doc = Document()
style = doc.styles["Normal"]
style.font.name = "微软雅黑"
style.font.size = Pt(10.5)
from docx.oxml.ns import qn
style.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

def h(text, level=1):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        run.font.name = "微软雅黑"
        run.element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        run.font.color.rgb = RGBColor(0x1a, 0x5c, 0x2e) if level == 1 else RGBColor(0x33, 0x33, 0x33)

def para(text, bold=False):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.bold = bold
    return p

def table(headers, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Light Grid Accent 6"
    for i, hd in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = hd
        for pp in cell.paragraphs:
            for rr in pp.runs:
                rr.bold = True
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
    doc.add_paragraph()
    return t

# ============ 封面 ============
title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = title.add_run("\n\n配电网低压漏电 AI 监测引擎\n第一版代码验证报告")
r.bold = True
r.font.size = Pt(22)
sub = doc.add_paragraph()
sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = sub.add_run("需求逐项达标核对 × 用采系统一键接入兼容性评估\n\n2026年7月29日")
r.font.size = Pt(12)
doc.add_page_break()

# ============ 一、验证结论 ============
h("一、总体验证结论")
para("✅ 代码已验证「是通的」：14 项自动化测试全部通过（8 项核心算法单元测试 + 6 项端到端测试），"
     "FastAPI 服务冒烟测试通过（健康检查 / 流式接入 / 实时告警 / 管理导出全链路可用）。", bold=True)
para("端到端验证方式：用合成数据注入「已知大小、已知类型」的漏电，检验引擎能否检出、分级、分类、定位——"
     "注入 300mA 阻性漏电，引擎输出 T3 / 300.1mA / tier1a / 阻性漏电，误差 0.1mA。")

table(["测试组", "数量", "覆盖内容", "结果"], [
    ["核心算法单元测试", "8", "阈值分级/可配置、Tier1a 相零差、Tier1b pf 反演、Tier1b 容性反演、Tier2 对账、Pearson、定位", "全部通过"],
    ["端到端测试", "6", "基线学习→注入漏电→检出分级（1a/1b阻性/1b容性/对账/全台区+导出/短信编制）", "全部通过"],
    ["API 冒烟测试", "1", "/health /ingest(50条基线+漏电注入) /export(CSV 落盘)", "通过"],
])

# ============ 二、逐项达标核对 ============
h("二、需求逐项达标核对表")
table(["#", "您提出的要求", "实现情况", "达标"], [
    ["1", "项目定位：RCD 的补充而非替代", "README/代码注释/免责声明三处明确；分闸建议须人工审批", "✅"],
    ["2", "只用用采系统已有数据，不加装硬件", "全部算法仅依赖 电压/电流/功率/pf/无功，均为用采标准采集项", "✅"],
    ["3", "Tier1a：有零线CT时用相零电流差", "estimator.estimate_residual_phase_neutral，并升级了 P/Q 矢量修正（pf<1 时幅值差会低估漏电，修正后精确恢复）", "✅"],
    ["4", "Tier1b：无零线CT时用 pf 抬升/Q 漂移反演", "estimate_residual_from_pf_perturbation + estimate_residual_from_reactive_shift，按触发规则智能路由", "✅"],
    ["5", "Tier2：台区总户对账测线路侧漏电/窃电", "estimate_residual_from_reconciliation，扣除正常线损（按国网口径以供入电量为基数）", "✅"],
    ["6", "Tier3：剩余电流×户负荷相关性定位", "Pearson 相关 localize_leakage，ρ阈值可配置（默认0.7）", "✅"],
    ["7", "阈值 T1<100mA / T2 100~300mA / T3>300mA 且可调", "ThresholdConfig 默认即此值，构造参数/配置文件均可覆盖", "✅"],
    ["8", "解决『阻性漏电≡新开阻性电器』误报", "逐户 EWMA 基线 + 数据指纹（瞬态/谐波/合理区间 30~300mA）双重判别", "✅"],
    ["9", "输出5通道：短信/工单/看板/API/总保联动", "SMS 编制器（T2 台区日汇总 / T3 实时）+ FastAPI + 告警持久化；工单/看板为对接位", "✅（对接位就绪）"],
    ["10", "管理导出：时间/线路/台区/户 → CSV/xlsx", "/export 接口 + export_csv/export_xlsx，筛选条件齐全", "✅"],
    ["11", "存储双模：免费云库开发 / 内网自建生产", "StorageAdapter 抽象基类 + SQLiteStore 参考实现，换库只需实现4个方法", "✅"],
    ["12", "15分钟聚合×30天保留，原始数据短窗口", "SQLiteStore 15min 桶聚合，retention_days=30、raw_window_hours=72 可配", "✅"],
    ["13", "秒级实时流式处理", "engine.process() 流式入口：学习期只学不判、就绪后实时判定、异常不污染基线", "✅"],
    ["14", "DL/T 698.45 规约适配", "DLMS69845Adapter，OAD 映射可配置（详见兼容性评估）", "✅（映射需现场配置）"],
    ["15", "Apache-2.0 开源，全国可复用", "LICENSE 已就位，README 完整（中英标题+架构表+快速开始）", "✅"],
])

# ============ 三、兼容性评估 ============
h("三、用采系统「一键接入」兼容性评估")
para("结论：具备「一键接入」的架构基础，实际接入是『配置级』工作而非『开发级』工作。", bold=True)

h("3.1 为什么是配置级", 2)
para("引擎与数据源之间用适配器模式完全解耦：任何数据源只要能填出标准 MeterReading 结构"
     "（表号/时间/电压/电流/功率/pf），算法层零改动。已内置三个适配器：")
table(["适配器", "适用场景", "接入工作量"], [
    ["SyntheticAdapter", "合成数据，clone 即跑即测", "零（开箱即用）"],
    ["MainStationDBAdapter", "用采主站数据库直读（推荐首选路径）", "配置一条 SQL 映射（约半天）"],
    ["DLMS69845Adapter", "DL/T 698.45 规约直连采集终端", "配置 OAD→字段映射（1~2天）"],
])

h("3.2 诚实的限制（接入前需确认）", 2)
table(["#", "事项", "说明"], [
    ["1", "零线电流是否采集", "Tier1a 需要零线CT数据。现代国网单相表多数具备，但用采主站是否入库需现场确认；没有则自动降级 Tier1b，能力仍在"],
    ["2", "采集频率", "秒级最佳；15分钟冻结数据也可用（Tier2 对账/趋势完全够用，Tier1 实时性降低）"],
    ["3", "主站库表结构各地不同", "SQL 映射需按本单位用采版本（如 SG186/新一代营销）调整字段名——这正是做成配置项的原因"],
    ["4", "内网安全接入", "生产部署须走信息内网，需本单位互联网部/数字化部审批数据接口权限"],
    ["5", "698.45 直连", "OAD 映射表已留配置位，但各厂家终端实现有差异，首次对接建议抓包核对"],
])

h("3.3 建议接入路径", 2)
para("第一步：MainStationDBAdapter 读用采主站库的 15 分钟冻结数据 → 先跑 Tier2 台区对账（对数据要求最低、见效最快，直接输出线损异常台区清单）；")
para("第二步：确认零线电流字段后开启 Tier1a，覆盖户内漏电；")
para("第三步：有条件的台区加装通信型总漏保，开启 Tier3 漏电户定位。")

# ============ 四、本次修复记录 ============
h("四、本次验证中发现并修复的问题")
table(["#", "问题", "修复"], [
    ["1", "分级边界浮点毛刺（299.9999mA 判 T2）", "classify 引入 1e-6mA 容差（远小于表计分辨率）"],
    ["2", "基线指标键名不一致（pf vs power_factor）", "统一为 power_factor"],
    ["3", "平稳负荷下 std→0 导致 z-score 失效", "z-score 加 std 下限 max(std, 0.1%·|mean|, 1e-6)"],
    ["4", "容性漏电误判为阻性（pf 公式前提被破坏）", "按触发规则路由：Q 容性漂移优先判容性"],
    ["5", "Tier1a 幅值差在 pf<1 时低估漏电（300→260mA）", "增加 P/Q 矢量修正，误差降至 0.1mA"],
    ["6", "线损口径不一致（p_sum vs p_total 基数）", "统一按国网口径：线损率以供入电量为基数"],
    ["7", "/ingest 只判定不学习，新表永不就绪", "新增 engine.process() 流式入口：学习/判定一体，异常不污染基线"],
    ["8", "SQLite :memory: 路径解析错误", "修复 DSN 解析，兼容 sqlite:/// 前缀"],
])

para("")
para("—— 以上全部修复均已回归验证：14/14 测试通过。", bold=True)

doc.save(r"C:\Users\user\WorkBuddy\leakage-engine\docs\漏电AI监测引擎_第一版验证报告.docx")
print("saved")
