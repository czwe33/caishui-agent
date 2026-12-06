import calendar
from datetime import date
import re

from app.common.exceptions import BusinessException


def get_month_range(month: str):
    """明确指定月份，使用日期范围查询，不默认采用当前月份。"""
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise BusinessException(message="月份格式应为 YYYY-MM", code=422)
    year, month_number = map(int, month.split("-"))
    try:
        start = date(year, month_number, 1)
        end = date(year, month_number, calendar.monthrange(year, month_number)[1])
    except ValueError as exc:
        raise BusinessException(message="月份不正确", code=422) from exc
    return start, end


def validate_page(page: int, page_size: int):
    if type(page) is not int or type(page_size) is not int or page < 1 or not 1 <= page_size <= 100:
        raise BusinessException(message="页码应大于零，每页数量应为 1 至 100", code=422)
