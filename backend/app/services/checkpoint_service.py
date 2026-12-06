import asyncio

from langgraph.checkpoint.base import (
    BaseCheckpointSaver, CheckpointTuple, WRITES_IDX_MAP, get_checkpoint_id, get_checkpoint_metadata,
)
from sqlalchemy import delete, select

from app.models.graph_checkpoint import GraphCheckpoint, GraphCheckpointWrite


def thread_config(thread_id, checkpoint_id=None, namespace=""):
    configurable = {"thread_id": thread_id, "checkpoint_ns": namespace}
    if checkpoint_id:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


class SqlAlchemyCheckpointSaver(BaseCheckpointSaver):
    """通过项目的 SQLAlchemy 会话保存 LangGraph 检查点和节点写入。"""

    def __init__(self, session_factory):
        super().__init__()
        self.session_factory = session_factory

    def _tuple(self, db, row):
        writes = db.scalars(select(GraphCheckpointWrite).filter_by(
            thread_id=row.thread_id, namespace=row.namespace, checkpoint_id=row.checkpoint_id,
        ).order_by(GraphCheckpointWrite.task_path, GraphCheckpointWrite.task_id, GraphCheckpointWrite.position)).all()
        return CheckpointTuple(
            config=thread_config(row.thread_id, row.checkpoint_id, row.namespace),
            checkpoint=self.serde.loads_typed((row.state_type, row.state)),
            metadata=self.serde.loads_typed((row.metadata_type, row.metadata_payload)),
            parent_config=thread_config(row.thread_id, row.parent_id, row.namespace) if row.parent_id else None,
            pending_writes=[(item.task_id, item.channel, self.serde.loads_typed((item.value_type, item.value))) for item in writes],
        )

    def get_tuple(self, config):
        scope = config["configurable"]
        query = select(GraphCheckpoint).filter_by(thread_id=scope["thread_id"], namespace=scope.get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)
        if checkpoint_id:
            query = query.filter_by(checkpoint_id=checkpoint_id)
        with self.session_factory() as db:
            row = db.scalar(query.order_by(GraphCheckpoint.checkpoint_id.desc()).limit(1))
            return self._tuple(db, row) if row else None

    def list(self, config, *, filter=None, before=None, limit=None):
        query = select(GraphCheckpoint).order_by(GraphCheckpoint.checkpoint_id.desc())
        if config:
            scope = config["configurable"]
            query = query.filter_by(thread_id=scope["thread_id"])
            if "checkpoint_ns" in scope:
                query = query.filter_by(namespace=scope["checkpoint_ns"])
            if get_checkpoint_id(config):
                query = query.filter_by(checkpoint_id=get_checkpoint_id(config))
        if before and get_checkpoint_id(before):
            query = query.where(GraphCheckpoint.checkpoint_id < get_checkpoint_id(before))
        if limit is not None and not filter:
            query = query.limit(limit)
        if limit == 0:
            return
        with self.session_factory() as db:
            remaining = limit
            for row in db.scalars(query):
                metadata = self.serde.loads_typed((row.metadata_type, row.metadata_payload))
                if filter and any(metadata.get(key) != value for key, value in filter.items()):
                    continue
                yield self._tuple(db, row)
                if remaining is not None:
                    remaining -= 1
                    if remaining == 0:
                        break

    def put(self, config, checkpoint, metadata, new_versions):
        scope = config["configurable"]
        namespace = scope.get("checkpoint_ns", "")
        state_type, state = self.serde.dumps_typed(checkpoint)
        metadata_type, metadata_payload = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))
        with self.session_factory.begin() as db:
            db.merge(GraphCheckpoint(
                thread_id=scope["thread_id"], namespace=namespace, checkpoint_id=checkpoint["id"],
                parent_id=get_checkpoint_id(config), state_type=state_type, state=state,
                metadata_type=metadata_type, metadata_payload=metadata_payload,
            ))
        return thread_config(scope["thread_id"], checkpoint["id"], namespace)

    def put_writes(self, config, writes, task_id, task_path=""):
        scope = config["configurable"]
        thread_id, namespace, checkpoint_id = scope["thread_id"], scope.get("checkpoint_ns", ""), scope["checkpoint_id"]
        with self.session_factory.begin() as db:
            for index, (channel, value) in enumerate(writes):
                position = WRITES_IDX_MAP.get(channel, index)
                key = (thread_id, namespace, checkpoint_id, task_id, position)
                if position >= 0 and db.get(GraphCheckpointWrite, key) is not None:
                    continue
                value_type, payload = self.serde.dumps_typed(value)
                db.merge(GraphCheckpointWrite(
                    thread_id=thread_id, namespace=namespace, checkpoint_id=checkpoint_id, task_id=task_id,
                    position=position, task_path=task_path, channel=channel, value_type=value_type, value=payload,
                ))

    def delete_thread(self, thread_id):
        with self.session_factory.begin() as db:
            db.execute(delete(GraphCheckpointWrite).filter_by(thread_id=thread_id))
            db.execute(delete(GraphCheckpoint).filter_by(thread_id=thread_id))

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        rows = await asyncio.to_thread(lambda: list(self.list(config, filter=filter, before=before, limit=limit)))
        for row in rows:
            yield row

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id):
        await asyncio.to_thread(self.delete_thread, thread_id)
