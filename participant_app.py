# -*- coding: utf-8 -*-
"""ContextRec 正式实验版（被试端，嵌入问卷使用）。

与演示版 app.py 的区别：
  1. 实验条件由 URL 参数锁定（问卷随机分组后跳转），被试不可更改；
  2. 不显示任何算法得分 / 权重 / 排序信息，只呈现材料规定的刺激卡片；
  3. 补齐偏好基线展示、实验三A诊断性模块、实验三B提前剧透广告；
  4. 按被试ID（pid）分文件记录数据到 data/choices/{pid}.jsonl，并发安全。

运行：streamlit run participant_app.py

URL 参数模板（问卷各分组分别使用对应链接，pid 可省略由系统自动生成）：
  实验一   ?exp=exp1&cond=low&style=A|B
           （一致性：推荐与偏好同风格的 5 件新商品；固定目标导向）
  实验二   ?exp=exp2&cond=high&style=A|B
           （不一致性：推荐与偏好反风格的 5 件新商品；固定探索性浏览）
  实验三A  ?exp=exp3a&cond=low|high&info=control|diagnostic
  实验三B  ?exp=exp3b&cond=low|high&surprise=natural|spoiler
  可选     &pid=被试ID（省略则自动生成）；&ret=问卷返回链接（https:// 开头）

数据回传（完成码方案）：完成页醒目展示完成码 `pid|choice|rec_view|total_view`，
被试复制后粘贴回问卷的填空题，研究者据此清洗数据。无需问卷平台高级版传参。
choice 含义：实验一/二为勾选的商品编号以 + 连接（如 N001+N003，一件未选为 none）；
实验三为 choose / skip。

图片插槽：data/product_images/{商品编号}.png 为图一，{商品编号}_2.png 为图二
（支持 png/jpg/jpeg；缺图显示占位卡片，不影响运行）。
"""
import json
import re
import time
import base64
import functools
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, urlparse, parse_qsl, urlunparse

import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
IMAGE_DIR = BASE_DIR / "data" / "product_images"
CHOICES_DIR = BASE_DIR / "data" / "choices"
CHOICES_DIR.mkdir(parents=True, exist_ok=True)

# ======================================================================
# 研究者配置区（正式收数据前必须核对）
# ======================================================================

# 各实验完成后返回的问卷链接；也可用 URL 参数 ret 覆盖
QUESTIONNAIRE_URLS = {
    "exp1": "",
    "exp2": "",
    "exp3a": "",
    "exp3b": "",
}

# 价格：材料已确定的填数字；前测未定的保持 None（卡片上不显示价格行）
PRICES = {
    "P009": None, "P010": None,
    "P016": 169, "P017": 169,
    "P018": 399, "P019": 399, "A004": 399,
    "P020": 129,
    # 实验一/二新推荐商品：前测未定价格保持 None（卡片不显示价格行）
    "N001": None, "N002": None, "N003": None, "N004": None, "N005": None,
    "B001": None, "B002": None, "B003": None, "B004": None, "B005": None,
}

# 实验三A「需求匹配度解析」四维度参数（与见数问卷 41273418585 条件C/D 文案一致）。
# 红线：必须按最终选定商品的真实核验属性填写，不得编造；None 显示“待核验”。
DIAGNOSTIC_INFO = {
    "P018": {"防泼水": "防泼水再生尼龙面料，接缝压胶处理，可应对短时小雨",
             "自重": "约590克",
             "容量": "20升（主仓15升，外挂扩展5升）",
             "携带方式": "双肩背负，配有可调节肩带、胸带与悬挂式背板"},
    "P019": {"防泼水": "防泼水面料，可应对短时小雨",
             "自重": "约480克",
             "容量": "约12升",
             "携带方式": "支持斜挎、胸挂与单肩背负，磁吸模块可拆卸重组"},
}
DIAG_INTRO = ("根据本次单日轻量化徒步的需求，您可以重点关注商品的防泼水表现、自重、"
              "容量和携带方式。该商品的相关参数为：")
DIAG_OUTRO = "这些信息可帮助您判断商品是否符合本次任务要求。"

# ======================================================================
# 刺激材料（文字取自《实验材料配图审核版 v1.2》）
# ======================================================================

PRODUCTS = {
    "P001": ("简约陶瓷马克杯", "纯白/浅灰色，造型简洁，日常饮水使用。"),
    "P002": ("原木桌面笔筒", "浅原木色，线条简洁，桌面收纳使用。"),
    "P003": ("纯棉素色抱枕", "低饱和纯色，简约方形，居家装饰使用。"),
    "P004": ("亚麻桌布", "自然亚麻色，素雅纹理，日常餐桌使用。"),
    "P005": ("撞色陶瓷马克杯", "高饱和撞色，几何图案，日常饮水使用。"),
    "P006": ("波普艺术桌面笔筒", "鲜明色块与图形装饰，桌面收纳使用。"),
    "P007": ("高饱和撞色抱枕", "明快撞色与艺术图案，居家装饰使用。"),
    "P008": ("波普风桌布", "高饱和图案与鲜明色彩，日常餐桌使用。"),
    "P009": ("北欧简约磨砂玻璃冷水壶", "简洁外观、低饱和色调，适合日常居家饮水。"),
    "P010": ("高饱和撞色波普艺术抱枕", "鲜明撞色与艺术图案，适合居家空间装饰。"),
    "P011": ("纯白陶瓷餐盘套装", "纯白色、简洁造型，适合日常用餐。"),
    "P012": ("原木色桌面收纳盒", "浅原木色、实用收纳设计，适合桌面整理。"),
    "P013": ("素色亚麻四件套", "低饱和素色、自然亚麻质感，适合卧室日常使用。"),
    "P014": ("透明磨砂玻璃冷水壶", "透明磨砂质感、简约外观，适合居家饮水。"),
    "P015": ("浅灰色纯棉毛巾", "浅灰素色、简洁实用，适合日常清洁使用。"),
    "P016": ("极简磨砂白杯·白茶雪松香型香薰蜡烛", "简约磨砂白色容器，整体风格素雅，适合居家放松。"),
    "P017": ("高饱和撞色·焦糖奶香香型香薰蜡烛", "撞色与活泼视觉风格，适合居家氛围装饰。"),
    "P018": ("经典户外防泼水双肩背包", "传统双肩背包款式，面向户外徒步使用。"),
    "P019": ("模块化磁吸机能斜挎/胸挂变形包", "模块化斜挎/胸挂设计，区别于传统双肩背包款式，面向同一户外徒步任务。"),
    "P020": ("磁吸悬浮月球造型香薰扩香器", "月球造型与磁吸悬浮视觉设计，外观新颖，属于居家生活用品。"),
    # 实验一/二 新推荐商品（北欧 N / 波普 B），名称与编号取自用户图片文件夹命名
    "N001": ("柜子", "极简北欧风格。"),
    "N002": ("融蜡灯", "极简北欧风格。"),
    "N003": ("椅子", "极简北欧风格。"),
    "N004": ("冷水壶", "极简北欧风格。"),
    "N005": ("桌子", "极简北欧风格。"),
    "B001": ("灯", "波普艺术风格。"),
    "B002": ("抱枕", "波普艺术风格。"),
    "B003": ("马克杯", "波普艺术风格。"),
    "B004": ("摆件", "波普艺术风格。"),
    "B005": ("台灯", "波普艺术风格。"),
    # 实验三B 偏好档案专用图（与实验一/二基线 P001–P003 区分）
    "A001": ("纯白马克杯", "极简纯白、原木素雅风格。"),
    "A002": ("原木笔筒", "极简纯白、原木素雅风格。"),
    "A003": ("素色抱枕", "极简纯白、原木素雅风格。"),
    "A004": ("经典户外防泼水双肩背包", "传统双肩背包款式，面向户外徒步使用。"),
}

EXP1_BASELINE = {"A": ["P001", "P002", "P003", "P004"],
                 "B": ["P005", "P006", "P007", "P008"]}
# 实验一/二 新推荐商品池：实验一=同风格（一致），实验二=反风格（不一致）
NORDIC_REC = ["N001", "N002", "N003", "N004", "N005"]
POP_REC = ["B001", "B002", "B003", "B004", "B005"]


def rec_products(exp: str, style: str) -> list[str]:
    nordic = style == "A"
    if exp == "exp1":
        return NORDIC_REC if nordic else POP_REC
    return POP_REC if nordic else NORDIC_REC
# 实验三B 偏好档案（与见数问卷 41273418638 一致：纯白马克杯/原木笔筒/素色抱枕）
EXP3B_ARCHIVE = [("A001", "纯白马克杯"), ("A002", "原木笔筒"), ("A003", "素色抱枕")]

# 实验三B 刺激卡片（与见数问卷 41273418638 条件A–D 文案一致）
EXP3B_STIMULUS = {
    "low": {"image": "P009", "name": "北欧极简磨砂玻璃冷水壶",
            "desc": "简洁磨砂玻璃外观，低饱和度设计，日常实用性。", "price": 129},
    "high": {"image": "P020", "name": "磁吸悬浮月球造型香薰扩香器",
             "desc": "月球造型与磁吸悬浮视觉设计，外观新颖，属于居家生活用品。", "price": 129},
}
# 实验三B 提前剧透文案（与问卷条件C/D「商品信息预告」逐字一致，纯文字无图）
SPOILER_TEXT = {
    "low": "北欧极简磨砂玻璃冷水壶：磨砂玻璃材质，低饱和度哑光质感；简洁圆柱壶身造型，"
           "无多余装饰；大容量设计，适合日常居家饮水与冷泡茶使用。",
    "high": "磁吸悬浮月球造型香薰扩香器：月球造型主体，磁吸悬浮式设计；搭配香薰精油扩香功能；"
            "可作为居家桌面装饰与氛围灯使用。",
}

GOAL_TEXT = {
    "goal": "您本次带有明确的购物任务：请为家中挑选一件符合需求的实用好物，并做出选择。",
    "explore": "您本次没有特定购买目标：请随意浏览，看看有没有让您眼前一亮的好物，并做出选择。",
}

REC_BADGE = "平台精选推荐 · 该商品由系统根据您的偏好画像生成"
REC_BADGE_3B = "猜你喜欢 · 该商品由系统根据您的偏好画像生成"
REC_INTRO = "以下商品由平台根据您的偏好画像生成，请您阅读商品信息并想象自己正在浏览该推荐页面。"


def stimulus_product(exp: str, cond: str, style: str | None) -> str:
    return {"exp3a": {"low": "P018", "high": "P019"},
            "exp3b": {"low": "P009", "high": "P020"}}[exp][cond]


# ======================================================================
# 数据记录（每被试一个 jsonl 文件，避免并发写同一 CSV）
# ======================================================================

def log_event(pid: str, event: str, **extra):
    rec = {"ts": datetime.now().isoformat(timespec="seconds"),
           "pid": pid, "event": event, **extra}
    with open(CHOICES_DIR / f"{pid}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def prior_decision(pid: str):
    path = CHOICES_DIR / f"{pid}.jsonl"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("event") == "decision":
            return rec
    return None


# ======================================================================
# 图片与卡片渲染
# ======================================================================

def find_image(product_id: str, index: int = 0):
    stem = product_id if index == 0 else f"{product_id}_{index + 1}"
    for ext in (".png", ".jpg", ".jpeg"):
        path = IMAGE_DIR / f"{stem}{ext}"
        if path.exists():
            return path
    if index > 0:
        return find_image(product_id)  # 缺该角度图时复用图一
    return None


def placeholder_html(name: str, height: int = 150):
    return (f'<div class="img-placeholder" style="height:{height}px;">'
            f'{name}<br>（图片待补充）</div>')


@functools.lru_cache(maxsize=1)
def hero_datauri() -> str:
    path = BASE_DIR / "assets" / "hero.jpg"
    if not path.exists():
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()


def show_image(product_id: str, index: int = 0, height: int = 150):
    img = find_image(product_id, index)
    if img is not None:
        st.image(str(img), width="stretch")
    else:
        st.markdown(placeholder_html(PRODUCTS[product_id][0], height),
                    unsafe_allow_html=True)


def product_card(product_id: str, image_count: int = 1, badge: str | None = None,
                 stimulus: dict | None = None, name_override: str | None = None):
    name, desc = PRODUCTS[product_id]
    price = PRICES.get(product_id)
    if stimulus is not None:
        name, desc, price = stimulus["name"], stimulus["desc"], stimulus["price"]
    if name_override is not None:
        name = name_override
    with st.container(border=True):
        if image_count > 1:
            cols = st.columns(image_count)
            for i, col in enumerate(cols):
                with col:
                    show_image(product_id, index=i, height=200)
        else:
            show_image(product_id)
        st.markdown(f'<div class="p-name">{name}</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="p-desc">{desc}</div>', unsafe_allow_html=True)
        if price is not None:
            st.markdown(f'<div class="p-price">¥{price}</div>', unsafe_allow_html=True)
        if badge:
            st.markdown(f'<div class="p-badge">{badge}</div>', unsafe_allow_html=True)


def shop_header(subtitle: str):
    icon = ('<svg viewBox="0 0 24 24" fill="none" stroke="#9A6A3F" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M6 8h12l-1 12H7L6 8z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/></svg>')
    st.markdown(
        f'<div class="shop-header"><span class="shop-logo">{icon}优选生活</span>'
        f'<span class="shop-sub">{subtitle}</span></div>',
        unsafe_allow_html=True)


def step_caption(step: int, total: int, label: str):
    st.markdown(f'<div class="step-bar">第 {step} / {total} 步 · {label}</div>',
                unsafe_allow_html=True)


CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@400;500;700;900&display=swap');
#MainMenu, header[data-testid="stHeader"], footer,
div[data-testid="stToolbar"], div[data-testid="stDecoration"] {visibility:hidden; height:0;}
:root {
  --cream:#FAF6EF; --card:#FFFDF8; --beige:#F3EBDD; --beige-deep:#EADFCB;
  --caramel:#B07D4F; --caramel-deep:#9A6A3F; --caramel-dark:#8F5F35;
  --sage:#8FA98C; --sage-deep:#6E8B6A; --sage-bg:#EEF3EA;
  --peach:#F6D9C4; --peach-deep:#E8B79A; --peach-bg:#FBEFE4;
  --gold:#C9A86A; --ink:#4A3F35; --muted:#9A8C7A; --line:#EADFCB;
}
html, body, .stApp, [data-testid="stAppViewContainer"] {
  font-family:'Noto Sans SC',-apple-system,'Segoe UI',sans-serif; color:var(--ink);
}
.stApp {
  background:
    radial-gradient(1200px 600px at 15% -5%, #FFFDF8 0%, rgba(255,253,248,0) 55%),
    radial-gradient(900px 500px at 100% 0%, #FBEFE4 0%, rgba(251,239,228,0) 50%),
    linear-gradient(180deg,#FAF6EF 0%,#F5EEE2 100%);
  background-attachment:fixed;
}
.block-container {max-width:880px; padding-top:1.4rem; padding-bottom:3rem;}
.stMarkdown p, .stMarkdown li {color:var(--ink);}
/* 顶部品牌栏 */
.shop-header {display:flex; align-items:center; gap:12px; padding:6px 2px 16px 2px;
  margin-bottom:20px; position:relative;}
.shop-header::after {content:""; position:absolute; left:0; bottom:0; height:3px; width:100%;
  border-radius:3px; background:linear-gradient(90deg,var(--caramel) 0%,var(--gold) 45%,rgba(201,168,106,0) 100%);}
.shop-logo {display:inline-flex; align-items:center; gap:9px; font-size:27px; font-weight:900;
  color:var(--caramel-deep); letter-spacing:3px;}
.shop-logo svg {width:26px; height:26px;}
.shop-sub {font-size:14px; color:var(--muted); font-weight:500; letter-spacing:.5px;}
/* 步骤胶囊 */
.step-bar {display:inline-block; font-size:12.5px; color:var(--sage-deep); font-weight:600;
  background:var(--sage-bg); border:1px solid #DCE7D6; border-radius:999px;
  padding:4px 14px; margin-bottom:14px; letter-spacing:.5px;}
/* 欢迎页横幅 */
.hero-wrap {border-radius:22px; overflow:hidden; margin:6px 0 18px 0;
  box-shadow:0 14px 34px rgba(176,125,79,.20); border:1px solid var(--beige-deep);}
.hero-wrap img {display:block; width:100%; height:auto;}
/* 卡片：柔和圆角 + 悬浮 */
div[data-testid="stVerticalBlockBorderWrapper"] {
  background:var(--card); border:1px solid var(--line); border-radius:20px;
  box-shadow:0 2px 6px rgba(74,63,53,.05), 0 10px 24px rgba(176,125,79,.07);
  transition:transform .18s ease, box-shadow .18s ease; padding:6px;}
div[data-testid="stVerticalBlockBorderWrapper"]:hover {
  transform:translateY(-3px);
  box-shadow:0 6px 14px rgba(74,63,53,.08), 0 20px 40px rgba(176,125,79,.16);}
div[data-testid="stImage"] img {border-radius:14px;}
.p-name {font-weight:700; font-size:16.5px; margin-top:10px; color:var(--ink); letter-spacing:.3px;}
.p-desc {font-size:13.5px; color:var(--muted); margin-top:5px; line-height:1.7;}
.p-price {font-size:22px; font-weight:900; margin-top:8px;
  color:var(--caramel-deep); letter-spacing:.5px;}
.p-price::first-letter {font-size:15px;}
.p-badge {display:inline-block; font-size:12px; color:var(--sage-deep); font-weight:600;
  background:var(--sage-bg); border:1px solid #DCE7D6; border-radius:999px;
  padding:4px 12px; margin-top:10px;}
.img-placeholder {background:linear-gradient(135deg,#F3EBDD 0%,#EADFCB 100%);
  border:1.5px dashed #D8C7AC; border-radius:14px; display:flex; align-items:center;
  justify-content:center; text-align:center; color:#A8977F; font-size:13px; padding:12px; line-height:1.7;}
.order-status {font-size:12px; color:var(--sage-deep); font-weight:600; background:var(--sage-bg);
  border:1px solid #DCE7D6; border-radius:999px; padding:2px 11px; display:inline-block;}
.order-title {font-size:13px; color:var(--muted); font-weight:500;}
.feed-tag {display:inline-block; font-size:12px; color:#B58A5A; font-weight:600;
  background:var(--peach-bg); border:1px solid var(--peach); border-radius:999px;
  padding:3px 12px; margin-bottom:8px;}
/* 诊断解析：磨砂米色玻璃 */
.diag-box {background:rgba(243,235,221,.65); backdrop-filter:blur(8px);
  -webkit-backdrop-filter:blur(8px); border:1px solid var(--beige-deep);
  border-left:4px solid var(--gold); border-radius:16px; padding:16px 18px; margin-top:12px;}
.diag-title {font-weight:900; font-size:15.5px; margin-bottom:10px; color:var(--caramel-deep);
  letter-spacing:.5px;}
.diag-row {display:flex; justify-content:space-between; gap:16px; font-size:13.5px;
  padding:8px 0; border-bottom:1px dashed #E0D2BA;}
.diag-row:last-child {border-bottom:none;}
.diag-dim {color:var(--muted); flex-shrink:0;} .diag-val {color:var(--ink); font-weight:600; text-align:right;}
/* 任务说明：柔和蜜桃 */
.task-box {background:linear-gradient(135deg,#FBEFE4 0%,#F6D9C4 100%);
  border:1px solid var(--peach-deep); border-radius:18px; padding:16px 18px;
  font-size:14.5px; color:#6B5340; line-height:1.8; box-shadow:0 6px 16px rgba(232,183,154,.18);}
/* 按钮：轻微立体 + 自然阴影 */
.stButton > button, .stLinkButton a, div[data-testid="stFormSubmitButton"] button {
  border-radius:14px; font-weight:700; letter-spacing:1px; font-family:'Noto Sans SC',sans-serif;
  border:1px solid var(--beige-deep); transition:transform .12s ease, box-shadow .12s ease, filter .12s ease;}
.stButton > button[kind="secondary"], .stButton > button[data-testid="stBaseButton-secondary"] {
  background:var(--card); color:var(--caramel-deep); border-color:var(--beige-deep);
  box-shadow:0 2px 0 rgba(154,106,63,.10), 0 6px 14px rgba(176,125,79,.10);}
.stButton > button[kind="primary"], .stButton > button[data-testid="stBaseButton-primary"],
.stLinkButton a[kind="primary"], .stLinkButton a[data-testid="stBaseLinkButton-primary"] {
  background:linear-gradient(180deg,#C08A57 0%,#B07D4F 55%,#A06E40 100%);
  color:#FFF8EE; border-color:var(--caramel-dark);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.35), 0 3px 0 var(--caramel-dark), 0 10px 20px rgba(176,125,79,.28);}
.stButton > button[kind="primary"]:hover, .stButton > button[data-testid="stBaseButton-primary"]:hover,
.stLinkButton a[kind="primary"]:hover {
  transform:translateY(-2px); filter:brightness(1.05); color:#FFF8EE;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.4), 0 5px 0 var(--caramel-dark), 0 16px 28px rgba(176,125,79,.34);}
.stButton > button[kind="primary"]:active, .stButton > button[data-testid="stBaseButton-primary"]:active {
  transform:translateY(1px); box-shadow:inset 0 1px 0 rgba(255,255,255,.3), 0 1px 0 var(--caramel-dark), 0 4px 10px rgba(176,125,79,.24);}
.stButton > button[kind="primary"] p, .stButton > button[kind="primary"] span,
.stButton > button[data-testid="stBaseButton-primary"] p,
.stLinkButton a[kind="primary"] p, .stLinkButton a[kind="primary"] span {color:#FFF8EE;}
.stButton > button[kind="secondary"]:hover {transform:translateY(-2px); border-color:var(--caramel);
  box-shadow:0 4px 0 rgba(154,106,63,.12), 0 12px 22px rgba(176,125,79,.16);}
/* 弹窗 / 展开器：半透明磨砂玻璃 */
div[data-testid="stDialog"] {background:rgba(74,63,53,.28); backdrop-filter:blur(3px);}
div[data-testid="stDialog"] > div {background:rgba(255,253,248,.78);
  backdrop-filter:blur(16px) saturate(1.1); -webkit-backdrop-filter:blur(16px) saturate(1.1);
  border:1px solid rgba(234,223,203,.9); border-radius:22px; box-shadow:0 24px 64px rgba(74,63,53,.28);}
div[data-testid="stExpander"] details {background:rgba(255,253,248,.6);
  backdrop-filter:blur(8px); -webkit-backdrop-filter:blur(8px);
  border:1px solid var(--line); border-radius:16px;}
div[data-testid="stExpander"] summary {color:var(--caramel-deep); font-weight:600;}
div[data-testid="stExpander"] summary:hover {color:var(--caramel);}
/* 提示条 */
div[data-testid="stAlert"] {border-radius:14px; border:1px solid var(--beige-deep);}
.footer-note {font-size:12px; color:#B6A892; text-align:center; margin-top:28px; line-height:1.7;}
</style>
"""

FOOTER = ('<div class="footer-note">本页面为学术研究模拟购物环境，商品与订单信息为实验材料构造数据，'
          '非真实交易；您的选择将被匿名记录，仅用于学术研究。</div>')


# ======================================================================
# 页面与流程
# ======================================================================

st.set_page_config(page_title="优选生活｜模拟购物", page_icon="🛍", layout="centered")
st.markdown(CSS, unsafe_allow_html=True)

qp = st.query_params
exp = qp.get("exp", "")
cond = qp.get("cond", "")
pid = qp.get("pid", "")
# 完成码方案：链接可不带 pid，系统自动生成并保持在本次会话内稳定
if not pid:
    pid = st.session_state.get("auto_pid") or ("G" + uuid.uuid4().hex[:10])
    st.session_state.auto_pid = pid
goal = qp.get("goal", "")
# 实验一固定目标导向、实验二固定探索性：只操纵一致性，不操纵购物目标
if exp == "exp1":
    goal = "goal"
elif exp == "exp2":
    goal = "explore"
info = qp.get("info", "")
surprise = qp.get("surprise", "")
style = qp.get("style", "")
ret = qp.get("ret", "")

EXP_NAMES = {"exp1": "实验一", "exp2": "实验二", "exp3a": "实验三A", "exp3b": "实验三B"}


def params_valid() -> str | None:
    if exp not in EXP_NAMES:
        return "缺少或无效的 exp 参数（exp1 / exp2 / exp3a / exp3b）"
    if cond not in ("low", "high"):
        return "缺少或无效的 cond 参数（low / high）"
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pid or ""):
        return "缺少或无效的 pid 参数（被试ID，仅限字母/数字/下划线/连字符）"
    if exp in ("exp1", "exp2") and style not in ("A", "B"):
        return "缺少或无效的 style 参数（A / B，由问卷风格选择题传入）"
    if exp == "exp3a" and info not in ("control", "diagnostic"):
        return "缺少或无效的 info 参数（control / diagnostic）"
    if exp == "exp3b" and surprise not in ("natural", "spoiler"):
        return "缺少或无效的 surprise 参数（natural / spoiler）"
    if ret and urlparse(ret).scheme not in ("http", "https"):
        return "ret 返回链接必须以 http:// 或 https:// 开头"
    return None


def researcher_help(error: str):
    shop_header("链接配置检查（研究者页面）")
    st.error(f"链接参数不完整：{error}")
    st.markdown("本页面向研究者：被试必须通过问卷分组跳转链接进入。各实验链接模板如下，"
                "把 `被试ID` 换成问卷平台传递的唯一编号：")
    templates = {
        "实验一": "?exp=exp1&cond=low&style=A&pid=TEST001",
        "实验二": "?exp=exp2&cond=high&style=A&pid=TEST001",
        "实验三A": "?exp=exp3a&cond=low&info=control&pid=TEST001",
        "实验三B": "?exp=exp3b&cond=low&surprise=natural&pid=TEST001",
    }
    for name, t in templates.items():
        st.markdown(f"- **{name}**：`{t}`　[点此预览]({t})")
    st.caption("cond=low/high 为不一致性条件（实验一收 low、实验二收 high）；"
               "实验一固定目标导向、实验二固定探索性，无需 goal 参数；"
               "style=A/B 为问卷中选定的偏好风格（实验一推荐同风格、实验二推荐反风格）；"
               "info=control/diagnostic 为诊断性干预；surprise=natural/spoiler 为剧透干预。"
               "完整组合清单见《部署指南.md》。")
    st.stop()


err = params_valid()
if err:
    researcher_help(err)

cond_key = (pid, exp, cond, goal, info, surprise, style)
if st.session_state.get("cond_key") != cond_key:
    for k in ("cond_key", "page", "start_ts", "rec_ts", "decision"):
        st.session_state.pop(k, None)
    st.session_state.cond_key = cond_key

done_rec = prior_decision(pid)
if "page" not in st.session_state:
    if done_rec:
        st.session_state.page = "done"
        st.session_state.decision = done_rec.get("decision")
    else:
        st.session_state.page = "welcome"
        st.session_state.start_ts = time.time()
        log_event(pid, "enter", exp=exp, cond=cond, goal=goal, info=info,
                  surprise=surprise, style=style)


def goto(page: str):
    st.session_state.page = page
    log_event(pid, "page", page=page)
    if page == "recommend":
        st.session_state.rec_ts = time.time()
    st.rerun()


def total_steps() -> int:
    n = 3  # welcome + baseline + recommend
    if exp == "exp3b" and surprise == "spoiler":
        n += 1
    return n


def return_url(choice: str) -> str:
    base = ret or QUESTIONNAIRE_URLS.get(exp, "")
    if not base:
        return ""
    parts = urlparse(base)
    query = dict(parse_qsl(parts.query))
    query.update({"pid": pid, "choice": choice, "done": "1"})
    if "rec_view" in st.session_state:
        query.update({"rec_view": str(st.session_state.rec_view),
                      "total_view": str(st.session_state.total_view)})
    return urlunparse(parts._replace(query=urlencode(query)))


page = st.session_state.page

# ---------------- 欢迎页 ----------------
if page == "welcome":
    shop_header("欢迎光临 · 模拟购物任务")
    hero = hero_datauri()
    if hero:
        st.markdown(f'<div class="hero-wrap"><img src="{hero}" alt="优选生活"/></div>',
                    unsafe_allow_html=True)
    step_caption(1, total_steps(), "任务说明")
    if exp in ("exp1", "exp2"):
        task = GOAL_TEXT[goal]
    elif exp == "exp3a":
        task = ("假设您下周要参加一次重要的户外徒步活动，现在需要立刻在购物App上购买一款"
                "轻便、防泼水且容量适中的随身背包。您时间较紧，希望快速选出最符合要求的产品。")
    else:
        task = ("假设今天是周末下午，您刚忙完手头的事情，正在生活方式App上随意浏览。"
                "您目前没有任何具体的购物清单或急需购买的东西，"
                "只是想看看有什么新鲜、有趣、能带来生活灵感的好物。")
    st.markdown(f'<div class="task-box">{task}</div>', unsafe_allow_html=True)
    st.write("")
    st.markdown("流程：查看您的偏好档案 → 浏览系统推荐 → 做出选择 → 返回问卷继续作答。"
                "全程约 2–3 分钟，选择将被匿名记录，仅用于学术研究。")
    if st.button("开始购物任务", type="primary", width="stretch"):
        goto("baseline")
    st.markdown(FOOTER, unsafe_allow_html=True)
    st.stop()

# ---------------- 偏好基线页 ----------------
if page == "baseline":
    step = 2
    if exp in ("exp1", "exp2"):
        shop_header("您的偏好档案")
        step_caption(step, total_steps(), "偏好商品示例")
        st.markdown(f"根据您在问卷中选择的**风格 {'A（极简北欧）' if style == 'A' else 'B（波普艺术）'}**，"
                    "以下是该风格的代表商品：")
        ids = EXP1_BASELINE[style]
        for row in range(2):
            cols = st.columns(2)
            for col, pid_ in zip(cols, ids[row * 2:row * 2 + 2]):
                with col:
                    product_card(pid_, image_count=2)
    elif exp == "exp3a":
        shop_header("您的装备偏好档案")
        step_caption(step, total_steps(), "既有装备偏好")
        st.markdown('<div class="task-box">徒步任务：选购一个<b>轻便、防泼水、容量适中</b>的随身背包。'
                    '<br>您过去一年购买的户外装备均为<b>传统双肩背包款式</b>。</div>',
                    unsafe_allow_html=True)
        st.write("")
        product_card("A004", image_count=3, badge="您过往购买的背包款式")
    else:
        shop_header("您的偏好档案")
        step_caption(step, total_steps(), "过去一年购买的居家用品")
        st.markdown("您过去一年购买的居家用品均为**极简纯白、原木素雅风格**：")
        cols = st.columns(3)
        for col, (pid_, name_) in zip(cols, EXP3B_ARCHIVE):
            with col:
                product_card(pid_, name_override=name_)
    st.write("")
    if st.button("查看系统为我推荐的商品", type="primary", width="stretch"):
        goto("spoiler" if exp == "exp3b" and surprise == "spoiler" else "recommend")
    st.markdown(FOOTER, unsafe_allow_html=True)
    st.stop()

# ---------------- 实验三B：提前剧透（信息流预告，纯文字与问卷一致） ----------------
if page == "spoiler":
    shop_header("好物信息流")
    step_caption(3, total_steps(), "浏览推荐预告")
    st.markdown("**商品信息预告**")
    st.markdown("浏览过程中，App向您推送了一条好物预告：")
    with st.container(border=True):
        st.markdown('<div class="feed-tag">好物预告 · 推广</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="p-desc" style="font-size:14.5px;">{SPOILER_TEXT[cond]}</div>',
                    unsafe_allow_html=True)
    if st.button("继续浏览", type="primary", width="stretch"):
        goto("recommend")
    st.markdown(FOOTER, unsafe_allow_html=True)
    st.stop()

# ---------------- 推荐页 ----------------
if page == "recommend":
    shop_header("猜你喜欢" if exp == "exp3b" else "为您精选")
    step = total_steps()
    step_caption(step, total_steps(), "浏览推荐并做出选择")
    if exp in ("exp1", "exp2"):
        ids = rec_products(exp, style)
        st.markdown("以下 5 件商品由平台根据您的偏好画像生成。请浏览后**勾选您愿意选择的商品**"
                    "（可多选，也可一件都不选），再点击确认。")
        selected = []
        for row in range(3):
            cols = st.columns(2)
            for col, pid_ in zip(cols, ids[row * 2:row * 2 + 2]):
                with col:
                    product_card(pid_, badge=REC_BADGE)
                    if st.checkbox("选择该商品", key=f"sel_{pid_}"):
                        selected.append(pid_)
        st.write("")
        if st.button("确认我的选择", type="primary", width="stretch"):
            decision = "+".join(selected) if selected else "none"
            rec_view = round(time.time() - st.session_state.get("rec_ts", time.time()), 1)
            total_view = round(time.time() - st.session_state.get("start_ts", time.time()), 1)
            log_event(pid, "decision", exp=exp, cond=cond, goal=goal, info=info,
                      surprise=surprise, style=style, selected=selected,
                      n_selected=len(selected), decision=decision,
                      rec_view_seconds=rec_view, total_view_seconds=total_view)
            st.session_state.decision = decision
            st.session_state.rec_view = rec_view
            st.session_state.total_view = total_view
            goto("done")
        st.markdown(FOOTER, unsafe_allow_html=True)
        st.stop()

    product_id = stimulus_product(exp, cond, style)
    if exp in ("exp3a", "exp3b"):
        st.markdown(REC_INTRO)
    if exp == "exp3b":
        product_card(product_id, image_count=3 if cond == "low" else 2,
                     badge=REC_BADGE_3B, stimulus=EXP3B_STIMULUS[cond])
    else:
        product_card(product_id, image_count=2, badge=REC_BADGE)

    if exp == "exp3a" and info == "diagnostic":
        dims = DIAGNOSTIC_INFO[product_id]
        rows = "".join(
            f'<div class="diag-row"><span class="diag-dim">{k}</span>'
            f'<span class="diag-val">{v if v is not None else "待核验"}</span></div>'
            for k, v in dims.items())
        st.markdown(f'<div class="diag-box"><div class="diag-title">需求匹配度解析</div>'
                    f'<div class="p-desc">{DIAG_INTRO}</div>{rows}'
                    f'<div class="p-desc" style="margin-top:8px;">{DIAG_OUTRO}</div></div>',
                    unsafe_allow_html=True)

    st.write("")
    c1, c2 = st.columns(2)
    choose = c1.button("选择该商品", type="primary", width="stretch")
    skip = c2.button("暂不选择", width="stretch")
    if choose or skip:
        decision = "choose" if choose else "skip"
        rec_view = round(time.time() - st.session_state.get("rec_ts", time.time()), 1)
        total_view = round(time.time() - st.session_state.get("start_ts", time.time()), 1)
        log_event(pid, "decision", exp=exp, cond=cond, goal=goal, info=info,
                  surprise=surprise, style=style, product_id=product_id,
                  decision=decision, rec_view_seconds=rec_view,
                  total_view_seconds=total_view)
        st.session_state.decision = decision
        st.session_state.rec_view = rec_view
        st.session_state.total_view = total_view
        goto("done")
    st.markdown(FOOTER, unsafe_allow_html=True)
    st.stop()

# ---------------- 完成页 ----------------
if page == "done":
    shop_header("任务完成")
    decision = st.session_state.get("decision", "choose")
    if exp in ("exp1", "exp2"):
        n = 0 if decision == "none" else len(decision.split("+"))
        if n > 0:
            st.success(f"您选择的 {n} 件商品已记录，感谢您的参与！")
        else:
            st.info("您的浏览结果已记录，感谢您的参与！")
    elif decision == "choose":
        st.success("您选择的商品已记录，感谢您的参与！")
    else:
        st.info("您的浏览结果已记录，感谢您的参与！")

    rec_view = st.session_state.get("rec_view", "")
    total_view = st.session_state.get("total_view", "")
    code = f"{pid}|{decision}|{rec_view}|{total_view}"
    st.markdown('<div class="task-box"><b>最后一步：</b>请复制下方完成码，'
                '返回问卷粘贴到对应的填空题，即可完成本次任务。</div>',
                unsafe_allow_html=True)
    st.code(code, language=None)
    st.caption("完成码包含您的匿名编号、选择与浏览时长，仅用于学术研究。"
               "点击代码框右上角可一键复制。")
    url = return_url(decision)
    if url:
        st.link_button("返回问卷继续作答", url, type="primary", width="stretch")
    st.markdown(FOOTER, unsafe_allow_html=True)
    st.stop()