from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
from uuid import uuid4
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter, range_boundaries
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.chat_file import ChatFile
from app.schemas.chat_file import ChatFileListItem, ChatFileListQuery, ChatFileResponse
from app.services import chat_file_image_service as image_service
from app.services import chat_file_layout_service as layout_service


MAX_FILE_BYTES = 8 * 1024 * 1024


def _archive_check(content):
    with ZipFile(BytesIO(content)) as archive:
        entries = archive.infolist()
        if len(entries) > 2000 or sum(item.file_size for item in entries) > 64 * 1024 * 1024:
            raise BusinessException(message="文件展开后体积过大，请拆分后上传", code=422)


@contextmanager
def _workbook(content):
    book = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
    try:
        yield book
    finally:
        book.close()


def upload_file(db, user, name, content):
    name = PurePath((name or "").replace("\\", "/")).name[:255]
    fmt = PurePath(name).suffix.lower().removeprefix(".")
    if fmt not in ("xlsx", "docx", "pdf") or not 0 < len(content) <= MAX_FILE_BYTES:
        raise BusinessException(message="请选择不超过 8 MB 的 .xlsx、.docx 或 .pdf 文件", code=422)
    try:
        if fmt in ("xlsx", "docx"):
            _archive_check(content)
        if fmt == "xlsx":
            with _workbook(content) as book:
                if not book.worksheets:
                    raise ValueError("文件没有工作表")
        elif fmt == "docx":
            Document(BytesIO(content))
        else:
            pages = PdfReader(BytesIO(content)).pages
            if not pages:
                raise ValueError("文件没有页面")
    except BusinessException:
        raise
    except Exception as exc:
        raise BusinessException(message="文件格式无法解析，请检查文件是否损坏或受保护", code=422) from exc
    digest = sha256(content).hexdigest()
    query = select(ChatFile).filter_by(user_id=user.id, content_hash=digest)
    item = db.scalar(query)
    if item is None:
        item = ChatFile(id=str(uuid4()), user_id=user.id, original_name=name, format=fmt, content_hash=digest, content=content)
        db.add(item)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            item = db.scalar(query)
            if item is None:
                raise
    return ChatFileResponse.model_validate(item)


def list_files(db, user, data: ChatFileListQuery) -> PageResponse[ChatFileListItem]:
    owner = ChatFile.user_id == user.id
    total = db.scalar(select(func.count()).select_from(ChatFile).where(owner))
    rows = db.scalars(select(ChatFile).where(owner).order_by(ChatFile.create_time.desc(), ChatFile.id)
                      .offset((data.page - 1) * data.page_size).limit(data.page_size)).all()
    return PageResponse[ChatFileListItem](list=[ChatFileListItem.model_validate(row) for row in rows], total=total)


def _owned_file(db, user, file_id):
    item = db.scalar(select(ChatFile).filter_by(id=str(file_id), user_id=user.id))
    if item is None:
        raise BusinessException(message="未找到该上传资料", code=404)
    return item


def accessible_files(db, user, ids):
    return [ChatFileResponse.model_validate(_owned_file(db, user, key)).model_dump(mode="json")
            for key in dict.fromkeys(map(str, ids))]


def _get_file(db, user, file_id, allowed_ids):
    if str(file_id) not in allowed_ids:
        raise BusinessException(message="该文件未在当前对话中引用", code=404)
    item = _owned_file(db, user, file_id)
    source = {"file_id": item.id, "file_name": item.original_name, "content_hash": item.content_hash}
    return item, source


def _sheet(book, name):
    if name not in book.sheetnames:
        raise BusinessException(message="没有指定工作表，请先读取工作表列表", code=422)
    return book[name]


def _cell_preview(cell, offset):
    value = str(cell.value) if cell.value is not None else None
    return {"cell": getattr(cell, "coordinate", None), "value": value[offset:offset + 300] if value is not None else None,
            "next_text_offset": offset + 300 if value and len(value) > offset + 300 else None}


def _blocks_for_query(sections, data, position_key):
    matching = []
    last = data.start - 1
    for index, section in enumerate(sections, 1):
        if index < data.start:
            continue
        if index >= data.start + 100:
            break
        last = index
        text = section()
        offset = data.text_offset
        if data.query:
            start = text.casefold().find(data.query.casefold())
            if start < 0:
                continue
            offset = max(0, start - 250)
        matching.append({position_key: index, "text": text[offset:offset + 1200], "text_offset": offset,
                         "next_text_offset": offset + 1200 if len(text) > offset + 1200 else None})
        if len(matching) == data.count:
            break
    return matching, last


def _excel_rows(sheet, cell_range):
    left, top, right, bottom = range_boundaries(cell_range)
    if right < left or bottom < top or right > 16384 or bottom > 1048576 or (right - left + 1) * (bottom - top + 1) > 200:
        raise BusinessException(message="单次最多查看 200 个单元格，请缩小区域", code=422)
    return sheet.iter_rows(min_row=top, max_row=bottom, min_col=left, max_col=right)


def _excel_cells(sheet, cell_range, offset):
    return [[_cell_preview(cell, offset) for cell in row] for row in _excel_rows(sheet, cell_range)]


def _image_directory(images, data):
    return {"total_images": len(images), "images": layout_service.indexed_images(images, data.start, data.count)}


def _office_image(images, data, load, source):
    if data.index is None:
        return {**source, **_image_directory(images, data)}
    metadata, key = layout_service.select_index(images, data.index, "嵌入图片")
    with image_service.open_office_image(load(key)) as image:
        return {**source, "image": {"index": data.index, **metadata}, **image_service.recognize_image(image, data)}


def _excel_metadata(sheet_layout):
    return {
        "tables": sheet_layout["tables"][:8], "total_tables": len(sheet_layout["tables"]),
        "total_images": len(sheet_layout["images"]),
        "images": layout_service.indexed_images(sheet_layout["images"], 1, 8),
    }


def _read_excel(content, data):
    with _workbook(content) as book, ZipFile(BytesIO(content)) as archive:
        if not data.sheet:
            if data.part != "content":
                raise BusinessException(message="请先选择 Excel 工作表", code=422)
            sheets = book.worksheets[data.start - 1:data.start - 1 + data.count]
        else:
            sheets = [_sheet(book, data.sheet)]
        try:
            sheet_layouts = layout_service.excel_layout(archive, {sheet.title for sheet in sheets})
        except Exception:
            if data.part != "content":
                raise
            sheet_layouts = {}

        def metadata(sheet):
            layout = sheet_layouts.get(sheet.title)
            return _excel_metadata(layout) if layout is not None else {"layout_status": "unavailable"}

        if not data.sheet:
            return {"sheets": [{"name": sheet.title, "rows": sheet.max_row, "columns": sheet.max_column, **metadata(sheet)}
                               for sheet in sheets], "total": len(book.worksheets)}
        sheet = sheets[0]
        source = {"sheet": sheet.title}
        if data.part == "content":
            cell_range = data.cell_range or "A1:H8"
            return {**source, **metadata(sheet), "range": cell_range, "rows": _excel_cells(sheet, cell_range, data.text_offset)}
        layout = sheet_layouts.get(sheet.title, {"tables": [], "images": []})
        if data.part == "image":
            return _office_image(layout["images"], data, archive.read, source)

        tables = layout["tables"]
        if data.index is None:
            return {**source, "total_tables": len(tables), "tables": tables[data.start - 1:data.start - 1 + data.count]}
        table = layout_service.select_index(tables, data.index, "Excel 原生表格")
        left, top, right, bottom = range_boundaries(table["range"])
        row_start = top + data.start - 1
        row_end = min(bottom, row_start + data.count - 1)
        col_start = left + data.column_start - 1
        col_end = min(right, col_start + 11)
        if row_start > bottom or col_start > right:
            return {**source, "table": table, "rows": [], "next_start": None, "next_column": None}
        area = f"{get_column_letter(col_start)}{row_start}:{get_column_letter(col_end)}{row_end}"
        return {**source, "table": table, "range": area, "rows": _excel_cells(sheet, area, data.text_offset),
                "next_start": row_end - top + 2 if row_end < bottom else None,
                "next_column": col_end - left + 2 if col_end < right else None}


def _read_word(content, data):
    document = Document(BytesIO(content))
    blocks = list(document.iter_inner_content())
    if data.part != "content":
        block = layout_service.select_index(blocks, data.block, "Word 内容块")
        source = {"block": data.block}
        if data.part == "image":
            return _office_image(layout_service.word_images(block, document.part), data, lambda part: part.blob, source)
        if hasattr(block, "text"):
            raise BusinessException(message="指定的 Word 内容块不是表格", code=422)
        rows = [[cell.text for cell in row.cells] for row in block.rows]
        columns = len(block.columns)
        return {**source, "table": {"rows": len(rows), "columns": columns},
                **layout_service.table_rows(rows, data, columns)}

    def text_of(block):
        if hasattr(block, "text"):
            return block.text
        return "\n".join(f"第{index}行 " + " | ".join(cell.text for cell in row.cells) for index, row in enumerate(block.rows, 1))

    selected, last = _blocks_for_query((lambda block=block: text_of(block) for block in blocks), data, "block")
    for entry in selected:
        block = blocks[entry["block"] - 1]
        images = layout_service.word_images(block, document.part)
        entry.update(kind="paragraph" if hasattr(block, "text") else "table",
                     total_images=len(images), images=layout_service.indexed_images(images, 1, 8))
        if entry["kind"] == "table":
            entry["table"] = {"rows": len(block.rows), "columns": len(block.columns)}
    result = {"total_blocks": len(blocks), "blocks": selected, "next_start": last + 1 if last < len(blocks) else None}
    if data.query:
        result["search_scope"] = "段落和表格文字。嵌入图片需要分别读取。"
    return result


def _read_pdf(content, data):
    if data.part != "content":
        if data.page is None:
            raise BusinessException(message="请指定要读取的 PDF 页码", code=422)
        if data.part == "table":
            return layout_service.read_pdf_table(content, data)
        with image_service.render_pdf_page(content, data.page) as image:
            return {"page": data.page, **image_service.recognize_image(image, data)}
    pages = PdfReader(BytesIO(content)).pages
    selected, last = _blocks_for_query((lambda page=page: page.extract_text() or "" for page in pages), data, "page")
    layout_service.pdf_layout(content, selected)
    for entry in selected:
        entry["has_text_layer"] = bool(entry["text"].strip()) if entry["text_offset"] == 0 else None
    result = {"total_pages": len(pages), "pages": selected, "next_start": last + 1 if last < len(pages) else None}
    if data.query:
        result["search_scope"] = "PDF 原生文字层。扫描页或图片中文字需要逐页识别。"
    return result


def read_file(db, user, data, allowed_ids):
    if data.part == "markdown":
        from app.services.chat_file_markdown_service import read_markdown

        return read_markdown(db, user, data, allowed_ids)
    item, source = _get_file(db, user, data.file_id, allowed_ids)
    result = {**source, "part": data.part}
    try:
        read = {"xlsx": _read_excel, "docx": _read_word, "pdf": _read_pdf}[item.format]
        return {**result, **read(item.content, data)}
    except BusinessException:
        raise
    except Exception as exc:
        raise BusinessException(message="文件内容无法读取，请检查原件", code=422) from exc


def total_file_rows(db, user, data, allowed_ids):
    item, source = _get_file(db, user, data.file_id, allowed_ids)
    if item.format != "xlsx":
        raise BusinessException(message="请选择 Excel 工作表计算", code=422)
    amount_column = column_index_from_string(data.amount_column)
    conditions = [(column_index_from_string(condition.column), condition.value) for condition in data.conditions]
    columns = [amount_column, *(column for column, _ in conditions)]
    left, right = min(columns), max(columns)
    if right > 16384 or (right - left + 1) * (data.end_row - data.start_row + 1) > 500000:
        raise BusinessException(message="选择的计算区域过大，请分批计算", code=422)
    amount = Decimal(0)
    matched = 0
    with _workbook(item.content) as book, localcontext() as precision:
        precision.prec = 64
        sheet = _sheet(book, data.sheet)
        rows = sheet.iter_rows(min_row=data.start_row, max_row=data.end_row, min_col=left, max_col=right, values_only=True)
        for number, row in enumerate(rows, data.start_row):
            if not any(value is not None for value in row):
                continue
            if any(str(row[column - left]).strip() != value.strip() for column, value in conditions):
                continue
            try:
                value = Decimal(str(row[amount_column - left]).strip())
                if not value.is_finite() or len(value.as_tuple().digits) > 38 or abs(value.as_tuple().exponent) > 18:
                    raise InvalidOperation
            except (ValueError, InvalidOperation) as exc:
                raise BusinessException(message=f"{data.amount_column}{number} 未取得可计算数值，请确认该行及列的口径", code=422) from exc
            amount += value
            matched += 1
    return {**source, "sheet": data.sheet, "amount_column": data.amount_column,
            "start_row": data.start_row, "end_row": data.end_row, "conditions": [item.model_dump() for item in data.conditions],
            "matched_rows": matched, "total": format(amount, "f")}
