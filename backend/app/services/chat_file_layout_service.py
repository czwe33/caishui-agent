from io import BytesIO
from posixpath import basename, dirname, join, normpath

import pdfplumber
from defusedxml.ElementTree import fromstring
from docx.oxml.ns import qn
from openpyxl.utils import get_column_letter, range_boundaries

from app.common.exceptions import BusinessException


def _package_links(archive, part=""):
    path = join(dirname(part), "_rels", basename(part) + ".rels")
    try:
        root = fromstring(archive.read(path))
    except KeyError:
        return {}
    links = {}
    for item in root:
        if item.get("TargetMode") == "External":
            continue
        target = item.get("Target", "")
        path = normpath(target.lstrip("/") if target.startswith("/") else join(dirname(part), target))
        if path == ".." or path.startswith("../") or path not in archive.NameToInfo:
            continue
        links[item.get("Id")] = (item.get("Type", "").rsplit("/", 1)[-1], path)
    return links


def _relationship_id(element, name):
    return next((value for key, value in element.attrib.items() if key.endswith("}" + name)), None)


def excel_layout(archive, sheet_names):
    workbook = next((path for role, path in _package_links(archive).values() if role == "officeDocument"), None)
    if workbook is None:
        return {}
    workbook_links = _package_links(archive, workbook)
    layout = {}
    for sheet in fromstring(archive.read(workbook)).findall("./{*}sheets/{*}sheet"):
        name = sheet.get("name")
        relationship = workbook_links.get(_relationship_id(sheet, "id"))
        if name not in sheet_names or relationship is None:
            continue
        tables, images = [], []
        for role, path in _package_links(archive, relationship[1]).values():
            if role == "table":
                element = fromstring(archive.read(path))
                cell_range = element.get("ref")
                left, top, right, bottom = range_boundaries(cell_range)
                tables.append({"index": len(tables) + 1, "name": element.get("displayName"),
                               "range": cell_range, "rows": bottom - top + 1, "columns": right - left + 1})
            elif role == "drawing":
                images.extend(_excel_images(archive, path))
        layout[name] = {"tables": tables, "images": images}
    return layout


def _excel_images(archive, drawing):
    links = _package_links(archive, drawing)
    images = []
    for anchor in fromstring(archive.read(drawing)):
        origin = anchor.find("./{*}from")
        cell = None
        if origin is not None:
            col = int(origin.findtext("./{*}col"))
            row = int(origin.findtext("./{*}row"))
            cell = f"{get_column_letter(col + 1)}{row + 1}"
        for blip in anchor.findall(".//{*}blip"):
            relationship = links.get(_relationship_id(blip, "embed"))
            if relationship and relationship[0] == "image":
                images.append(({"cell": cell}, relationship[1]))
    return images


def word_images(block, part):
    images = []
    embedded = [element.get(qn("r:embed")) for element in block._element.xpath(".//a:blip")]
    embedded.extend(element.get(qn("r:id")) for element in block._element.xpath(
        ".//*[local-name()='imagedata' and namespace-uri()='urn:schemas-microsoft-com:vml']"
    ))
    for key in embedded:
        relation = part.rels.get(key)
        if relation and not relation.is_external and relation.reltype.endswith("/image"):
            target = relation.target_part
            images.append(({"mime_type": target.content_type}, target))
    return images


def indexed_images(images, start, count):
    return [
        {"index": index, **metadata}
        for index, (metadata, _) in enumerate(images[start - 1:start - 1 + count], start)
    ]


def select_index(items, index, label):
    if index is None or index > len(items):
        raise BusinessException(message=f"{label}不存在，请先查看该位置的内容目录", code=404)
    return items[index - 1]


def table_rows(rows, data, column_count):
    if data.column_start > column_count:
        raise BusinessException(message="表格列号超出范围", code=422)
    column_end = min(column_count, data.column_start + 11)
    return {
        "rows": [
            {"row": index, "cells": [value[:300] if value is not None else None
                                      for value in row[data.column_start - 1:column_end]]}
            for index, row in enumerate(rows[data.start - 1:data.start - 1 + data.count], data.start)
        ],
        "next_start": data.start + data.count if data.start - 1 + data.count < len(rows) else None,
        "column_start": data.column_start,
        "next_column": column_end + 1 if column_end < column_count else None,
    }


def _pdf_tables(page):
    if len(page.edges) > 2000:
        raise BusinessException(message="当前页线条较多，无法直接提取表格，请按页面图片读取", code=422)
    return sorted(page.find_tables(), key=lambda table: (table.bbox[1], table.bbox[0]))


def _pdf_table_metadata(tables):
    return [{"index": index, "bbox": list(table.bbox), "rows": len(table.rows), "columns": len(table.columns)}
            for index, table in enumerate(tables, 1)]


def pdf_layout(content, selected):
    if not selected:
        return
    numbers = [entry["page"] for entry in selected]
    try:
        with pdfplumber.open(BytesIO(content), pages=numbers) as document:
            for entry, page in zip(selected, document.pages, strict=True):
                try:
                    entry.update(image_count=len(page.images), tables=_pdf_table_metadata(_pdf_tables(page)),
                                 table_coordinate_unit="pt", layout_status="available")
                except Exception:
                    entry["layout_status"] = "unavailable"
    except Exception:
        # 原文字层仍可读取，版面分析失败时可单独尝试渲染该页。
        for entry in selected:
            entry.setdefault("layout_status", "unavailable")


def read_pdf_table(content, data):
    with pdfplumber.open(BytesIO(content), pages=[data.page]) as document:
        page = select_index(document.pages, 1, "PDF 页面")
        tables = _pdf_tables(page)
        metadata = _pdf_table_metadata(tables)
        result = {"page": data.page, "table_coordinate_unit": "pt", "tables": metadata}
        if data.index is None:
            return result
        table = select_index(tables, data.index, "PDF 表格")
        return {**result, "table": metadata[data.index - 1],
                **table_rows(table.extract(), data, len(table.columns))}
