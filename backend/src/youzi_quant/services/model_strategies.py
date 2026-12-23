"""模型模拟盘与研究回放共用的策略定义。键名用于持久化，展示名称可独立调整。"""
DAILY_PLANS = (
    ("逐日双模型确认", "consensus", True),
    ("逐日量价", "daily_basic", True),
    ("逐日情绪题材", "daily_model", True),
    ("双模型同名额原序", "daily_matched", True),
)


SHORT_PLANS = (
    ("逐日情绪题材 · 3 日", "short3", 3),
    ("三日同名额原序", "short3_matched", 3),
    ("逐日情绪题材 · 1 日", "short1", 1),
    ("一日同名额原序", "short1_matched", 1),
)


PLANS = (
    ("轮动龙头＋动态退出", "leaders", True),
    ("启动形态＋固定退出", "shape_fixed", False),
    ("强势题材＋固定退出", "strong", False),
    ("轮动龙头＋固定退出", "leaders_fixed", False),
    ("启动形态＋动态退出", "shape", True),
    ("新闻确认＋动态退出", "news", True),
    ("情绪题材模型", "model", True),
    ("基础量价模型", "basic", True),
    ("模型同名额原序", "matched", True),
    *DAILY_PLANS,
    ("长历史 · 基础", "long_base", True),
    ("长历史 · KDJ", "long_kdj", True),
    ("长历史 · MACD", "long_macd", True),
    ("长历史 · KDJ＋MACD", "technical", True),
    ("收益与胜率联合", "joint", True),
    ("盈利分类", "direction", True),
    ("联合同名额回归", "joint_matched", True),
    ("五日回归固定退出", "daily_fixed", False),
    ("五日到期回归", "expiry", False),
    ("五日到期双指标", "expiry_ta", False),
    ("五日到期融合", "blend", False),
    ("长短周期确认", "confirmed_macd", False),
    ("市场宽度过滤", "breadth", False),
    ("融合同名额原序", "blend_matched", False),
)


STRATEGIES = {key: (name, 5, dynamic) for name, key, dynamic in PLANS}
STRATEGIES.update({key: (name, hold, True) for name, key, hold in SHORT_PLANS})
