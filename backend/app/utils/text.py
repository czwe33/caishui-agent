import re


def clean_business_name(value: str):
    """仅清理名称末尾的模拟说明，保留有业务意义的括号。"""
    return re.sub(r"(?:\s*[（(](?:比赛)?模拟[）)])+\s*$", "", value.strip()).strip()
