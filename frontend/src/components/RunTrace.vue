<template>
    <section class="trace-view" aria-label="运行轨迹">
        <div class="trace-toolbar">
            <el-select
                :model-value="runId"
                class="trace-run-select"
                placeholder="选择对话轮次"
                aria-label="选择轨迹轮次"
                @change="$emit('select', $event)"
            >
                <el-option v-for="run in runs" :key="run.id" :value="run.id" :label="run.label" />
            </el-select>
            <el-radio-group v-model="kind" size="small" aria-label="轨迹类型">
                <el-radio-button value="all">全部</el-radio-button>
                <el-radio-button value="model">模型</el-radio-button>
                <el-radio-button value="tool">工具</el-radio-button>
            </el-radio-group>
            <el-checkbox
                v-model="showDuration"
                title="按实际调用耗时分配色块宽度；虚线表示未记录耗时"
                >时长</el-checkbox
            >
            <el-input
                v-model="search"
                class="trace-search"
                placeholder="搜索调用、参数或结果"
                :prefix-icon="Search"
                clearable
                aria-label="搜索轨迹"
            />
            <el-button
                :icon="Refresh"
                :loading="fetching"
                :disabled="!runId"
                circle
                aria-label="刷新轨迹"
                @click="loadRun"
            />
        </div>
        <el-alert v-if="error" :title="error" type="error" :closable="false" />
        <template v-if="record">
            <div class="trace-meta">
                <span v-if="record.memories?._agent">{{ record.memories._agent.name }}</span>
                <span :class="['run-status', record.status]">{{
                    traceLabels[record.status] || record.status
                }}</span>
                <span>{{ modelCount }} 次模型调用</span><span>{{ toolCount }} 次工具调用</span>
                <span v-if="traceDuration(record.memories?._timing?.elapsed_ms)"
                    >本轮 {{ traceDuration(record.memories._timing.elapsed_ms) }}</span
                >
            </div>
            <div v-if="record.children?.length || childRunId" class="trace-meta">
                <el-button v-if="childRunId" type="primary" link @click="openChild(null)">返回主运行</el-button>
                <template v-else>
                    <span>子运行</span>
                    <el-button v-for="child in record.children" :key="child.run_id" type="primary" link @click="openChild(child.run_id)">
                        {{ child.name }} · {{ traceLabels[child.status] || child.status }}
                    </el-button>
                </template>
            </div>
            <div class="trace-map" aria-label="调用顺序">
                <div v-for="lane in ['input', 'model', 'tool']" :key="lane" class="trace-lane">
                    <span class="lane-name">{{ traceLabels[lane] }}</span>
                    <div
                        class="lane-bars"
                        :style="{
                            gridTemplateColumns: traceColumns(entries, showDuration)
                        }"
                    >
                        <template v-for="entry in entries" :key="entry.id">
                            <button
                                v-if="entry.kind === lane"
                                :class="[
                                    'trace-bar',
                                    lane,
                                    {
                                        failed:
                                            entry.status === 'error' || entry.status === 'blocked',
                                        selected: selectedId === entry.id,
                                        untimed: showDuration && !hasTraceDuration(entry.duration)
                                    }
                                ]"
                                :title="`${entry.step}. ${entry.title} · ${traceDuration(entry.duration) || '未记录耗时'}`"
                                :aria-label="`查看第${entry.step}步：${entry.title}`"
                                @click="selectEntry(entry)"
                            />
                            <span v-else />
                        </template>
                    </div>
                </div>
            </div>
            <div class="trace-workspace">
                <div class="trace-rows">
                    <button
                        v-for="entry in visibleEntries"
                        :key="entry.id"
                        :class="['trace-row', { active: selectedId === entry.id }]"
                        :aria-expanded="selectedId === entry.id"
                        @click="selectEntry(entry)"
                    >
                        <span class="step-number">{{ entry.step }}</span>
                        <span :class="['kind-badge', entry.kind]">{{
                            entry.kind === 'model' ? '助手' : traceLabels[entry.kind]
                        }}</span>
                        <span
                            v-if="entry.kind !== 'model' || entry.title !== '助手'"
                            class="entry-title"
                            >{{ entry.title }}</span
                        >
                        <span class="entry-summary">{{ entry.summary }}</span>
                        <span
                            v-if="entry.unlinked"
                            class="entry-status"
                            title="旧记录缺少模型调用关联，仅按保存顺序展示"
                            >未关联</span
                        >
                        <span
                            v-if="showDuration && traceDuration(entry.duration)"
                            class="entry-duration"
                            >{{ traceDuration(entry.duration) }}</span
                        >
                        <span
                            v-if="['error', 'blocked', 'skipped', 'running', 'paused'].includes(entry.status)"
                            :class="['entry-status', entry.status]"
                            >{{ traceLabels[entry.status] }}</span
                        >
                    </button>
                    <el-empty
                        v-if="!visibleEntries.length"
                        description="没有匹配的轨迹"
                        :image-size="70"
                    />
                </div>
                <aside v-if="selected" class="trace-inspector" aria-label="步骤详情">
                    <div class="inspector-header">
                        <span :class="['kind-badge', selected.kind]">{{
                            selected.kind === 'model' ? '助手' : traceLabels[selected.kind]
                        }}</span>
                        <span
                            >第 {{ selected.step }} 步<span v-if="selected.modelIndex">
                                · 第 {{ selected.modelIndex }} 次模型调用</span
                            ></span
                        >
                        <el-button
                            text
                            :icon="Close"
                            aria-label="关闭步骤详情"
                            @click="selectedId = null"
                        />
                    </div>
                    <el-tabs v-model="detailTab" class="inspector-tabs">
                        <el-tab-pane label="概述" name="overview">
                            <dl class="trace-facts">
                                <dt>名称</dt>
                                <dd>{{ selected.title }}</dd>
                                <dt>状态</dt>
                                <dd>{{ traceLabels[selected.status] || selected.status }}</dd>
                                <template v-if="selected.unlinked"
                                    ><dt>调用关联</dt>
                                    <dd>旧记录未保存关联，仅按保存顺序展示</dd></template
                                >
                                <template v-if="selected.model"
                                    ><dt>模型</dt>
                                    <dd>{{ selected.model }}</dd></template
                                >
                                <template v-if="traceDuration(selected.duration)"
                                    ><dt>耗时</dt>
                                    <dd>{{ traceDuration(selected.duration) }}</dd></template
                                >
                                <template v-if="selected.raw?.attempt_count > 1">
                                    <dt>尝试次数</dt>
                                    <dd>{{ selected.raw.attempt_count }} 次 · 失败记录 {{ selected.raw.attempt_errors?.join('、') }}</dd>
                                </template>
                                <template v-if="selected.raw?.operation_id">
                                    <dt>操作编号</dt>
                                    <dd>{{ selected.raw.operation_id }}</dd>
                                    <dt>写入回执</dt>
                                    <dd>{{ selected.raw.receipt ? (selected.raw.receipt.current_matches ? '已提交，现值一致' : '已提交，现值需核实') : '未查到已提交回执' }}</dd>
                                </template>
                                <template v-if="selected.usage"
                                    ><dt>Token</dt>
                                    <dd>
                                        输入 {{ selected.usage.input_tokens ?? '—' }} / 输出
                                        {{ selected.usage.output_tokens ?? '—' }}
                                    </dd></template
                                >
                                <template v-if="selected.context">
                                    <dt>输入预算</dt>
                                    <dd>估算 {{ selected.context.estimated_tokens }} / {{ selected.context.input_budget }} token</dd>
                                    <template v-if="selected.context.window_messages !== undefined">
                                        <dt>上下文</dt>
                                        <dd>近期消息 {{ selected.context.window_messages }} 条 · 摘要来源 {{ selected.context.summary_sources?.length || 0 }} 个</dd>
                                    </template>
                                </template>
                                <template v-if="typeof selected.executed === 'boolean'"
                                    ><dt>工具已调用</dt>
                                    <dd>{{ selected.executed ? '是' : '否' }}</dd></template
                                >
                                <template v-if="selected.permission"
                                    ><dt>权限检查</dt>
                                    <dd>
                                        {{ selected.permission.code }} ·
                                        {{
                                            selected.permission.code === 403
                                                ? '拒绝'
                                                : selected.permission.route === 'reject_tools'
                                                  ? '拦截'
                                                  : '通过'
                                        }}
                                    </dd></template
                                >
                            </dl>
                            <h4>输出预览</h4>
                            <pre class="trace-preview">{{
                                selected.kind === 'model'
                                    ? traceText(selected.output?.content) || selected.summary
                                    : formatTraceValue(selected.output)
                            }}</pre>
                        </el-tab-pane>
                        <el-tab-pane label="预览" name="preview">
                            <h4>{{ selected.kind === 'tool' ? '调用参数' : '输入' }}</h4>
                            <pre>{{ formatTraceValue(selected.input) }}</pre>
                            <h4>{{ selected.kind === 'tool' ? '返回结果' : '输出' }}</h4>
                            <pre>{{ formatTraceValue(selected.output) }}</pre>
                        </el-tab-pane>
                        <el-tab-pane label="原始内容" name="raw">
                            <pre>{{ formatTraceValue(selected.raw) }}</pre>
                        </el-tab-pane>
                    </el-tabs>
                </aside>
            </div>
        </template>
        <div v-else class="trace-empty">
            <el-empty :description="fetching ? '正在读取轨迹…' : '选择一轮对话查看执行轨迹'" />
        </div>
    </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Close, Refresh, Search } from '@element-plus/icons-vue'
import { getRunApi } from '@/api/ai'
import {
    buildTraceEntries,
    formatTraceValue,
    hasTraceDuration,
    traceColumns,
    traceDuration,
    traceLabels,
    traceText
} from '@/utils/trace'

const props = defineProps({
    runId: { type: String, default: null },
    runs: { type: Array, default: () => [] },
    pending: Boolean
})
defineEmits(['select'])
const record = ref(null)
const childRunId = ref(null)
const fetching = ref(false)
const error = ref('')
const search = ref('')
const kind = ref('all')
const showDuration = ref(false)
const selectedId = ref(null)
const detailTab = ref('overview')
const entries = computed(() => buildTraceEntries(record.value))
const selected = computed(() => entries.value.find((entry) => entry.id === selectedId.value))
const modelCount = computed(() => entries.value.filter((entry) => entry.kind === 'model').length)
const toolCount = computed(() => entries.value.filter((entry) => entry.kind === 'tool').length)
const visibleEntries = computed(() =>
    entries.value.filter(
        (entry) =>
            (kind.value === 'all' || entry.kind === kind.value) &&
            `${entry.title} ${entry.summary}`
                .toLocaleLowerCase()
                .includes(search.value.trim().toLocaleLowerCase())
    )
)
let generation = 0
let timer
let stopped = false

const selectEntry = (entry) => {
    selectedId.value = entry.id
    detailTab.value = 'overview'
}
const loadRun = async () => {
    clearTimeout(timer)
    if (!props.runId) return
    const ticket = ++generation
    const id = childRunId.value || props.runId
    fetching.value = true
    error.value = ''
    try {
        const result = await getRunApi(id)
        if (ticket !== generation || stopped) return
        record.value = result.data
        if (props.pending) timer = setTimeout(loadRun, 2000)
    } catch (reason) {
        if (ticket === generation && !stopped) error.value = reason.message || '轨迹读取失败'
    } finally {
        if (ticket === generation && !stopped) fetching.value = false
    }
}
const openChild = (id) => {
    childRunId.value = id
    selectedId.value = null
    loadRun()
}
watch(
    () => props.runId,
    () => {
        generation += 1
        clearTimeout(timer)
        record.value = null
        childRunId.value = null
        selectedId.value = null
        search.value = ''
        error.value = ''
        fetching.value = false
        loadRun()
    },
    { immediate: true }
)
watch(
    () => props.pending,
    () => {
        if (props.runId) loadRun()
    }
)
onBeforeUnmount(() => {
    stopped = true
    generation += 1
    clearTimeout(timer)
})
</script>

<style scoped>
.trace-view {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-height: 0;
    overflow: hidden;
    background: var(--workspace-paper);
}
.trace-toolbar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    padding: 12px 0;
}
.trace-run-select {
    width: 260px;
    max-width: 100%;
}
.trace-search {
    width: 220px;
    margin-left: auto;
}
.trace-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    padding: 0 0 10px;
    color: var(--workspace-muted);
    font-size: 12px;
}
.run-status.completed {
    color: #529b2e;
}
.run-status.error,
.entry-status.error,
.entry-status.blocked {
    color: #e45a5a;
}
.trace-map {
    flex-shrink: 0;
    padding: 6px 2px 10px;
    border-block: 1px solid var(--workspace-line);
}
.trace-lane {
    display: flex;
    align-items: center;
    height: 17px;
    gap: 8px;
}
.lane-name {
    width: 30px;
    flex-shrink: 0;
    font-size: 11px;
    color: var(--workspace-muted);
}
.lane-bars {
    display: grid;
    flex: 1;
    gap: 4px;
    align-items: center;
    min-width: 0;
}
.trace-bar {
    display: block;
    height: 9px;
    min-width: 0;
    width: 100%;
    padding: 0;
    border: 0;
    border-radius: 2px;
    cursor: pointer;
}
.trace-bar.input {
    background: #c7d4e6;
}
.trace-bar.model {
    background: #9a80bb;
}
.trace-bar.tool {
    background: #e99435;
}
.trace-bar.failed {
    background: #f26363;
}
.trace-bar.selected {
    outline: 1px solid var(--el-color-primary);
    outline-offset: 2px;
}
.trace-bar.untimed {
    background: transparent;
    border: 1px dashed #b6becb;
}
.trace-workspace {
    display: flex;
    flex: 1;
    min-height: 0;
    overflow: hidden;
}
.trace-rows {
    flex: 1;
    min-width: 0;
    overflow-y: auto;
    scrollbar-gutter: stable;
    padding-top: 6px;
}
.trace-row {
    display: flex;
    width: 100%;
    align-items: center;
    gap: 10px;
    padding: 10px 8px;
    border: 0;
    border-bottom: 1px solid var(--workspace-line);
    background: var(--workspace-paper);
    cursor: pointer;
    text-align: left;
    color: var(--workspace-ink);
    font: inherit;
    font-size: 12px;
}
.trace-row:hover {
    background: #f8faff;
}
.trace-row.active {
    background: var(--el-color-primary-light-9);
}
.step-number {
    width: 22px;
    color: var(--workspace-muted);
    flex-shrink: 0;
    font-size: 11px;
}
.kind-badge {
    display: inline-block;
    border-radius: 3px;
    padding: 2px 6px;
    flex-shrink: 0;
    font-size: 12px;
    font-weight: 400;
}
.kind-badge.input {
    color: #6e88a5;
    background: #eff3f8;
}
.kind-badge.model {
    color: #8863b4;
    background: #f0ebf6;
}
.kind-badge.tool {
    color: #d38524;
    background: #fff4e6;
}
.entry-title {
    flex-shrink: 0;
    max-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: monospace;
}
.entry-summary {
    flex: 1;
    min-width: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    color: var(--workspace-muted);
}
.entry-duration,
.entry-status {
    flex-shrink: 0;
    color: var(--workspace-muted);
    font-size: 11px;
}
.trace-inspector {
    flex: 0 0 40%;
    width: 40%;
    min-width: 310px;
    max-width: 520px;
    min-height: 0;
    border-left: 1px solid var(--workspace-line);
    background: var(--workspace-paper);
    overflow: hidden;
    display: flex;
    flex-direction: column;
}
.inspector-header {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 10px 16px;
    font-size: 12px;
    color: var(--workspace-muted);
    border-bottom: 1px solid var(--workspace-line);
}
.inspector-header .el-button {
    margin-left: auto;
}
.inspector-tabs {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: 0 16px;
}
.inspector-tabs :deep(.el-tabs__header) {
    flex-shrink: 0;
    margin-bottom: 12px;
}
.inspector-tabs :deep(.el-tabs__content) {
    flex: 1;
    overflow-y: auto;
    scrollbar-gutter: stable;
}
.trace-facts {
    display: grid;
    grid-template-columns: 72px minmax(0, 1fr);
    gap: 12px;
    font-size: 12px;
    line-height: 1.6;
}
.trace-facts dt {
    color: var(--workspace-muted);
}
.trace-facts dd {
    margin: 0;
    overflow-wrap: anywhere;
}
h4 {
    font-size: 12px;
    font-weight: 500;
    color: var(--workspace-muted);
    margin: 20px 0 8px;
}
pre {
    font-size: 12px;
    line-height: 1.8;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    margin: 0 0 18px;
    color: var(--el-text-color-regular);
}
.trace-empty {
    flex: 1;
    display: grid;
    place-items: center;
}
@media (max-width: 800px) {
    .trace-search {
        width: 180px;
    }
    .trace-toolbar {
        gap: 8px;
    }
    .trace-workspace {
        position: relative;
    }
    .trace-inspector {
        position: absolute;
        inset: 0 0 0 auto;
        width: min(430px, 100%);
        min-width: 0;
        max-width: 100%;
        box-shadow: -4px 0 14px #0000000d;
    }
}
</style>
