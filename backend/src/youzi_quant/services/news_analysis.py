"""新闻证据分类与保守归并，不能从标题推定事实或个股收益。"""
import re
from youzi_quant.services.news_sources import DISCLOSURE, EXCHANGE, FEEDS

# 标题匹配词、相关行业检索词。行业仅作查找入口，不能据此推断公司业务。
TOPICS = {
    "智能感知": ("传感器 智能感知 雷达 光学", "光学 电子元件 仪器仪表"),
    "算电协同": ("算电协同 电力数据中心 智算中心", "电力 电网 电源 通信"),
    "人工智能": ("人工智能 AI 算力 大模型 超算 智能体 数据中心", "软件 计算机 消费电子 通信 半导体"),
    "芯片": ("芯片 半导体 光刻 集成电路 存储器", "半导体 电子元件 电子化学 电子设备制造"),
    "机器人": ("机器人 具身智能 工业自动化", "自动化 通用设备 专用设备"),
    "智能汽车": ("智能汽车 智能驾驶 自动驾驶 辅助驾驶 车联网", "汽车 乘用车 商用车"),
    "汽车产业": ("汽车 新能源车 车企 乘用车", "汽车 乘用车 商用车"),
    "核能": ("核电 核技术 核聚变 核能", "核电 电力 电源设备 专用设备"),
    "新能源": ("光伏 风电 储能 锂电 电池 新能源 氢能", "光伏 电池 风电 电力 电源"),
    "航空航天": ("商业航天 火箭 卫星 航空 低空经济 无人机", "航天 航空 飞行器"),
    "医药健康": ("创新药 医药 医疗 生物制药 药品", "医药 医疗 制药 生物 中药"),
    "基础设施": ("基建 轨道交通 高铁 水利 基础设施 城市更新", "工程 建筑 水泥 铁路"),
    "大消费": ("消费 零售 文旅 旅游 餐饮 以旧换新", "家居 商业 零售 百货 食品 旅游 家电 餐饮 住宿 酒、饮料"),
    "资源材料": ("稀土 有色金属 黄金 铜矿 钢铁 原油 煤炭", "有色 黑色金属 钢铁 石油 煤炭"),
    "金融政策": ("央行 降息 降准 货币政策 证监会 资本市场 政策性银行 逆回购 再贷款 深交所 上交所", "银行 证券 保险 多元金融"),
    "外贸物流": ("外贸 出口 关税 跨境电商 跨境贸易 物流 航运", "贸易 物流 港口 航运 水上运输 运输代理"),
}


RISK = re.compile("拟禁|禁止|制裁|限制|下调|下滑|亏损|预亏|下降|调查|立案|处罚|风险|减持|下跌|跌停|终止|暂停|延期|召回|黑客|冲突|遇阻|取消|暴跌|洗钱")
SUPPORT = re.compile("获批|批准|中标|增持|补贴|支持|扶持|投产|落地|突破|签约|上调|增长|创新高|正式发布|印发")
UNCERTAIN = re.compile("传闻|网传|据传|消息人士|尚未证实|辟谣|澄清|不属实|否认")
PENDING = re.compile("拟|有望|或将|预计|计划|征求意见|将于|即将")
TERMS = {name: [re.compile(r"(?<![A-Z])AI(?![A-Z])", re.I) if word == "AI" else re.compile(word)
                for word in words.split()] for name, (words, _) in TOPICS.items()}


def classify(item: dict) -> dict:
    """记录实际命中词和位置，摘要只在标题无题材时补充。"""
    title = item["title"]
    channel = item.get("channel", "")
    source = FEEDS.get(channel, "历史来源")
    evidence = "公司披露" if channel == DISCLOSURE else "交易所发布" if channel in EXCHANGE else "媒体报道"
    matches = {}
    basis = "标题"
    for basis, text in (("标题", title), ("摘要", item.get("excerpt") or "")):
        if not text:
            continue
        for name, terms in TERMS.items():
            if name == "外贸物流" and re.search("洗钱|犯罪|诈骗|走私", title):
                continue
            hit = next((m for term in terms if (m := term.search(text))), None)
            if hit:
                matches[name] = hit.group()
        if matches:
            break
    risk = RISK.search(title)
    support = SUPPORT.search(title)
    status = "传闻或澄清" if UNCERTAIN.search(title) else "计划或预期" if PENDING.search(title) else evidence
    tone = "中性或不明"
    if risk:
        tone = "多空并存" if support else "风险提示"
    elif support and status != "传闻或澄清":
        tone = "积极措辞"
    return dict(item, topics=list(matches), matches=matches, basis=basis if matches else None,
                source=source, evidence=evidence, status=status, tone=tone,
                cue="、".join(m.group() for m in (risk, support) if m))


def event_key(row: dict) -> tuple:
    """相同标题在同日合并。只有明确的标准发布可跨标题归并，保留风险和澄清差异。"""
    title = re.sub(r"[^\w]", "", row["title"]).upper()
    if ("机器人" in title and ("产品标识码" in title or "数字身份" in title)
            and ("国标" in title or "国家标准" in title) and "发布" in title):
        title = "机器人产品标识码国家标准发布"
    return (row["published"][:10], title, row["status"] in ("传闻或澄清", "计划或预期"),
            bool(RISK.search(row["title"])), row.get("channel") == DISCLOSURE)


def group_news(rows: list[dict]) -> list[dict]:
    """保留全部来源，组内优先展示交易所原文，其次为最近的报道。"""
    groups = {}
    for item in rows:
        row = classify(item)
        groups.setdefault(event_key(row), []).append(row)
    events = []
    for reports in groups.values():
        primary = next((r for r in reports if r["evidence"] == "交易所发布"), reports[0])
        others = [r for r in reports if r is not primary]
        events.append(dict(primary, others=others, reports=len(reports),
                           latest=max(r["published"] for r in reports)))
    return events
