"""主板选股范围与公开简称核验。历史回放使用当日状态，不用后来的名字。"""
import re
import unicodedata


def normalized(name: str) -> str:
    """统一全半角、大小写和夹在风险标记中的空白。"""
    return "".join(unicodedata.normalize("NFKC", name).upper().split())


def board_reason(code: str) -> str:
    """只允许六位沪深主板代码。"""
    if re.fullmatch(r"(00|60)[0-9]{4}", code):
        return ""
    if code.startswith("68"):
        return "科创板不参与主板筛选"
    if code.startswith("30"):
        return "创业板不参与主板筛选"
    return "非沪深主板代码"


def risk_name(name: str) -> bool:
    """可识别 ST、*ST、S*ST 以及退市整理标记。"""
    text = normalized(name)
    return "ST" in text or "退" in text
