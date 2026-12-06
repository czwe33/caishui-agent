"""规则文件加载、向量库构建和带适用范围过滤的检索。"""

import argparse
from contextlib import contextmanager
from datetime import date, datetime
from hashlib import sha256
import json
import logging
from os import link
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import quote

import yaml
from pydantic import ValidationError

from app.common.constants import BusinessPermission
from app.common.exceptions import BusinessException
from app.config import CHROMA_DIR, KB_DIR, settings
from app.schemas.kb import RuleCreate, RuleDetail, RuleList, RuleMarkdownBody, RuleStatusUpdate, RuleSummary, RuleUpdate
from app.services.permission_service import get_business_company_ids, has_business_permission, is_admin, require_business_permission
from app.services.user_service import get_current_user


logger = logging.getLogger(__name__)
_knowledge_lock = RLock()
_collection = None
_passage_collection = None
_embedding_fn = None
METADATA_FIELDS = (
    "rule_id", "rule_name", "company_ids",
    "effective_from", "enabled",
)


def _read_rule_markdown(text: str, source: str):
    if not text.startswith("---\n"):
        raise BusinessException(message=f"规则文件缺少元数据：{source}")
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        raise BusinessException(message=f"规则元数据格式不正确：{source}")
    try:
        raw = yaml.safe_load(parts[0][4:])
    except yaml.YAMLError as exc:
        raise BusinessException(message=f"规则元数据格式不正确：{source}") from exc
    if not isinstance(raw, dict) or any(key not in raw for key in METADATA_FIELDS):
        raise BusinessException(message=f"规则元数据不完整：{source}")
    metadata = {key: raw[key] for key in METADATA_FIELDS}
    _validate_metadata(metadata, source)
    content = parts[1].strip()
    if not content:
        raise BusinessException(message=f"规则正文不能为空：{source}")
    return metadata, content


def preview_rule_markdown(markdown: str) -> RuleCreate | RuleMarkdownBody:
    """读取上传正文及可选的规则元数据，正式保存仍走规则接口。"""
    text = markdown.removeprefix("\ufeff").replace("\r\n", "\n")
    try:
        if not text.startswith("---\n"):
            return RuleMarkdownBody(content=text)
        metadata, content = _read_rule_markdown(text, "上传的 Markdown")
        metadata["effective_from"] = datetime.strptime(str(metadata["effective_from"]), "%Y%m%d").date()
        return RuleCreate(**metadata, content=content)
    except ValidationError as exc:
        field = exc.errors()[0]["loc"][0]
        raise BusinessException(message=f"Markdown 的 {field} 不符合规则表单要求", code=422) from exc


def _load_catalog(directory: Path | None = None):
    catalog = {}
    for path in sorted((directory or KB_DIR).glob("*.md")):
        metadata, content = _read_rule_markdown(path.read_text(encoding="utf-8-sig"), path.name)
        document_id = path.stem
        if document_id in catalog:
            raise BusinessException(message=f"规则文件重复：{document_id}")
        catalog[document_id] = (path, {"id": document_id, "content": content, "metadata": metadata})
    return catalog


def load_rules(directory: Path | None = None):
    """读取 Markdown 的 YAML 元数据和完整正文。"""
    catalog = _load_catalog(directory)
    if not catalog:
        raise BusinessException(message="知识库目录中没有规则文档")
    rules = [rule for _, rule in catalog.values()]
    _validate_versions(rules)
    return rules


def _validate_metadata(metadata: dict, filename: str):
    for key in ("rule_id", "rule_name"):
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise BusinessException(message=f"{filename} 的 {key} 必须为非空字符串")
    companies = metadata["company_ids"]
    if not isinstance(companies, list) or not companies:
        raise BusinessException(message=f"{filename} 的适用企业不能为空")
    if any(not isinstance(item, str) or not item.strip() for item in companies):
        raise BusinessException(message=f"{filename} 的企业编号格式不正确")
    if len(companies) != len(set(companies)):
        raise BusinessException(message=f"{filename} 的适用企业重复")
    if type(metadata["enabled"]) is not bool:
        raise BusinessException(message=f"{filename} 的 enabled 必须为布尔值")
    if type(metadata["effective_from"]) is not int or len(str(metadata["effective_from"])) != 8:
        raise BusinessException(message=f"{filename} 的生效日期必须为 YYYYMMDD 整数")
    try:
        datetime.strptime(str(metadata["effective_from"]), "%Y%m%d")
    except ValueError as exc:
        raise BusinessException(message=f"{filename} 的生效日期不正确") from exc


def get_embedding_fn():
    global _embedding_fn
    if _embedding_fn is None:
        from chromadb.utils import embedding_functions

        _embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=settings.EMBEDDING_MODEL_NAME,
            normalize_embeddings=True,
            local_files_only=settings.EMBEDDING_LOCAL_FILES_ONLY,
        )
    return _embedding_fn


def get_collection():
    """延迟加载 Chroma 和 embedding，普通框架启动无需下载模型。"""
    global _collection
    if _collection is None:
        _collection = _open_collection(settings.CHROMA_COLLECTION_NAME)
    return _collection


def get_passage_collection():
    global _passage_collection
    if _passage_collection is None:
        _passage_collection = _open_collection(f"{settings.CHROMA_COLLECTION_NAME}_passages")
    return _passage_collection


def _open_collection(name):
    import chromadb

    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_or_create_collection(name=name, embedding_function=get_embedding_fn())


def build_vector_store():
    """增量同步完整规则和用于排序的段落索引。"""
    with _knowledge_lock:
        rules = load_rules()
        with _publishing():
            return _sync_rules(rules)


def _pending_marker():
    return CHROMA_DIR / f".{settings.CHROMA_COLLECTION_NAME}.sync-pending"


@contextmanager
def _publishing():
    marker = _pending_marker()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    yield
    marker.unlink(missing_ok=True)


def _require_synced():
    if _pending_marker().exists():
        raise BusinessException(message="知识库上次同步未完成，请在知识库页面重新同步", code=503)


def _sync_rules(rules):
    passages = _passage_records(rules)
    rule_collection = get_collection()
    passage_collection = get_passage_collection()
    stored_rules = _read_collection(rule_collection)
    stored_passages = _read_collection(passage_collection)
    passage_counts = _sync_collection(passage_collection, passages, stored_passages)
    return {
        "rule_count": len(rules),
        **_sync_collection(rule_collection, rules, stored_rules),
        "passages": {"count": len(passages), **passage_counts},
    }


def _rule_revision(rule):
    # 保持已落盘旧规则的校验摘要，避免仅移除字段就让历史会话失效。
    prefix = f"{rule['metadata']['rule_id']}_v"
    if rule["id"].startswith(prefix):
        rule = {**rule, "metadata": {**rule["metadata"], "version": rule["id"][len(prefix):]}}
    return sha256(json.dumps(rule, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def knowledge_revision(company_ids):
    """标识当前用户可用的启用规则，供同会话识别过期答复。"""
    with _knowledge_lock:
        ids = set(company_ids)
        revisions = [_rule_revision(rule) for _, rule in _load_catalog().values()
                     if rule["metadata"]["enabled"] and ids.intersection(rule["metadata"]["company_ids"])]
        pending = _pending_marker().exists()
        return sha256(json.dumps([pending, sorted(revisions)]).encode()).hexdigest()


def _company_access(db, user):
    """可读企业决定能看到哪些规则；维护还要求管理员身份及对应企业写权限。"""
    current_user = get_current_user(db, user.id)
    readable = set(get_business_company_ids(db, current_user, BusinessPermission.RULES_READ))
    writable = {
        company_id for company_id in readable if has_business_permission(current_user, company_id, BusinessPermission.RULES_MANAGE)
    } if is_admin(current_user) else set()
    return readable, writable


def _rule_response(path, rule, writable, detail=False):
    metadata = rule["metadata"]
    fields = {
        **metadata, "id": rule["id"], "source": path.name,
        "effective_from": datetime.strptime(str(metadata["effective_from"]), "%Y%m%d").date(),
        "can_edit": set(metadata["company_ids"]).issubset(writable),
    }
    if detail:
        return RuleDetail(**fields, content=rule["content"], revision=_rule_revision(rule))
    return RuleSummary(**fields)


def list_rules(db, user):
    readable, writable = _company_access(db, user)
    with _knowledge_lock:
        catalog = _load_catalog()
        rows = [_rule_response(path, rule, writable) for path, rule in catalog.values()
                if readable.intersection(rule["metadata"]["company_ids"])]
    return RuleList(rules=rows, writable_company_ids=sorted(writable), can_sync=_can_sync(catalog, writable))


def _find_rule(catalog, document_id, readable):
    if document_id not in catalog:
        raise BusinessException(message="规则不存在", code=404)
    path, rule = catalog[document_id]
    if not readable.intersection(rule["metadata"]["company_ids"]):
        raise BusinessException(message="没有该规则的访问权限", code=403)
    return path, rule


def get_rule_detail(db, user, document_id):
    readable, writable = _company_access(db, user)
    with _knowledge_lock:
        path, rule = _find_rule(_load_catalog(), document_id, readable)
        return _rule_response(path, rule, writable, detail=True)


def _validate_versions(rules):
    """同企业同规则在同一天只能发布一个启用版本。"""
    seen = set()
    for rule in rules:
        metadata = rule["metadata"]
        if not metadata["enabled"]:
            continue
        for company_id in metadata["company_ids"]:
            key = (company_id, metadata["rule_id"], metadata["effective_from"])
            if key in seen:
                raise BusinessException(message=f"规则 {metadata['rule_id']} 在同一企业和生效日已有启用版本，请先停用旧版", code=409)
            seen.add(key)


def _publish_rule(catalog, path, rule):
    """先更新索引，再新增规则文件或保存指定版本的更正。"""
    original = {key: item for key, (_, item) in catalog.items()}
    desired = {**original, rule["id"]: rule}
    _validate_versions(desired.values())
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as staged:
        staged_path = Path(staged.name)
    try:
        header = yaml.safe_dump(rule["metadata"], allow_unicode=True, sort_keys=False)
        staged_path.write_text(f"---\n{header}---\n\n{rule['content']}\n", encoding="utf-8")
        with _publishing():
            try:
                _sync_rules(desired.values())
                if rule["id"] in original:
                    staged_path.replace(path)
                else:
                    # 新增文件使用排他方式，即使目标文件在同步期间出现也不会覆盖它。
                    link(staged_path, path)
            except Exception as exc:
                try:
                    _sync_rules(original.values())
                except Exception:
                    logger.exception("规则索引修复失败")
                    raise BusinessException(message="规则未保存，索引暂不可用，请在知识库页面重新同步", code=503) from exc
                logger.exception("规则发布失败，已恢复原索引")
                return False
    finally:
        staged_path.unlink(missing_ok=True)
    return True


def save_rule(db, user, data: RuleCreate | RuleUpdate | RuleStatusUpdate, document_id: str | None = None):
    """新增、更新及启停共用校验、索引同步和发布路径。"""
    readable, writable = _company_access(db, user)
    with _knowledge_lock:
        if not writable:
            raise BusinessException(message="需要管理员及企业写权限才能维护规则", code=403)
        _require_synced()
        catalog = _load_catalog()
        if document_id is None:
            document_id = f"{data.rule_id}_{data.effective_from:%Y%m%d}"
            if document_id in catalog:
                companies = "+".join(quote(company, safe="") for company in sorted(data.company_ids))
                document_id = f"{document_id}_{companies}"
            if document_id in catalog:
                raise BusinessException(message="已存在相同编号、生效日期和企业的规则，请编辑原规则", code=409)
            if len(document_id.encode("utf-8")) > 240:
                raise BusinessException(message="适用企业过多，请分开发布规则", code=422)
            path = KB_DIR / f"{document_id}.md"
            if path.exists():
                raise BusinessException(message="规则源文件已存在", code=409)
            metadata = {"rule_id": data.rule_id, "enabled": data.enabled}
            previous_companies = set()
        else:
            path, previous = _find_rule(catalog, document_id, readable)
            metadata = dict(previous["metadata"])
            previous_companies = set(metadata["company_ids"])
            if not previous_companies.issubset(writable):
                raise BusinessException(message="需要规则涉及的全部企业的维护权限", code=403)
            if data.revision != _rule_revision(previous):
                raise BusinessException(message="当前版本已被修改，请重新打开后再保存", code=409)

        if isinstance(data, (RuleCreate, RuleUpdate)):
            metadata.update(
                rule_name=data.rule_name, company_ids=data.company_ids,
                effective_from=int(data.effective_from.strftime("%Y%m%d")),
            )
            content = data.content
        else:
            metadata["enabled"] = data.enabled
            content = previous["content"]
        affected_companies = previous_companies.union(metadata["company_ids"])
        # writable 已含管理员身份、企业写权限和企业存在性，不必逐企业再校验一遍。
        if not affected_companies.issubset(writable):
            raise BusinessException(message="需要规则涉及的全部企业的维护权限", code=403)
        _validate_metadata(metadata, path.name)
        rule = {"id": document_id, "metadata": metadata, "content": content.replace("\r\n", "\n")}
        if not _publish_rule(catalog, path, rule):
            raise BusinessException(message="知识库同步失败，本次更改未保存，请稍后重试", code=503)
        return _rule_response(path, rule, writable, detail=True)


def _can_sync(catalog, writable):
    return bool(writable) and all(set(rule["metadata"]["company_ids"]).issubset(writable)
                                  for _, rule in catalog.values())


def resync_rules(db, user):
    """只允许能维护全部规则企业的用户执行整库修复。"""
    _, writable = _company_access(db, user)
    with _knowledge_lock:
        if not _can_sync(_load_catalog(), writable):
            raise BusinessException(message="需要知识库全部企业的维护权限", code=403)
        try:
            build_vector_store()
        except BusinessException:
            raise
        except Exception as exc:
            logger.exception("知识库同步失败")
            raise BusinessException(message="知识库同步失败，请检查向量模型和存储配置后重试", code=503) from exc


def _passage_records(rules):
    records = {}
    for rule in rules:
        metadata = rule["metadata"]
        passage_metadata = {**metadata, "parent_rule_id": rule["id"]}
        for part in rule["content"].split("\n\n"):
            if not part.strip():
                continue
            content = f"{metadata['rule_name']}\n{part.strip()}"
            digest = sha256(content.encode("utf-8")).hexdigest()
            record_id = f"{rule['id']}:{digest}"
            records[record_id] = {"id": record_id, "content": content, "metadata": passage_metadata}
    return list(records.values())


def _read_collection(collection):
    existing = collection.get(include=["documents", "metadatas"])
    stored = {
        record_id: (content, metadata or {})
        for record_id, content, metadata in zip(
            existing["ids"], existing["documents"], existing["metadatas"]
        )
    }
    embedding_config = collection.configuration_json.get("embedding_function") or {}
    stored_model = (embedding_config.get("config") or {}).get("model_name")
    if stored and stored_model and stored_model != settings.EMBEDDING_MODEL_NAME:
        raise BusinessException(message="知识库的向量模型已变更，请配置新的 Chroma 集合后同步")
    return stored


def _sync_collection(collection, records, stored):
    document_updates = []
    metadata_updates = []
    added_count = 0
    for record in records:
        record_id = record["id"]
        if record_id not in stored:
            document_updates.append(record)
            added_count += 1
            continue

        previous_content, previous_metadata = stored[record_id]
        metadata = record["metadata"]
        changes = {
            key: value for key, value in metadata.items()
            if type(previous_metadata.get(key)) is not type(value)
            or previous_metadata.get(key) != value
        }
        # Chroma 合并元数据，用 None 删除旧库中已废弃的字段。
        changes.update(dict.fromkeys(previous_metadata.keys() - metadata.keys()))
        if previous_content != record["content"]:
            document_updates.append({**record, "metadata": {**metadata, **changes}})
        elif changes:
            metadata_updates.append((record_id, changes))

    if document_updates:
        collection.upsert(
            ids=[record["id"] for record in document_updates],
            documents=[record["content"] for record in document_updates],
            metadatas=[record["metadata"] for record in document_updates],
        )
    if metadata_updates:
        collection.update(
            ids=[record_id for record_id, _ in metadata_updates],
            metadatas=[changes for _, changes in metadata_updates],
        )
    stale_ids = sorted(stored.keys() - {record["id"] for record in records})
    if stale_ids:
        collection.delete(ids=stale_ids)
    return {
        "added_count": added_count,
        "updated_count": len(document_updates) - added_count,
        "metadata_updated_count": len(metadata_updates),
        "removed_count": len(stale_ids),
        "unchanged_count": len(records) - len(document_updates) - len(metadata_updates),
    }


def warmup():
    """启动预热可复用同一构建入口，确保更新和停用实际生效。"""
    return build_vector_store()


def build_filter(company_id: str, business_date: date | str):
    """由程序构造企业、启停和业务日期过滤，不能让模型直接传 where。"""
    if not isinstance(company_id, str) or not company_id.strip():
        raise BusinessException(message="请先确定当前企业")
    if isinstance(business_date, datetime):
        business_date = business_date.date()
    if isinstance(business_date, str):
        value = business_date + "-01" if len(business_date) == 7 else business_date
        try:
            business_date = date.fromisoformat(value)
        except ValueError as exc:
            raise BusinessException(message="业务日期应为 YYYY-MM 或 YYYY-MM-DD") from exc
    if not isinstance(business_date, date):
        raise BusinessException(message="请先确定业务日期")
    conditions = [
        {"company_ids": {"$contains": company_id}},
        {"enabled": True},
        {"effective_from": {"$lte": int(business_date.strftime("%Y%m%d"))}},
    ]
    return {"$and": conditions}


def _latest_versions(metadatas: list[dict]):
    selected = {}
    seen = set()
    for index, metadata in enumerate(metadatas):
        rule_id = metadata["rule_id"]
        effective_from = metadata["effective_from"]
        key = (rule_id, effective_from)
        previous = selected.get(rule_id)
        if key in seen:
            raise BusinessException(message=f"规则 {rule_id} 存在冲突的有效版本")
        seen.add(key)
        if previous is None or effective_from > previous[0]:
            selected[rule_id] = effective_from, index
    return sorted(index for _, index in selected.values())


def _agent_rule_filter(where, rule_ids):
    if rule_ids:
        return {"$and": [*where["$and"], {"rule_id": {"$in": rule_ids}}]}
    return where


def get_rules(company_id: str, business_date: date | str, allowed_rule_ids=None):
    """精确取得适用规则，本身不校验权限；业务入口请使用 get_applicable_rules。"""
    with _knowledge_lock:
        if allowed_rule_ids == []:
            return []
        where = _agent_rule_filter(build_filter(company_id, business_date), allowed_rule_ids)
        result = _get_applicable_rules(where, include=["documents", "metadatas"])
        return _rule_records(result["ids"], result["documents"], result["metadatas"])


def get_applicable_rules(db, current_user, company_id: str, business_date: date | str, allowed_rule_ids=None):
    """先按当前用户校验企业范围，再精确取得该企业该日期的适用规则。"""
    require_business_permission(db, current_user, company_id, BusinessPermission.RULES_READ)
    return get_rules(company_id, business_date, allowed_rule_ids)


def _get_applicable_rules(where, include):
    _require_synced()
    collection = get_collection()
    if collection.count() == 0:
        raise BusinessException(message="规则向量库尚未构建，请先初始化知识库")
    result = collection.get(where=where, include=include)
    indices = _latest_versions(result["metadatas"])
    return {key: [result[key][index] for index in indices] for key in ["ids", *include]}


def _rule_records(ids, documents, metadatas):
    sources = _load_catalog()
    return [
        {"id": record_id, "content": content, "metadata": {key: metadata[key] for key in METADATA_FIELDS},
         "source": sources[record_id][0].name if record_id in sources else f"{record_id}.md"}
        for record_id, content, metadata in zip(ids, documents, metadatas)
    ]


def search_rules(
    query: str,
    company_id: str,
    business_date: date | str,
    limit: int | None = None,
    strategy: str | None = None,
    allowed_rule_ids=None,
):
    """在适用范围内检索规则。段落模式的 limit 限制段落候选数。"""
    if not query.strip():
        raise BusinessException(message="检索问题不能为空")
    if limit is not None and limit < 1:
        raise BusinessException(message="检索数量必须大于零")
    strategy = strategy or settings.KB_SEARCH_STRATEGY
    if strategy not in ("dense", "passage"):
        raise BusinessException(message="不支持的规则检索策略")
    with _knowledge_lock:
        if allowed_rule_ids == []:
            return []
        where = _agent_rule_filter(build_filter(company_id, business_date), allowed_rule_ids)
        rule_ids = _get_applicable_rules(where, include=["metadatas"])["ids"]
        if not rule_ids:
            return []
        if strategy == "passage":
            return _search_passages(query, where, rule_ids, limit or settings.KB_PASSAGE_TOP_K)
        result = get_collection().query(
            query_texts=[query],
            ids=rule_ids,
            where=where,
            n_results=min(limit or 3, len(rule_ids)),
            include=["documents", "metadatas"],
        )
        return _rule_records(result["ids"][0], result["documents"][0], result["metadatas"][0])


def search_applicable_rules(db, current_user, query, company_id, business_date, limit=None, strategy=None, allowed_rule_ids=None):
    """先按当前用户校验企业范围，再在适用规则内检索。"""
    require_business_permission(db, current_user, company_id, BusinessPermission.RULES_READ)
    return search_rules(query, company_id, business_date, limit=limit, strategy=strategy, allowed_rule_ids=allowed_rule_ids)


def _search_passages(query, where, rule_ids, limit):
    """按命中的段落顺序去重，回取对应的完整规则。"""
    collection = get_passage_collection()
    count = collection.count()
    if count:
        passage_filter = {"$and": [
            *where["$and"],
            {"parent_rule_id": {"$in": rule_ids}},
        ]}
        matches = collection.query(
            query_texts=[query], where=passage_filter,
            n_results=min(limit, count), include=["metadatas"],
        )["metadatas"][0]
        if matches:
            parent_ids = list(dict.fromkeys(item["parent_rule_id"] for item in matches))
            result = get_collection().get(ids=parent_ids, where=where, include=["documents", "metadatas"])
            rules = _rule_records(result["ids"], result["documents"], result["metadatas"])
            by_id = {rule["id"]: rule for rule in rules}
            return [by_id[parent_id] for parent_id in parent_ids if parent_id in by_id]
    raise BusinessException(message="规则段落索引尚未同步，请运行知识库同步命令", code=503)


def search(query: str, company_id: str, business_date: date | str, limit: int | None = None):
    rules = search_rules(query, company_id, business_date, limit)
    return "\n\n".join(
        f"[{rule['metadata']['rule_name']} · {rule['source']}]\n{rule['content']}"
        for rule in rules
    ) or "没有找到适用的启用规则"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="规则知识库管理")
    parser.add_argument("--check", action="store_true", help="只检查规则文档，不加载模型")
    args = parser.parse_args()
    result = {"rule_count": len(load_rules())} if args.check else build_vector_store()
    print(json.dumps(result, ensure_ascii=False))
